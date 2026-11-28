"""Account-scoped writing topics and links to the read-only material library."""
import json
import hashlib
import uuid

from library import now


class TopicConflict(ValueError):
    """Another editor saved different text since the submitted revision."""


def topic_title(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("请填写选题名称。")
    return value.strip()


MATERIAL_FIELDS = ("key", "category", "title", "creator", "origin", "url", "source_path")
MATERIAL_CATEGORIES = {"idea", "peer", "published"}


def material_fingerprint(materials):
    return hashlib.sha256(json.dumps(sorted(m["key"] for m in materials)).encode()).hexdigest()



class TopicStore:
    def __init__(self, library, initialize=True):
        self.library = library
        self.db = library.db
        if not initialize:
            return
        with library.lock:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS writing_topics(
                    id TEXT PRIMARY KEY,
                    project TEXT NOT NULL,
                    title TEXT NOT NULL,
                    draft TEXT NOT NULL DEFAULT '',
                    revision INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS writing_topics_project
                    ON writing_topics(project, updated_at);
                CREATE TABLE IF NOT EXISTS topic_materials(
                    topic_id TEXT NOT NULL REFERENCES writing_topics(id),
                    key TEXT NOT NULL,
                    snapshot TEXT NOT NULL,
                    PRIMARY KEY(topic_id, key)
                );
                CREATE TABLE IF NOT EXISTS topic_create_requests(
                    project TEXT NOT NULL, request_id TEXT NOT NULL, topic_id TEXT NOT NULL,
                    payload_hash TEXT NOT NULL, PRIMARY KEY(project,request_id)
                );
                CREATE TABLE IF NOT EXISTS topic_saved_jobs(
                    topic_id TEXT NOT NULL, job_id TEXT NOT NULL,
                    PRIMARY KEY(topic_id,job_id)
                );
                CREATE TABLE IF NOT EXISTS topic_find_inputs(
                    id TEXT PRIMARY KEY, project TEXT NOT NULL, topic_id TEXT NOT NULL,
                    records TEXT
                );
                CREATE TABLE IF NOT EXISTS topic_job_inputs(
                    id TEXT PRIMARY KEY, project TEXT NOT NULL, topic_id TEXT NOT NULL,
                    sources TEXT NOT NULL
                );
            """)

    def list(self, project):
        self.library.check_project(project)
        with self.library.lock:
            rows = self.db.execute("""
                SELECT t.id, t.title, t.updated_at,
                       (SELECT count(*) FROM topic_materials m WHERE m.topic_id=t.id) AS material_count
                FROM writing_topics t WHERE t.project=?
                ORDER BY t.updated_at DESC, t.rowid DESC
            """, (project,))
            return {"items": [dict(row) for row in rows]}

    def _row(self, project, topic_id):
        self.library.check_project(project)
        if not isinstance(topic_id, str) or not topic_id:
            raise ValueError("请选择一个选题。")
        topic = self.db.execute(
            "SELECT id,title,draft,revision,updated_at FROM writing_topics WHERE project=? AND id=?",
            (project, topic_id),
        ).fetchone()
        if topic is None:
            raise ValueError("当前账号找不到这个选题。")
        return topic

    def get(self, project, topic_id):
        with self.library.lock:
            topic = dict(self._row(project, topic_id))
            materials = []
            for saved in self.db.execute(
                "SELECT key,snapshot FROM topic_materials WHERE topic_id=? ORDER BY rowid", (topic_id,)
            ):
                record = self.library.records.get(saved["key"])
                available = bool(record and record["project"] == project)
                metadata = json.loads(saved["snapshot"])
                if available:
                    metadata.update({k: record.get(k, "") for k in MATERIAL_FIELDS if k != "category"})
                    if record.get("category") in MATERIAL_CATEGORIES:
                        metadata["category"] = record["category"]
                materials.append(dict(metadata, available=available))
            return dict(topic, materials=materials, material_count=len(materials))

    def _add(self, project, topic_id, key):
        record = self.library.records.get(key)
        if not record or record["project"] != project or record.get("category") not in MATERIAL_CATEGORIES:
            raise ValueError("请选择当前账号中的点子、对标原作或已发布作品。")
        snapshot = {field: record.get(field, "") for field in MATERIAL_FIELDS}
        return self.db.execute(
            "INSERT OR IGNORE INTO topic_materials(topic_id,key,snapshot) VALUES(?,?,?)",
            (topic_id, key, json.dumps(snapshot, ensure_ascii=False)),
        ).rowcount

    def create(self, project, title, key=None, from_job_id=None, request_id=None):
        self.library.check_project(project)
        title = topic_title(title)
        if request_id is not None and (not isinstance(request_id,str) or not 1 <= len(request_id) <= 128):
            raise ValueError("新建选题请求无效，请重新打开新建窗口。")
        signature = hashlib.sha256(json.dumps([title,key,from_job_id],ensure_ascii=False).encode()).hexdigest()
        topic_id = uuid.uuid4().hex
        with self.library.lock, self.db:
            if request_id:
                previous = self.db.execute("SELECT topic_id,payload_hash FROM topic_create_requests WHERE project=? AND request_id=?",
                                           (project,request_id)).fetchone()
                if previous:
                    if previous["payload_hash"] != signature:
                        raise ValueError("这次新建请求已经保存了其他内容，请重新打开新建窗口。")
                    return self.get(project,previous["topic_id"])
            self.db.execute("INSERT INTO writing_topics(id,project,title,updated_at) VALUES(?,?,?,?)",
                            (topic_id, project, title, now()))
            if key is not None:
                self._add(project, topic_id, key)
            if from_job_id is not None:
                saved = self.db.execute("SELECT kind,result FROM jobs WHERE id=? AND project=? AND status='completed'",
                                        (from_job_id,project)).fetchone()
                if saved is None:
                    raise ValueError("当前账号找不到可保存的探索结果。")
                result = json.loads(saved["result"])
                cited = {c.get("source_id") for c in result.get("citations", [])}
                for source in result.get("sources", []):
                    record = self.library.records.get(source.get("key"))
                    if (source.get("source_id") in cited and record and record["project"] == project
                            and record.get("category") in MATERIAL_CATEGORIES):
                        self._add(project, topic_id,record["key"])
                if saved["kind"] == "draft":
                    self.db.execute("UPDATE writing_topics SET draft=? WHERE id=?", (result.get("markdown", ""),topic_id))
                self.db.execute("INSERT INTO topic_saved_jobs VALUES(?,?)", (topic_id,from_job_id))
            if request_id:
                self.db.execute("INSERT INTO topic_create_requests VALUES(?,?,?,?)",(project,request_id,topic_id,signature))
            return self.get(project, topic_id)

    def save(self, project, topic_id, revision, title, draft):
        title = topic_title(title)
        if not isinstance(draft, str) or type(revision) is not int or revision < 1:
            raise ValueError("草稿或版本无效，请重新打开选题。")
        with self.library.lock, self.db:
            current = self._row(project, topic_id)
            if current["title"] == title and current["draft"] == draft:
                return self.get(project, topic_id)
            changed = self.db.execute("""
                UPDATE writing_topics SET title=?,draft=?,revision=revision+1,updated_at=?
                WHERE project=? AND id=? AND revision=?
            """, (title, draft, now(), project, topic_id, revision)).rowcount
            if not changed:
                raise TopicConflict("这个选题已在另一个窗口修改，请先核对最新草稿。")
            return self.get(project, topic_id)

    def set_material(self, project, topic_id, key, add):
        if type(add) is not bool or not isinstance(key, str) or not key.startswith(str(project) + ":"):
            raise ValueError("请指定当前账号的材料和加入或移出操作。")
        with self.library.lock, self.db:
            self._row(project, topic_id)
            if add:
                changed = self._add(project, topic_id, key)
            else:
                changed = self.db.execute("DELETE FROM topic_materials WHERE topic_id=? AND key=?",
                                          (topic_id, key)).rowcount
            if changed:
                self.db.execute("UPDATE writing_topics SET updated_at=? WHERE project=? AND id=?",
                                (now(), project, topic_id))
            return self.get(project, topic_id)

    def find(self, runtime, project, topic_id, revision, brief=""):
        if not isinstance(brief, str):
            raise ValueError("请用文字填写找材料要求。")
        with self.library.lock, self.db:
            topic = self.get(project, topic_id)
            if type(revision) is not int or revision != topic["revision"]:
                raise TopicConflict("选题已更新，请先保存后再找材料。")
            baseline = material_fingerprint(topic["materials"])
            signature = [project, topic_id, topic["title"], brief, baseline,
                         self.library.health.get("refreshed_at", "")]
            input_id = hashlib.sha256(json.dumps(signature, ensure_ascii=False).encode()).hexdigest()
            self.db.execute("INSERT OR IGNORE INTO topic_find_inputs VALUES(?,?,?,NULL)",
                            (input_id, project, topic_id))
            payload = {"topic_id":topic_id, "topic_title":topic["title"], "topic_revision":revision,
                       "material_baseline":baseline, "find_input_id":input_id, "brief":brief,
                       "question":topic["title"]}
            return runtime.create(project, "materials", payload)

    def apply_found(self, project, payload, result, job_id):
        topic = self.get(project, payload["topic_id"])
        application = {"status":"applied", "added":[], "skipped":[]}
        if (topic["title"] != payload["topic_title"] or
                material_fingerprint(topic["materials"]) != payload["material_baseline"]):
            application["status"] = "stale"
            application["message"] = "查找期间题名或材料发生变化，结果已保留，请重新查找以加入当前选题。"
            return application
        if not result.get("selected_materials"):
            application["status"] = "insufficient_evidence"
            return application
        frozen = find_sources(self.library, project, payload)
        by_key = {r["key"]:r for r in frozen or []}
        existing = {m["key"] for m in topic["materials"]}
        for selected in result["selected_materials"][:8]:
            key = selected["key"]
            source = by_key.get(key)
            current = self.library.records.get(key)
            quote = selected.get("quote")
            if not source or not isinstance(quote, str) or not quote.strip() or quote not in source.get("body", ""):
                raise ValueError("自动选材引用未通过候选原文核对。")
            if key in existing:
                continue
            if not current or current["project"] != project or current.get("category") not in MATERIAL_CATEGORIES:
                application["skipped"].append({"key":key,"reason":"原文已移除或归属改变"})
                continue
            if quote not in current.get("body", ""):
                application["skipped"].append({"key":key,"reason":"候选原文已经更新，需重新核对"})
                continue
            if len(existing) >= 24:
                application["skipped"].append({"key":key,"reason":"本题已达24条材料"})
                continue
            snapshot = {field:current.get(field, "") for field in MATERIAL_FIELDS}
            snapshot.update(selection_origin="ai", selection_reason=selected["reason"],
                            selection_quote=selected["quote"], selection_job_id=job_id,
                            selection_body_status=source.get("body_status", ""))
            self.db.execute("INSERT OR IGNORE INTO topic_materials VALUES(?,?,?)",
                            (topic["id"],key,json.dumps(snapshot,ensure_ascii=False)))
            existing.add(key)
            application["added"].append(key)
        if application["added"]:
            self.db.execute("UPDATE writing_topics SET updated_at=? WHERE id=?", (now(),topic["id"]))
        return application

    def start(self, runtime, project, topic_id, kind, revision, brief=""):
        if kind not in ("ask", "draft") or not isinstance(brief, str):
            raise ValueError("请选择分析本题材料或写口播稿。")
        with self.library.lock, self.db:
            topic = self.get(project, topic_id)
            if type(revision) is not int or revision != topic["revision"]:
                raise TopicConflict("选题已更新，请先保存或重新打开后再创作。")
            if len(topic["materials"]) > 24:
                raise ValueError("本题超过24条材料，请先调整到24条以内再创作。")
            records, skipped = [], []
            for material in topic["materials"]:
                if material["available"]:
                    record = self.library.get(material["key"], project)
                    if record.get("body", "").strip():
                        records.append(record)
                        continue
                skipped.append(dict(material, reason="原文不存在或没有可分析正文"))
            if not records:
                raise ValueError("本题还没有可分析正文，请先添加有原文的材料。")
            serialized = json.dumps(records, ensure_ascii=False, sort_keys=True)
            input_id = hashlib.sha256((project + topic_id + serialized).encode()).hexdigest()
            self.db.execute("INSERT OR IGNORE INTO topic_job_inputs VALUES(?,?,?,?)",
                            (input_id, project, topic_id, serialized))
            payload = {"topic_id": topic_id, "topic_scope": True, "topic_input_id": input_id,
                       "topic_title": topic["title"], "topic_revision": revision,
                       "keys": [r["key"] for r in records], "skipped_sources": skipped,
                       "original_draft": topic["draft"], "brief": brief,
                       "question": "围绕选题《" + topic["title"] + "》" + (
                           "综合分析本题材料。梳理本人点子、对标做法、已发作品各能支持什么，指出可讲内容和证据缺口。"
                           if kind == "ask" else "写一份面向本账号听众的待确认口播稿。")}
            return runtime.create(project, kind, payload)

    def jobs(self, runtime, project, topic_id):
        with self.library.lock:
            self._row(project, topic_id)
            rows = self.db.execute("SELECT id FROM jobs WHERE project=? AND (json_extract(payload,'$.topic_id')=? OR id IN (SELECT job_id FROM topic_saved_jobs WHERE topic_id=?)) ORDER BY created_at DESC,rowid DESC",
                                   (project, topic_id, topic_id)).fetchall()
            return {"items": [runtime.get(project, row["id"]) for row in rows]}


def topic_sources(library, project, payload):
    """Read the immutable input shared by the first attempt and all retries."""
    topic_id, input_id = payload.get("topic_id"), payload.get("topic_input_id")
    with library.lock:
        if not topic_id or payload.get("topic_scope") is not True:
            raise ValueError("请从本题的创作按钮提交任务。")
        if not library.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='topic_job_inputs'").fetchone():
            raise ValueError("请从本题的创作按钮提交任务。")
        row = library.db.execute("SELECT id FROM writing_topics WHERE id=? AND project=?", (topic_id, project)).fetchone()
        if row is None:
            raise ValueError("当前账号找不到这个选题。")
        saved = library.db.execute("SELECT sources FROM topic_job_inputs WHERE id=? AND project=? AND topic_id=?",
                                   (input_id, project, topic_id)).fetchone()
        if saved is None:
            raise ValueError("本题创作输入已缺失，请重新提交。")
        records = json.loads(saved["sources"])
        if not records or payload.get("keys") != [r["key"] for r in records]:
            raise ValueError("本题材料与保存的创作输入不一致。")
        return records


def find_sources(library, project, payload, records=None):
    """Validate a search request and preserve the first candidate snapshot for retries."""
    with library.lock:
        if not library.db.execute("SELECT name FROM sqlite_master WHERE name='topic_find_inputs'").fetchone():
            raise ValueError("请从选题里的自动找材料入口提交。")
        topic = library.db.execute("SELECT id FROM writing_topics WHERE project=? AND id=?",
                                   (project,payload.get("topic_id"))).fetchone()
        row = library.db.execute("SELECT records FROM topic_find_inputs WHERE id=? AND project=? AND topic_id=?",
                                 (payload.get("find_input_id"),project,payload.get("topic_id"))).fetchone()
        if not topic or row is None:
            raise ValueError("当前账号找不到这次选材输入。")
        if row["records"] is not None:
            return json.loads(row["records"])
        if records is not None:
            with library.db:
                library.db.execute("UPDATE topic_find_inputs SET records=? WHERE id=? AND records IS NULL",
                                   (json.dumps(records,ensure_ascii=False),payload["find_input_id"]))
            return records
        return None

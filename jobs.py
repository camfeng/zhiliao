"""Durable, project-scoped jobs and source-change handling for the workbench."""
import hashlib
import json
import logging
import threading
import time
import uuid
from pathlib import Path

from capture import extract_url
from library import PROJECTS, now

KINDS = {"ask", "dissect", "topics", "draft", "capture", "materials"}
ACTIVE = {"queued", "running"}
LOG = logging.getLogger("zhiliao.jobs")


class JobCancelled(Exception):
    pass


def body_hash(record):
    return hashlib.sha256((record.get("body", "") + "\n" + record.get("caption", "")).encode()).hexdigest()


class Runtime:
    def __init__(self, library, ai=None, capture=None, start=False, recover_running=False):
        self.library = library
        self.lock = library.lock
        self.db = library.db
        self.stop_event = threading.Event()
        self.wake = threading.Event()
        self.threads = []
        self.committing_captures = set()
        self.job_dir = library.data / "jobs"
        self.job_dir.mkdir(exist_ok=True)
        if ai is None:
            from ai_engine import AIEngine
            ai = AIEngine(library)
        if capture is None:
            from capture import CaptureEngine
            capture = CaptureEngine(library)
        self.ai, self.capture = ai, capture
        with self.lock, self.db:
            self.db.executescript("""
            CREATE TABLE IF NOT EXISTS jobs(
              id TEXT PRIMARY KEY, project TEXT NOT NULL, kind TEXT NOT NULL,
              status TEXT NOT NULL, payload TEXT NOT NULL, progress TEXT NOT NULL,
              result TEXT, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
              dedup TEXT NOT NULL, automatic INTEGER NOT NULL DEFAULT 0);
            CREATE INDEX IF NOT EXISTS jobs_project_time ON jobs(project,created_at);
            CREATE TABLE IF NOT EXISTS settings(project TEXT PRIMARY KEY,payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS analyses(
              project TEXT NOT NULL,key TEXT NOT NULL,body_hash TEXT NOT NULL,
              job_id TEXT NOT NULL,payload TEXT NOT NULL,created_at TEXT NOT NULL,
              PRIMARY KEY(project,key));
            CREATE TABLE IF NOT EXISTS seen_records(project TEXT,key TEXT,body_hash TEXT,
              PRIMARY KEY(project,key));
            CREATE TABLE IF NOT EXISTS runtime_meta(key TEXT PRIMARY KEY,value TEXT);
            """)
            if recover_running:
                self.db.execute("UPDATE jobs SET status='failed',error=?,progress=?,updated_at=? WHERE status='running'", ("上一次服务在任务执行期间退出。结果未标为完成，可点击重试。", "服务重启，等待手动重试", now()))
        self.last_signature = None
        self.last_scan_error = ""
        self.establish_baseline()
        if start:
            self.start()

    def settings(self, project, update=None):
        self.library.check_project(project)
        with self.lock:
            row = self.db.execute("SELECT payload FROM settings WHERE project=?", (project,)).fetchone()
            settings = {"auto_refresh": True, "auto_analyze": False, "auto_capture": False}
            if row:
                settings.update(json.loads(row["payload"]))
            if update is not None:
                for key in ("auto_refresh", "auto_analyze", "auto_capture"):
                    if key in update:
                        if not isinstance(update[key], bool):
                            raise ValueError("自动处理设置必须是开关值。")
                        settings[key] = update[key]
                with self.db:
                    self.db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (project, json.dumps(settings)))
                    if "auto_refresh" in update:
                        for other in PROJECTS:
                            if other == project:
                                continue
                            old = self.db.execute("SELECT payload FROM settings WHERE project=?", (other,)).fetchone()
                            other_settings = json.loads(old["payload"]) if old else {}
                            other_settings["auto_refresh"] = settings["auto_refresh"]
                            self.db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (other, json.dumps(other_settings)))
            settings["refresh_interval_seconds"] = 60
            settings["daily_capture_limit_per_creator"] = 5
            return settings

    def establish_baseline(self):
        """First install records all existing material without starting a mass AI run."""
        with self.lock:
            count = self.db.execute("SELECT COUNT(*) FROM seen_records").fetchone()[0]
            if count == 0 and self.library.records:
                with self.db:
                    self.db.executemany("INSERT OR REPLACE INTO seen_records VALUES(?,?,?)", [(r["project"], r["key"], body_hash(r)) for r in self.library.records.values()])

    def refresh(self, force=False):
        result = self.library.refresh()
        with self.lock:
            migration = self.db.execute("SELECT value FROM runtime_meta WHERE key='vault_categories_v2'").fetchone()
            if not migration:
                # Broadening the Obsidian adapter is a historical backfill, not new content.
                with self.db:
                    self.db.executemany("INSERT OR REPLACE INTO seen_records VALUES(?,?,?)", [(r["project"], r["key"], body_hash(r)) for r in self.library.records.values() if r.get("vault_source")])
                    self.db.execute("INSERT INTO runtime_meta VALUES('vault_categories_v2','done')")
        self.observe_records()
        self.last_signature = self.source_signature()
        self.last_scan_error = ""
        return result

    def observe_records(self):
        """Add automatic work only for genuinely new/changed text, once per hash."""
        with self.lock, self.db:
            previous = {r["key"]: r["body_hash"] for r in self.db.execute("SELECT key,body_hash FROM seen_records")}
            enabled = {p: self.settings(p)["auto_analyze"] for p in PROJECTS}
            seen = []
            submitted = 0
            for record in self.library.records.values():
                digest = body_hash(record)
                if previous.get(record["key"]) == digest:
                    continue
                project = record["project"]
                if record["body"] and record.get("default_visible", True) and enabled[project]:
                    try:
                        self._create(project, "dissect", {"keys": [record["key"]]}, automatic=True)
                    except ValueError as exc:
                        LOG.warning("Auto-analysis deferred: %s", exc)
                        break  # Unseen rows are retried on the next scan.
                    submitted += 1
                seen.append((project, record["key"], digest))
            self.db.executemany("INSERT OR REPLACE INTO seen_records VALUES(?,?,?)", seen)
            return submitted

    def source_signature(self):
        paths = [Path(self.library.config["ai_archive"]), Path(self.library.config["ai_vault"]) / ".system/active-index.json", Path(self.library.config["monitor_root"]) / "config/watchlist.json"]
        paths.extend((Path(self.library.config["monitor_root"]) / "data").glob("douyin-monitor-*.json"))
        paths.extend(self.library.data.glob("inbox/*/*.json"))
        vault = Path(self.library.config["ai_vault"])
        if vault.is_dir():
            paths.extend(p for p in vault.rglob("*.md") if not any(part.startswith(".") for part in p.relative_to(vault).parts) and not p.is_symlink())
        watch = Path(self.library.config["monitor_root"]) / "config/watchlist.json"
        if watch.is_file():
            try:
                paths.extend(Path(e["output_markdown"]) for e in json.loads(watch.read_text(encoding="utf-8")).get("creators", []) if e.get("output_markdown"))
            except (OSError, ValueError, KeyError):
                pass
        marks = []
        for path in sorted(set(paths)):
            try:
                stat = path.stat()
                marks.append((str(path), stat.st_mtime_ns, stat.st_size))
            except OSError:
                marks.append((str(path), None, None))
        return hashlib.sha256(json.dumps(marks).encode()).hexdigest()

    def start(self):
        if self.threads:
            return
        self.last_signature = self.source_signature()
        for lane in ("ai", "capture", "watcher"):
            thread = threading.Thread(target=self._watch if lane == "watcher" else self._worker, args=() if lane == "watcher" else (lane,), name="zhiliao-" + lane, daemon=True)
            self.threads.append(thread)
            thread.start()

    def close(self):
        self.stop_event.set()
        self.wake.set()
        for thread in self.threads:
            thread.join(timeout=3)

    def create(self, project, kind, payload=None, automatic=False):
        with self.lock, self.db:
            return self._create(project, kind, payload, automatic)

    def _create(self, project, kind, payload, automatic=False):
        self.library.check_project(project)
        if kind not in KINDS or not isinstance(payload or {}, dict):
            raise ValueError("任务类型或输入无效。")
        payload = dict(payload or {})
        if len(json.dumps(payload, ensure_ascii=False)) > 50000:
            raise ValueError("任务输入过长，请缩短到 5 万字以内。")
        keys = payload.get("keys", [])
        if not isinstance(keys, list) or len(keys) > 24 or not all(isinstance(k, str) for k in keys):
            raise ValueError("每次最多选择 24 条材料。")
        if kind == "materials":
            from topics import find_sources
            find_sources(self.library, project, payload)
        elif payload.get("topic_id") or payload.get("topic_scope") or payload.get("topic_input_id"):
            from topics import topic_sources
            if kind not in ("ask", "draft"):
                raise ValueError("本题创作仅支持材料分析和口播稿。")
            topic_sources(self.library, project, payload)
        else:
            for key in keys:
                self.library.get(key, project)
        if kind == "dissect" and len(keys) != 1:
            raise ValueError("单次拆解请选择一条材料，批量请使用批量拆解。")
        if kind == "capture":
            if payload.get("request_id"):
                matches = [r for r in self.library.requests(project) if r["id"] == int(payload["request_id"])]
                if not matches:
                    raise ValueError("找不到当前账号的采集请求。")
                if payload.get("url") and extract_url(payload["url"]) != matches[0]["url"]:
                    raise ValueError("采集请求与所提供的链接不一致。")
                payload["url"] = matches[0]["url"]
                payload.setdefault("note", matches[0]["note"])
            saved = self.library.request_capture(project, str(payload.get("url", "")).replace("\\:", ":"), payload.get("note", ""))
            payload["url"] = saved["url"]
            payload["limit"] = min(5, max(1, int(payload.get("limit", 5))))
        dedup_data = {"project": project, "kind": kind, "payload": payload}
        if kind == "dissect":
            dedup_data["body_hash"] = body_hash(self.library.get(keys[0], project))
        digest = hashlib.sha256(json.dumps(dedup_data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        existing = self.db.execute("SELECT id FROM jobs WHERE dedup=? AND status IN ('queued','running') ORDER BY created_at DESC LIMIT 1", (digest,)).fetchone()
        if existing:
            return self.get(project, existing["id"])
        if automatic and kind == "dissect":
            previous = self.db.execute("SELECT body_hash,job_id FROM analyses WHERE project=? AND key=?", (project, keys[0])).fetchone()
            if previous and previous["body_hash"] == dedup_data["body_hash"]:
                return self.get(project, previous["job_id"])
        queued = self.db.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0]
        if queued >= 100:
            raise ValueError("当前队列已有 100 个任务，请完成一批后再添加。")
        job_id, timestamp = uuid.uuid4().hex, now()
        self.db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (job_id, project, kind, "queued", json.dumps(payload, ensure_ascii=False), "等待处理", None, None, timestamp, timestamp, digest, int(automatic)))
        self.wake.set()
        return self.get(project, job_id)

    def get(self, project, job_id):
        self.library.check_project(project)
        with self.lock:
            row = self.db.execute("SELECT * FROM jobs WHERE id=? AND project=?", (job_id, project)).fetchone()
            if not row:
                raise ValueError("找不到当前账号的任务。")
            result = dict(row)
            result["payload"] = json.loads(result["payload"])
            result["result"] = json.loads(result["result"]) if result["result"] else None
            result["automatic"] = bool(result["automatic"])
            return result

    def list(self, project, limit=80):
        self.library.check_project(project)
        with self.lock:
            # Keep every active task visible even when a large batch exceeds the history page.
            rows = self.db.execute("SELECT id FROM jobs WHERE project=? AND status IN ('queued','running') ORDER BY created_at DESC", (project,)).fetchall()
            rows += self.db.execute("SELECT id FROM jobs WHERE project=? AND status NOT IN ('queued','running') ORDER BY created_at DESC LIMIT ?", (project, min(200, max(1, limit)))).fetchall()
            return {"items": [self.get(project, r["id"]) for r in rows]}

    def cancel(self, project, job_id):
        self.library.check_project(project)
        with self.lock, self.db:
            if (project, job_id) in self.committing_captures:
                raise ValueError("这条采集已开始入库，正在保存结果。")
            self.db.execute("UPDATE jobs SET status='cancelled',progress='已取消',updated_at=? WHERE id=? AND project=? AND status IN ('queued','running')", (now(), job_id, project))
            return self.get(project, job_id)

    def retry(self, project, job_id):
        job = self.get(project, job_id)
        if job["status"] in ACTIVE:
            return job
        return self.create(project, job["kind"], job["payload"], job["automatic"])

    def batch_analyze(self, project, keys, brief=""):
        self.library.check_project(project)
        if not isinstance(keys, list) or len(keys) > 24 or not all(isinstance(k, str) for k in keys):
            raise ValueError("每批最多选择 24 条材料。")
        with self.lock, self.db:
            records = [self.library.get(k, project) for k in dict.fromkeys(keys)]
            items, skipped = [], 0
            for record in records:
                if not record["body"]:
                    skipped += 1
                    continue
                payload = {"keys": [record["key"]]}
                if brief:
                    payload["brief"] = brief
                items.append(self._create(project, "dissect", payload))
            return {"items": items, "skipped": skipped}

    def _update(self, job_id, **fields):
        allowed = {"status", "progress", "result", "error"}
        if any(k not in allowed for k in fields):
            raise ValueError("无效任务字段")
        with self.lock, self.db:
            row = self.db.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row or row["status"] == "cancelled":
                raise JobCancelled("任务已取消")
            fields["updated_at"] = now()
            values = [json.dumps(v, ensure_ascii=False) if k == "result" and v is not None else v for k, v in fields.items()]
            self.db.execute("UPDATE jobs SET " + ",".join(k + "=?" for k in fields) + " WHERE id=?", values + [job_id])

    def _claim(self, lane):
        with self.lock, self.db:
            condition = "kind='capture'" if lane == "capture" else "kind!='capture'"
            row = self.db.execute("SELECT id,project FROM jobs WHERE status='queued' AND " + condition + " ORDER BY automatic ASC,created_at ASC LIMIT 1").fetchone()
            if not row:
                return None
            self.db.execute("UPDATE jobs SET status='running',progress='准备材料',updated_at=? WHERE id=?", (now(), row["id"]))
            return self.get(row["project"], row["id"])

    def run_one(self, lane="ai"):
        job = self._claim(lane)
        if not job:
            return False
        job_id = job["id"]
        directory = self.job_dir / job_id
        task_key = (job["project"], job_id)
        try:
            directory.mkdir(exist_ok=True)
            original_hashes = {} if job["payload"].get("topic_scope") else {key: body_hash(self.library.get(key, job["project"])) for key in job["payload"].get("keys", [])}
            def progress(message):
                if self.stop_event.is_set() and task_key not in self.committing_captures:
                    raise JobCancelled("服务停止，任务未完成")
                self._update(job_id, progress=str(message)[:1000])
            engine = self.capture if lane == "capture" else self.ai
            if lane == "capture":
                def begin_commit():
                    with self.lock:
                        progress("正在保存采集结果")
                        self.committing_captures.add(task_key)
                result = engine.run(job["project"], job["payload"], directory, progress, begin_commit=begin_commit)
                self.observe_records()
            else:
                result = engine.run(job["kind"], job["project"], job["payload"], directory, progress)
            progress("保存结果")
            with self.lock, self.db:
                if self.get(job["project"], job_id)["status"] == "cancelled":
                    raise JobCancelled("任务已取消")
                if job["kind"] == "materials":
                    from topics import TopicStore
                    result["material_application"] = TopicStore(self.library, initialize=False).apply_found(job["project"], job["payload"], result, job_id)
                if job["kind"] == "dissect" and result.get("status") != "insufficient_evidence":
                    key = job["payload"]["keys"][0]
                    if original_hashes[key] != body_hash(self.library.get(key, job["project"])):
                        raise ValueError("分析期间原文发生变化，请按最新版重新拆解。")
                    self.db.execute("INSERT OR REPLACE INTO analyses VALUES(?,?,?,?,?,?)", (job["project"], key, original_hashes[key], job_id, json.dumps(result, ensure_ascii=False), now()))
                self.db.execute("UPDATE jobs SET status='completed',progress='已完成',result=?,error=NULL,updated_at=? WHERE id=?", (json.dumps(result, ensure_ascii=False), now(), job_id))
        except JobCancelled:
            with self.lock, self.db:
                self.db.execute("UPDATE jobs SET status='failed',progress='服务停止，等待手动重试',error='服务在任务执行期间退出。',updated_at=? WHERE id=? AND status='running'", (now(), job_id))
        except Exception as exc:
            status = "blocked" if "Blocked" in type(exc).__name__ or getattr(exc, "blocked", False) else "failed"
            try:
                self._update(job_id, status=status, progress="需要处理连接或登录" if status == "blocked" else "执行失败，可重试", error=str(exc)[:3000])
            except JobCancelled:
                pass
            if lane == "capture" and job["automatic"] and status == "blocked" and any(s in str(exc).lower() for s in ("native pipe", "浏览器连接不可用", "chrome未连接")):
                # A global browser transport failure affects the whole scheduled batch.
                # Preserve each task, without launching the same failing bridge repeatedly.
                with self.lock, self.db:
                    self.db.execute("UPDATE jobs SET status='blocked',progress='共享浏览器连接阻塞，尚未访问页面',error=?,updated_at=? WHERE kind='capture' AND automatic=1 AND status='queued'", ("本轮首个采集任务确认浏览器桥接断连，其余任务暂未访问页面：" + str(exc)[:2000], now()))
            LOG.warning("Job %s %s: %s", job_id, status, exc)
        finally:
            with self.lock:
                self.committing_captures.discard(task_key)
        return True

    def _worker(self, lane):
        while not self.stop_event.is_set():
            if not self.run_one(lane):
                self.wake.wait(2)
                self.wake.clear()

    def _watch(self):
        while not self.stop_event.wait(60):
            try:
                if not any(self.settings(p)["auto_refresh"] for p in PROJECTS):
                    continue
                signature = self.source_signature()
                if signature != self.last_signature:
                    self.refresh()
                else:
                    self.observe_records()  # Resume overflow without rescanning unchanged sources.
            except Exception as exc:
                self.last_scan_error = str(exc)[:1000]
                LOG.warning("Source refresh failed: %s", exc)

    def analyses(self, project):
        self.library.check_project(project)
        with self.lock:
            rows = self.db.execute("SELECT * FROM analyses WHERE project=? ORDER BY created_at DESC LIMIT 200", (project,)).fetchall()
            return {"items": [dict(json.loads(r["payload"]), key=r["key"], job_id=r["job_id"], created_at=r["created_at"], stale=r["key"] not in self.library.records or body_hash(self.library.records[r["key"]]) != r["body_hash"]) for r in rows]}

    def daily_updates(self):
        """Native automation calls this. It never creates another scheduler or thread."""
        created = []
        monitor = Path(self.library.config["monitor_root"])
        watchpath = monitor / "config/watchlist.json"
        watchlist = json.loads(watchpath.read_text(encoding="utf-8")).get("creators", []) if watchpath.is_file() else []
        mapping = self.library.config.get("monitor_projects", {})
        candidates = []
        for creator in watchlist:
            project = mapping.get(creator["name"].rstrip("~"))
            if project in PROJECTS and creator.get("profile_url"):
                candidates.append((project, creator["profile_url"], creator["name"]))
        with self.lock:
            for row in self.db.execute("SELECT project,url,note FROM requests WHERE url LIKE '%/user/%'"):
                candidates.append((row["project"], row["url"], row["note"] or "工作台已关注博主"))
        seen = set()
        for project, url, name in candidates:
            url = extract_url(url)
            if not self.settings(project)["auto_capture"] or (project, url) in seen:
                continue
            seen.add((project, url))
            # A completed/blocked attempt today is not repeated by a second maintenance call.
            date = now()[:10]
            with self.lock:
                existing = self.db.execute("SELECT id FROM jobs WHERE project=? AND kind='capture' AND created_at LIKE ? AND json_extract(payload,'$.url')=? AND automatic=1", (project, date + "%", url)).fetchone()
                if not existing:
                    created.append(self.create(project, "capture", {"url": url, "note": f"每日增量：{name}，只检查最新作品；已有ID不重复采集", "limit": 5}, automatic=True))
        refreshed_at = None
        if any(self.settings(project)["auto_refresh"] for project in PROJECTS):
            self.refresh()
            refreshed_at = now()
        return {"queued": len(created), "items": created, "refreshed_at": refreshed_at}


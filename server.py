#!/usr/bin/env python3
"""Local-only HTTP application, Python standard library only."""
import argparse
import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from library import Library, ROOT, now
from topics import TopicConflict, TopicStore


def make_handler(library, runtime=None):
    topics = TopicStore(library)
    with library.lock, library.db:
        library.db.execute("""CREATE TABLE IF NOT EXISTS source_link_reports(
            project TEXT NOT NULL, key TEXT NOT NULL, url TEXT NOT NULL,
            reported_at TEXT NOT NULL, PRIMARY KEY(project,key,url))""")
        library.db.execute("""CREATE TABLE IF NOT EXISTS source_link_checks(
            project TEXT NOT NULL, key TEXT NOT NULL, url TEXT NOT NULL,
            checked_at TEXT NOT NULL, outcome TEXT NOT NULL, detail TEXT NOT NULL,
            PRIMARY KEY(project,key,url))""")

    def record_with_link_reports(project, key):
        record = library.get(key, project)
        with library.lock:
            reports = {r["url"]:r["reported_at"] for r in library.db.execute(
                "SELECT url,reported_at FROM source_link_reports WHERE project=? AND key=?", (project,key))}
            checks = {r["url"]:dict(r) for r in library.db.execute(
                "SELECT url,checked_at,outcome,detail FROM source_link_checks WHERE project=? AND key=?", (project,key))}
        record["source_links"] = [dict(link, reported_unavailable=link["url"] in reports,
                                     reported_at=reports.get(link["url"], ""),
                                     check_result=checks.get(link["url"], {}).get("outcome", ""),
                                     checked_at=checks.get(link["url"], {}).get("checked_at", ""),
                                     check_detail=checks.get(link["url"], {}).get("detail", ""))
                                  for link in record.get("source_links", [])]
        return record

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            if str(args[1] if len(args) > 1 else "") not in ("200", "304"):
                super().log_message(fmt, *args)

        def send(self, value, status=200, content_type="application/json; charset=utf-8"):
            media_type = content_type.split(";", 1)[0].strip().lower()
            if "charset=" not in content_type.lower() and (media_type.startswith("text/") or media_type in ("application/javascript", "application/json", "image/svg+xml")):
                content_type += "; charset=utf-8"
            content = json.dumps(value, ensure_ascii=False).encode() if isinstance(value, (dict, list)) else value.encode() if isinstance(value, str) else value
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(content)

        def allowed(self):
            expected = f"127.0.0.1:{self.server.server_port}"
            if self.headers.get("Host") != expected:
                self.send({"error": "仅允许本机地址访问。"}, 403)
                return False
            return True

        def do_GET(self):
            if not self.allowed():
                return
            parsed = urlsplit(self.path)
            p = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            project = p.get("project", "ai")
            try:
                if parsed.path == "/api/projects":
                    from settings import PROJECTS
                    return self.send({"projects": PROJECTS})
                if parsed.path == "/api/health":
                    return self.send({"ok": True, "app": "知料", "version": 2, "app_version": "0.1.0", "ui_revision": "public-0.1.0"})
                if parsed.path == "/api/topics":
                    return self.send(topics.list(p.get("project")))
                if parsed.path == "/api/topic":
                    return self.send(topics.get(p.get("project"), p.get("id")))
                if runtime is not None:
                    library.check_project(project)
                    if parsed.path == "/api/topic-jobs":
                        return self.send(topics.jobs(runtime, project, p.get("id")))
                    if parsed.path == "/api/ai-status":
                        status = runtime.ai.status()
                        status.setdefault("available", status.get("ready", False))
                        status.setdefault("detail", status.get("label", ""))
                        return self.send(status)
                    if parsed.path == "/api/capture-status":
                        return self.send(runtime.capture.status(project))
                    if parsed.path == "/api/jobs":
                        return self.send(runtime.list(project))
                    if parsed.path == "/api/job":
                        return self.send(runtime.get(project, p.get("id", "")))
                    if parsed.path == "/api/settings":
                        return self.send(runtime.settings(project))
                    if parsed.path == "/api/analyses":
                        return self.send(runtime.analyses(project))
                if parsed.path == "/api/stats":
                    library.check_project(project)
                    return self.send(library.stats(project))
                if parsed.path == "/api/search":
                    return self.send(library.search(project=project, q=p.get("q", "")[:1000], creator=p.get("creator", ""), kind=p.get("kind", ""), body=p.get("body", ""), selected=p.get("selected") == "true", sort=p.get("sort", "relevance"), offset=int(p.get("offset", 0)), limit=int(p.get("limit", 30)), category=p.get("category", ""), media_format=p.get("format", ""), scope=p.get("scope", "")))
                if parsed.path == "/api/record":
                    return self.send(record_with_link_reports(project, p.get("key")))
                if parsed.path == "/api/requests":
                    return self.send(library.requests(project))
                if parsed.path == "/api/pending":
                    return self.send(library.pending(project))
                if parsed.path.startswith("/api/"):
                    return self.send({"error": "接口不存在。"}, 404)
                file = (ROOT / "static" / ("index.html" if parsed.path == "/" else parsed.path.lstrip("/"))).resolve()
                if not file.is_relative_to((ROOT / "static").resolve()) or not file.is_file():
                    return self.send({"error": "文件不存在。"}, 404)
                return self.send(file.read_bytes(), content_type=mimetypes.guess_type(file.name)[0] or "application/octet-stream")
            except (ValueError, KeyError, TypeError) as exc:
                self.send({"error": str(exc)}, 400)

        def do_POST(self):
            if not self.allowed():
                return
            expected = f"http://127.0.0.1:{self.server.server_port}"
            if self.headers.get("Origin") != expected or not self.headers.get("Content-Type", "").startswith("application/json"):
                return self.send({"error": "请求来源不匹配。"}, 403)
            try:
                length = int(self.headers.get("Content-Length", 0))
                if length < 1 or length > 20_000_000:
                    return self.send({"error": "文件为空或超过 20MB。"}, 413)
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError("请求需要包含当前账号和操作内容。")
                project = data.get("project")
                library.check_project(project)
                path = urlsplit(self.path).path
                if path == "/api/source-link-report":
                    key, url, unavailable = data.get("key"), data.get("url"), data.get("unavailable")
                    record = record_with_link_reports(project, key)
                    if type(unavailable) is not bool or url not in {link["url"] for link in record["source_links"]}:
                        raise ValueError("请选择这条资料实际留存的入口。")
                    with library.lock, library.db:
                        if unavailable:
                            library.db.execute("INSERT OR REPLACE INTO source_link_reports VALUES(?,?,?,?)",
                                               (project,key,url,now()))
                        else:
                            library.db.execute("DELETE FROM source_link_reports WHERE project=? AND key=? AND url=?",
                                               (project,key,url))
                    return self.send(record_with_link_reports(project, key))
                if path == "/api/topic-create":
                    return self.send(topics.create(project, data.get("title"), data.get("key"), data.get("from_job_id"), data.get("request_id")))
                if path == "/api/topic-save":
                    return self.send(topics.save(project, data.get("id"), data.get("revision"), data.get("title"), data.get("draft")))
                if path == "/api/topic-material":
                    return self.send(topics.set_material(project, data.get("id"), data.get("key"), data.get("add")))
                if runtime is not None:
                    if path == "/api/topic-find":
                        return self.send(topics.find(runtime, project, data.get("id"), data.get("revision"), data.get("brief", "")))
                    if path == "/api/topic-run":
                        return self.send(topics.start(runtime, project, data.get("id"), data.get("kind"), data.get("revision"), data.get("brief", "")))
                    if path == "/api/jobs":
                        return self.send(runtime.create(project, data.get("kind"), data.get("payload", {})))
                    if path == "/api/capture":
                        return self.send(runtime.create(project, "capture", {k: v for k, v in data.items() if k != "project"}))
                    if path == "/api/job-cancel":
                        return self.send(runtime.cancel(project, data["id"]))
                    if path == "/api/job-retry":
                        return self.send(runtime.retry(project, data["id"]))
                    if path == "/api/batch-analyze":
                        return self.send(runtime.batch_analyze(project, data.get("keys", []), data.get("brief", "")))
                    if path == "/api/settings":
                        return self.send(runtime.settings(project, data))
                    if path == "/api/maintenance":
                        return self.send(runtime.daily_updates())
                if path == "/api/refresh":
                    if runtime:
                        runtime.refresh(force=True)
                    else:
                        library.refresh()
                    return self.send(library.stats(project))
                if path == "/api/annotation":
                    return self.send(library.annotation(data["key"], data.get("selected"), data.get("note"), project))
                if path == "/api/import":
                    library.import_data(data["payload"], project, data.get("filename", "导入材料"))
                    if runtime:
                        runtime.observe_records()
                    return self.send(library.stats(project))
                if path == "/api/request":
                    return self.send(library.request_capture(project, data["url"], data.get("note", "")))
                if path == "/api/resolve-request":
                    return self.send(library.resolve_request(project, data["id"], data["url"]))
                if path == "/api/export":
                    return self.send({"markdown": library.export(project, data.get("keys"), data.get("question", ""), data.get("mode", "选材整理"))})
                return self.send({"error": "接口不存在。"}, 404)
            except TopicConflict as exc:
                self.send({"error": str(exc)}, 409)
            except (ValueError, KeyError, TypeError) as exc:
                self.send({"error": str(exc)}, 400)
            except Exception:
                self.send({"error": "操作失败，已保存的数据仍保留；请查看服务日志。"}, 500)
                raise

    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8771)
    args = parser.parse_args()
    library = Library()
    # Bind before recovering jobs, so a duplicate launch cannot disturb a live worker.
    server = ThreadingHTTPServer(("127.0.0.1", args.port), BaseHTTPRequestHandler)
    from jobs import Runtime
    runtime = Runtime(library, recover_running=True)
    runtime.refresh(force=True)
    runtime.start()
    server.RequestHandlerClass = make_handler(library, runtime)
    print(f"知料已启动：http://127.0.0.1:{args.port}（仅本机）", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        runtime.close()
        server.server_close()


if __name__ == "__main__":
    main()

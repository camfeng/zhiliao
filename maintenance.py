#!/usr/bin/env python3
"""Wake the local service and enqueue today's incremental creator updates."""
import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = "http://127.0.0.1:8771"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def request(path, payload=None):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode() if payload is not None else None, headers={"Origin": BASE, "Content-Type": "application/json"})
    with OPENER.open(req, timeout=30) as response:
        return json.load(response)


def ensure_service():
    try:
        health = request("/api/health")
        if health.get("app") == "知料" and health.get("version", 0) >= 2:
            return
        raise RuntimeError("8771 端口运行的是旧版本，请先重启知料。")
    except (urllib.error.URLError, ConnectionError):
        runtime = ROOT / ".runtime"
        runtime.mkdir(exist_ok=True)
        with (runtime / "server.log").open("ab") as log:
            subprocess.Popen([sys.executable, str(ROOT / "server.py"), "--port", "8771"], cwd=ROOT, stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
        for _ in range(30):
            try:
                if request("/api/health").get("version", 0) >= 2:
                    return
            except (urllib.error.URLError, ConnectionError):
                pass
            time.sleep(.5)
        raise RuntimeError("知料服务未启动，请查看 .runtime/server.log。")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--status", action="store_true", help="只回读当前待处理/受阻任务")
    parser.add_argument("--once", action="store_true", help="执行一次增量排队")
    args = parser.parse_args()
    ensure_service()
    if not args.status:
        result = request("/api/maintenance", {"project": "ai"})
        print(json.dumps({"queued": result["queued"], "refreshed_at": result["refreshed_at"]}, ensure_ascii=False))
    jobs = []
    for project in ("ai", "parenting"):
        jobs.extend(request("/api/jobs?project=" + project)["items"])
    print(json.dumps({"active": [{"id": j["id"], "project": j["project"], "kind": j["kind"], "progress": j["progress"]} for j in jobs if j["status"] in ("queued", "running")], "blocked": [{"id": j["id"], "project": j["project"], "error": j["error"]} for j in jobs if j["status"] == "blocked"], "completed": sum(j["status"] == "completed" for j in jobs)}, ensure_ascii=False))


if __name__ == "__main__":
    main()

import json
import tempfile
import unittest
from pathlib import Path

from jobs import Runtime, body_hash
from library import Library


class FakeAI:
    def __init__(self):
        self.calls = 0

    def status(self):
        return {"available": True, "provider": "test"}

    def run(self, kind, project, payload, directory, progress):
        self.calls += 1
        progress("测试中")
        return {"title": "原文分析", "markdown": "仅测试队列持久化，不是模型质量验收。", "tags": ["测试分类"], "sources": [{"source_id": "S1", "key": payload.get("keys", [""])[0]}], "citations": [], "provider": "test", "missing_facts": []}


class FakeCapture:
    def status(self):
        return {"available": False}

    def run(self, project, payload, directory, progress, begin_commit=None):
        class CaptureBlocked(Exception):
            pass
        raise CaptureBlocked("浏览器连接不可用")


class JobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        archive = self.root / "archive.jsonl"
        archive.write_text(json.dumps({"id": "100", "author": "博主", "_account": "博主", "title": "AI 剪辑", "transcript": "这是一条真实测试文稿。"}), encoding="utf-8")
        vault = self.root / "vault"
        (vault / ".system").mkdir(parents=True)
        (vault / ".system/active-index.json").write_text('{"entries":[]}', encoding="utf-8")
        self.monitor = self.root / "monitor"
        (self.monitor / "config").mkdir(parents=True)
        (self.monitor / "data").mkdir()
        (self.monitor / "config/watchlist.json").write_text(json.dumps({"creators": [{"name": "亲子博主", "profile_url": "https://www.douyin.com/user/example"}]}), encoding="utf-8")
        self.library = Library(self.root, {"ai_archive": str(archive), "ai_vault": str(vault), "monitor_root": str(self.monitor), "monitor_projects": {"亲子博主": "parenting"}})
        self.library.refresh()
        self.ai = FakeAI()
        self.runtime = Runtime(self.library, self.ai, FakeCapture())

    def tearDown(self):
        self.runtime.close()
        self.library.db.close()
        self.temp.cleanup()

    def test_initial_material_does_not_trigger_mass_analysis(self):
        before = self.library.db.total_changes
        self.runtime.observe_records()
        self.assertEqual(self.library.db.total_changes, before)
        self.assertEqual(self.runtime.list("ai")["items"], [])

    def test_queue_overflow_is_observed_again_after_a_slot_is_free(self):
        self.runtime.settings("ai", {"auto_analyze": True})
        jobs = [self.runtime.create("ai", "ask", {"question": str(i)}) for i in range(100)]
        self.library.import_data({"works": [{"id": "555", "transcript": "刚入库的作品"}]}, "ai", "new.json")
        self.assertEqual(self.runtime.observe_records(), 0)
        self.runtime.cancel("ai", jobs[0]["id"])
        self.assertEqual(self.runtime.observe_records(), 1)
        self.assertEqual(self.runtime.observe_records(), 0)

    def test_job_completion_persisted_and_tag_searchable(self):
        job = self.runtime.create("ai", "dissect", {"keys": ["ai:video:100"]})
        self.assertEqual(job["status"], "queued")
        self.runtime.run_one()
        self.assertEqual(self.runtime.get("ai", job["id"])["status"], "completed")
        self.assertEqual(self.library.get("ai:video:100", "ai")["ai_tags"], ["测试分类"])
        self.assertEqual(self.library.search("ai", "测试分类")["total"], 1)
        self.assertEqual(len(self.runtime.analyses("ai")["items"]), 1)

    def test_active_duplicates_reuse_job_and_cancel_does_not_run(self):
        job = self.runtime.create("ai", "ask", {"question": "剪辑"})
        duplicate = self.runtime.create("ai", "ask", {"question": "剪辑"})
        self.assertEqual(job["id"], duplicate["id"])
        self.runtime.cancel("ai", job["id"])
        self.assertFalse(self.runtime.run_one())
        retry = self.runtime.retry("ai", job["id"])
        self.assertNotEqual(retry["id"], job["id"])

    def test_jobs_and_material_are_project_scoped(self):
        job = self.runtime.create("ai", "ask", {"question": "AI"})
        for method in (self.runtime.get, self.runtime.cancel, self.runtime.retry):
            with self.assertRaises(ValueError):
                method("parenting", job["id"])
        with self.assertRaises(ValueError):
            self.runtime.create("parenting", "dissect", {"keys": ["ai:video:100"]})

    def test_new_import_auto_analyzed_once(self):
        self.runtime.settings("ai", {"auto_analyze": True})
        self.library.import_data({"works": [{"id": "200", "transcript": "新文稿"}]}, "ai", "new.json")
        self.assertEqual(self.runtime.observe_records(), 1)
        self.runtime.observe_records()
        self.assertEqual(len(self.runtime.list("ai")["items"]), 1)
        self.runtime.run_one()
        self.runtime.observe_records()
        self.assertEqual(self.ai.calls, 1)

    def test_disabled_auto_analyze_does_not_enqueue(self):
        self.runtime.settings("ai", {"auto_analyze": False})
        self.library.import_data({"works": [{"id": "201", "transcript": "不自动拆解"}]}, "ai", "new.json")
        self.runtime.observe_records()
        self.assertEqual(self.runtime.list("ai")["items"], [])

    def test_capture_blocker_is_not_success_and_can_retry(self):
        job = self.runtime.create("ai", "capture", {"url": "https://www.douyin.com/video/123456789"})
        self.runtime.run_one("capture")
        result = self.runtime.get("ai", job["id"])
        self.assertEqual(result["status"], "blocked")
        self.assertIn("浏览器", result["error"])
        self.assertIsNone(result["result"])

    def test_capture_commit_finishes_if_a_cancel_arrives_during_save(self):
        job = self.runtime.create("ai", "capture", {"url": "https://www.douyin.com/video/100"})
        def save(project, payload, directory, progress, begin_commit):
            begin_commit()
            with self.assertRaisesRegex(ValueError, "入库"):
                self.runtime.cancel(project, job["id"])
            return {"works_count": 1}
        self.runtime.capture.run = save
        self.runtime.run_one("capture")
        self.assertEqual(self.runtime.get("ai", job["id"])["status"], "completed")

    def test_daily_incremental_idempotent_and_respects_switch(self):
        self.runtime.settings("parenting", {"auto_capture": True})
        first = self.runtime.daily_updates()
        self.assertEqual(first["queued"], 1)
        self.assertEqual(self.runtime.daily_updates()["queued"], 0)
        self.assertEqual(first["items"][0]["payload"]["limit"], 5)

    def test_daily_updates_respect_disabled_refresh_and_normalize_profile_urls(self):
        self.runtime.settings("parenting", {"auto_capture": True})
        path = self.monitor / "config/watchlist.json"
        watch = json.loads(path.read_text(encoding="utf-8"))
        watch["creators"][0]["profile_url"] += "?from=share"
        path.write_text(json.dumps(watch), encoding="utf-8")
        self.runtime.settings("ai", {"auto_refresh": False})
        first = self.runtime.daily_updates()
        self.assertEqual(first["queued"], 1)
        self.assertIsNone(first["refreshed_at"])
        self.runtime.run_one("capture")
        self.assertEqual(self.runtime.daily_updates()["queued"], 0)

    def test_restart_does_not_falsely_complete_interrupted_job(self):
        job = self.runtime.create("ai", "ask", {"question": "AI"})
        self.runtime._claim("ai")
        other = Runtime(self.library, self.ai, FakeCapture(), recover_running=True)
        self.assertEqual(other.get("ai", job["id"])["status"], "failed")
        other.close()

    def test_analysis_invalidates_when_original_changes(self):
        job = self.runtime.create("ai", "dissect", {"keys": ["ai:video:100"]})
        self.runtime.run_one()
        self.library.records["ai:video:100"]["body"] = "原文已修改"
        self.assertNotIn("ai_tags", self.library.get("ai:video:100", "ai"))
        self.assertTrue(self.runtime.analyses("ai")["items"][0]["stale"])

    def test_active_tasks_never_disappear_behind_history_limit(self):
        for i in range(5):
            self.runtime.create("ai", "ask", {"question": "问题" + str(i)})
        self.assertEqual(len(self.runtime.list("ai", limit=1)["items"]), 5)

    def test_missing_material_fails_job_without_stopping_worker(self):
        job = self.runtime.create("ai", "dissect", {"keys": ["ai:video:100"]})
        del self.library.records["ai:video:100"]
        self.assertTrue(self.runtime.run_one())
        self.assertEqual(self.runtime.get("ai", job["id"])["status"], "failed")
        self.runtime.create("ai", "ask", {"question": "后续任务"})
        self.assertTrue(self.runtime.run_one())

    def test_batch_keeps_focus_and_rolls_back_when_queue_fills(self):
        self.library.import_data({"works": [{"id": "101", "transcript": "第二份原文"}]}, "ai", "another.json")
        keys = ["ai:video:100", "ai:video:101"]
        for i in range(99):
            self.runtime.create("ai", "ask", {"question": f"占用队列 {i}"})
        with self.assertRaisesRegex(ValueError, "100"):
            self.runtime.batch_analyze("ai", keys, "只比较开头")
        self.assertEqual(len(self.runtime.list("ai")["items"]), 99)
        self.runtime.cancel("ai", self.runtime.list("ai")["items"][0]["id"])
        items = self.runtime.batch_analyze("ai", keys, "只比较开头")["items"]
        self.assertEqual([item["payload"]["brief"] for item in items], ["只比较开头"] * 2)

    def test_completed_job_survives_late_cancel_and_empty_result_does_not_create_analysis(self):
        self.ai.run = lambda *args: {"status": "insufficient_evidence", "sources": []}
        job = self.runtime.create("ai", "dissect", {"keys": ["ai:video:100"]})
        self.runtime.run_one()
        self.assertEqual(self.runtime.cancel("ai", job["id"])["status"], "completed")
        self.assertEqual(self.runtime.analyses("ai")["items"], [])

    def test_storage_error_fails_one_job_and_shutdown_is_not_user_cancellation(self):
        job = self.runtime.create("ai", "ask", {"question": "第一条"})
        (self.runtime.job_dir / job["id"]).write_text("这里无法建目录", encoding="utf-8")
        self.assertTrue(self.runtime.run_one())
        self.assertEqual(self.runtime.get("ai", job["id"])["status"], "failed")
        job = self.runtime.create("ai", "ask", {"question": "第二条"})
        self.runtime.stop_event.set()
        self.assertTrue(self.runtime.run_one())
        self.assertEqual(self.runtime.get("ai", job["id"])["status"], "failed")

    def test_capture_request_with_a_different_url_is_rejected_before_queueing(self):
        self.library.request_capture("ai", "https://www.douyin.com/video/111", "")
        request_id = self.library.requests("ai")[0]["id"]
        with self.assertRaisesRegex(ValueError, "链接不一致"):
            self.runtime.create("ai", "capture", {"request_id": request_id, "url": "https://www.douyin.com/video/222"})
        self.assertEqual(self.runtime.list("ai")["items"], [])

    def test_vault_backfill_is_baselined_without_launching_mass_ai(self):
        vault = Path(self.library.config['ai_vault'])
        folder = vault / '01 原始素材/我的点子'
        folder.mkdir(parents=True)
        (folder / '浮墨.md').write_text('---\ntype: personal-notes\n---\n# 点子\n\n- **旧点子**。原来已经记过的灵感。', encoding="utf-8")
        self.runtime.refresh()
        self.assertEqual(self.runtime.list('ai')['items'], [])
        self.assertEqual(self.library.search('ai', category='idea')['total'], 1)


if __name__ == "__main__":
    unittest.main()

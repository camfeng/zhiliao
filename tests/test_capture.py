import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from capture import CaptureBlocked, CaptureEngine, extract_url, observation_text, text_supported
from library import Library


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        skill = self.root / "skill"
        (skill / "scripts").mkdir(parents=True)
        (skill / "SKILL.md").write_text("# Test capture workflow", encoding="utf-8")
        # External Skill validation is a plugin contract, mocked in core tests.
        from unittest.mock import patch
        validator_patch = patch.object(CaptureEngine, '_validate_skill', return_value=None)
        validator_patch.start()
        self.addCleanup(validator_patch.stop)
        self.config = {"ai_archive": str(self.root / "absent.jsonl"), "ai_vault": str(self.root / "vault"),
                       "monitor_root": str(self.root / "monitor"), "monitor_skill": str(skill / "SKILL.md"), "capture_enabled": True}
        self.library = Library(self.root, self.config)
        self.library.refresh()
        self.body = "这是实际页面上的逐字稿。第一步保存原视频链接，第二步逐段核对正文。"
        self.work = {"id": "1111111111111111111", "url": "https://www.douyin.com/video/1111111111111111111",
                     "caption": "把视频变成知识材料", "published_at": "2026-11-25 12:30", "likes": "100", "comments": "0", "favorites": "20", "shares": "5",
                     "transcript": self.body, "transcript_source_url": "https://www.biji.com/post/example/web", "notes": "", "top_comments": []}
        self.envelope = {"status": "captured", "reason": "", "listing_complete": False, "observation_urls": [self.work["url"]],
                         "capture": {"creator": {"name": "真实作者", "douyin_id": "123", "profile_url": "https://www.douyin.com/user/example"},
                                     "captured_at": "2026-11-26", "notes": [], "works": [self.work]}}

    def tearDown(self):
        self.library.db.close()
        self.temp.cleanup()

    def runner(self, envelope=None, evidence=None, tool=True):
        output = copy.deepcopy(self.envelope if envelope is None else envelope)
        evidence = evidence if evidence is not None else json.dumps(output["capture"], ensure_ascii=False)
        def invoke(prompt, job_dir, callback):
            events = Path(job_dir) / "fake-browser-events.jsonl"
            item = {"type": "mcp_tool_call" if tool else "agent_message", "server": "cua_repl", "tool": "js", "status": "completed", "result": {"content": [{"type": "text", "text": evidence}]}}
            events.write_text(json.dumps({"type": "item.completed", "item": item}, ensure_ascii=False) + "\n", encoding="utf-8")
            return output, events
        return invoke

    def test_full_capture_is_validated_and_read_back_in_project(self):
        engine = CaptureEngine(self.library, runner=self.runner())
        result = engine.run("ai", {"url": self.work["url"]}, self.root / "job1")
        self.assertEqual(result["works_count"], 1)
        self.assertEqual(result["new_count"], 1)
        self.assertEqual(self.library.get(result["keys"][0], "ai")["body"], self.body)
        self.assertEqual(self.library.stats("parenting")["total"], 0)
        self.assertEqual(self.library.requests("ai"), [])

    def test_existing_exact_record_is_reused_without_claiming_live_capture(self):
        engine = CaptureEngine(self.library, runner=self.runner())
        engine.run("ai", {"url": self.work["url"]}, self.root / "job1")
        def must_not_run(*args):
            raise AssertionError("Existing exact transcript should not invoke a browser")
        result = CaptureEngine(self.library, runner=must_not_run).run("ai", {"url": self.work["url"]}, self.root / "job2")
        self.assertTrue(result["reused_local"])
        self.assertEqual(result["new_count"], 0)
        self.assertIn("未重新抓取", result["message"])

    def test_claimed_text_without_tool_evidence_never_enters_library(self):
        for name, runner in [("no-tool", self.runner(tool=False)), ("mismatch", self.runner(evidence="没有该作品原文"))]:
            with self.subTest(name=name), self.assertRaises(CaptureBlocked):
                CaptureEngine(self.library, runner=runner).run("ai", {"url": self.work["url"]}, self.root / name)
        self.assertEqual(self.library.stats("ai")["total"], 0)

    def test_missing_transcript_and_wrong_requested_id_are_blocked(self):
        for field, value in [("transcript", "未获取"), ("url", "https://www.douyin.com/video/9999999")]:
            payload = copy.deepcopy(self.envelope)
            payload["capture"]["works"][0][field] = value
            with self.subTest(field=field), self.assertRaises(CaptureBlocked):
                CaptureEngine(self.library, runner=self.runner(payload)).run("ai", {"url": self.work["url"]}, self.root / field)

    def test_browser_blocker_is_visible_and_no_updates_requires_list(self):
        payload = copy.deepcopy(self.envelope)
        payload["status"] = "blocked"
        payload["reason"] = "Chrome native pipe closed before response"
        payload["capture"]["works"] = []
        with self.assertRaisesRegex(CaptureBlocked, "native pipe"):
            CaptureEngine(self.library, runner=self.runner(payload)).run("ai", {"url": self.work["url"]}, self.root / "blocked")
        payload["status"] = "no_updates"
        payload["listing_complete"] = False
        with self.assertRaises(CaptureBlocked):
            CaptureEngine(self.library, runner=self.runner(payload)).run("ai", {"url": "https://www.douyin.com/user/example"}, self.root / "no-list")

    def test_profile_result_is_bounded_and_does_not_repeat_baseline(self):
        engine = CaptureEngine(self.library, runner=self.runner())
        engine.run("ai", {"url": self.work["url"]}, self.root / "job1")
        with self.assertRaisesRegex(CaptureBlocked, "已有作品"):
            engine.run("ai", {"url": "https://www.douyin.com/user/example"}, self.root / "repeat")

    def test_connection_detail_is_project_scoped_including_legacy_status(self):
        private = "采集阻塞：AI账号来源 https://v.douyin.com/private"
        path = self.library.data / "capture-connection.json"
        path.write_text(json.dumps({"detail": private, "last_check": "旧时间"}), encoding="utf-8")
        engine = CaptureEngine(self.library)
        for project in ("ai", "parenting"):
            self.assertNotIn("private", engine.status(project)["detail"])
        engine._save_status("ai", private)
        restarted = CaptureEngine(self.library)
        self.assertEqual(restarted.status("ai")["detail"], private)
        self.assertNotIn("private", restarted.status("parenting")["detail"])
        self.assertFalse(restarted.status("parenting")["available"])

    def test_profile_rechecks_listing_after_a_successful_profile_capture(self):
        profile = self.envelope["capture"]["creator"]["profile_url"]
        first = CaptureEngine(self.library, runner=self.runner()).run("ai", {"url": profile}, self.root / "first")
        self.assertEqual(first["new_count"], 1)
        result = copy.deepcopy(self.envelope)
        result.update(status="no_updates", listing_complete=True)
        result["capture"]["works"] = []
        listing = profile + "\n" + self.work["url"]
        engine = CaptureEngine(self.library, runner=self.runner(result, evidence=listing))
        checked = engine.run("ai", {"url": profile}, self.root / "second")
        self.assertFalse(checked["reused_local"])
        self.assertEqual(checked["works_count"], 0)
        for label, evidence in [("unknown", listing + "\nhttps://www.douyin.com/video/9999"),
                                ("other-profile", listing.replace("/user/example", "/user/example-other"))]:
            with self.subTest(label=label), self.assertRaises(CaptureBlocked):
                CaptureEngine(self.library, runner=self.runner(result, evidence=evidence)).run("ai", {"url": profile}, self.root / label)

    def test_long_transcript_evidence_preserves_order_and_checks_short_tail(self):
        first, second = "甲" * 100, "乙" * 100
        self.assertTrue(text_supported(first + second + "末句", first + "抓取分段" + second + "末句"))
        self.assertFalse(text_supported(first + second, second + "抓取分段" + first))
        self.assertFalse(text_supported(first + second + "假末句", first + second + "真末句"))

    def test_url_parser_and_observation_filter(self):
        self.assertEqual(extract_url("分享 https\\://v.douyin.com/example/ 复制"), "https://v.douyin.com/example")
        with self.assertRaises(ValueError):
            extract_url("https://notdouyin.example/video/123")
        self.assertTrue(text_supported("第一句。\n第二句。", "第一句。第二句。"))
        self.assertFalse(text_supported("伪造的新句子", "真实的旧句子"))


if __name__ == '__main__':
    unittest.main()

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ai_engine import AIEngine, AIError, AIValidationError
from library import Library


class AIEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        archive = self.root / "ai.jsonl"
        archive.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in [
            {"id": "111", "author": "参考作者", "_account": "参考作者", "title": "知识库怎么找原话", "transcript": "我把逐字稿放进资料库，再按关键词查原话。原视频链接也保留下来。"},
            {"id": "222", "author": "参考作者", "_account": "参考作者", "title": "知识库只有标题", "transcript": "未获取"},
        ]), encoding="utf-8")
        monitor = self.root / "monitor"
        (monitor / "data").mkdir(parents=True)
        (monitor / "data/douyin-monitor-parent.json").write_text(json.dumps({"creator": {"name": "亲子作者"}, "works": [{"id": "333", "title": "带娃", "transcript": "亲子账号独有的原文，不得串到AI号。"}]}), encoding="utf-8")
        self.library = Library(self.root, {"ai_archive": str(archive), "ai_vault": str(self.root / "missing-vault"), "monitor_root": str(monitor), "monitor_projects": {"亲子作者": "parenting"}})
        self.library.refresh()
        self.engine = AIEngine(self.library)

    def tearDown(self):
        self.library.db.close()
        self.temp.cleanup()

    def result(self, quote="我把逐字稿放进资料库，再按关键词查原话。"):
        return {"title": "知识库查原话", "markdown": "这份资料展示了按关键词检索逐字稿的做法。[S1]", "tags": ["知识库", "检索"], "citations": [{"source_id": "S1", "quote": quote}], "missing_facts": []}

    def test_real_context_project_boundary_and_verified_quote(self):
        prompts = []
        def provider(prompt, directory, callback):
            prompts.append(prompt)
            if directory.name == "retrieval-plan":
                return {"title": "检索计划", "markdown": "查知识库与原话检索。", "tags": ["知识库", "原话"], "citations": [], "missing_facts": []}
            return self.result()
        with patch.object(self.engine, "_provider", side_effect=provider):
            result = self.engine.run("ask", "ai", {"question": "知识库如何查原话"}, self.root / "data/job1")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["sources"][0]["key"], "ai:video:111")
        self.assertNotIn("亲子账号独有的原文", prompts[-1])
        self.assertEqual(result["citations"][0]["quote"], "我把逐字稿放进资料库，再按关键词查原话。")
        self.assertNotIn("text", result["sources"][0])

    def test_semantic_retrieval_plan_finds_material_after_no_keyword_match(self):
        self.library.import_data({"creator": {"name": "参考作者"}, "works": [{"id": "444", "title": "开头与悬念", "transcript": "开头先提出一个问题，后面用具体过程回答。"}]}, "ai", "hook.json")
        calls = []
        def provider(prompt, directory, callback):
            calls.append(directory.name)
            if directory.name == "retrieval-plan":
                return {"title": "检索计划", "markdown": "查开头和悬念。", "tags": ["开头", "悬念"], "citations": [], "missing_facts": []}
            return {"title": "怎样让人继续听", "markdown": "这份原文建议先提出问题，再用过程回答。[S1]", "tags": ["开头"], "citations": [{"source_id": "S1", "quote": "开头先提出一个问题，后面用具体过程回答。"}], "missing_facts": []}
        with patch.object(self.engine, "_provider", side_effect=provider):
            result = self.engine.run("ask", "ai", {"question": "怎么让观众愿意继续听下去"}, self.root / "data/semantic")
        self.assertEqual(calls, ["retrieval-plan", "semantic"])
        self.assertEqual(result["sources"][0]["key"], "ai:video:444")
        self.assertEqual(result["retrieval"]["planned_keywords"], ["开头", "悬念"])

    def test_cross_project_explicit_selection_is_rejected(self):
        with self.assertRaisesRegex(AIError, "当前账号"):
            self.engine.run("ask", "ai", {"keys": ["parenting:video:333"], "question": "带娃"}, self.root / "data/job")

    def test_snapshot_cites_original_transcript_when_newer_metadata_was_merged(self):
        record = self.library.get("ai:video:111", "ai")
        record.update(source_path="最新互动数据.json", transcript_source_path="原始逐字稿.md")
        source = self.engine._snapshot([record], "", "dissect")[0]
        self.assertEqual(source["source_path"], "原始逐字稿.md")
        self.assertEqual(source["record_source_path"], "最新互动数据.json")

    def test_missing_transcript_never_calls_model(self):
        with patch.object(self.engine, "_provider") as model:
            result = self.engine.run("dissect", "ai", {"keys": ["ai:video:222"]}, self.root / "data/job")
            model.assert_not_called()
        self.assertEqual(result["status"], "insufficient_evidence")

    def test_fabricated_quotes_are_repaired_once_then_rejected(self):
        with patch.object(self.engine, "_provider", return_value=self.result("不存在的原话")) as model:
            with self.assertRaisesRegex(AIError, "拒绝保存"):
                self.engine.run("dissect", "ai", {"keys": ["ai:video:111"]}, self.root / "data/job")
            self.assertEqual(model.call_count, 2)

    def test_dangling_citation_and_fake_source_are_rejected(self):
        sources = [{"source_id": "S1", "text": "真实原话"}]
        result = self.result("真实原话")
        result["markdown"] += "还引用另一个来源。[S99]"
        with self.assertRaises(AIValidationError):
            self.engine.validate_result(result, sources)
        result = self.result("真实原话")
        result["citations"][0]["source_id"] = "S99"
        with self.assertRaises(AIValidationError):
            self.engine.validate_result(result, sources)

    def test_task_artifacts_cannot_write_to_original_source_directory(self):
        with self.assertRaisesRegex(AIError, "data"):
            self.engine.run("ask", "ai", {"keys": ["ai:video:111"]}, self.root / "original-vault")

    def test_draft_preserves_user_facts_and_account_rules_in_prompt(self):
        with patch.object(self.engine, "_provider", return_value=self.result()) as model:
            self.engine.run("draft", "ai", {"keys": ["ai:video:111"], "brief": "讲我这次的知识库", "experience": "我昨天才开始做，还没有实际获客。"}, self.root / "data/draft")
        prompt = model.call_args.args[0]
        self.assertIn("我昨天才开始做，还没有实际获客。", prompt)
        self.assertIn("当前账号：我的主账号", prompt)
        self.assertIn("待确认口播稿", prompt)

    def test_provider_progress_exposes_reconnect_and_transport_fallback(self):
        directory = self.root / "provider"
        directory.mkdir()
        events = directory / "provider.events.jsonl"
        events.write_text(json.dumps({"type": "error", "message": "Reconnecting... 3/5 (request timed out)"}), encoding="utf-8")
        self.assertIn("重连（3/5）", self.engine._provider_progress(directory, 42))
        self.assertIn("42 秒", self.engine._provider_progress(directory, 42))
        with events.open("a") as stream:
            stream.write('\n' + json.dumps({"type": "item.completed", "item": {"type": "error", "message": "Falling back from WebSockets to HTTPS transport. request timed out"}}))
        self.assertIn("切换连接方式", self.engine._provider_progress(directory, 43))
        with events.open("a") as stream:
            stream.write('\n' + json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "result"}}))
        self.assertIn("已返回内容", self.engine._provider_progress(directory, 44))

    def test_provider_progress_preserves_phase_without_events(self):
        self.assertIn("规划检索词", self.engine._provider_progress(self.root / "retrieval-plan", 2))
        self.assertIn("修正引用", self.engine._provider_progress(self.root / "citation-repair", 3))

    def test_progress_cancellation_terminates_child_process(self):
        script = self.root / "slow-provider"
        pidfile = self.root / "child.pid"
        script.write_text("#!/usr/bin/env python3\nimport os,time\nfrom pathlib import Path\nPath(" + repr(str(pidfile)) + ").write_text(str(os.getpid()))\ntime.sleep(60)\n", encoding="utf-8")
        script.chmod(0o700)
        self.engine.executable = str(script)
        class Cancelled(Exception):
            pass
        def cancel(_):
            raise Cancelled()
        with self.assertRaises(Cancelled):
            self.engine._provider("test", self.root / "data/cancel", cancel)
        pid = int(pidfile.read_text(encoding="utf-8"))
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)


if __name__ == "__main__":
    unittest.main()

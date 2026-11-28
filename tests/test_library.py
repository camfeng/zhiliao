import json
import tempfile
import unittest
from pathlib import Path

from library import Library, metric, rank


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.archive = self.root / "archive.jsonl"
        self.vault = self.root / "vault"
        (self.vault / ".system").mkdir(parents=True)
        (self.vault / "01 原始素材").mkdir()
        (self.vault / "01 原始素材/我的原话.md").write_text("# 我的原话\n\n我用 AI 做了一个知识库，尚未销售。", encoding="utf-8")
        (self.vault / ".system/active-index.json").write_text(json.dumps({"entries": [{"path": "01 原始素材/我的原话.md", "title": "我的原话"}]}), encoding="utf-8")
        self.monitor = self.root / "monitor"
        (self.monitor / "data").mkdir(parents=True)
        (self.monitor / "config").mkdir()
        (self.monitor / "config/watchlist.json").write_text('{"creators": []}', encoding="utf-8")
        self.archive.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in [
            {"id": "111", "url": "https://www.douyin.com/video/111", "author": "博主甲", "_account": "博主甲", "title": "AI 剪辑知识库", "date": "2026-11-01", "transcript": "这是我的剪辑流程。AI帮助我检索知识库。", "likes": 0},
            {"id": "222", "author": "误入作者", "_account": "博主甲", "title": "不得混入", "transcript": "其他人的作品"},
            {"id": "333", "url": "https://www.douyin.com/video/333", "author": "博主甲", "_account": "博主甲", "title": "只有标题", "transcript": "未获取", "likes": None},
        ]), encoding="utf-8")
        self.config = {"ai_archive": str(self.archive), "ai_vault": str(self.vault), "monitor_root": str(self.monitor), "monitor_projects": {"亲子博主": "parenting"}}
        self.capture("2026-01.json", "2026-01-01", "孩子的生活就是课堂")
        self.capture("2026-02.json", "2026-02-01", "未获取", likes=200)
        self.library = Library(self.root, self.config)
        self.library.refresh()

    def tearDown(self):
        self.library.db.close()
        self.temp.cleanup()

    def capture(self, name, date, text, likes=10):
        payload = {"creator": {"name": "亲子博主"}, "captured_at": date, "works": [{"id": "111", "title": "孩子的生活", "transcript": text, "likes": likes}]}
        (self.monitor / "data" / ("douyin-monitor-" + name)).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def test_domain_isolation_and_author_mismatch(self):
        self.assertEqual(self.library.stats("ai")["total"], 3)
        self.assertEqual(self.library.stats("parenting")["total"], 1)
        self.assertEqual(self.library.search(project="ai", q="孩子")["total"], 0)
        self.assertEqual(self.library.search(project="parenting", q="知识库")["total"], 0)
        self.assertNotIn("ai:video:222", self.library.records)
        with self.assertRaises(ValueError):
            self.library.export("ai", ["parenting:video:111"])
        with self.assertRaises(ValueError):
            self.library.annotation("parenting:video:111", True, project="ai")

    def test_duplicate_capture_preserves_transcript_and_updates_metrics(self):
        record = self.library.get("parenting:video:111", "parenting")
        self.assertEqual(record["body"], "孩子的生活就是课堂")
        self.assertEqual(record["metrics"]["likes"], 200)
        self.assertEqual(record["captured_at"], "2026-02-01")
        self.assertIn("2026-01", record["transcript_source_path"])
        self.assertEqual(record["transcript_captured_at"], "2026-01-01")

    def test_missing_is_not_replaced_by_caption(self):
        record = self.library.get("ai:video:333", "ai")
        self.assertEqual(record["body"], "")
        self.assertEqual(record["body_status"], "缺少逐字稿")
        text = self.library.export("ai", [record["key"]])
        self.assertIn("未获取逐字稿。仅有发布配文：只有标题", text)

    def test_selection_note_survive_refresh_and_restart(self):
        self.library.annotation("ai:video:111", True, "借这个做法，用自己的真实项目", "ai")
        self.library.refresh()
        other = Library(self.root, self.config)
        try:
            self.assertEqual(other.get("ai:video:111", "ai")["note"], "借这个做法，用自己的真实项目")
            self.assertTrue(other.get("ai:video:111", "ai")["selected"])
            export = other.export("ai")
            self.assertIn("这是我的剪辑流程。AI帮助我检索知识库。", export)
            self.assertIn("[材料1]", export)
            self.assertIn("https://www.douyin.com/video/111", export)
            self.assertIn("借这个做法", export)
        finally:
            other.db.close()

    def test_absent_source_retains_last_usable_index(self):
        self.archive.unlink()
        self.library.refresh()
        self.assertEqual(self.library.stats("ai")["videos"], 2)
        self.assertTrue(any("保留" in w for w in self.library.health["warnings"]))

    def test_import_validation_and_reimport_deduplication(self):
        payload = {"creator": {"name": "新增博主"}, "works": [{"id": "999", "title": "新材料", "transcript": "新的真实原文"}]}
        self.library.import_data(payload, "ai", "capture.json")
        self.library.import_data(payload, "ai", "capture.json")
        self.assertEqual(self.library.search(project="ai", q="新的真实原文")["total"], 1)
        for invalid in [[], {"works": [{}]}, {"works": [{"id": "1"}, {"id": "1"}]}]:
            with self.assertRaises(ValueError):
                self.library.import_data(invalid, "ai", "invalid.json")

    def test_official_inbox_is_project_specific(self):
        payload = {"creator": {"name": "新AI博主"}, "works": [{"id": "998", "title": "自动接入材料", "transcript": "正式采集原文"}]}
        path = self.root / "data/inbox/ai/新采集.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        self.library.refresh()
        self.assertEqual(self.library.search(project="ai", q="正式采集原文")["total"], 1)
        self.assertEqual(self.library.search(project="parenting", q="正式采集原文")["total"], 0)

    def test_request_dedup_and_actual_ingestion_status(self):
        url = "https://www.douyin.com/video/1234567890"
        self.library.request_capture("ai", url, "研究做法")
        self.library.request_capture("ai", url, "重复保存")
        self.assertEqual(len(self.library.requests("ai")), 1)
        self.assertEqual(self.library.requests("ai")[0]["status"], "待采集")
        self.library.import_data({"works": [{"id": "1234567890", "transcript": "正式采集结果"}]}, "ai", "new.json")
        self.assertEqual(self.library.requests("ai")[0]["status"], "已入库")
        self.assertTrue(self.library.requests("ai")[0]["has_transcript"])

    def test_markdown_transcript_is_exact_and_missing_is_visible(self):
        text = '# 博主报告\n\n## 1. 原题\n\n- 发布时间：2026-09-27 18:01\n- 点赞：2529\n- 评论：43\n- 收藏：648\n- 转发：659\n- 作品链接：https://www.douyin.com/video/567890\n\n### 高赞评论 Top 5\n\n1. **评论者**（赞 82，3天前·广东）：这是原评论。\n\n### 完整文案\n\n我说的原话，第一句。\n\n第二句！\n\n## 点赞量超过1万作品索引\n不要混入原文'
        records = self.library.parse_markdown(text, "原作者", "ai", Path("report.md"))
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["body"], "我说的原话，第一句。\n\n第二句！")
        self.assertEqual(records[0]["published_at"], "2026-09-27 18:01")
        self.assertEqual(records[0]["metrics"]["likes"], "2529")
        self.assertEqual(records[0]["metrics"]["favorites"], "648")
        self.assertEqual(records[0]["top_comments"][0]["comment"], "这是原评论。")
        self.assertIn("赞 82", records[0]["raw_report_section"])

    def test_short_link_reconciliation_requires_actual_record(self):
        short = "https://v.douyin.com/example/"
        self.library.request_capture("ai", short, "知识库")
        row = self.library.requests("ai")[0]
        self.assertTrue(row["needs_link"])
        with self.assertRaises(ValueError):
            self.library.resolve_request("ai", row["id"], "555555")
        self.library.import_data({"works": [{"id": "555555", "source_url": short, "title": "已采集的作品", "transcript": "真实采集文本"}]}, "ai", "new.json")
        self.assertEqual(self.library.requests("ai")[0]["status"], "已入库")
        self.library.request_capture("ai", "https://v.douyin.com/another/", "手动关联")
        second = self.library.requests("ai")[0]
        self.library.resolve_request("ai", second["id"], "https://www.douyin.com/video/555555")
        self.assertEqual(self.library.requests("ai")[0]["status"], "已入库")

    def test_search_missing_metric_and_chinese_query(self):
        self.assertEqual(metric("2.5万"), 25000)
        self.assertEqual(metric(0), 0)
        self.assertIsNone(metric("未获取"))
        self.assertEqual(self.library.search(project="ai", q="AI 剪辑")["items"][0]["key"], "ai:video:111")
        self.assertEqual(self.library.search(project="ai", q="火星采矿机器")["total"], 0)
        results = self.library.search(project="ai", kind="video", sort="likes")["items"]
        self.assertEqual(results[0]["metrics"]["likes"], 0)

    def test_unindexed_personal_ideas_and_published_work_get_distinct_categories(self):
        folder = self.vault / '01 原始素材/我的点子'
        folder.mkdir()
        source = folder / '浮墨.md'
        source.write_text('---\ntype: personal-notes\n---\n# 点子合集\n\n- **我临时想到的题**（11-21 10:30）。这句保留原话。[浮墨原卡](https://v.flomoapp.com/mine/?memo_id=abc)', encoding="utf-8")
        published = self.vault / '03 内容创作/已发布作品'
        published.mkdir(parents=True)
        (published / '作品.md').write_text('---\ntype: published-work\nstatus: published_unverified\n---\n# 我的作品\n\n这是平台记录，同题文案仍待确认。', encoding="utf-8")
        self.library.refresh()
        ideas = self.library.search('ai', category='idea')
        works = self.library.search('ai', category='published')
        self.assertEqual(ideas['total'], 1)
        self.assertEqual(works['items'][0]['creator'], '我的主账号')
        self.assertEqual(ideas['items'][0]['origin'], '浮墨')
        self.assertTrue(all(r['category'] != 'system' for r in self.library.search('ai', q='点子合集')['items']))
        self.assertEqual(self.library.search('ai', category='system', q='点子合集')['total'], 1)
        self.assertEqual(self.library.stats('ai')['source_inventory']['vault']['indexed_files'], 3)

    def test_snapshot_does_not_replace_existing_original_transcript_or_title(self):
        folder = self.vault / '01 原始素材/作品链接'
        folder.mkdir()
        (folder / '同行.md').write_text('---\ntype: source-index\n---\n# 收藏\n\n| 标题 | 作者 | 原作品 |\n|---|---|---|\n| 摘录：这是摘要标题 | 博主甲 | [原作品](https://www.douyin.com/video/111) |', encoding="utf-8")
        self.library.refresh()
        record = self.library.get('ai:video:111', 'ai')
        self.assertEqual(record['title'], 'AI 剪辑知识库')
        self.assertEqual(record['body'], '这是我的剪辑流程。AI帮助我检索知识库。')
        self.assertTrue(record['has_transcript'])
        self.assertGreaterEqual(len(record['source_trace']), 2)

    def test_observation_is_searchable_but_still_missing_a_transcript(self):
        record = self.library.normalize({'id': '444', 'url': 'https://www.douyin.com/video/444', 'title': '只有页面摘录', 'transcript': '这是一段页面观察。', 'text_kind': 'observation'}, '另一作者', 'ai', 'snapshot.json')
        self.library.records[record['key']] = record
        self.assertFalse(record['has_transcript'])
        self.assertEqual(self.library.search('ai', body='missing', q='页面观察')['total'], 1)

    def test_material_home_has_three_categories_and_ai_keeps_reference_notes(self):
        result = self.library.search('ai', scope='materials')
        self.assertEqual(result['total'], 2)
        self.assertTrue(all(r['category'] in ('peer', 'idea', 'published') for r in result['items']))
        self.assertEqual(self.library.stats('ai')['material_total'], 2)
        self.assertEqual(self.library.search('ai', category='resource')['total'], 1)
        self.assertEqual(self.library.search('ai', q='尚未销售')['total'], 1)
        self.assertEqual(self.library.search('ai', scope='materials', q='尚未销售')['total'], 0)


    def test_failed_import_does_not_break_refresh_or_later_imports(self):
        bad = {"format": "markdown", "text": ["不是正文字符串"]}
        with self.assertRaises(ValueError):
            self.library.import_data(bad, "ai", "异常.md")
        self.assertEqual(self.library.db.execute("SELECT count(*) FROM imports").fetchone()[0], 0)
        # An invalid row left by an older version should not block other sources.
        with self.library.db:
            self.library.db.execute("INSERT INTO imports(project,filename,payload,created_at) VALUES(?,?,?,?)",
                                    ("ai", "历史异常.md", json.dumps(bad), "2026-01-01"))
        self.library.import_data({"works": [{"id": "999", "transcript": "新采集的正文"}]}, "ai", "新.json")
        self.assertTrue(self.library.get("ai:video:999", "ai")["has_transcript"])
        self.assertTrue(any("历史异常.md" in w for w in self.library.stats("ai")["health"]["warnings"]))

    def test_request_transcript_status_and_profile_type(self):
        profile = 'https://www.douyin.com/user/example'
        work = 'https://www.douyin.com/video/444'
        self.library.request_capture("ai", work, "")
        self.library.request_capture("ai", profile, "")
        payload = {"works": [{"id": "444", "source_url": profile, "transcript": "截取的页面信息", "text_kind": "observation"}]}
        self.library.import_data(payload, "ai", "摘录.json")
        with self.library.db:
            self.library.db.execute("INSERT OR REPLACE INTO request_links VALUES(?,?,?)", ("ai", profile, "444"))
        profile_row, work_row = self.library.requests("ai")
        self.assertFalse(work_row["has_transcript"])
        self.assertEqual(profile_row["status"], "已保存主页")
        with self.assertRaises(ValueError):
            self.library.resolve_request("ai", profile_row["id"], "444")

    def test_project_source_inventory_warnings_and_pending_are_scoped(self):
        parent = self.library.stats("parenting")
        self.assertFalse(parent["source_inventory"])
        self.assertFalse(parent["health"]["source_inventory"])
        self.assertTrue(all(source["project"] == "parenting" for source in parent["health"]["sources"]))
        self.assertFalse(any("作者缺失" in msg for msg in parent["health"]["warnings"]))
        folder = self.monitor / "data/pending"
        folder.mkdir()
        for name in ("亲子博主", "未分配"):
            (folder / (name + ".state.json")).write_text(json.dumps({"creator": {"name": name}}), encoding="utf-8")
        self.assertEqual(self.library.pending("ai"), [])
        self.assertEqual([r["creator"]["name"] for r in self.library.pending("parenting")], ["亲子博主"])

    def test_export_keeps_remaining_selection_after_one_source_is_removed(self):
        for key in ["ai:video:111", "ai:video:333"]:
            self.library.annotation(key, True, project="ai")
        self.archive.write_text(self.archive.read_text(encoding="utf-8").splitlines()[0], encoding="utf-8")
        self.library.refresh()
        self.assertEqual(self.library.stats("ai")["selected"], 1)
        self.assertIn("AI 剪辑知识库", self.library.export("ai"))


    def test_transcript_missing_filter_uses_public_format(self):
        for wid, url in (("444", "https://www.douyin.com/note/444"),
                         ("555", "https://www.douyin.com/article/555")):
            row = self.library.normalize({"id": wid, "url": url}, "原作者", "ai", "source")
            self.library.records[row["key"]] = row
        video = self.library.normalize({"id":"abc", "url":"https://www.youtube.com/watch?v=abc", "transcript":"视频简介", "text_kind":"observation", "category":"peer"}, "作者", "ai", "观察.md", kind="note")
        self.library.records[video["key"]] = video
        self.assertEqual({r["id"] for r in self.library.search("ai", body="missing")["items"]}, {"333", "abc"})
        self.assertEqual({r["id"] for r in self.library.search("ai", media_format="note")["items"]}, {"444", "555"})


    def test_quoted_query_requires_the_whole_phrase_in_one_field(self):
        row = self.library.records["ai:video:111"]
        row.update(title="AI 剪辑", body=("开场。" * 100) + "最后用 AI 一键成片。", top_comments=[{"nickname": "读者", "comment": "先看原文再取材。"}])
        self.library.records["ai:video:333"]["title"] = "一键完成内容，今天聊成片"
        for query in ('“一键成片”', '"一键成片"'):
            results = self.library.search("ai", q=query)
            self.assertEqual(results["total"], 1)
            self.assertIn("一键成片", results["items"][0]["excerpt"])
        self.assertEqual(self.library.search("ai", q='“博主甲”')["total"], 2)
        self.assertEqual(self.library.search("ai", q='“先看原文再取材”')["total"], 1)
        self.assertIn("先看原文再取材", self.library.search("ai", q='“先看原文再取材”')["items"][0]["excerpt"])


if __name__ == '__main__':
    unittest.main()

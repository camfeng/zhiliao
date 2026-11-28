import tempfile
import unittest
from pathlib import Path

from vault import digest, read_vault


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def put(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def test_personal_collection_split_preserves_parent_key_and_exact_words(self):
        path = self.put('01 原始素材/我的点子/浮墨.md', '---\ntype: personal-notes\n---\n# 点子合集\n\n- **做一个工作台**（11-21 09:31）。“就用大白话说清楚。”[浮墨原卡](https://v.flomoapp.com/mine/?memo_id=abc)\n- **第二个点子**。先看看。')
        records, inventory, _ = read_vault(self.root)
        parent = next(r for r in records if r['key'] == 'ai:note:' + digest(path.resolve()))
        ideas = [r for r in records if r['category'] == 'idea']
        self.assertFalse(parent['default_visible'])
        self.assertEqual(len(ideas), 2)
        self.assertIn('“就用大白话说清楚。”', ideas[0]['body'])
        self.assertEqual(ideas[0]['url'], 'https://v.flomoapp.com/mine?memo_id=abc')
        self.assertEqual(ideas[0]['parent_source_key'], parent['key'])
        self.assertEqual(inventory['files'], 1)

    def test_empty_inbox_and_maintenance_do_not_become_material(self):
        self.put('01 原始素材/工作台收件箱/随手记.md', '# 随手记\n## 待整理\n<!-- 从下一行写 -->\n## 怎么找回来\n说明')
        self.put('AGENTS.md', '# 执行要求\n不要作为正文。')
        self.put('.system/hidden.md', '# 系统缓存')
        records, inventory, _ = read_vault(self.root)
        self.assertEqual(inventory['files'], 2)
        self.assertEqual(inventory['material_cards'], 0)
        self.assertTrue(all(not r['default_visible'] for r in records))

    def test_raw_snapshot_stays_observation_and_author_is_preserved(self):
        snapshot = self.put('data/snapshot.json', '{"raw_text":"这是画面观察，未取得完整逐字稿。","creator":"真实作者","interaction_snapshot":{"like":12}}')
        self.put('01 原始素材/作品链接/收藏.md', '---\ntype: source-index\n---\n# 收藏\n| 标题或摘录 | 作者 | 作品链接 | 本地记录 |\n|---|---|---|---|\n| 原题 | 真实作者 | [原作品](https://www.douyin.com/video/123456) | [快照](' + snapshot.as_uri() + ') |')
        records, _, _ = read_vault(self.root)
        peer = next(r for r in records if r['category'] == 'peer')
        self.assertEqual(peer['key'], 'ai:video:123456')
        self.assertFalse(peer['has_transcript'])
        self.assertEqual(peer['text_kind'], 'observation')
        self.assertIn('未取得完整逐字稿', peer['body'])
        self.assertEqual(peer['metrics']['likes'], 12)

    def test_explicit_transcript_attachment_is_not_rewritten(self):
        transcript = self.put('data/full.txt', '第一句原话。\n第二句原话！')
        self.put('01 原始素材/外部素材/得到.md', '---\ntype: external-samples\n---\n# 收藏\n## 原作者 · 1 条\n- **原作品题名**。[抖音作品](https://www.douyin.com/video/123456) · [逐字转写](' + transcript.as_uri() + ')')
        records, _, _ = read_vault(self.root)
        peer = next(r for r in records if r['category'] == 'peer')
        self.assertEqual(peer['body'], transcript.read_text(encoding="utf-8"))
        self.assertEqual(peer['creator'], '原作者')
        self.assertTrue(peer['has_transcript'])

    def test_published_and_archive_preserve_evidence_status(self):
        path = self.put('03 内容创作/已发布作品/作品.md', '---\ntype: published-work\nstatus: published_unverified\n---\n# 我的作品\n**抖音**　2026-09-09 17:23:00\n[抖音作品](https://www.douyin.com/video/998877)\n同题稿待确认。')
        self.put('04 复盘与决策/历史存档/旧方法.md', '# 旧方法\n保留旧证据。')
        records, _, _ = read_vault(self.root)
        published = next(r for r in records if r['category'] == 'published')
        self.assertEqual(published['key'], 'ai:note:' + digest(path.resolve()))
        self.assertEqual(published['creator'], '我的主账号')
        self.assertEqual(published['source_status'], 'published_unverified')
        self.assertIn('同题稿待确认', published['body'])
        self.assertFalse(next(r for r in records if r['category'] == 'archive')['default_visible'])


    def test_plain_idea_file_and_multiline_bullet_keep_original_words(self):
        single = self.put('01 原始素材/我的点子/备忘录里的点子.md', '# 看到的一个现象\n\n用我自己的录像试试看。')
        self.put('01 原始素材/我的点子/新浮墨合集.md', '# 浮墨合集\n\n- **选题一** 原话第一段。\n  这是同一个点子的第二段。\n- **选题二** 下一个点子。')
        self.put('01 原始素材/我的点子/空模板.md', '# 空模板\n<!-- 写点子 -->')
        records, _, _ = read_vault(self.root)
        ideas = [r for r in records if r['category'] == 'idea']
        self.assertEqual(len(ideas), 3)
        first = next(r for r in ideas if r['title'] == '选题一')
        self.assertIn('这是同一个点子的第二段。', first['body'])
        self.assertNotIn('下一个点子', first['body'])
        solo = next(r for r in ideas if r['title'] == '看到的一个现象')
        self.assertEqual(solo['body'], single.read_text(encoding="utf-8"))
        self.assertEqual(solo['origin'], '备忘录')
        self.assertEqual(solo['key'], 'ai:note:' + digest(single.resolve()))


if __name__ == '__main__':
    unittest.main()

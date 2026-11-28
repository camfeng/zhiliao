import unittest

from source_links import source_links


class SourceLinkTests(unittest.TestCase):
    def test_public_work_preserves_identity_and_does_not_claim_accessibility(self):
        source = 'https://www.douyin.com/video/3333333333333333333?from=share#x'
        links = source_links({'url': source, 'source_url': source, 'category': 'peer'})
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]['url'], 'https://www.douyin.com/video/3333333333333333333')
        self.assertEqual(links[0]['original_url'], source)
        self.assertEqual(links[0]['kind'], 'public_work')
        self.assertEqual(links[0]['availability'], 'unverified')

    def test_backend_and_private_note_are_labeled_as_account_entries(self):
        back = 'https://creator.douyin.com/creator-micro/content/post/video?mid=2222222222222222222'
        personal = 'https://www.biji.com/mine/notes/abc'
        xhs = 'https://creator.xiaohongshu.com/statistics/note-detail?noteId=abc'
        links = source_links({'url': back, 'platform_links': [personal, xhs], 'title': '示例（抖音自见）'})
        self.assertEqual([x['kind'] for x in links], ['creator_backend', 'personal_note', 'creator_backend'])
        self.assertTrue(all(x['availability'] == 'login_required' for x in links))
        self.assertIn('自见', links[0]['notice'])
        self.assertEqual([x['url'] for x in links], [back, personal, xhs])

    def test_private_douyin_status_does_not_hide_other_platforms(self):
        links = source_links({'category': 'published', 'url': 'https://www.douyin.com/video/123',
                              'platform_links': ['https://www.xiaohongshu.com/explore/abc'],
                              'body': '## 抖音\n\n发布于昨天 · 视频 · 自见\n\n## 小红书\n公开'})
        self.assertEqual(links[0]['availability'], 'historical_private')
        self.assertEqual(links[1]['availability'], 'unverified')

    def test_other_platform_private_status_does_not_relabel_public_douyin(self):
        record = {"category":"published", "url":"https://www.douyin.com/video/123",
                  "body":"## 抖音\n发布于昨天 · 视频 · 公开\n## 小红书\n状态自见"}
        self.assertEqual(source_links(record)[0]["availability"], "unverified")

    def test_only_explicit_work_links_are_recovered_from_published_document(self):
        body = '[抖音作品](https://www.douyin.com/video/123)\n[笔记数据详情](https://creator.xiaohongshu.com/statistics/note-detail?noteId=abc)\n[参考资料](https://example.com/reference)'
        links = source_links({'category':'published', 'body':body})
        self.assertEqual(len(links), 2)
        self.assertEqual(links[0]['kind'], 'public_work')
        self.assertEqual(links[1]['kind'], 'creator_backend')
        self.assertEqual(source_links({'category':'peer','body':body}), [])

    def test_own_management_fallback_is_restricted_to_verified_ownership(self):
        own = {"category":"published", "owner":"self", "project":"ai", "creator":"我的主账号",
               "url":"https://www.douyin.com/video/123"}
        links = source_links(own)
        self.assertEqual(links[-1]["kind"], "creator_management")
        self.assertEqual(links[-1]["availability"], "login_required")
        self.assertIn("列表", links[-1]["notice"])
        for invalid in (dict(own,category="peer"),dict(own,owner="third_party"),dict(own,creator="我的第二账号"),dict(own,project="unknown",creator=None)):
            self.assertFalse(any(link["kind"] == "creator_management" for link in source_links(invalid)))

    def test_unsafe_and_non_url_values_never_become_links(self):
        links = source_links({'url':'javascript:alert(1)', 'source_url':None,
                              'platform_links':[123, 'file:///tmp/example', 'https://name:secret@example.com/video']})
        self.assertEqual(links, [])


if __name__ == '__main__':
    unittest.main()

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer

from library import Library
from server import make_handler
from topics import TopicConflict, TopicStore


class TopicTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.library = Library(self.temp.name, {})
        self.addCleanup(self.library.db.close)
        self.store = TopicStore(self.library)
        for project, category in (("ai", "idea"), ("ai", "peer"), ("ai", "published"),
                                  ("ai", "resource"), ("parenting", "idea")):
            key = f"{project}:note:{category}"
            record = dict(key=key, project=project, category=category, title=f"{category} 的原题",
                          creator="原作者", origin="备忘录", source_path="/source/test.md", url="")
            self.library.records[key] = record
            with self.library.db:
                self.library.db.execute("INSERT INTO records VALUES(?,?,?)",
                                        (key, project, json.dumps(record, ensure_ascii=False)))

    def test_reopen_with_originals_draft_and_account_isolation(self):
        one = self.store.create("ai", " 我的第一个选题 ", "ai:note:idea")
        self.store.set_material("ai", one["id"], "ai:note:peer", True)
        self.store.set_material("ai", one["id"], "ai:note:published", True)
        draft = "  还没写完的开头\n\n下一段记得补演示。\n"
        self.store.save("ai", one["id"], one["revision"], "整理后的题目", draft)
        two = self.store.create("ai", "第二题", "ai:note:idea")
        self.store.create("parenting", "第二账号的选题", "parenting:note:idea")

        reopened = Library(self.temp.name, {})
        self.addCleanup(reopened.db.close)
        store = TopicStore(reopened)
        actual = store.get("ai", one["id"])
        self.assertEqual((actual["title"], actual["draft"]), ("整理后的题目", draft))
        self.assertEqual([(m["category"], m["available"]) for m in actual["materials"]],
                         [("idea", True), ("peer", True), ("published", True)])
        self.assertEqual(store.get("ai", two["id"])["draft"], "")
        self.assertEqual({t["id"]: t["material_count"] for t in store.list("ai")["items"]},
                         {one["id"]: 3, two["id"]: 1})
        self.assertEqual([t["title"] for t in store.list("parenting")["items"]], ["第二账号的选题"])
        for edit in (lambda: store.get("parenting", one["id"]),
                     lambda: store.save("parenting", one["id"], 1, "另一题", "越界"),
                     lambda: store.set_material("parenting", one["id"], "parenting:note:idea", True)):
            with self.assertRaises(ValueError):
                edit()

    def test_rollback_and_material_retry_preserve_unfiled_bookmarks(self):
        self.library.annotation("ai:note:peer", True, "标星笔记", "ai")
        for key in ("parenting:note:idea", "ai:note:resource", "ai:missing"):
            with self.assertRaises(ValueError):
                self.store.create("ai", "无效原作", key)
        self.assertEqual(self.store.list("ai")["items"], [])
        topic = self.store.create("ai", "同一条材料", "ai:note:peer")
        self.assertEqual(self.store.set_material("ai", topic["id"], "ai:note:peer", True), topic)
        removed = self.store.set_material("ai", topic["id"], "ai:note:peer", False)
        self.assertEqual(removed["revision"], topic["revision"])
        self.assertEqual(self.store.set_material("ai", topic["id"], "ai:note:peer", False), removed)
        saved = self.library.db.execute("SELECT selected,note FROM annotations WHERE key='ai:note:peer'").fetchone()
        self.assertEqual(tuple(saved), (1, "标星笔记"))

    def test_missing_source_remains_visible_and_removable(self):
        topic = self.store.create("ai", "保留出处", "ai:note:idea")
        del self.library.records["ai:note:idea"]
        material, = self.store.get("ai", topic["id"])["materials"]
        self.assertFalse(material["available"])
        self.assertEqual(material["title"], "idea 的原题")
        self.assertEqual(material["source_path"], "/source/test.md")
        self.assertEqual(self.store.set_material("ai", topic["id"], material["key"], False)["material_count"], 0)

    def test_two_concurrent_editors_and_retry(self):
        topic = self.store.create("ai", "竞争保存")
        def write(text):
            try:
                return self.store.save("ai", topic["id"], topic["revision"], topic["title"], text)["draft"]
            except TopicConflict:
                return None
        with ThreadPoolExecutor(2) as workers:
            outcomes = list(workers.map(write, ["第一份草稿", "第二份草稿"]))
        self.assertEqual(outcomes.count(None), 1)
        actual = self.store.get("ai", topic["id"])
        self.assertEqual(actual["draft"], next(value for value in outcomes if value))
        self.assertEqual(actual["revision"], topic["revision"] + 1)
        self.assertEqual(write(actual["draft"]), actual["draft"])
        self.assertEqual(self.store.get("ai", topic["id"])["revision"], actual["revision"])

    def test_http_contract_and_conflict(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.library))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        base = f"http://127.0.0.1:{server.server_port}"

        def call(path, payload=None):
            body = json.dumps(payload).encode() if payload is not None else None
            req = urllib.request.Request(base + "/api/" + path, body,
                                         {"Origin": base, "Content-Type": "application/json"})
            with opener.open(req, timeout=5) as response:
                return json.load(response)

        topic = call("topic-create", dict(project="ai", title="新选题"))
        args = dict(project="ai", id=topic["id"])
        linked = call("topic-material", dict(args, key="ai:note:peer", add=True))
        self.assertEqual(linked["material_count"], 1)
        saved = call("topic-save", dict(args, revision=1, title=topic["title"], draft="草稿"))
        self.assertEqual(saved, call("topic?project=ai&id=" + topic["id"]))
        self.assertEqual(call("topics?project=ai")["items"][0]["material_count"], 1)
        with self.assertRaises(urllib.error.HTTPError) as error:
            call("topic-save", dict(args, revision=1, title=topic["title"], draft="过期内容"))
        self.assertEqual(error.exception.code, 409)
        with self.assertRaises(urllib.error.HTTPError) as missing:
            call("topics")
        self.assertEqual(missing.exception.code, 400)


if __name__ == "__main__":
    unittest.main()

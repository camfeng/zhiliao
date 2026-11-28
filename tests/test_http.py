import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from server import make_handler
import test_jobs


class HTTPTests(test_jobs.JobTests):
    # Reuse the isolated fixture, not inherited queue tests.
    def setUp(self):
        super().setUp()
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.library, self.runtime))
        self.base = 'http://127.0.0.1:' + str(self.server.server_port)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        super().tearDown()

    def call(self, path, payload=None, origin=None):
        req = urllib.request.Request(self.base + path, json.dumps(payload).encode() if payload is not None else None, {'Content-Type': 'application/json', 'Origin': origin or self.base})
        with self.opener.open(req, timeout=5) as response:
            return json.load(response)

    def test_http_jobs_to_analysis_and_project_rejection(self):
        result = self.call('/api/jobs', {'project': 'ai', 'kind': 'dissect', 'payload': {'keys': ['ai:video:100']}})
        self.runtime.run_one()
        job = self.call('/api/job?project=ai&id=' + result['id'])
        self.assertEqual(job['status'], 'completed')
        analyses = self.call('/api/analyses?project=ai')
        self.assertEqual(analyses['items'][0]['key'], 'ai:video:100')
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.call('/api/job?project=parenting&id=' + result['id'])
        self.assertEqual(error.exception.code, 400)

    def test_http_settings_and_same_origin(self):
        self.call('/api/settings', {'project': 'ai', 'auto_refresh': False, 'auto_analyze': False})
        self.assertFalse(self.call('/api/settings?project=parenting')['auto_refresh'])
        self.assertFalse(self.call('/api/settings?project=parenting')['auto_analyze'])
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.call('/api/jobs', {'project': 'ai', 'kind': 'ask', 'payload': {'question': 'AI'}}, 'https://external.example')
        self.assertEqual(error.exception.code, 403)

    def test_page_and_scripts_explicitly_serve_utf8(self):
        from library import ROOT
        for path in ('/', '/app.js', '/topics.js', '/style.css'):
            with self.opener.open(self.base + path, timeout=5) as response:
                self.assertEqual(response.headers.get_content_charset(), 'utf-8')
                expected = ROOT / 'static' / ('index.html' if path == '/' else path.lstrip('/'))
                self.assertEqual(response.read().decode('utf-8'), expected.read_text(encoding='utf-8'))

    def test_http_queue_cancel_and_retry(self):
        job = self.call('/api/jobs', {'project': 'ai', 'kind': 'ask', 'payload': {'question': 'AI'}})
        self.call('/api/job-cancel', {'project': 'ai', 'id': job['id']})
        retry = self.call('/api/job-retry', {'project': 'ai', 'id': job['id']})
        self.assertEqual(retry['status'], 'queued')
        self.assertNotEqual(retry['id'], job['id'])

    def test_write_requires_account_and_returns_only_its_inventory(self):
        payload = {'filename': 'note.md', 'payload': {'format': 'markdown', 'text': '本次测试的原文'}}
        for invalid in (payload, []):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.call('/api/import', invalid)
            self.assertEqual(error.exception.code, 400)
        self.assertEqual(self.library.db.execute("SELECT COUNT(*) FROM imports").fetchone()[0], 0)
        result = self.call('/api/import', dict(payload, project='parenting'))
        self.assertEqual(result['all_total'], 1)
        self.assertEqual(self.call('/api/refresh', {'project': 'parenting'})['all_total'], 1)
        self.assertEqual(self.call('/api/stats?project=ai')['all_total'], 1)

    def test_batch_preserves_research_question(self):
        result = self.call('/api/batch-analyze', {'project': 'ai', 'keys': ['ai:video:100'], 'brief': '核对开头的承诺'})
        job = self.call('/api/job?project=ai&id=' + result['items'][0]['id'])
        self.assertEqual(job['payload']['brief'], '核对开头的承诺')


# Inherited tests exercise the same fixture through direct calls; do not duplicate
# them as HTTP tests or require extra sockets for unrelated queue checks.
for _name in list(vars(test_jobs.JobTests)):
    if _name.startswith('test_'):
        setattr(HTTPTests, _name, None)


if __name__ == '__main__':
    unittest.main()

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from library import Library
from server import make_handler


class SourceLinkReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.library = Library(self.temp.name, {})
        record = self.library.normalize({'id':'123', 'url':'https://www.douyin.com/video/123',
                                         'transcript':'已经保存的正文'}, '作者', 'ai', Path('source.json'))
        self.key = record['key']
        self.library.records[self.key] = record
        self.server = ThreadingHTTPServer(('127.0.0.1',0), make_handler(self.library))
        self.base = 'http://127.0.0.1:' + str(self.server.server_port)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.library.db.close()
        self.temp.cleanup()

    def call(self,path,data=None):
        req=urllib.request.Request(self.base+'/api/'+path,
              json.dumps(data).encode() if data is not None else None,
              {'Origin':self.base,'Content-Type':'application/json'})
        with self.opener.open(req,timeout=5) as response:
            return json.load(response)

    def test_report_is_reversible_and_preserves_material(self):
        data={'project':'ai','key':self.key,'url':'https://www.douyin.com/video/123','unavailable':True}
        result=self.call('source-link-report',data)
        self.assertTrue(result['source_links'][0]['reported_unavailable'])
        self.assertEqual(result['body'],'已经保存的正文')
        self.assertEqual(result['source_links'][0]['availability'],'unverified')
        self.assertTrue(self.call('record?project=ai&key='+self.key)['source_links'][0]['reported_unavailable'])
        data['unavailable']=False
        self.assertFalse(self.call('source-link-report',data)['source_links'][0]['reported_unavailable'])

    def test_visible_platform_failure_is_shown_without_claiming_deletion(self):
        url='https://www.douyin.com/video/123'
        detail='未登录页面显示视频不存在，原因仍待核对。'
        with self.library.db:
            self.library.db.execute('INSERT INTO source_link_checks VALUES(?,?,?,?,?,?)',
                ('ai',self.key,url,'2026-11-26','not_found',detail))
        record=self.call('record?project=ai&key='+self.key)
        link=record['source_links'][0]
        self.assertEqual(link['check_result'],'not_found')
        self.assertEqual(link['check_detail'],detail)
        self.assertEqual(link['availability'],'unverified')
        self.assertFalse(link['reported_unavailable'])
        self.assertEqual(record['url'],url)
        self.assertEqual(record['body'],'已经保存的正文')

    def test_report_rejects_other_account_and_unrelated_url(self):
        data={'project':'parenting','key':self.key,'url':'https://www.douyin.com/video/123','unavailable':True}
        with self.assertRaises(urllib.error.HTTPError) as exc:
            self.call('source-link-report',data)
        self.assertEqual(exc.exception.code,400)
        data.update(project='ai',url='https://example.com/unrelated')
        with self.assertRaises(urllib.error.HTTPError) as exc:
            self.call('source-link-report',data)
        self.assertEqual(exc.exception.code,400)
        self.assertEqual(self.library.db.execute('SELECT count(*) FROM source_link_reports').fetchone()[0],0)

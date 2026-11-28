import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from ai_engine import AIEngine, AIError
from server import make_handler
from topics import TopicConflict, TopicStore
import test_jobs


class TopicTaskTests(test_jobs.JobTests):
    def setUp(self):
        super().setUp()
        self.store = TopicStore(self.library)
        self.topic = self.store.create('ai', '普通人如何做AI博主', 'ai:video:100')

    def launch(self, kind='ask', brief='分析现有材料'):
        return self.store.start(self.runtime, 'ai', self.topic['id'], kind, self.topic['revision'], brief)

    def test_frozen_inputs_retry_and_results_stay_in_original_topic(self):
        saved = self.store.save('ai', self.topic['id'], 1, self.topic['title'], '我的待确认草稿 [S99]')
        self.topic = saved
        one = self.launch('draft')
        self.assertEqual(one['id'], self.launch('draft')['id'])
        self.assertEqual(one['payload']['original_draft'], saved['draft'])
        self.store.set_material('ai', saved['id'], 'ai:video:100', False)
        del self.library.records['ai:video:100']
        engine = AIEngine(self.library)
        self.library.search = lambda **kwargs: self.fail('本题写稿不得检索库外材料')
        sources = engine._retrieve('draft', 'ai', one['payload'])
        self.assertEqual(sources[0]['body'], '这是一条真实测试文稿。')
        prompt = engine._prompt('draft', 'ai', one['payload'], engine._snapshot(sources, '', 'draft'))
        self.assertIn('旧[S编号]', prompt)
        self.runtime.cancel('ai', one['id'])
        two = self.runtime.retry('ai', one['id'])
        self.assertEqual(two['payload'], one['payload'])
        self.runtime.run_one()
        self.assertEqual(self.runtime.get('ai', two['id'])['status'], 'completed')
        self.assertEqual(self.store.get('ai', saved['id'])['draft'], saved['draft'])
        self.assertEqual({j['id'] for j in self.store.jobs(self.runtime, 'ai', saved['id'])['items']}, {one['id'], two['id']})
        self.assertEqual(self.store.jobs(self.runtime, 'ai', self.store.create('ai', '另一题')['id'])['items'], [])

    def test_empty_missing_over_limit_and_stale_inputs_are_explicit(self):
        empty = self.store.create('ai', '空题')
        with self.assertRaises(ValueError):
            self.store.start(self.runtime, 'ai', empty['id'], 'draft', 1)
        self.store.save('ai', self.topic['id'], 1, self.topic['title'], '新稿')
        with self.assertRaises(TopicConflict):
            self.launch()
        self.topic['revision'] = 2
        self.library.records['ai:video:100']['body'] = ''
        with self.assertRaises(ValueError):
            self.launch()
        for index in range(25):
            record = dict(self.library.records['ai:video:100'], key=f'ai:video:x{index}', id=f'x{index}', body='新正文')
            self.library.records[record['key']] = record
            self.store.set_material('ai', empty['id'], record['key'], True)
        with self.assertRaisesRegex(ValueError, '24'):
            self.store.start(self.runtime, 'ai', empty['id'], 'ask', 1)
        self.assertEqual(self.store.jobs(self.runtime, 'ai', empty['id'])['items'], [])

    def test_missing_material_is_recorded_and_forged_scope_rejected(self):
        missing = dict(self.library.records['ai:video:100'], key='ai:video:missing', id='missing')
        self.library.records[missing['key']] = missing
        self.store.set_material('ai', self.topic['id'], missing['key'], True)
        del self.library.records[missing['key']]
        job = self.launch()
        self.assertEqual(job['payload']['skipped_sources'][0]['key'], missing['key'])
        for payload in ({'topic_id':self.topic['id'], 'keys':['ai:video:100']},
                        dict(job['payload'], keys=[]),
                        dict(job['payload'], topic_input_id='forged')):
            with self.assertRaises(ValueError):
                self.runtime.create('ai', 'ask', payload)
        with self.assertRaises(ValueError):
            self.runtime.create('parenting', 'ask', job['payload'])
        with self.assertRaises(ValueError):
            self.store.jobs(self.runtime, 'parenting', self.topic['id'])
        engine = AIEngine(self.library)
        with self.assertRaises(AIError):
            engine._retrieve('draft', 'ai', {'topic_scope': True, 'keys': []})

    def test_topic_history_survives_global_history_limit_and_database_reopen(self):
        one = self.launch()
        self.runtime.run_one()
        for index in range(83):
            other = self.runtime.create('ai', 'ask', {'question': str(index)})
            self.runtime.cancel('ai', other['id'])
        self.assertNotIn(one['id'], [j['id'] for j in self.runtime.list('ai')['items']])
        reopened = type(self.library)(self.root, self.library.config)
        try:
            other_store = TopicStore(reopened)
            self.assertEqual(other_store.jobs(self.runtime, 'ai', self.topic['id'])['items'][0]['id'], one['id'])
        finally:
            reopened.db.close()

    def test_http_topic_submission_contract(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.library, self.runtime))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = 'http://127.0.0.1:' + str(server.server_port)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        def call(path, payload=None):
            req = urllib.request.Request(base + '/api/' + path, json.dumps(payload).encode() if payload is not None else None,
                                         {'Origin':base, 'Content-Type':'application/json'})
            with opener.open(req, timeout=5) as response:
                return json.load(response)
        try:
            payload = dict(project='ai', id=self.topic['id'], revision=1, kind='ask')
            job = call('topic-run', payload)
            self.runtime.run_one()
            result = call('topic-jobs?project=ai&id=' + self.topic['id'])
            self.assertEqual(result['items'][0]['id'], job['id'])
            self.assertEqual(result['items'][0]['status'], 'completed')
            with self.assertRaises(urllib.error.HTTPError) as error:
                call('topic-run', dict(payload, revision=0))
            self.assertEqual(error.exception.code, 409)
        finally:
            server.shutdown(); server.server_close(); thread.join()


# Reuse the isolated fixture without rerunning its unrelated inherited tests.
for _name in vars(test_jobs.JobTests):
    if _name.startswith('test_'):
        setattr(TopicTaskTests, _name, None)

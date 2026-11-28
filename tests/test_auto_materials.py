import json
import unittest
from unittest.mock import patch

from ai_engine import AIEngine
from topics import TopicStore, TopicConflict, find_sources
import test_jobs


class AutoMaterialTests(test_jobs.JobTests):
    def setUp(self):
        super().setUp()
        self.store = TopicStore(self.library)
        self.topic = self.store.create('ai', 'AI剪辑')
        self.engine = AIEngine(self.library)
        self.runtime.ai = self.engine
        self.calls = []

    def model(self, prompt, directory, callback):
        self.calls.append(prompt)
        if directory.name == 'retrieval-plan':
            return dict(title='检索计划', markdown='寻找AI剪辑', tags=['AI剪辑'], citations=[], missing_facts=[])
        sources = json.JSONDecoder().raw_decode(prompt.split('引用来源快照：\n')[1])[0]
        chosen = sources[:1]
        return dict(title='AI剪辑材料', markdown='\n\n'.join('原题与本题相关，可以参考其具体过程。[' + s['source_id'] + ']' for s in chosen),
                    tags=['AI剪辑'], citations=[dict(source_id=s['source_id'],quote=s['text']) for s in chosen], missing_facts=[])

    def launch(self):
        return self.store.find(self.runtime, 'ai', self.topic['id'], self.topic['revision'])

    def test_auto_selects_only_cited_source_and_records_reason(self):
        self.library.records['ai:video:100']['top_comments'] = [{'comment':'这个评论不应作为选材引用'}]
        job = self.launch()
        self.assertEqual(job['id'], self.launch()['id'])
        with patch.object(self.engine, '_provider', side_effect=self.model):
            self.runtime.run_one()
        actual = self.runtime.get('ai',job['id'])
        self.assertEqual(actual['status'],'completed')
        self.assertEqual(actual['result']['material_application']['added'],['ai:video:100'])
        material = self.store.get('ai',self.topic['id'])['materials'][0]
        self.assertEqual(material['selection_origin'],'ai')
        self.assertEqual(material['selection_job_id'],job['id'])
        self.assertIn('本题相关',material['selection_reason'])
        self.assertNotIn('这个评论不应作为选材引用',self.calls[-1])
        self.assertEqual(self.store.get('ai',self.topic['id'])['draft'],'')

    def test_user_change_blocks_old_apply_and_failed_retries_reuse_snapshot(self):
        job = self.launch()
        def changing_model(prompt,directory,callback):
            result = self.model(prompt,directory,callback)
            if directory.name != 'retrieval-plan':
                self.store.save('ai', self.topic['id'],1,'另一个题目','仍在写的草稿')
            return result
        with patch.object(self.engine,'_provider',side_effect=changing_model):self.runtime.run_one()
        actual = self.runtime.get('ai',job['id'])
        self.assertEqual(actual['result']['material_application']['status'],'stale')
        self.assertEqual(self.store.get('ai',self.topic['id'])['materials'],[])
        original = find_sources(self.library,'ai',job['payload'])[0]['body']
        self.library.records['ai:video:100']['body'] = '后来变化的正文'
        retry = self.runtime.retry('ai',job['id'])
        with patch.object(self.engine,'_provider',side_effect=self.model):self.runtime.run_one()
        self.assertEqual(find_sources(self.library,'ai',retry['payload'])[0]['body'],original)
        self.assertEqual(self.store.get('ai',self.topic['id'])['draft'],'仍在写的草稿')

    def test_empty_selection_is_valid_and_cancel_does_not_add(self):
        job = self.launch()
        self.runtime.cancel('ai',job['id'])
        self.assertFalse(self.runtime.run_one())
        retry = self.runtime.retry('ai',job['id'])
        def no_match(prompt,directory,callback):
            if directory.name == 'retrieval-plan':return self.model(prompt,directory,callback)
            return dict(title='缺少相关材料',markdown='这些候选与本题无直接关系。',tags=[],citations=[],missing_facts=['相关原文'])
        with patch.object(self.engine,'_provider',side_effect=no_match):self.runtime.run_one()
        self.assertEqual(self.runtime.get('ai',retry['id'])['result']['material_application']['status'],'insufficient_evidence')
        self.assertEqual(self.store.get('ai',self.topic['id'])['materials'],[])
        with self.assertRaises(ValueError):self.store.find(self.runtime,'parenting',self.topic['id'],1)
        with self.assertRaises(TopicConflict):self.store.find(self.runtime,'ai',self.topic['id'],0)

    def test_changed_membership_capacity_and_current_originals_are_checked(self):
        job = self.launch()
        def add_manual(prompt,directory,callback):
            result = self.model(prompt,directory,callback)
            if directory.name != 'retrieval-plan':self.store.set_material('ai',self.topic['id'],'ai:video:100',True)
            return result
        with patch.object(self.engine,'_provider',side_effect=add_manual):self.runtime.run_one()
        actual = self.runtime.get('ai',job['id'])
        self.assertEqual(actual['result']['material_application']['status'],'stale')
        self.assertNotIn('selection_origin',self.store.get('ai',self.topic['id'])['materials'][0])

    def test_create_retry_and_capacity_limit_are_safe(self):
        one = self.store.create('ai','同一次请求',request_id='request-one')
        self.assertEqual(one['id'],self.store.create('ai','同一次请求',request_id='request-one')['id'])
        with self.assertRaises(ValueError):self.store.create('ai','换了名字',request_id='request-one')
        for i in range(24):
            key = 'ai:video:manual' + str(i)
            self.library.records[key] = dict(self.library.records['ai:video:100'],key=key,id='manual'+str(i))
            self.store.set_material('ai',self.topic['id'],key,True)
        job = self.launch()
        find_sources(self.library,'ai',job['payload'],[self.library.get('ai:video:100','ai')])
        with patch.object(self.engine,'_provider',side_effect=self.model):self.runtime.run_one()
        result = self.runtime.get('ai',job['id'])['result']
        self.assertEqual(result['material_application']['added'],[])
        self.assertEqual(len(self.store.get('ai',self.topic['id'])['materials']),24)
        self.assertIn('24',result['material_application']['skipped'][0]['reason'])

    def test_exploration_saved_as_topic_is_atomic_and_only_links_cited_sources(self):
        one = self.runtime.create('ai','draft',{'question':'AI'})
        result = dict(title='探索稿',markdown='我的待确认稿',citations=[{'source_id':'S1','quote':'原话'}],
                      sources=[{'source_id':'S1','key':'ai:video:100'},{'source_id':'S2','key':'parenting:video:fake'}])
        with self.library.db:self.library.db.execute("UPDATE jobs SET status='completed',result=? WHERE id=?",(json.dumps(result),one['id']))
        topic = self.store.create('ai','从探索保存',from_job_id=one['id'])
        self.assertEqual(topic['draft'],'我的待确认稿')
        self.assertEqual([m['key'] for m in topic['materials']],['ai:video:100'])
        self.assertEqual(self.store.jobs(self.runtime,'ai',topic['id'])['items'][0]['id'],one['id'])
        count = len(self.store.list('ai')['items'])
        with self.assertRaises(ValueError):self.store.create('ai','不应留下空题',from_job_id='missing')
        self.assertEqual(len(self.store.list('ai')['items']),count)


for name in vars(test_jobs.JobTests):
    if name.startswith('test_'):setattr(AutoMaterialTests,name,None)

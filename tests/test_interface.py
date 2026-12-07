"""Local HTTP integration using mocked inference, never a model benchmark."""
from copy import deepcopy
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch
import app
import parser
from parser import ROOT, load_json, write_json

class InterfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        shutil.copytree(ROOT/'data',self.root/'data')
        shutil.copytree(ROOT/'ui',self.root/'ui')
        for name in ('POLICY.md','models.py','parser.py'):
            shutil.copyfile(ROOT/name,self.root/name)
        self.root_patch = patch.object(app,'ROOT',self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.job_patch = patch.object(app, 'benchmark_running', return_value=False)
        self.job_patch.start()
        self.addCleanup(self.job_patch.stop)
        self.server = ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.close_server)
        self.case = app.development_cases()[0]
        self.expected = load_json(ROOT/'data/gold.json')[self.case['id']]['expected']

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()

    def call(self,path='/',payload=None,headers=None):
        conn=HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        h={'Content-Type':'application/json'}
        h.update(headers or {})
        conn.request('GET' if payload is None else 'POST',path,body=None if payload is None else json.dumps(payload),headers=h)
        response=conn.getresponse()
        body=response.read()
        conn.close()
        return response.status,body

    def payload(self):
        return dict(text=self.case['text'],context=deepcopy(self.case['context']),model='mock-model',mode='schema',example_id=self.case['id'])

    def test_static_and_local_origin(self):
        status,body=self.call()
        self.assertEqual(status,200)
        self.assertIn(b'PM Parser',body)
        self.assertEqual(self.call('/../parser.py')[0],404)
        self.assertEqual(self.call(headers={'Host':'evil.example'})[0],403)
        self.assertEqual(self.call('/api/parse',self.payload(),{'Origin':'https://evil.example'})[0],403)

    def test_security_master_browser_routes_are_paginated_and_read_only(self):
        from secmaster import build_database
        rows = [dict(security_id='0700.HK', ticker='00700', name='TENCENT', currency='HKD', subcategory='Equity Securities (Main Board)'),
                dict(security_id='8001.HK', ticker='08001', name='SYNTHETIC GEM', currency='HKD', subcategory='Equity Securities (GEM)')]
        build_database(rows, {'source_label': 'SYNTHETIC TEST DATA'}, self.root/'data/secmaster/hk_equities.sqlite3')
        status,body=self.call('/api/security-master?q=Tencent&limit=1')
        self.assertEqual(status,200)
        data=json.loads(body)
        self.assertEqual(len(data['records']),1)
        self.assertGreater(data['total'],data['filtered_total'])
        status,body=self.call('/api/security-master/record?id=0700.HK')
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body)['record']['ticker'],'00700')
        self.assertTrue(json.loads(body)['aliases'])
        self.assertEqual(self.call('/api/security-master?offset=-1')[0],400)
        self.assertEqual(self.call('/api/security-master',{})[0],404)

    def test_only_development_examples_are_exposed(self):
        status,body=self.call('/api/examples')
        ids={x['id'] for x in json.loads(body)['cases']}
        self.assertEqual(status,200)
        self.assertEqual(len(ids),70)
        self.assertFalse(ids & set(load_json(ROOT/'data/splits.json')['test']))
        self.assertEqual(self.call('/api/replay?id=case_008')[0],400)

    def test_hk_case_browser_exposes_only_140_development_cases(self):
        status,body=self.call('/api/hk-cases')
        self.assertEqual(status,200)
        cases=json.loads(body)['cases']
        self.assertEqual(len(cases),140)
        self.assertEqual(len({c['category'] for c in cases}),10)
        held=set(load_json(self.root/'data/apac/hk_cash_equities_v1/splits.json')['test'])
        self.assertFalse(held & {c['id'] for c in cases})
        self.assertEqual(self.call('/api/hk-case?id=hk_015')[0],400)
        status,body=self.call('/api/hk-case?id=hk_001')
        self.assertEqual(status,200)
        result=json.loads(body)
        self.assertEqual(result['expected']['orders'][0]['instrument'],'0700.HK')
        self.assertEqual(result['responses'],[])

    def test_prompt_preview_is_exact_and_does_not_read_answers(self):
        real_load = app.load_json
        def guard(path):
            if Path(path).name == 'gold.json':
                raise AssertionError('Prompt preview loaded the answer key')
            return real_load(path)
        with patch.object(app, 'load_json', side_effect=guard):
            status, body = self.call('/api/prompt')
        info = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(info['system_prompt'], parser.system_prompt())
        self.assertEqual(info['schema'], parser.ParsedInstruction.model_json_schema())
        self.assertEqual(info['sha256'], app.hashlib.sha256(info['system_prompt'].encode()).hexdigest())
        for mode in ('schema', 'unconstrained'):
            with patch.object(parser, 'request_json', return_value={'message': {'content': '{}'}}) as request:
                parser.infer('mock-model', self.case, 'http://localhost:11434', mode, 5)
            payload = request.call_args.args[2]
            self.assertEqual(payload['messages'][0], {'role':'system','content':info['system_prompt']})
            self.assertEqual(json.loads(payload['messages'][1]['content']),
                             {'text':self.case['text'], 'context':self.case['context']})
            self.assertEqual('format' in payload, mode == 'schema')

    def test_answer_key_is_loaded_only_after_inference(self):
        returned = False
        real_load = app.load_json
        def guard(path):
            if Path(path).name == 'gold.json' and not returned:
                raise AssertionError('Answer key loaded before inference completed')
            return real_load(path)
        def fake_infer(*args):
            nonlocal returned
            returned = True
            return {'raw':json.dumps(self.expected)}
        with patch.object(app,'load_json',side_effect=guard), patch.object(app,'request_json',return_value={'models':[{'name':'mock-model'}]}), patch.object(app,'infer',side_effect=fake_infer):
            status, body = self.call('/api/parse',self.payload())
        self.assertEqual(status,200)
        self.assertTrue(json.loads(body)['semantic']['exact_match'])

    def test_hk_lookup_preview_and_live_request_use_database_not_supplied_aliases(self):
        from secmaster import build_database
        build_database([{'security_id':'0700.HK','ticker':'00700','name':'TENCENT',
                         'exchange':'XHKG','asset_class':'EQUITY','currency':'HKD'}],
                       {'source_label':'SYNTHETIC TEST DATA'}, self.root/'data/secmaster/hk_equities.sqlite3')
        payload = self.payload() | {'security_lookup':'hk'}
        payload['context']['instrument_aliases'] = {'Tencent':'FAKE'}
        with patch.object(app,'infer') as infer, patch.object(app,'request_json') as request:
            status, body = self.call('/api/prepare',payload)
            infer.assert_not_called()
            request.assert_not_called()
        preview = json.loads(body)
        self.assertEqual(status,200)
        self.assertEqual(preview['security_lookup']['metadata']['records'],1)
        self.assertNotIn('FAKE',json.dumps(preview['case']['context']))
        def fake_infer(model,case,*args):
            self.assertEqual(case['context'],preview['case']['context'])
            return {'raw':json.dumps(self.expected)}
        with patch.object(app,'request_json',return_value={'models':[{'name':'mock-model'}]}), patch.object(app,'infer',side_effect=fake_infer):
            status, body = self.call('/api/parse',payload)
        result = json.loads(body)
        self.assertEqual(status,200)
        self.assertTrue(result['reference_validation']['valid'])
        self.assertIsNone(result['semantic'])
        self.assertTrue(list((self.root/'runs').glob('interactive-*/security-lookup.json')))

    def test_missing_hk_snapshot_does_not_fall_back_to_supplied_context(self):
        database = self.root/'data/secmaster/hk_equities.sqlite3'
        if database.exists():
            database.unlink()  # Only the test's disposable copy.
        with patch.object(app,'infer') as infer:
            status, body = self.call('/api/prepare',self.payload() | {'security_lookup':'hk'})
            self.assertEqual(status,400)
            self.assertIn('database is missing',json.loads(body)['error'])
            infer.assert_not_called()

    def test_live_route_saves_raw_and_scores_exact_unchanged_example(self):
        prediction={'id':'interactive_mock','raw':json.dumps(self.expected),'latency_ms':123,'response':{'done':True,'done_reason':'stop'}}
        def fake_infer(model,case,url,mode,timeout):
            self.assertEqual(set(case),{'id','text','context'})
            return prediction
        with patch.object(app,'request_json',return_value={'models':[{'name':'mock-model','digest':'test-only'}]}),patch.object(app,'infer',side_effect=fake_infer):
            status,body=self.call('/api/parse',self.payload())
        data=json.loads(body)
        self.assertEqual(status,200)
        self.assertEqual(data['source'],'live')
        self.assertTrue(data['semantic']['exact_match'])
        self.assertTrue(data['schema_valid'])
        self.assertEqual(len(list((self.root/'runs').glob('interactive-*/responses.json'))),1)

    def test_edited_message_has_no_answer_key(self):
        payload=self.payload()
        payload['text']='Buy 999 shares Tencent.'
        prediction={'id':'interactive_mock','raw':json.dumps(self.expected)}
        with patch.object(app,'request_json',return_value={'models':[{'name':'mock-model'}]}),patch.object(app,'infer',return_value=prediction):
            status,body=self.call('/api/parse',payload)
        self.assertEqual(status,200)
        self.assertIsNone(json.loads(body)['semantic'])

    def test_playground_is_unscored_even_if_it_copies_a_development_case(self):
        payload=self.payload() | {'workspace':'playground'}
        real_load=app.load_json
        def guard(path):
            if Path(path).name=='gold.json':
                raise AssertionError('Playground must not read benchmark labels')
            return real_load(path)
        for mode in ('schema','unconstrained'):
            payload['mode']=mode
            def fake_infer(model,case,base,actual_mode,timeout):
                self.assertEqual(actual_mode,mode)
                self.assertEqual(case['text'],payload['text'])
                return {'raw':json.dumps(self.expected)}
            with patch.object(app,'load_json',side_effect=guard),patch.object(app,'request_json',return_value={'models':[{'name':'mock-model'}]}),patch.object(app,'infer',side_effect=fake_infer):
                status,body=self.call('/api/parse',payload)
            result=json.loads(body)
            self.assertEqual(status,200)
            self.assertEqual(result['workspace'],'playground')
            self.assertIsNone(result['semantic'])
            self.assertIsNone(result['case_id'])
            self.assertEqual(result['effective_payload'],{'text':payload['text'],'context':payload['context']})

    def test_playground_can_prepare_empty_context_without_model_inference(self):
        payload={'workspace':'playground','text':'Buy 1k Tencent',
                 'context':{'instrument_aliases':{},'active_orders':[]},'security_lookup':'supplied'}
        with patch.object(app,'infer') as infer:
            status,body=self.call('/api/prepare',payload)
            infer.assert_not_called()
        self.assertEqual(status,200)
        data=json.loads(body)
        self.assertEqual(data['case']['context'],payload['context'])
        self.assertIsNone(data['security_lookup'])

    def test_concurrent_inference_rejected(self):
        app.INFERENCE_LOCK.acquire()
        try:
            with patch.object(app,'request_json',return_value={'models':[{'name':'mock-model'}]}):
                self.assertEqual(self.call('/api/parse',self.payload())[0],409)
        finally:
            app.INFERENCE_LOCK.release()

    def test_live_inference_blocked_during_benchmark_suite(self):
        with patch.object(app,'benchmark_running',return_value=True), patch.object(app,'infer') as infer:
            status, body = self.call('/api/parse',self.payload())
        self.assertEqual(status,409)
        self.assertIn('Development benchmarks',json.loads(body)['error'])
        infer.assert_not_called()

    def test_benchmark_cards_identify_model_and_incomplete_run(self):
        out=self.root/'runs'/'dev-example'
        write_json(out/'config.json',{'model':'mock-model','mode':'schema','split':'dev','case_ids':['a','b']})
        write_json(out/'responses.json',[{'id':'a','raw':'{}'}])
        write_json(out/'report.json',{'summary':{'cases':2}})
        with patch.object(app,'benchmark_progress',return_value=None):
            status, body = self.call('/api/benchmarks')
        run=json.loads(body)['runs'][0]
        self.assertEqual(status,200)
        self.assertEqual(run['model'],'mock-model')
        self.assertTrue(run['incomplete'])
        self.assertEqual(run['saved'],1)

    def test_offline_health_and_invalid_input(self):
        with patch.object(app,'request_json',side_effect=OSError('offline')):
            status,body=self.call('/api/health')
            self.assertEqual(status,200)
            self.assertFalse(json.loads(body)['online'])
        payload=self.payload()
        payload['context']['expected']={}
        self.assertEqual(self.call('/api/parse',payload)[0],400)

    def test_invalid_response_and_request_failure_remain_visible(self):
        for prediction in ({'raw':'not JSON'},{'raw':'{"status":"PARSED"}'},{'error':'timed out'}):
            result=app.format_result(self.case,prediction,'live','mock-model')
            self.assertFalse(result['schema_valid'])
            self.assertTrue(result['validation_errors'])
            self.assertIsNone(result['instruction'])
            if prediction.get('error'):
                self.assertEqual(result['request_error'], prediction['error'])

    def test_ambiguous_alias_candidates_and_context_validation(self):
        payload=self.payload()
        payload['context']['instrument_aliases']['Alibaba']=['9988.HK','BABA.N']
        app.validate_input(payload)
        for context in ({'instrument_aliases':{},'active_orders':[{}]}, {'instrument_aliases':{'x':[1]},'active_orders':[]}):
            with self.assertRaises(ValueError):
                app.validate_input(payload|{'context':context})

if __name__ == '__main__':
    unittest.main()

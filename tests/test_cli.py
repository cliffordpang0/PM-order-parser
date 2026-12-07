"""Mocked CLI integration. Temporary outputs are never published as inference results."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import json
import shutil
import tempfile
import unittest
from unittest.mock import patch
import parser

class CLITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=parser.ROOT)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ('parser.py','models.py','POLICY.md','schema.json','benchmark_manifest.json'):
            shutil.copyfile(parser.ROOT/name,self.root/name)
        shutil.copytree(parser.ROOT/'data',self.root/'data')
        self.expected = parser.load_json(self.root/'data/gold.json')['case_001']['expected']
        self.real_load = parser.load_json
        self.requests = []

    def fake_request(self, url, route, payload=None, timeout=120):
        self.requests.append((route,payload))
        if route == '/api/chat':
            return {'message':{'role':'assistant','content':json.dumps(self.expected)},
                    'done':True,'done_reason':'stop','load_duration':1000000}
        if route == '/api/version':
            return {'version':'MOCK_TEST_ONLY'}
        if route == '/api/tags':
            return {'models':[]}
        return {'details':{'quantization_level':'MOCK_TEST_ONLY'}}

    def invoke(self, args, request=None, loader=None):
        with patch.object(parser,'ROOT',self.root), patch.object(parser,'request_json',request or self.fake_request), patch.object(parser,'load_json',loader or self.real_load), patch('sys.argv',['parser.py',*args]), redirect_stdout(StringIO()):
            parser.main()

    def test_runner_does_not_load_answers_or_send_labels(self):
        def guarded_load(path):
            if Path(path).name == 'gold.json':
                raise AssertionError('Inference loaded answers')
            return self.real_load(path)
        out = self.root/'run'
        self.invoke(['run','--model','MOCK_TEST_ONLY','--limit','1','--out',str(out)],loader=guarded_load)
        chat = [p for route,p in self.requests if route == '/api/chat'][0]
        user_payload = json.loads(chat['messages'][1]['content'])
        self.assertEqual(set(user_payload),{'text','context'})
        self.assertIn('format',chat)
        self.assertEqual(chat['format'],parser.ParsedInstruction.model_json_schema())
        config = self.real_load(out/'config.json')
        self.assertEqual(config['case_ids'],['case_001'])
        self.assertEqual(self.real_load(out/'responses.json')[0]['response']['done'],True)
        self.invoke(['score','--run',str(out)])
        self.assertEqual(self.real_load(out/'report.json')['summary']['cases'],1)
        self.assertTrue((out/'report.md').is_file())

    def test_unconstrained_request_has_no_format(self):
        self.invoke(['run','--model','MOCK_TEST_ONLY','--mode','unconstrained','--limit','1','--out',str(self.root/'base')])
        payload = [p for route,p in self.requests if route == '/api/chat'][0]
        self.assertNotIn('format',payload)
        self.assertEqual(payload['options'],parser.OPTIONS)

    def test_preflight_failure_creates_no_run(self):
        out = self.root/'failure'
        def fail(*args,**kwargs):
            raise OSError('mock service unavailable')
        with self.assertRaises(OSError):
            self.invoke(['run','--model','MOCK_TEST_ONLY','--out',str(out)],request=fail)
        self.assertFalse(out.exists())

    def test_request_failures_are_saved_without_repair(self):
        def fail_chat(url, route, payload=None, timeout=120):
            if route == '/api/chat':
                raise TimeoutError('mock timeout')
            return self.fake_request(url,route,payload,timeout)
        out = self.root/'timeouts'
        self.invoke(['run','--model','MOCK_TEST_ONLY','--limit','2','--out',str(out)],request=fail_chat)
        saved = self.real_load(out/'responses.json')
        self.assertEqual(len(saved),2)
        self.assertTrue(all('error' in p for p in saved))
        self.invoke(['score','--run',str(out)])
        self.assertEqual(self.real_load(out/'report.json')['summary']['request_failure'],2)

    def test_changed_answer_key_rejected(self):
        out = self.root/'freeze_test'
        self.invoke(['run','--model','MOCK_TEST_ONLY','--limit','1','--out',str(out)])
        with (self.root/'data/gold.json').open('a',encoding='utf-8') as file:
            file.write('\n')
        with self.assertRaisesRegex(ValueError,'Answer key changed'):
            self.invoke(['score','--run',str(out)])

if __name__ == '__main__':
    unittest.main()

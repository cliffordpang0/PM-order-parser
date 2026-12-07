"""Meaningful checks for the paired HK experiment; no real inference in tests."""
from copy import deepcopy
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch
import build_hk_dataset as fixtures
import hk_benchmark as hk
from parser import digest, load_json
from secmaster import build_database, prepare_case


class HKBenchmarkTests(unittest.TestCase):
    def test_balanced_200_case_split_and_immutable_original_dataset(self):
        paths=[hk.ROOT/'data'/name for name in ('inputs.json','gold.json','splits.json')]
        before=[digest(p) for p in paths]
        inputs,gold,splits=fixtures.fixtures()
        self.assertEqual(fixtures.check(inputs,gold,splits),dict(cases=200,dev=140,test=60,categories=10,per_category=20))
        self.assertEqual(before,[digest(p) for p in paths])
        self.assertFalse(set(splits['dev'])&set(splits['test']))
        for case in inputs:
            self.assertNotIn('expected',case['context'])
            self.assertNotIn('rationale',case['context'])

    def test_rejects_duplicate_messages_and_split_contamination(self):
        inputs,gold,splits=fixtures.fixtures()
        inputs[1]['text']=inputs[0]['text']
        with self.assertRaises(ValueError):
            fixtures.check(inputs,gold,splits)
        inputs,gold,splits=fixtures.fixtures()
        splits['test'][0]=splits['dev'][0]
        with self.assertRaises(ValueError):
            fixtures.check(inputs,gold,splits)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=hk.ROOT)
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.database=self.root/'db.sqlite3'
        build_database([dict(security_id='0700.HK',ticker='00700',name='TENCENT',
                             exchange='XHKG',asset_class='EQUITY',currency='HKD')],
                       {'source_label':'SYNTHETIC TEST DATA'},self.database)

    def examples(self):
        inputs,gold,splits=fixtures.fixtures()
        ids=['hk_001','hk_006']
        cases=[c for c in inputs if c['id'] in ids]
        evidence={}
        for c in cases:
            _,result=prepare_case(c,self.database)
            result['lookup_latency_ms']=1
            evidence[c['id']]=result
        return cases,{cid:gold[cid] for cid in ids},evidence

    def test_gate_rejection_does_not_become_an_exact_match_or_hide_lookup_failure(self):
        cases,gold,evidence=self.examples()
        predictions=[dict(id=c['id'],raw=json.dumps(gold[c['id']]['expected'])) for c in cases]
        report=hk.score_run(cases,gold,predictions,evidence,self.database)
        self.assertEqual(report['summary']['exact_match'],2)
        self.assertEqual(report['security_metrics']['reference_rejected'],1)
        self.assertEqual(report['security_metrics']['retrieved_expected_new_legs'],1)
        self.assertEqual(report['security_metrics']['expected_new_legs'],2)
        self.assertEqual(report['security_metrics']['postcheck_correct_actionable'],1)
        bad=deepcopy(gold[cases[0]['id']]['expected'])
        bad['orders'][0]['instrument']='FAKE.HK'
        predictions[0]['raw']=json.dumps(bad)
        changed=hk.score_run(cases,gold,predictions,evidence,self.database)
        self.assertEqual(changed['summary']['exact_match'],1)
        self.assertEqual(changed['security_metrics']['reference_rejected'],2)

    def test_truncated_invalid_json_is_a_request_failure(self):
        cases,gold,evidence=self.examples()
        report=hk.score_run(cases,gold,[dict(id=cases[0]['id'],raw='{',truncated=True)],evidence,self.database)
        self.assertEqual(report['summary']['request_failure'],2) # Truncated + missing.
        self.assertFalse(report['results'][0]['exact_match'])

    def test_paired_wins_losses_use_case_ids_and_raw_outputs(self):
        cases,gold,evidence=self.examples()
        exact=[dict(id=c['id'],raw=json.dumps(gold[c['id']]['expected'])) for c in cases]
        incorrect=deepcopy(exact)
        incorrect[0]['raw']='{}'
        before=hk.score_run(cases,gold,incorrect,evidence,self.database)
        after=hk.score_run(cases,gold,list(reversed(exact)),evidence,self.database)
        pair=hk.paired_comparison({(hk.MODELS[0],'baseline'):before,(hk.MODELS[0],'security_lookup'):after})[0]
        self.assertEqual((pair['wins'],pair['losses'],pair['unchanged'],pair['exact_match_delta']),(1,0,1,1))

    def test_runner_never_sends_held_out_case_and_resume_skips_saved_attempts(self):
        inputs,gold,splits=fixtures.fixtures()
        cases=[inputs[0],inputs[160],inputs[14]] # Two dev, one held out.
        tiny_gold={c['id']:gold[c['id']] for c in cases}
        tiny_splits={'dev':[c['id'] for c in cases[:2]],'test':[cases[2]['id']]}
        runs=self.root/'runs'; progress=runs/'progress.json'; lock=self.root/'lock.json'
        hashes={'db.sqlite3':digest(self.database)}
        manifest=dict(dataset='SYNTHETIC TEST',counts={'cases':3},reference={},comparison='test',
                      authoring='test',split_caveat='test',hashes=hashes)
        calls=[]
        def fake_infer(model,case,base,mode,timeout):
            self.assertIn(case['id'],tiny_splits['dev'])
            self.assertEqual(mode,'schema')
            self.assertEqual(set(case),{'id','text','context'})
            self.assertNotIn('expected',json.dumps(case))
            calls.append((model,case['id'],case['context']))
            return dict(id=case['id'],raw=json.dumps(tiny_gold[case['id']]['expected']),latency_ms=1)
        def fake_request(base,route,payload=None,timeout=120):
            return {'models':[dict(name=m,digest='TEST_ONLY') for m in hk.MODELS]} if route=='/api/tags' else {}
        with patch.multiple(hk,ROOT=self.root,RUNS=runs,PROGRESS=progress,LOCK=lock,DATABASE=self.database), \
             patch.object(hk,'freeze',return_value=manifest),patch.object(hk,'fingerprint',return_value=hashes), \
             patch.object(hk,'dataset',return_value=(cases,tiny_gold,tiny_splits)), \
             patch.object(hk,'benchmark_running',return_value=False), \
             patch.object(hk,'infer',side_effect=fake_infer),patch.object(hk,'request_json',side_effect=fake_request):
            hk.run()
            self.assertEqual(len(calls),16)
            self.assertNotEqual(calls[0][2]['instrument_aliases'],calls[1][2]['instrument_aliases'])
            self.assertFalse(lock.exists())
            plan=load_json(progress)
            self.assertEqual(plan['status'],'complete')
            suite=runs/plan['suite']
            self.assertEqual(len(load_json(suite/'baseline-inputs.json')),2)
            self.assertNotIn(cases[2]['id'],json.dumps(load_json(suite/'lookups.json')))
            hk.run(suite)
            self.assertEqual(len(calls),16)


if __name__=='__main__':
    unittest.main()

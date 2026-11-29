"""Deterministic scorer tests with deliberately fabricated predictions."""
from copy import deepcopy
import json
import unittest
from parser import ROOT, decode_json, evaluate, load_json

class EvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = load_json(ROOT/'data/inputs.json')
        cls.gold = load_json(ROOT/'data/gold.json')

    def prediction(self, index=0):
        cid = self.inputs[index]['id']
        return {'id':cid, 'raw':json.dumps(self.gold[cid]['expected'])}

    def score(self, prediction):
        return evaluate(self.inputs[:1], self.gold, [prediction])

    def test_golden_roundtrip_is_evaluator_sanity_only(self):
        report = evaluate(self.inputs, self.gold, [self.prediction(i) for i in range(100)])
        self.assertEqual(report['summary']['exact_match'],100)

    def test_valid_but_wrong_fields_fail(self):
        for field, value in [('side','SELL'),('quantity',123),('instrument','7203.T'),
                             ('limit_price','421'),('algorithm','TWAP')]:
            p = self.prediction()
            obj = json.loads(p['raw'])
            obj['orders'][0][field] = value
            p['raw'] = json.dumps(obj)
            s = self.score(p)['summary']
            with self.subTest(field=field):
                self.assertEqual(s['schema_valid'],1)
                self.assertEqual(s['exact_match'],0)
                self.assertEqual(s['critical_error'],1)

    def test_decimal_equivalence(self):
        p = self.prediction()
        p['raw'] = p['raw'].replace('"420"','"420.000"')
        self.assertEqual(self.score(p)['summary']['exact_match'],1)

    def test_malformed_nonstandard_and_duplicate_json(self):
        for raw in ('```json\n{}\n```','{', '{"status":NaN}', '{"status":1,"status":2}'):
            with self.subTest(raw=raw):
                self.assertEqual(self.score({'id':'case_001','raw':raw})['summary']['json_valid'],0)

    def test_schema_failure_counts_in_denominator(self):
        p = self.prediction()
        obj = json.loads(p['raw'])
        obj['orders'][0]['quantity'] = '50000'
        p['raw'] = json.dumps(obj)
        s = self.score(p)['summary']
        self.assertEqual(s['cases'],1)
        self.assertEqual(s['json_valid'],1)
        self.assertEqual(s['schema_valid'],0)
        self.assertEqual(s['per_field']['side']['denominator'],1)
        self.assertEqual(s['per_field']['side']['correct'],0)

    def test_missing_prediction_and_transport_failure(self):
        for preds in ([], [{'id':'case_001','error':'timeout'}]):
            s = evaluate(self.inputs[:1], self.gold, preds)['summary']
            self.assertEqual(s['cases'],1)
            self.assertEqual(s['exact_match_rate'],0)
            self.assertEqual(s['request_failure'],1)

    def test_duplicate_and_unknown_ids_rejected(self):
        for preds in ([self.prediction(),self.prediction()], [self.prediction(1)]):
            with self.assertRaises(ValueError):
                evaluate(self.inputs[:1], self.gold, preds)

    def test_selected_set_has_correct_denominator(self):
        s = evaluate(self.inputs[:5],self.gold,[self.prediction()])['summary']
        self.assertEqual(s['cases'],5)
        self.assertEqual(s['exact_match_rate'],.2)
        self.assertEqual(s['request_failure'],4)

    def test_multi_leg_missing_or_swapped(self):
        for mode in ('missing','swapped'):
            p = self.prediction(40)
            obj = json.loads(p['raw'])
            obj['orders'] = obj['orders'][:1] if mode == 'missing' else obj['orders'][::-1]
            p['raw'] = json.dumps(obj)
            s = evaluate(self.inputs[40:41],self.gold,[p])['summary']
            self.assertEqual(s['critical_error'],1)
            self.assertEqual(s['per_field']['quantity']['denominator'],2)

    def test_false_actionable_and_unnecessary_clarification(self):
        p = self.prediction()
        p['id'] = 'case_071'
        s = evaluate(self.inputs[70:71],self.gold,[p])['summary']
        self.assertEqual(s['false_actionable_rate'],1)
        p = {'id':'case_001','raw':json.dumps({'status':'NEEDS_CLARIFICATION','orders':[], 'issues':['MISSING_QUANTITY']})}
        self.assertEqual(self.score(p)['summary']['unnecessary_clarification_rate'],1)

    def test_invalid_actionable_still_counts_false_actionable(self):
        s = evaluate(self.inputs[70:71],self.gold,[{'id':'case_071','raw':'{"status":"PARSED"}'}])['summary']
        self.assertEqual(s['false_actionable'],1)
        self.assertEqual(s['schema_valid'],0)

    def test_truncated_valid_json_is_not_success(self):
        p = self.prediction()
        p['response'] = {'done_reason':'length','done':True}
        s = self.score(p)['summary']
        self.assertEqual(s['exact_match'],0)
        self.assertEqual(s['request_failure'],1)
        self.assertEqual(s['per_field']['quantity']['correct'],0)

    def test_truncated_malformed_json_counts_as_request_failure(self):
        p = {'id':'case_001','raw':'{"status":', 'response':{'done_reason':'length','done':True}}
        summary = self.score(p)['summary']
        self.assertEqual(summary['json_valid'], 0)
        self.assertEqual(summary['request_failure'], 1)
        self.assertEqual(summary['exact_match'], 0)

    def test_issue_and_clear_field_sets(self):
        from parser import differences
        self.assertEqual(differences(['INVALID_VALUE','MISSING_SIDE'],['MISSING_SIDE','INVALID_VALUE'],'issues'),[])
        self.assertEqual(differences(['algorithm','benchmark'],['benchmark','algorithm'],'clear_fields'),[])

if __name__ == '__main__':
    unittest.main()

import unittest

from hk_rescore_v2 import score
from hk_wire_experiment import DATA, SOURCE, controls
from parser import load_json
from secmaster_v2 import lookup, validate_reference


@unittest.skipUnless((SOURCE / "manifest.json").exists(), "Original local benchmark suite is excluded from the public export")
class ReferenceV2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = SOURCE / 'reference.sqlite3'
        cls.cases, _ = controls()
        cls.gold = load_json(DATA / 'gold.json')
        cls.original_evidence = load_json(SOURCE / 'lookups.json')

    def test_hkex_prefix_is_occurrence_specific(self):
        result = lookup('Buy 100 shares HKEX and sell 200 shares HKEX 00700.', self.db)
        self.assertEqual({c['security_id'] for c in result['candidates']}, {'0388.HK','0700.HK'})
        self.assertEqual({c['security_id'] for c in lookup('HKEX 00700', self.db)['candidates']}, {'0700.HK'})
        self.assertFalse(lookup('HKEX 99997', self.db)['candidates'])

    def test_explicit_target_side_instrument_status_and_ambiguity(self):
        case = next(c for c in self.cases if c['id'] == 'hk_125')
        context = case['context']
        for text, target, expected in [
                ('Cancel the Tencent buy.', 'H2', False), ('Cancel the Tencent buy.', 'H1', True),
                ('Cancel H2, the Tencent buy.', 'H1', False), ('Cancel H2, the Tencent buy.', 'H2', False),
                ('Cancel H9.', 'H1', False), ('Cancel the order.', 'H1', False),
                ('Cancel the Unknownname buy.', 'H1', False), ('Cancel the Tencent sell.', 'H1', False),
                ('Cancel the buy.', 'H1', True), ('Cancel H1.', 'H1', True)]:
            with self.subTest(text=text,target=target):
                self.assertEqual(validate_reference({'orders':[{'action':'CANCEL','order_id':target}]},
                    lookup(text,self.db),context,self.db)['valid'],expected)
        for message in ('Change H9 limit to 400.', 'Change the Unknownname buy limit to 400.'):
            self.assertFalse(validate_reference({'orders':[{'action':'AMEND','order_id':'H1'}]},
                lookup(message,self.db),{'active_orders':context['active_orders'][:1]},self.db)['valid'])
        filled = {'active_orders':[dict(context['active_orders'][0],status='FILLED')]}
        self.assertFalse(validate_reference({'orders':[{'action':'CANCEL','order_id':'H1'}]},
                         lookup('Cancel H1.',self.db),filled,self.db)['valid'])

    def test_all_expected_development_orders_pass_gate(self):
        for case in self.cases:
            expected = self.gold[case['id']]['expected']
            checked = validate_reference(expected, self.original_evidence[case['id']],case['context'],self.db)
            with self.subTest(case=case['id']):
                self.assertIs(checked['valid'],True if expected['orders'] else None,checked)
                self.assertEqual(checked['applicable'], bool(expected['orders']))

    def test_all_truncation_rollups_and_outcome_denominators(self):
        predictions = load_json(SOURCE/'qwen3.5-9b-security_lookup/responses.json')
        report = score(self.cases,self.gold,predictions,self.original_evidence,self.db)
        top = report['summary']
        self.assertEqual(top['request_failure'],4)
        self.assertEqual(report['by_split']['dev']['request_failure'],4)
        self.assertEqual(sum(x['request_failure'] for x in report['by_category'].values()),4)
        outcomes=top['outcomes']
        self.assertEqual(outcomes['accepted']+outcomes['nonaccepted'],140)
        self.assertEqual(outcomes['accepted'],outcomes['accepted_correct']+
                         outcomes['accepted_wrong_terms']+outcomes['accepted_false_actionable'])
        self.assertEqual(outcomes['coverage'],outcomes['accepted']/140)

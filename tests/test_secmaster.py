"""Reference lookup tests use an explicitly synthetic miniature universe."""
import json
from pathlib import Path
import tempfile
import unittest
from secmaster import build_database, lookup, prepare_case, validate_reference


def record(code, name, currency='HKD'):
    return dict(security_id=str(int(code)).zfill(4)+'.HK', ticker=code,
                name=name, exchange='XHKG', asset_class='EQUITY', currency=currency,
                isin='SYNTHETIC', board_lot=100, subcategory='Equity Securities (Main Board)')


class SecurityLookupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/'master.sqlite3'
        self.records = [record('00700','TENCENT'), record('80700','TENCENT-R','CNY'),
                        record('00005','HSBC HOLDINGS'), record('00388','HKEX'),
                        record('09999','SHARED NAME'), record('08888','SHARED NAME')]
        build_database(self.records, {'source_label':'SYNTHETIC TEST DATA'}, self.path)

    def test_exact_and_qualified_codes_preserve_identifiers(self):
        for text in ['Buy 50k Tencent HK', 'Buy 50k 700 HK', 'Buy 50k 00700.HK', '700']:
            result = lookup(text, self.path)
            self.assertEqual([c['security_id'] for c in result['candidates']], ['0700.HK'])
            self.assertEqual(result, lookup(text, self.path))

    def test_quantity_and_substrings_do_not_become_tickers(self):
        for text in ['Buy 700 shares of unknown', 'Buy 50k Tencentish', 'buy unknown at 5']:
            self.assertEqual(lookup(text,self.path)['candidates'], [])

    def test_explicit_rmb_counter_does_not_also_select_shorter_name(self):
        result = lookup('Buy 1k TENCENT-R',self.path)
        self.assertEqual([c['security_id'] for c in result['candidates']], ['80700.HK'])

    def test_spelling_suggestion_cannot_become_an_accepted_alias(self):
        result = lookup('Buy 50k Tencnet', self.path)
        self.assertEqual(result['candidates'], [])
        self.assertIn('0700.HK', [c['security_id'] for c in result['suggestions']])
        self.assertEqual(result['instrument_aliases'], {})

    def test_unfamiliar_nickname_remains_unresolved(self):
        result = lookup('Buy 50k mysterynickname', self.path)
        self.assertEqual(result['candidates'], [])
        self.assertEqual(result['suggestions'], [])

    def test_alias_collision_keeps_both_candidates(self):
        result = lookup('Buy 1k shared name', self.path)
        self.assertEqual(len(result['candidates']), 2)
        self.assertEqual(result['instrument_aliases']['shared name'], ['8888.HK','9999.HK'])
        check = validate_reference({'orders':[{'action':'NEW','instrument':'8888.HK'}]},
                                   result,{'active_orders':[]},self.path)
        self.assertFalse(check['valid'])

    def test_sql_text_is_data_and_lookup_is_read_only(self):
        lookup("'; DROP TABLE securities; --", self.path)
        self.assertEqual(len(lookup('Tencent',self.path)['candidates']), 1)

    def test_prepare_replaces_supplied_aliases_and_preserves_order_context(self):
        case = {'id':'test', 'text':'Buy 1k Tencent', 'context':{
            'instrument_aliases':{'fake':'FAKE'},'active_orders':[], 'message_id':'m'}}
        prepared, result = prepare_case(case,self.path)
        self.assertNotIn('fake',prepared['context']['instrument_aliases'])
        self.assertEqual(case['context']['instrument_aliases'], {'fake':'FAKE'})
        self.assertEqual(prepared['context']['message_id'],'m')

    def test_reference_rejects_hallucinated_or_suggestion_only_selection(self):
        context = {'active_orders':[]}
        result = lookup('Buy 50k Tencnet',self.path)
        for sid in ['0700.HK','FAKE']:
            check = validate_reference({'orders':[{'action':'NEW','instrument':sid}]},result,context,self.path)
            self.assertFalse(check['valid'])
        result = lookup('Buy 50k Tencent',self.path)
        self.assertTrue(validate_reference({'orders':[{'action':'NEW','instrument':'0700.HK'}]},result,context,self.path)['valid'])

    def test_amendments_need_active_targets_in_hk_snapshot(self):
        result = lookup('Cancel O1',self.path)
        instruction = {'orders':[{'action':'CANCEL','order_id':'O1'}]}
        for status, sid in [('FILLED','0700.HK'),('WORKING','7203.T')]:
            context = {'active_orders':[{'order_id':'O1','status':status,'instrument':sid}]}
            self.assertFalse(validate_reference(instruction,result,context,self.path)['valid'])

    def test_reimport_replaces_snapshot_without_stale_aliases(self):
        build_database([record('00005','HSBC HOLDINGS')], {'source_label':'SECOND SYNTHETIC SNAPSHOT'}, self.path)
        self.assertEqual(lookup('Tencent',self.path)['candidates'],[])
        self.assertEqual(lookup('HSBC',self.path)['metadata']['records'],1)


if __name__ == '__main__':
    unittest.main()

"""Contract tests; synthetic predictions here are software fixtures, never model results."""
from copy import deepcopy
import unittest
from pydantic import ValidationError
from models import Order, ParsedInstruction
from parser import ROOT, load_json

class ValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gold = load_json(ROOT/'data/gold.json')

    def baseline(self):
        return deepcopy(self.gold['case_001']['expected'])

    def reject_order(self, **changes):
        value = self.baseline()
        value['orders'][0].update(changes)
        with self.assertRaises(ValidationError):
            ParsedInstruction.model_validate(value)

    def test_all_labels_validate(self):
        for cid, label in self.gold.items():
            with self.subTest(cid=cid):
                ParsedInstruction.model_validate(label['expected'])

    def test_strict_types(self):
        for value in ('50000', 1.5, True, 0, -1):
            with self.subTest(value=value):
                self.reject_order(quantity=value)

    def test_prices(self):
        for value in ('NaN', 'Infinity', '-2', '0', '1e2', '1,000', 'garbage', ' 10'):
            with self.subTest(value=value):
                self.reject_order(limit_price=value)

    def test_invalid_participation(self):
        for value in (0., -.1, 1.1, float('nan'), float('inf'), True, '0.1'):
            with self.subTest(value=value):
                self.reject_order(participation_cap=value)

    def test_unknown_fields_and_missing_fields(self):
        self.reject_order(extra='ignored?')
        v = self.baseline()
        del v['orders'][0]['algorithm']
        with self.assertRaises(ValidationError):
            ParsedInstruction.model_validate(v)

    def test_new_invariants(self):
        for changes in (dict(instrument=None), dict(side=None), dict(quantity=None),
                        dict(order_id='O1'), dict(quantity_semantics='TOTAL'),
                        dict(clear_fields=['algorithm']), dict(quantity_unit=None),
                        dict(order_type='MARKET'), dict(instrument=' ')):
            with self.subTest(changes=changes):
                self.reject_order(**changes)

    def test_notional_invariants(self):
        value = deepcopy(self.gold['case_032']['expected']['orders'][0])
        for changes in (dict(currency=None), dict(quantity=12), dict(notional=None),
                        dict(quantity_unit='SHARES')):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                Order.model_validate(value | changes)

    def test_cancel_cannot_contain_changes(self):
        base = deepcopy(self.gold['case_061']['expected']['orders'][0])
        for changes in (dict(order_id=None), dict(side='BUY'), dict(instrument='0700.HK'),
                        dict(algorithm='VWAP'), dict(quantity=1,quantity_unit='SHARES'),
                        dict(clear_fields=['algorithm']), dict(currency='HKD')):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                Order.model_validate(base | changes)

    def test_amend_invariants(self):
        base = deepcopy(self.gold['case_051']['expected']['orders'][0])
        for changes in (dict(quantity_semantics=None), dict(order_id=None),
                        dict(instrument='0700.HK'), dict(quantity=None,quantity_unit=None),
                        dict(clear_fields=['algorithm','algorithm']), dict(algorithm='VWAP',clear_fields=['algorithm'])):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                Order.model_validate(base | changes)

    def test_clearing_is_distinct_from_no_change(self):
        base = deepcopy(self.gold['case_055']['expected']['orders'][0])
        Order.model_validate(base)
        for changes in (dict(clear_fields=[]), dict(order_type='MARKET')):
            with self.assertRaises(ValidationError):
                Order.model_validate(base | changes)

    def test_status_combinations(self):
        for value in (dict(status='PARSED',orders=[],issues=[]),
                      dict(status='NO_ACTION',orders=self.baseline()['orders'],issues=[]),
                      dict(status='NEEDS_CLARIFICATION',orders=[],issues=[]),
                      dict(status='NEEDS_CLARIFICATION',orders=[],issues=['INVALID_VALUE','INVALID_VALUE'])):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                ParsedInstruction.model_validate(value)

if __name__ == '__main__':
    unittest.main()

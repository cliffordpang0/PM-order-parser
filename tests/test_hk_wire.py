import json
import unittest

from pydantic import ValidationError

from hk_wire import Amend, Cancel, New, WIRE, adapt, decode_wire
from hk_wire_experiment import DATA, SOURCE, controls, request_payload
from parser import load_json


@unittest.skipUnless((SOURCE / "manifest.json").exists(), "Original local benchmark suite is excluded from the public export")
class WireTests(unittest.TestCase):
    def test_all_development_labels_round_trip_losslessly(self):
        cases, config = controls()
        labels = load_json(DATA / 'gold.json')
        for c in cases:
            expected = labels[c['id']]['expected']
            wire = {'status': expected['status']}
            if expected['orders']:
                classes = {'NEW': New, 'AMEND': Amend, 'CANCEL': Cancel}
                wire['orders'] = [{k: leg[k] for k in classes[leg['action']].model_fields}
                                  for leg in expected['orders']]
            if expected['issues']:
                wire['issues'] = expected['issues']
            with self.subTest(case=c['id']):
                self.assertEqual(adapt(wire), expected)
                payload = request_payload(c, config, WIRE.json_schema(), 'system')
                self.assertEqual(json.loads(payload['messages'][1]['content']),
                                 {'text': c['text'], 'context': c['context']})

    def test_invalid_branches_and_extras_rejected(self):
        for value in ({'status': 'PARSED', 'orders': []},
                      {'status': 'NO_ACTION', 'orders': []},
                      {'status': 'NEEDS_CLARIFICATION', 'issues': []},
                      {'status': 'PARSED', 'orders': [{'action':'CANCEL','order_id':'H1','quantity':1}]}):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                adapt(value)
        with self.assertRaises(ValueError):
            decode_wire('{"status":"PARSED","status":"NO_ACTION"}')

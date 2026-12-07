"""Read-only search, pagination and record provenance without model inference."""
from pathlib import Path
import tempfile
import unittest
from parser import digest
from secmaster import build_database
from security_browser import browse,record


class SecurityBrowserTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db=Path(self.temp.name)/'master.sqlite3'
        rows=[dict(security_id='0700.HK',ticker='00700',name='TENCENT',currency='HKD',
                   subcategory='Equity Securities (Main Board)',isin='TEST-SHARED',board_lot=100),
              dict(security_id='80700.HK',ticker='80700',name='TENCENT-R',currency='CNY',
                   subcategory='Equity Securities (Main Board)',isin='TEST-SHARED',board_lot=100),
              dict(security_id='8001.HK',ticker='08001',name='SYNTHETIC GEM',currency='HKD',
                   subcategory='Equity Securities (GEM)',isin='TEST-GEM',board_lot=200)]
        build_database(rows,{'source_label':'SYNTHETIC TEST DATA','source_url':'https://example.com/test'},self.db)

    def test_global_counts_partial_search_and_exact_canonical_id(self):
        data=browse(self.db,'Tencent')
        self.assertEqual((data['total'],data['filtered_total']),(3,2))
        self.assertEqual(data['currencies'],{'CNY':1,'HKD':2})
        self.assertEqual(browse(self.db,'0700.HK')['filtered_total'],1)
        self.assertEqual(browse(self.db,'Tencent Holdings')['records'][0]['security_id'],'0700.HK')
        self.assertEqual(browse(self.db,'TEST-SHARED')['filtered_total'],2)

    def test_currency_board_filters_and_page_boundaries(self):
        self.assertEqual(browse(self.db,currency='CNY')['records'][0]['security_id'],'80700.HK')
        self.assertEqual(browse(self.db,board='Equity Securities (GEM)')['filtered_total'],1)
        a=browse(self.db,limit=1);b=browse(self.db,offset=1,limit=1)
        self.assertNotEqual(a['records'],b['records'])
        last=browse(self.db,offset=500,limit=1)
        self.assertEqual(last['offset'],2)
        self.assertEqual(len(last['records']),1)

    def test_parameters_cannot_modify_database_or_expand_like_wildcards(self):
        before=digest(self.db)
        for query in ["' OR 1=1; DROP TABLE securities; --",'%', '_', 'nonexistent']:
            self.assertEqual(browse(self.db,query)['filtered_total'],0)
        record(self.db,'0700.HK')
        self.assertEqual(before,digest(self.db))

    def test_record_contains_alias_provenance_and_source(self):
        data=record(self.db,'0700.HK')
        self.assertTrue(any(a['kind']=='curated_alias' and a['label']=='Tencent Holdings' for a in data['aliases']))
        self.assertEqual(data['metadata']['source_label'],'SYNTHETIC TEST DATA')
        with self.assertRaises(ValueError):record(self.db,'MISSING')

    def test_invalid_filters_and_page_ranges_fail_explicitly(self):
        for kwargs in [{'currency':'FAKE'},{'board':'FAKE'},{'offset':-1},{'limit':0},{'limit':101},{'query':'x'*201}]:
            with self.assertRaises(ValueError):browse(self.db,**kwargs)


if __name__=='__main__':unittest.main()

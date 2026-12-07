from datetime import date
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import duckdb
import collect_dart_all as collector

class DartCollectionTests(unittest.TestCase):
    def test_month_boundaries(self):
        self.assertEqual(list(collector.month_ranges(date(2024,2,28),date(2024,3,1))),[
            ('2024-02',date(2024,2,28),date(2024,2,29)),('2024-03',date(2024,3,1),date(2024,3,1))])

    def test_network_error_does_not_reveal_secret(self):
        with patch.object(collector.urllib.request,'urlopen',side_effect=OSError('url?crtfc_key=SECRET')),patch.object(collector.time,'sleep'):
            with self.assertRaises(RuntimeError) as result:
                collector.fetch('SECRET',date(2024,1,1),date(2024,1,31),1)
            self.assertNotIn('SECRET',str(result.exception))

    def run_sample(self, root, incomplete=False):
        def fetch(key,start,end,page):
            items=[dict(rcept_no=str(page),rcept_dt='20240101',report_nm='sample')]
            if incomplete and page==2:items=[]
            return dict(status='000',total_count=2,total_page=2,list=items)
        args=['collect_dart_all.py','--start','2024-01-01','--end','2024-01-31','--workers','2']
        with patch.object(collector,'DB',root/'sample.duckdb'),patch.object(collector,'load_opendart_key',return_value='private'),patch.object(collector,'fetch',side_effect=fetch) as calls,patch.object(collector.sys,'argv',args),patch.object(collector.time,'sleep'):
            value=collector.main()
        return value,calls.call_count

    def test_pagination_insert_and_resume_are_complete_and_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            self.assertEqual(self.run_sample(root),(0,2))
            self.assertEqual(self.run_sample(root),(0,0))
            with duckdb.connect(str(root/'sample.duckdb'),read_only=True) as c:
                self.assertEqual(c.execute('select count(*) from dart_list').fetchone()[0],2)
                self.assertEqual(c.execute('select status from dart_month').fetchone()[0],'done')

    def test_incomplete_pagination_is_never_marked_done(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            with self.assertRaises(ValueError):self.run_sample(root,True)
            with duckdb.connect(str(root/'sample.duckdb'),read_only=True) as c:
                self.assertEqual(c.execute('select count(*) from dart_month').fetchone()[0],0)

if __name__=='__main__':unittest.main()

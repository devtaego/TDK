"""Full-calendar uncertainty, release bundling and sample independence tests."""
from datetime import date
import json
import unittest

import duckdb
import numpy as np
import pandas as pd

from analyze_daily import HERE, resolve_path
from analyze_all_ecos import full_forbidden, measure_all, overlap_for, profiles_for
from full_ecos_calendar import board_candidates, build_calendar, internet_embargo


class FullEcosTests(unittest.TestCase):
    def setUp(self):
        self.config=json.loads((HERE/'config.json').read_text(encoding='utf-8'))
        # 설정의 경로는 ${AIR_DATA_ROOT} 같은 환경변수를 쓴다. 테스트에서도 먼저 푼다.
        for key in ('index_directory','release_file'):
            self.config[key]=str(resolve_path(self.config[key],HERE))

    def record(self,key,positions,known=True,family='CPI'):
        return {'calendar_key':key,'candidate_indices':json.dumps(positions),
            'earliest_event_index':min(positions),'latest_event_index':max(positions),
            'mapping_certainty':'known_pre_close_clock' if known else 'date_only_or_close_time_unresolved',
            'is_analysis_target':True,'analysis_family':family,'priority_release_key':None,
            'release_date':'2022-01-10','release_at_kst':'2022-01-10T08:00:00+09:00' if known else None}

    def test_ppi_explicit_internet_embargo(self):
        text='이 자료는 12월 21일 석간부터 취급하여 주십시오. 단, 통신/방송/인터넷 매체는 12월 21일 06:00 이후부터 취급 가능'
        rows=internet_embargo(text,date(2021,12,21))
        self.assertEqual(rows[0]['release_at_kst'],'2021-12-21T06:00:00+09:00')
        self.assertEqual(internet_embargo('문의처 06:00',date(2021,12,21)),[])

    def test_date_only_keeps_two_candidates_without_inventing_clock(self):
        calendar=pd.DatetimeIndex(['2026-07-30','2026-07-31','2026-08-03','2026-08-04'])
        self.assertEqual(board_candidates(date(2026,7,31),calendar),[1,2])
        self.assertEqual(board_candidates(date(2026,8,1),calendar),[2])

    def test_certain_and_possible_overlap_remain_distinct(self):
        rows=[self.record('self',[10]),self.record('known',[10]),self.record('date',[10,11],False)]
        known,possible=overlap_for('self',10,1,rows)
        self.assertEqual(known,['known'])
        self.assertEqual(possible,['date'])
        self.assertEqual(overlap_for('self',11,1,rows),([],['date']))

    def test_following_day_release_is_only_in_two_day_window(self):
        rows=[self.record('a',[10]),self.record('b',[11])]
        self.assertEqual(overlap_for('a',10,1,rows),([],[]))
        self.assertEqual(overlap_for('a',10,2,rows),(['b'],[]))

    def test_uncertain_calendar_candidates_and_spill_excluded_from_controls(self):
        rows=[self.record('a',[5]),self.record('date',[9,10],False)]
        np.testing.assert_array_equal(full_forbidden(rows,20,[1,2]),[5,6,9,10,11])

    def test_date_only_scenarios_never_enter_exact_estimates(self):
        calendar=pd.bdate_range('2021-12-06',periods=100)
        close=100*np.exp(np.arange(100)*.001)
        frame=pd.DataFrame({'index_code':'001','date':calendar,'close':close,'volume':100})
        rows=[self.record('a',[25]),self.record('date',[30,31],False)]
        obs,uncertain,_,_,bundles=measure_all(frame,rows,self.config)
        self.assertEqual(len(obs),2)
        self.assertTrue(all(r['calendar_key']=='a' for r in obs))
        self.assertEqual(len(uncertain),4)
        self.assertTrue(all(not r['eligible_for_point_estimate'] for r in uncertain))
        keys=[(r['index_code'],r['event_date'],r['horizon']) for r in bundles]
        self.assertEqual(len(keys),len(set(keys)))

    def test_same_day_documents_are_not_independent_profile_samples(self):
        config=dict(self.config,indices={'001':{'name':'test','level':'market'}},horizons=[1])
        rows=[self.record('a',[25]),self.record('b',[25])]
        obs=[{'calendar_key':r['calendar_key'],'event_date':'2022-01-10','index_code':'001',
            'family':'CPI','horizon':1,'ecos_isolated':False,'macro_and_disclosure_isolated':False,'split':'training',
            'reaction_multiple':2.,'return':.02,'definite_overlap_count':1,'possible_overlap_count':0} for r in rows]
        profiles=profiles_for(obs,rows,config)
        point=next(p for p in profiles if p['cohort']=='all_exact_clock' and p['split']=='pooled')
        self.assertEqual(point['scored_release_count'],2)
        self.assertEqual(point['scored_event_dates'],1)

    def test_full_local_scope_and_annual_bundles(self):
        with duckdb.connect() as c:
            dates=c.execute('select date from read_parquet(?) order by date',
                [self.config['index_directory']+'/001.parquet']).df()['date']
        rows,info=build_calendar(self.config,pd.DatetimeIndex(dates))
        self.assertEqual(len(rows),563)
        self.assertEqual(info['analysis_target_bundles'],562)
        self.assertEqual(info['macro_rounds_collapsed'],527)
        annual=[r for r in rows if r['analysis_family']=='NATIONAL_ACCOUNTS']
        self.assertEqual(len(annual),5)
        self.assertTrue(all(r['source_round_count']==2 for r in annual))
        unknown=[r for r in rows if r['mapping_certainty']!='known_pre_close_clock']
        self.assertEqual(len(unknown),104)
        self.assertTrue(all(r['release_at_kst'] is None for r in unknown))
        self.assertEqual(sum(r['is_proxy_clock'] for r in rows),40)


if __name__=='__main__': unittest.main()

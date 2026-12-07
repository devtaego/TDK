import json
import unittest
import numpy as np
import pandas as pd
from analyze_daily import HERE
from analyze_all_ecos import measure_all
from analyze_sectors import align_index


class SectorTests(unittest.TestCase):
    def test_short_history_is_missing_not_backfilled(self):
        calendar=pd.bdate_range('2021-12-06',periods=120)
        short=pd.DataFrame({'index_code':'028','date':calendar[60:],'close':np.arange(60)+100.,'volume':100.})
        aligned=align_index(short,calendar,'028')
        self.assertTrue(aligned.close.iloc[:60].isna().all())
        config=json.loads((HERE/'config.json').read_text(encoding='utf-8'))
        event={'calendar_key':'early','candidate_indices':'[30]','earliest_event_index':30,'latest_event_index':30,
            'mapping_certainty':'known_pre_close_clock','is_analysis_target':True,'analysis_family':'CPI',
            'priority_release_key':None,'release_date':'2022-01-17','release_at_kst':'2022-01-17T08:00:00+09:00'}
        obs,*_=measure_all(aligned,[event],config)
        self.assertTrue(all(r['return'] is None and r['reaction_multiple'] is None for r in obs))
        self.assertTrue(all('price_not_available_for_window' in r['score_status'] for r in obs))

    def test_official_name_mapping_matches_response(self):
        names=json.loads((HERE/'sector_names.json').read_text(encoding='utf-8'))
        evidence=json.loads((HERE/'sector-name-evidence.json').read_text(encoding='utf-8'))
        raw={str(r['code']).strip().zfill(3):str(r['name']).strip() for q in evidence['requests'] for r in q['rows']}
        self.assertEqual(names,raw)
        self.assertEqual(evidence['local_codes_matched'],47)


if __name__=='__main__':unittest.main()

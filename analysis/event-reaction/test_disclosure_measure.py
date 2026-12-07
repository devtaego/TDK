"""measure_all 이 섹터 공시 겹침 플래그를 사건과 대조군에 올바로 반영하는지 본다."""
import json
import unittest

import numpy as np
import pandas as pd

from analyze_all_ecos import measure_all, cohort_rows, COHORTS

CONFIG = {
    'horizons': [1, 2], 'pre_event_volatility_sessions': 20, 'control_lookback_sessions': 120,
    'control_minimum': 5, 'control_maximum': 40, 'control_volatility_ratio_bounds': [0.2, 5.0],
    'archive_start': '2020-01-01', 'validation_start': '2024-01-01',
}


def frame(n=200, seed=1):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range('2020-01-01', periods=n)
    close = 100 * np.cumprod(1 + rng.normal(0, 0.01, n))
    return pd.DataFrame({'date': dates, 'close': close, 'volume': np.full(n, 1e6), 'index_code': 'X'})


def target(i, key='t1'):
    return {'calendar_key': key, 'priority_release_key': key, 'analysis_family': 'CPI', 'is_analysis_target': True,
            'mapping_certainty': 'known_pre_close_clock', 'candidate_indices': json.dumps([i]),
            'earliest_event_index': i, 'release_date': '2020', 'release_at_kst': '2020'}


class DisclosureOverlap(unittest.TestCase):
    def test_flagged_day_inside_window_breaks_isolation_but_not_macro_isolation(self):
        f = frame()
        flags = np.zeros(len(f), dtype=bool)
        flags[151] = True  # inside the 2-day window of an event at 150
        rows, _, _, _, _ = measure_all(f, [target(150)], CONFIG, disclosure_flags=flags)
        r = [x for x in rows if x['horizon'] == 2][0]
        self.assertTrue(r['ecos_isolated'])
        self.assertTrue(r['disclosure_overlap'])
        self.assertFalse(r['macro_and_disclosure_isolated'])

    def test_unknown_days_break_isolation_but_not_controls(self):
        f = frame()
        unknown = np.zeros(len(f), dtype=bool)
        unknown[151] = True
        rows, _, controls_u, _, _ = measure_all(f, [target(150)], CONFIG, disclosure_unknown=unknown)
        rows0, _, controls0, _, _ = measure_all(f, [target(150)], CONFIG)
        r = [x for x in rows if x['horizon'] == 2][0]
        self.assertTrue(r['disclosure_overlap'])
        self.assertEqual(len(controls_u), len(controls0))  # controls unchanged for unknown days

    def test_no_flags_matches_old_behaviour(self):
        f = frame()
        rows_a, _, ctrl_a, _, _ = measure_all(f, [target(150)], CONFIG)
        rows_b, _, ctrl_b, _, _ = measure_all(f, [target(150)], CONFIG, disclosure_flags=np.zeros(len(f), dtype=bool))
        self.assertEqual([r['control_count'] for r in rows_a], [r['control_count'] for r in rows_b])
        self.assertTrue(all(not r['disclosure_overlap'] for r in rows_b))

    def test_controls_avoid_flagged_days(self):
        f = frame()
        flags = np.zeros(len(f), dtype=bool)
        flags[[40, 41, 60, 61, 100]] = True
        _, _, controls, _, _ = measure_all(f, [target(150)], CONFIG, disclosure_flags=flags)
        starts = {pd.Timestamp(c['control_start_date']) for c in controls}
        dates = pd.DatetimeIndex(f.date)
        flagged_dates = set(dates[np.flatnonzero(flags)])
        self.assertFalse(starts & flagged_dates)

    def test_length_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            measure_all(frame(), [target(150)], CONFIG, disclosure_flags=np.zeros(10, dtype=bool))

    def test_new_cohort_requires_column(self):
        self.assertIn('without_macro_and_disclosure_in_window', COHORTS)
        with self.assertRaises(ValueError):
            cohort_rows(pd.DataFrame({'ecos_isolated': [True]}), 'without_macro_and_disclosure_in_window')
        g = pd.DataFrame({'macro_and_disclosure_isolated': [True, False]})
        self.assertEqual(len(cohort_rows(g, 'without_macro_and_disclosure_in_window')), 1)


if __name__ == '__main__':
    unittest.main()

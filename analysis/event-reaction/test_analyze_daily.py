"""Tests for financial window alignment, provenance and comparison leakage."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import unittest

import numpy as np
import pandas as pd

from analyze_daily import (HERE, block_interval, canonical, control_indices,
                           forward_return, map_releases, measure, resolve_path,
                           select_releases, validate_prices)


class DailyReactionTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((HERE/'config.json').read_text(encoding='utf-8'))

    def event(self, day, key='e', family='CPI'):
        return {'release_key': key, 'family': family, 'release_date': day,
                'release_at_kst': day+'T08:00:00+09:00', 'is_proxy_clock': False}

    def frame(self, calendar):
        close = 100*np.exp(np.cumsum(.005 + .002*np.sin(np.arange(len(calendar)))))
        return pd.DataFrame({'index_code': '001', 'date': calendar, 'open': close,
            'high': close*1.01, 'low': close*.99, 'close': close, 'volume': 100,
            'price_scale': 100, 'source': 'test', 'observed_at': pd.Timestamp('2026-12-06')})

    def test_compounded_return_windows(self):
        close = np.array([100., 110., 99., 118.8])
        np.testing.assert_allclose(forward_return(close, 1)[1:], [.1, -.1, .2])
        result = forward_return(close, 2)
        np.testing.assert_allclose(result[1:3], [-.01, .08])
        self.assertTrue(np.isnan(result[0]) and np.isnan(result[-1]))

    def test_weekend_maps_to_next_observed_session(self):
        calendar = pd.DatetimeIndex(['2026-07-30', '2026-07-31', '2026-08-03', '2026-08-04'])
        row = map_releases([self.event('2026-08-01')], calendar)[0]
        self.assertEqual(row['event_date'], '2026-08-03')
        self.assertTrue(row['released_on_nontrading_day'])

    def test_publication_date_not_board_or_reference_date_is_used(self):
        calendar = pd.bdate_range('2026-04-20', '2026-05-08')
        event = self.event('2026-05-01')
        event.update(board_date='2026-05-06', period_key='202604')
        self.assertEqual(map_releases([event], calendar)[0]['event_date'], '2026-05-01')

    def test_controls_are_strictly_past_and_do_not_touch_events(self):
        calendar = pd.bdate_range('2021-12-06', periods=300)
        pre_vol = np.full(300, .01)
        event_index, horizon = 250, 2
        forbidden = np.array([240, 241, 245, 246, 250, 251])
        result = control_indices(event_index, horizon, calendar, pre_vol, forbidden, self.config)
        self.assertGreater(len(result), 0)
        self.assertTrue(np.all(result+horizon-1 < event_index))
        self.assertTrue(np.all(calendar[result].dayofweek == calendar[event_index].dayofweek))
        self.assertFalse(np.isin(result, forbidden).any())
        self.assertFalse(np.isin(result+1, forbidden).any())

    def test_gap_duration_must_match(self):
        calendar = pd.bdate_range('2021-12-06', periods=300)
        # Remove Monday so Tuesday spans four calendar days from Friday.
        calendar = calendar.delete(245)
        self.assertEqual(calendar[245].dayofweek, 1)
        result = control_indices(245, 1, calendar, np.full(len(calendar), .01), [], self.config)
        self.assertEqual(len(result), 0)

    def test_insufficient_controls_do_not_destroy_observed_return(self):
        frame = self.frame(pd.bdate_range('2021-12-06', periods=60))
        events = map_releases([self.event('2021-12-31')], pd.DatetimeIndex(frame.date))
        rows, _ = measure(frame, events, self.config)
        self.assertIsNotNone(rows[0]['return'])
        self.assertIsNone(rows[0]['reaction_multiple'])
        self.assertIn('insufficient_past_controls', rows[0]['score_status'])

    def test_overlap_is_checked_per_horizon(self):
        frame = self.frame(pd.bdate_range('2021-12-06', periods=80))
        events = map_releases([self.event('2022-01-10'), self.event('2022-01-11', 'other', 'RATE')],
                              pd.DatetimeIndex(frame.date))
        rows, _ = measure(frame, events, self.config)
        first = [r for r in rows if r['release_key'] == 'e']
        self.assertEqual([r['priority_overlap_count'] for r in first], [0, 1])

    def test_future_prices_cannot_change_existing_controls_or_scores(self):
        frame = self.frame(pd.bdate_range('2021-12-06', periods=350))
        day = frame.date.iloc[300].date().isoformat()
        events = map_releases([self.event(day)], pd.DatetimeIndex(frame.date))
        before, controls_before = measure(frame, events, self.config)
        future = frame.copy()
        future.loc[302:, 'close'] *= 10
        after, controls_after = measure(future, events, self.config)
        self.assertEqual(before, after)
        self.assertEqual(controls_before, controls_after)

    def test_duplicate_or_inconsistent_ohlc_is_rejected(self):
        frame = self.frame(pd.bdate_range('2022-01-03', periods=30))
        validate_prices(frame, '001')
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            validate_prices(pd.concat([frame, frame.iloc[:1]]), '001')
        frame.loc[0, 'close'] = frame.loc[0, 'high']*2
        with self.assertRaisesRegex(ValueError, 'OHLC'):
            validate_prices(frame, '001')

    def test_known_sources_keep_proxy_and_exclude_followup(self):
        path = resolve_path(self.config['release_file'], HERE)
        payload = json.loads(path.read_text(encoding='utf-8'))
        rows, excluded = select_releases(payload, self.config)
        self.assertEqual(len(rows), 179)
        self.assertEqual(sum(r['is_proxy_clock'] for r in rows), 40)
        self.assertEqual(excluded[0]['family'], 'TRADE_DETAIL')
        self.assertTrue(all(r['family'] != 'TRADE_DETAIL' for r in rows))

    def test_tampered_or_afternoon_clock_is_rejected(self):
        path = resolve_path(self.config['release_file'], HERE)
        payload = json.loads(path.read_text(encoding='utf-8'))
        payload['rows'][0]['release_at_kst'] = '2021-12-31T16:00:00+09:00'
        with self.assertRaisesRegex(ValueError, 'hash'):
            select_releases(payload, self.config)
        row = payload['rows'][0]
        row['release_at_utc'] = '2021-12-31T07:00:00+00:00'
        row['record_hash'] = hashlib.sha256(canonical({k:v for k,v in row.items() if k!='record_hash'}).encode()).hexdigest()
        with self.assertRaisesRegex(ValueError, 'morning'):
            select_releases(payload, self.config)

    def test_small_sample_interval_is_withheld_and_bootstrap_reproducible(self):
        self.assertEqual(block_interval([1, 2, 3], self.config, 'x'), (None, None))
        values = np.linspace(.5, 2, 25)
        self.assertEqual(block_interval(values, self.config, 'x'), block_interval(values, self.config, 'x'))


if __name__ == '__main__':
    unittest.main()

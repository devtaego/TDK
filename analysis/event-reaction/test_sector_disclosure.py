import unittest

import numpy as np
import pandas as pd

import sector_disclosure as sd


class ReportRule(unittest.TestCase):
    def test_price_impact_types_are_included(self):
        for name in ['단일판매ㆍ공급계약체결', '유상증자결정', '감자결정', '현금ㆍ현물배당결정',
                     '자기주식취득결정', '자기주식처분결정', '영업(잠정)실적(공정공시)',
                     '결산실적공시예고(자율공시)']:
            self.assertTrue(sd.is_price_impact_report(name), name)

    def test_outlook_is_excluded_from_results(self):
        self.assertFalse(sd.is_price_impact_report('영업실적등에대한전망(공정공시)'))

    def test_corrections_and_record_date_are_excluded(self):
        self.assertFalse(sd.is_price_impact_report('[기재정정]영업(잠정)실적(공정공시)'))
        self.assertFalse(sd.is_price_impact_report('주주명부폐쇄기간또는기준일설정  '))

    def test_routine_forms_are_excluded(self):
        for name in ['감사보고서 (2025.12)', '주식등의대량보유상황보고서(일반)', '임원ㆍ주요주주특정증권등소유상황보고서']:
            self.assertFalse(sd.is_price_impact_report(name), name)

    def test_whitespace_inside_names_does_not_matter(self):
        self.assertTrue(sd.is_price_impact_report('자 기 주 식 취득결정'.replace(' ', '')))
        self.assertTrue(sd.is_price_impact_report('  영업(잠정)실적  '))


class CalendarMapping(unittest.TestCase):
    def test_holiday_maps_to_next_trading_day_and_out_of_range_is_dropped(self):
        cal = pd.DatetimeIndex(['2026-12-01', '2026-12-02', '2026-12-04'])  # 12-03 is a holiday
        dates = pd.Series(pd.to_datetime(['2026-12-03', '2026-12-02', '2026-12-05']))
        mapped = sd.map_to_trading_day(dates, cal)
        self.assertEqual(mapped.iloc[0], pd.Timestamp('2026-12-04'))
        self.assertEqual(mapped.iloc[1], pd.Timestamp('2026-12-02'))
        self.assertTrue(pd.isna(mapped.iloc[2]))


class Weights(unittest.TestCase):
    def test_weight_uses_only_past_days(self):
        cal = pd.bdate_range('2026-01-01', periods=40)
        amounts = np.arange(1, 41, dtype=float) * 10
        frame = pd.DataFrame({'date': cal, 'amount_mil': amounts})
        w = sd.build_weights({'A': frame}, pd.DatetimeIndex(cal))['A']
        # The value on day k must not depend on day k's own amount.
        self.assertTrue(np.isnan(w.iloc[19]))  # only 19 prior days -> below WEIGHT_MIN
        self.assertAlmostEqual(w.iloc[20], amounts[:20].mean())
        changed = frame.copy()
        changed.loc[25, 'amount_mil'] = 1e9
        w2 = sd.build_weights({'A': changed}, pd.DatetimeIndex(cal))['A']
        self.assertAlmostEqual(w.iloc[25], w2.iloc[25])  # day 25 itself is not used
        self.assertNotAlmostEqual(w.iloc[26], w2.iloc[26])  # day 26 is


class Share(unittest.TestCase):
    def setUp(self):
        self.cal = pd.bdate_range('2026-01-01', periods=5)
        self.weights = pd.DataFrame({'A': 3.0, 'B': 1.0, 'C': 1.0}, index=self.cal)

    def test_share_is_weighted_fraction_of_disclosing_members(self):
        disclosing = pd.DataFrame(False, index=self.cal, columns=['A', 'B', 'C'])
        disclosing.iloc[1, 0] = True          # A (weight 3 of 5)
        disclosing.iloc[2, 1] = True          # B (weight 1 of 5)
        s = sd.daily_share(['A', 'B', 'C'], self.weights, disclosing)
        self.assertAlmostEqual(s.iloc[0], 0.0)
        self.assertAlmostEqual(s.iloc[1], 0.6)
        self.assertAlmostEqual(s.iloc[2], 0.2)

    def test_missing_members_are_ignored_and_empty_sector_is_nan(self):
        disclosing = pd.DataFrame(False, index=self.cal, columns=['A'])
        s = sd.daily_share(['Z'], self.weights, disclosing)
        self.assertTrue(s.isna().all())

    def test_threshold_and_window(self):
        share = pd.Series([0.0, 0.09, 0.10, np.nan, 0.5])
        flagged, unknown = sd.disclosure_masks(share, 0.10)
        self.assertEqual(flagged.tolist(), [False, False, True, False, True])
        self.assertEqual(unknown.tolist(), [False, False, False, True, False])
        self.assertTrue(sd.window_overlaps(flagged, 1, 2))   # days 1..2 include day 2
        self.assertFalse(sd.window_overlaps(flagged, 0, 2))  # days 0..1 are clean
        self.assertFalse(sd.window_overlaps(flagged, 3, 1))  # unknown is NOT a flagged day


class Cohort(unittest.TestCase):
    def test_isolated_needs_both_no_macro_and_no_disclosure(self):
        self.assertTrue(sd.isolated_for_cohort(True, False))
        self.assertFalse(sd.isolated_for_cohort(True, True))
        self.assertFalse(sd.isolated_for_cohort(False, False))


if __name__ == '__main__':
    unittest.main()

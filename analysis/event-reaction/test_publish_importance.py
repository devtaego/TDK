"""별점 규칙 단위 테스트 (외부 데이터 없이 돈다)."""
import unittest

import pandas as pd

from publish_importance import MIN_EVENTS, assign_stars, build_sql, score_frame


class TestStars(unittest.TestCase):
    def test_three_stars_needs_interval_above_one(self):
        stars, _ = assign_stars(multiple=1.8, ci_low=1.2, sample_count=25)
        self.assertEqual(stars, 3)

    def test_high_multiple_but_interval_crosses_one_is_two(self):
        stars, reason = assign_stars(multiple=1.8, ci_low=0.9, sample_count=25)
        self.assertEqual(stars, 2)
        self.assertIn("≤ 1", reason)

    def test_moderate_multiple_is_two(self):
        self.assertEqual(assign_stars(1.3, 0.8, 25)[0], 2)

    def test_ordinary_multiple_is_one(self):
        self.assertEqual(assign_stars(1.0, 0.7, 25)[0], 1)
        self.assertEqual(assign_stars(0.5, 0.2, 25)[0], 1)

    def test_small_sample_is_held(self):
        stars, reason = assign_stars(2.5, 1.5, MIN_EVENTS - 1)
        self.assertIsNone(stars)
        self.assertIn("보류", reason)

    def test_missing_multiple_is_held(self):
        self.assertIsNone(assign_stars(None, 1.2, 30)[0])
        self.assertIsNone(assign_stars(float("nan"), 1.2, 30)[0])

    def test_held_status_overrides(self):
        self.assertIsNone(assign_stars(2.0, 1.5, 50, estimate_status="insufficient_controls")[0])

    def test_missing_interval_caps_at_two(self):
        stars, reason = assign_stars(2.0, None, 30)
        self.assertEqual(stars, 2)
        self.assertIn("신뢰구간 보류", reason)

    def test_hold_is_null_not_zero(self):
        self.assertIsNone(assign_stars(1.8, 1.2, 2)[0])


class TestFrame(unittest.TestCase):
    def setUp(self):
        self.df = pd.DataFrame([
            {"model_run_id": "run-a", "index_code": "013", "family": "CPI", "horizon_days": 1,
             "cohort": "all", "split": "full", "sample_count": 25,
             "reaction_multiple": 1.8, "ci95_low": 1.2, "estimate_status": "ok"},
            {"model_run_id": "run-a", "index_code": "018", "family": "CPI", "horizon_days": 1,
             "cohort": "all", "split": "full", "sample_count": 4,
             "reaction_multiple": 3.0, "ci95_low": 2.0, "estimate_status": "ok"},
        ])

    def test_scores_each_row(self):
        got = score_frame(self.df)
        vals = got["stars"].tolist()
        self.assertEqual(vals[0], 3)
        self.assertTrue(pd.isna(vals[1]))          # 보류는 NA로 남는다
        self.assertEqual(str(got["stars"].dtype), "Int64")  # 0으로 떨어지지 않는다
        self.assertTrue(all(got["stars_rule_version"] == "stars-v1"))

    def test_sql_writes_null_for_hold(self):
        sql = build_sql(score_frame(self.df))
        self.assertIn("set stars = 3", sql)
        self.assertIn("set stars = null", sql)
        self.assertNotIn("set stars = 0", sql)

    def test_sql_targets_the_published_run(self):
        sql = build_sql(score_frame(self.df))
        self.assertIn("model_run_id = 'run-a'", sql)
        self.assertIn("begin;", sql)
        self.assertTrue(sql.strip().endswith("commit;"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

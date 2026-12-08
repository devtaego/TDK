import unittest
import pandas as pd
from combine_importance import (ESTIMATE_STATUS, MissingCalendarStar,
                                RULE_VERSION, combine, combine_frame, summarize)


class TestCombineRule(unittest.TestCase):
    def test_둘_다_있으면_평균(self):
        v, basis, _ = combine(3, 1, False)
        self.assertEqual(v, 2.0); self.assertEqual(basis, "blended")

    def test_평균은_반올림하지_않는다(self):
        v, basis, _ = combine(3, 2, False)
        self.assertEqual(v, 2.5)   # 0.5 단위를 그대로 남긴다
        self.assertEqual(basis, "blended")

    def test_실증_보류면_달력_단독(self):
        v, basis, reason = combine(None, 2, False)
        self.assertEqual(v, 2.0); self.assertEqual(basis, "calendar_only")
        self.assertIn("단독", reason)

    def test_대용이면_평균에서_빼고_실증만(self):
        v, basis, _ = combine(2, 1, True)
        self.assertEqual(v, 2.0)          # 달력 1 이 섞이지 않았다
        self.assertEqual(basis, "empirical_only")

    def test_대용이고_실증도_보류면_점수가_없다(self):
        v, basis, _ = combine(None, 1, True)
        self.assertIsNone(v); self.assertEqual(basis, "unscored")

    def test_점수없음은_0이_아니다(self):
        v, _, _ = combine(None, 1, True)
        self.assertIsNone(v)
        self.assertNotEqual(v, 0)

    def test_NaN_실증은_보류로_본다(self):
        v, basis, _ = combine(float("nan"), 3, False)
        self.assertEqual(v, 3.0); self.assertEqual(basis, "calendar_only")

    def test_달력이_없으면_멈춘다(self):
        with self.assertRaises(MissingCalendarStar):
            combine(2, None, False)

    def test_근거마다_서비스_상태가_정해진다(self):
        self.assertEqual(ESTIMATE_STATUS["blended"], "ready")
        self.assertEqual(ESTIMATE_STATUS["empirical_only"], "ready")
        self.assertEqual(ESTIMATE_STATUS["calendar_only"], "research_prior")
        self.assertEqual(ESTIMATE_STATUS["unscored"], "low_sample")

    def test_업종_차이가_절반으로_눌린다(self):
        """같은 family 에서 실증이 3 과 1 로 갈려도 평균 후 간격이 1 로 줄어든다."""
        high, _, _ = combine(3, 2, False)
        low, _, _ = combine(1, 2, False)
        self.assertEqual(high - low, 1.0)   # 실증 간격 2 → 1


def frame(rows):
    return pd.DataFrame(rows)


class TestCombineFrame(unittest.TestCase):
    def base(self, **kw):
        row = dict(reaction_multiple=1.6, ci95_low=1.1, sample_count=31,
                   estimate_status="exploratory_interval_available",
                   importance_stars=1, importance_is_proxy=False)
        row.update(kw); return row

    def test_실데이터_모양을_받는다(self):
        out = combine_frame(frame([self.base()]))
        self.assertEqual(out.loc[0, "empirical_stars"], 3)
        self.assertEqual(out.loc[0, "combined_stars"], 2.0)
        self.assertEqual(out.loc[0, "combined_basis"], "blended")
        self.assertEqual(out.loc[0, "service_estimate_status"], "ready")
        self.assertEqual(out.loc[0, "combined_rule_version"], RULE_VERSION)

    def test_표본_부족은_달력_단독으로_간다(self):
        out = combine_frame(frame([self.base(sample_count=2, importance_stars=3)]))
        self.assertTrue(pd.isna(out.loc[0, "empirical_stars"]))
        self.assertEqual(out.loc[0, "combined_stars"], 3.0)
        self.assertEqual(out.loc[0, "combined_basis"], "calendar_only")
        self.assertEqual(out.loc[0, "service_estimate_status"], "research_prior")

    def test_HOUSING_처럼_대용이고_표본_0이면_점수가_없다(self):
        out = combine_frame(frame([self.base(sample_count=0, importance_stars=1,
                                             importance_is_proxy=True)]))
        self.assertIsNone(out.loc[0, "combined_stars"])
        self.assertEqual(out.loc[0, "combined_basis"], "unscored")
        self.assertEqual(out.loc[0, "service_estimate_status"], "low_sample")

    def test_달력_컬럼이_없으면_안내하며_멈춘다(self):
        with self.assertRaises(SystemExit) as e:
            combine_frame(frame([{k: v for k, v in self.base().items()
                                  if not k.startswith("importance")}]))
        self.assertIn("apply_calendar_importance", str(e.exception))

    def test_요약이_근거와_별점을_센다(self):
        out = combine_frame(frame([
            self.base(),                                      # blended 2.0
            self.base(sample_count=2, importance_stars=3),     # calendar_only 3.0
            self.base(sample_count=0, importance_is_proxy=True),  # unscored
        ]))
        s = summarize(out)
        self.assertEqual(s["rows"], 3)
        self.assertEqual(s["by_basis"]["blended"], 1)
        self.assertEqual(s["by_basis"]["calendar_only"], 1)
        self.assertEqual(s["by_basis"]["unscored"], 1)
        self.assertEqual(s["empirical_held"], 2)
        self.assertEqual(s["proxy_rows"], 1)


if __name__ == "__main__":
    unittest.main()

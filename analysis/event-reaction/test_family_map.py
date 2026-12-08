import json, tempfile, unittest
from pathlib import Path
from family_map import (COHORTS, UnknownFamily, UnpublishableHorizon, check,
                        estimate_status_for, horizon_for, load_map,
                        type_code_for, variant_key_for)

M = load_map()
# 2026-12-06 운영 DB 조회값
OBSERVED = ["BOP","CPI","GDP","GNI","HOUSING","INDUSTRY","LABOR",
            "NATIONAL_ACCOUNTS","PPI","RATE","TRADE","TRADE_FINAL"]
TYPE_CODES = ["MONETARY_POLICY.RATE_DECISION","MACRO_RELEASE.INFLATION",
              "MACRO_RELEASE.GROWTH","MACRO_RELEASE.PRODUCTION_TRADE",
              "MACRO_RELEASE.BALANCE_OF_PAYMENTS","MACRO_RELEASE.LABOR",
              "MACRO_RELEASE.HOUSING"]


class TestMapping(unittest.TestCase):
    def test_관측된_12개_family_가_전부_매핑에_있다(self):
        for f in OBSERVED:
            self.assertTrue(type_code_for(M, f))

    def test_RATE_는_거시발표가_아니라_통화정책이다(self):
        self.assertEqual(type_code_for(M, "RATE"), "MONETARY_POLICY.RATE_DECISION")

    def test_모르는_family_는_추측하지_않고_멈춘다(self):
        with self.assertRaises(UnknownFamily) as e:
            type_code_for(M, "SOMETHING_NEW")
        self.assertIn("family_type_map.json", str(e.exception))

    def test_공백은_다듬어_읽는다(self):
        self.assertEqual(type_code_for(M, "  CPI "), "MACRO_RELEASE.INFLATION")

    def test_다대일_충돌이_문서와_일치한다(self):
        for tc, fams in M["_collisions"].items():
            if tc.startswith("_"):
                continue
            for f in fams:
                self.assertEqual(type_code_for(M, f), tc)

    def test_연결하지_않은_type_code_는_매핑에_없다(self):
        values = set(M["family_to_type_code"].values())
        for tc in M["_unmapped_type_codes"]:
            if not tc.startswith("_"):
                self.assertNotIn(tc, values)


class TestVariantKey(unittest.TestCase):
    def test_family_와_cohort_를_합친다(self):
        self.assertEqual(variant_key_for("CPI", "all_exact_clock"), "CPI|all_exact_clock")

    def test_같은_type_code_라도_family_가_다르면_variant_key_가_다르다(self):
        a = variant_key_for("CPI", "all_exact_clock")
        b = variant_key_for("PPI", "all_exact_clock")
        self.assertEqual(type_code_for(M, "CPI"), type_code_for(M, "PPI"))
        self.assertNotEqual(a, b)   # 섞이지 않는다

    def test_cohort_4종_전부_받는다(self):
        self.assertIn("without_macro_and_disclosure_in_window", COHORTS)
        for c in COHORTS:
            self.assertTrue(variant_key_for("CPI", c))

    def test_모르는_cohort_는_멈춘다(self):
        with self.assertRaises(UnknownFamily):
            variant_key_for("CPI", "made_up")

    def test_빈_family_는_멈춘다(self):
        with self.assertRaises(UnknownFamily):
            variant_key_for("", "all_exact_clock")


class TestHorizon(unittest.TestCase):
    def test_1일은_1d(self):
        self.assertEqual(horizon_for(M, 1), "1d")

    def test_2일은_2d(self):
        """마이그레이션 14 로 서비스 테이블이 '2d' 를 받는다."""
        self.assertEqual(horizon_for(M, 2), "2d")

    def test_분석이_내는_두_구간_모두_발행할_수_있다(self):
        self.assertEqual({horizon_for(M, d) for d in (1, 2)}, {"1d", "2d"})

    def test_모르는_구간은_발행하지_않는다(self):
        for days in (0, 3, 5, 10):
            with self.assertRaises(UnpublishableHorizon):
                horizon_for(M, days)


class TestEstimateStatus(unittest.TestCase):
    def test_구간이_있고_측정을_쓸_수_있으면_ready(self):
        self.assertEqual(
            estimate_status_for(M, "exploratory_interval_available", True), "ready")

    def test_측정을_못_쓰면_ready_로_안_보낸다(self):
        self.assertEqual(
            estimate_status_for(M, "exploratory_interval_available", False), "low_sample")

    def test_표본_부족은_low_sample(self):
        self.assertEqual(
            estimate_status_for(M, "insufficient_events_for_interval", True), "low_sample")

    def test_모르는_상태는_멈춘다(self):
        with self.assertRaises(UnknownFamily):
            estimate_status_for(M, "whatever", True)


class TestCheck(unittest.TestCase):
    def test_정상이면_오류가_없다(self):
        problems = check(M, OBSERVED, TYPE_CODES)
        self.assertEqual([p for p in problems if p.startswith("[오류]")], [])

    def test_관측_family_가_매핑에_없으면_오류(self):
        problems = check(M, OBSERVED + ["NEW_ONE"], TYPE_CODES)
        self.assertTrue(any("NEW_ONE" in p and "[오류]" in p for p in problems))

    def test_event_types_에_없는_type_code_면_오류(self):
        problems = check(M, OBSERVED, [t for t in TYPE_CODES if t != "MACRO_RELEASE.LABOR"])
        self.assertTrue(any("MACRO_RELEASE.LABOR" in p and "[오류]" in p for p in problems))

    def test_관측되지_않은_family_는_경고일뿐(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = json.loads(json.dumps(M))
            m["family_to_type_code"]["FUTURE"] = "MACRO_RELEASE.LABOR"
            p = Path(tmp) / "m.json"
            p.write_text(json.dumps(m), encoding="utf-8")
            problems = check(load_map(p), OBSERVED, TYPE_CODES)
        self.assertTrue(any("FUTURE" in x and "[경고]" in x for x in problems))
        self.assertEqual([x for x in problems if x.startswith("[오류]")], [])


if __name__ == "__main__":
    unittest.main()

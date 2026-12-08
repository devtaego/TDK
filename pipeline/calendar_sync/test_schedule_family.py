import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from schedule_family import (FAMILIES_WITHOUT_SCHEDULE, INDICATOR_TO_FAMILY,
                             UnknownIndicator, family_for, indicator_of,
                             is_macro_key, validate_schedules)

# 운영 DB 실측 case_key
REAL = {
    "KR:BOK:RATE_DECISION:2022-05-26": "RATE",
    "KR:BOK:PPI:2026-11:preliminary": "PPI",
    "KR:MODS:CPI:2026-12:release": "CPI",
    "KR:BOK:GNI:2026Q3:preliminary": "GNI",
    "KR:BOK:BOP:2026-10:preliminary": "BOP",
}
# 수집기가 내는 키 (마이그레이션 04 의 정규식이 받는 것)
COLLECTED = ("KR:BOK:RATE_MEETING:2027:03", "KR:BOK:PPI:2027-01:preliminary",
             "KR:MODS:CPI:2027-01:release", "KR:BOK:GDP:2027Q1:advance",
             "KR:BOK:GNI:2027Q1:preliminary", "KR:BOK:BOP:2027-01:preliminary",
             "KR:BOK:M2:2027-01:release", "KR:MODS:LABOR:2026-11:release",
             "KR:MODS:INDUSTRY:2026-11:release", "KR:BOK:NATIONAL_ACCOUNTS:2026:preliminary")
# 기업 사건 case_key
COMPANY = ("005930:1:2026-11-12", "20261204800397", "142760:1:2026-11-13")


class TestRealKeys(unittest.TestCase):
    def test_운영_DB_의_case_key_가_전부_해석된다(self):
        for key, family in REAL.items():
            self.assertEqual(family_for(key), family, key)

    def test_같은_type_code_의_CPI_와_PPI_가_갈린다(self):
        self.assertNotEqual(family_for("KR:MODS:CPI:2026-12:release"),
                            family_for("KR:BOK:PPI:2026-11:preliminary"))

    def test_지표_코드를_뽑는다(self):
        self.assertEqual(indicator_of("KR:BOK:PPI:2026-11:preliminary"), "PPI")


class TestCollectorKeys(unittest.TestCase):
    def test_수집기가_내는_키_전부_해석된다(self):
        self.assertEqual(validate_schedules(COLLECTED), [])

    def test_수집_시점_키와_case_key_가_같은_family_로_간다(self):
        self.assertEqual(family_for("KR:BOK:RATE_MEETING:2027:03"),
                         family_for("KR:BOK:RATE_DECISION:2027-03-12"))

    def test_M2_는_대응_family_가_없다(self):
        self.assertIsNone(family_for("KR:BOK:M2:2027-01:release"))


class TestRefusal(unittest.TestCase):
    def test_모르는_지표는_멈추고_고칠_곳을_알려준다(self):
        with self.assertRaises(UnknownIndicator) as e:
            family_for("KR:BOK:NEWTHING:2027-01:release")
        msg = str(e.exception)
        self.assertIn("NEWTHING", msg)
        self.assertIn("INDICATOR_TO_FAMILY", msg)

    def test_기업_사건_키는_거절한다(self):
        for key in COMPANY:
            with self.assertRaises(UnknownIndicator):
                family_for(key)
            self.assertFalse(is_macro_key(key))

    def test_거시_키는_is_macro_key_가_참(self):
        for key in COLLECTED:
            self.assertTrue(is_macro_key(key))

    def test_빈_값도_거절한다(self):
        for key in ("", None, "   "):
            with self.assertRaises(UnknownIndicator):
                family_for(key)

    def test_여러_문제를_모아_돌려준다(self):
        problems = validate_schedules(["KR:BOK:AAA:x:y", "KR:BOK:BBB:x:y", "KR:BOK:CPI:2027-01:release"])
        self.assertEqual(len(problems), 2)


class TestCoverageGap(unittest.TestCase):
    def test_일정이_없는_family_는_매핑에도_없다(self):
        mapped = {v for v in INDICATOR_TO_FAMILY.values() if v}
        for family in FAMILIES_WITHOUT_SCHEDULE:
            self.assertNotIn(family, mapped, family)

    def test_일정_수집_가능한_family_는_9개다(self):  # 2026-12-08: 고용·산업활동·연간 국민계정 추가
        self.assertEqual({v for v in INDICATOR_TO_FAMILY.values() if v},
                         {"RATE", "PPI", "CPI", "GDP", "GNI", "BOP", "LABOR", "INDUSTRY", "NATIONAL_ACCOUNTS"})


if __name__ == "__main__":
    unittest.main()

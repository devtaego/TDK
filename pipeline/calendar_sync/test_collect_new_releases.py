"""2026-12-08 추가 지표: 국가데이터처 보도계획(고용동향·산업활동동향), 한국은행 공표일정(연간 국민계정).
보도계획 표의 행은 2026-12 실제 페이지(https://www.mods.go.kr/newsPln.es?mid=a10305000000&oa_mm=12)에서 옮겼다."""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_bok_schedule import parse_mods, parse_mods_cpi, release_fields  # noqa: E402
from schedule_family import validate_schedules  # noqa: E402

ROWS = [
    ("12.02.( 수 )", "08:00", "2026년 11월 소비자물가동향"),
    ("12.11.( 금 )", "12:00", "2025년 일자리행정통계 결과"),
    ("12.16.( 수 )", "08:00", "2026년 11월 고용동향"),
    ("12.17.( 목 )", "12:00", "2025년 육아휴직통계 결과"),
    ("12.30.( 수 )", "08:00", "2026년 11월 산업활동동향"),
    ("12.30.( 수 )", "08:00", "최근 경기순환기의 기준순환일 설정"),
    ("12.31.( 목 )", "08:00", "2026년 12월 및 연간 소비자물가동향"),
]


def page(rows, heading="2026년 12월 보도계획"):
    body = "".join(f"<tr><td>{a}</td><td>{b}</td><td>{c}</td></tr>" for a, b, c in rows)
    return (f"<html><h3>{heading}</h3><table><tr><th>보도일자</th><th>보도시간</th><th>보도자료명</th></tr>"
            f"{body}</table></html>").encode()


class TestMods(unittest.TestCase):
    def test_고용동향_산업활동동향_CPI_를_뽑는다(self):
        got = {r.schedule_key: r for r in parse_mods(page(ROWS), "https://www.mods.go.kr/newsPln.es?x", date(2026, 12, 1))}
        self.assertEqual(sorted(got), ["KR:MODS:CPI:2026-11:release", "KR:MODS:CPI:2026-12:release",
                                       "KR:MODS:INDUSTRY:2026-11:release", "KR:MODS:LABOR:2026-11:release"])
        labor = got["KR:MODS:LABOR:2026-11:release"]
        self.assertEqual((labor.type_code, labor.release_date, labor.release_at),
                         ("MACRO_RELEASE.LABOR", "2026-12-16", "2026-12-16T08:00:00+09:00"))
        self.assertEqual(got["KR:MODS:INDUSTRY:2026-11:release"].type_code, "MACRO_RELEASE.PRODUCTION_TRADE")
        self.assertEqual(validate_schedules(got), [])

    def test_부가_통계는_받지_않는다(self):
        titles = {r.title for r in parse_mods(page(ROWS), "u", date(2026, 12, 1))}
        self.assertNotIn("2025년 일자리행정통계 결과", titles)
        self.assertNotIn("최근 경기순환기의 기준순환일 설정", titles)

    def test_예전_이름은_CPI_만(self):
        self.assertEqual({r.schedule_key.split(":")[2] for r in parse_mods_cpi(page(ROWS), "u", date(2026, 12, 1))}, {"CPI"})

    def test_다른_달_보도계획이면_빈_값(self):
        self.assertEqual(parse_mods(page(ROWS, "2026년 11월 보도계획"), "u", date(2026, 12, 1)), [])


class TestBokNationalAccounts(unittest.TestCase):
    def test_연간_국민계정은_최근_연도의_잠정(self):
        self.assertEqual(release_fields("2024년 국민계정(확정) 및 2025년 국민계정(잠정)"),
                         ("NATIONAL_ACCOUNTS:2025:preliminary", "MACRO_RELEASE.GROWTH"))

    def test_국민소득_국민대차대조표는_그대로(self):
        self.assertEqual(release_fields("2026년 3/4분기 국민소득(잠정)"), ("GNI:2026Q3:preliminary", "MACRO_RELEASE.GROWTH"))
        self.assertIsNone(release_fields("2025년 국민대차대조표(잠정)"))


if __name__ == "__main__":
    unittest.main()

"""종목 마스터 이력 단위 테스트 (외부 데이터 없이 돈다)."""
import unittest

import pandas as pd

from build_instrument_history import TRACKED, build_sql, diff_snapshots, q


def frame(rows):
    df = pd.DataFrame(rows).set_index("code")
    for c in TRACKED:
        if c not in df.columns:
            df[c] = ""
    return df[TRACKED].sort_index()


PREV = frame([
    {"code": "005930", "name": "삼성전자", "marketName": "거래소", "upName": "전기/전자", "state": ""},
    {"code": "111111", "name": "폐지예정", "marketName": "거래소", "upName": "화학", "state": ""},
    {"code": "222222", "name": "옛이름",   "marketName": "코스닥", "upName": "제약", "state": ""},
])
CURR = frame([
    {"code": "005930", "name": "삼성전자", "marketName": "거래소", "upName": "전기/전자", "state": ""},
    {"code": "222222", "name": "새이름",   "marketName": "거래소", "upName": "의료/정밀기기", "state": "거래정지"},
    {"code": "333333", "name": "신규상장", "marketName": "코스닥", "upName": "기계/장비", "state": ""},
])


class TestDiff(unittest.TestCase):
    def setUp(self):
        self.changes = diff_snapshots(PREV, CURR, "2026-12-06")

    def kinds(self, code):
        return sorted(c["change"] for c in self.changes if c["code"] == code)

    def test_new_code_is_listed(self):
        self.assertEqual(self.kinds("333333"), ["listed"])

    def test_missing_code_is_delisted(self):
        self.assertEqual(self.kinds("111111"), ["delisted"])

    def test_unchanged_code_produces_nothing(self):
        self.assertEqual(self.kinds("005930"), [])

    def test_multiple_field_changes_are_separate_rows(self):
        # 222222 는 이름·시장·업종·상태가 한꺼번에 바뀌었다
        self.assertEqual(self.kinds("222222"),
                         ["market_changed", "renamed", "sector_changed", "state_changed"])

    def test_change_row_keeps_before_and_after(self):
        rename = [c for c in self.changes if c["change"] == "renamed"][0]
        self.assertEqual((rename["before"], rename["after"]), ("옛이름", "새이름"))

    def test_first_run_marks_everything_listed(self):
        first = diff_snapshots(None, CURR, "2026-12-06")
        self.assertEqual({c["change"] for c in first}, {"listed"})
        self.assertEqual(len(first), len(CURR))


class TestSql(unittest.TestCase):
    def setUp(self):
        self.sql = build_sql(diff_snapshots(PREV, CURR, "2026-12-06"), CURR, "2026-12-06")

    def test_delisting_closes_instead_of_deleting(self):
        self.assertIn("update air.instruments set active_to", self.sql)
        self.assertNotIn("delete from air.instruments", self.sql)

    def test_new_listing_inserts(self):
        self.assertIn("insert into air.instruments", self.sql)
        self.assertIn("'333333'", self.sql)

    def test_sector_change_closes_old_and_opens_new(self):
        self.assertIn("update air.instrument_classifications set valid_to", self.sql)
        self.assertIn("insert into air.instrument_classifications", self.sql)

    def test_wrapped_in_transaction(self):
        self.assertTrue(self.sql.strip().startswith("--"))
        self.assertIn("begin;", self.sql)
        self.assertTrue(self.sql.strip().endswith("commit;"))

    def test_quote_literal_escapes(self):
        # air.instruments 에는 종목명 컬럼이 없어 이름은 SQL에 들어가지 않는다.
        # 작은따옴표 처리는 리터럴 함수에서 직접 확인한다.
        self.assertEqual(q("O'Brien"), "'O''Brien'")
        self.assertEqual(q(""), "null")
        self.assertEqual(q(None), "null")

    def test_sector_name_with_quote_is_escaped(self):
        prev = frame([{"code": "444444", "name": "가", "marketName": "거래소", "upName": "화학"}])
        curr = frame([{"code": "444444", "name": "가", "marketName": "거래소", "upName": "O'Brien 업종"}])
        sql = build_sql(diff_snapshots(prev, curr, "2026-12-06"), curr, "2026-12-06")
        self.assertIn("'O''Brien 업종'", sql)


if __name__ == "__main__":
    unittest.main(verbosity=2)

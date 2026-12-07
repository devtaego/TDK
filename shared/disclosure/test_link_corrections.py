"""정정 연결 단위 테스트 (외부 데이터 없이 돈다)."""
import unittest

from link_corrections import build_sql, filing_type, is_correction, link_corrections, strip_prefix


def f(rcept, code, title, date):
    return {"rcept_no": rcept, "stock_code": code, "report_nm": title, "rcept_dt": date}


class TestClassify(unittest.TestCase):
    def test_prefix_marks_correction(self):
        self.assertTrue(is_correction("[기재정정]단일판매ㆍ공급계약체결"))
        self.assertTrue(is_correction("[첨부정정]현금ㆍ현물배당결정"))
        self.assertFalse(is_correction("단일판매ㆍ공급계약체결"))

    def test_prefix_stripped_before_type(self):
        self.assertEqual(strip_prefix("[기재정정]현금ㆍ현물배당결정"), "현금ㆍ현물배당결정")
        self.assertEqual(filing_type("[기재정정]현금ㆍ현물배당결정"), "DIVIDEND")

    def test_type_rules(self):
        self.assertEqual(filing_type("단일판매ㆍ공급계약체결"), "SUPPLY_CONTRACT")
        self.assertEqual(filing_type("유상증자결정"), "CAPITAL_CHANGE")
        self.assertEqual(filing_type("주식소각결정"), None)
        self.assertEqual(filing_type("자기주식취득결정"), "TREASURY_STOCK")
        self.assertEqual(filing_type("결산실적공시예고"), "EARNINGS_FORECAST")
        self.assertEqual(filing_type("영업(잠정)실적(공정공시)"), "EARNINGS")

    def test_earnings_forecast_is_not_earnings(self):
        # '전망'이 들어간 실적 공시는 유형에서 제외한다
        self.assertIsNone(filing_type("영업실적 전망"))


class TestLink(unittest.TestCase):
    def test_unique_match(self):
        rows = link_corrections([
            f("1", "005930", "현금ㆍ현물배당결정", "20260301"),
            f("2", "005930", "[기재정정]현금ㆍ현물배당결정", "20260310"),
        ])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["confidence"], "unique")
        self.assertEqual(rows[0]["target_rcept_no"], "1")

    def test_ambiguous_when_two_originals(self):
        rows = link_corrections([
            f("1", "005930", "단일판매ㆍ공급계약체결", "20260301"),
            f("2", "005930", "단일판매ㆍ공급계약체결", "20260305"),
            f("3", "005930", "[기재정정]단일판매ㆍ공급계약체결", "20260310"),
        ])
        self.assertEqual(rows[0]["confidence"], "ambiguous")
        self.assertEqual(rows[0]["target_rcept_no"], "")

    def test_missing_when_no_prior(self):
        rows = link_corrections([f("1", "005930", "[기재정정]현금ㆍ현물배당결정", "20260310")])
        self.assertEqual(rows[0]["confidence"], "missing")

    def test_other_company_is_not_a_candidate(self):
        rows = link_corrections([
            f("1", "000660", "현금ㆍ현물배당결정", "20260301"),
            f("2", "005930", "[기재정정]현금ㆍ현물배당결정", "20260310"),
        ])
        self.assertEqual(rows[0]["confidence"], "missing")

    def test_other_type_is_not_a_candidate(self):
        rows = link_corrections([
            f("1", "005930", "단일판매ㆍ공급계약체결", "20260301"),
            f("2", "005930", "[기재정정]현금ㆍ현물배당결정", "20260310"),
        ])
        self.assertEqual(rows[0]["confidence"], "missing")

    def test_window_excludes_old_filing(self):
        rows = link_corrections([
            f("1", "005930", "현금ㆍ현물배당결정", "20250101"),
            f("2", "005930", "[기재정정]현금ㆍ현물배당결정", "20260310"),
        ], window_days=180)
        self.assertEqual(rows[0]["confidence"], "missing")

    def test_recorrection_chains_to_previous_correction(self):
        rows = link_corrections([
            f("1", "005930", "현금ㆍ현물배당결정", "20260301"),
            f("2", "005930", "[기재정정]현금ㆍ현물배당결정", "20260310"),
            f("3", "005930", "[기재정정]현금ㆍ현물배당결정", "20260320"),
        ])
        second = [r for r in rows if r["correction_rcept_no"] == "3"][0]
        self.assertEqual(second["target_rcept_no"], "2")
        self.assertTrue(second["target_is_correction"])
        self.assertEqual(second["confidence"], "unique")

    def test_non_correction_rows_are_not_emitted(self):
        rows = link_corrections([f("1", "005930", "현금ㆍ현물배당결정", "20260301")])
        self.assertEqual(rows, [])


class TestSql(unittest.TestCase):
    def test_unique_links_ambiguous_reviews(self):
        rows = link_corrections([
            f("1", "005930", "현금ㆍ현물배당결정", "20260301"),
            f("2", "005930", "[기재정정]현금ㆍ현물배당결정", "20260310"),
            f("3", "000660", "[기재정정]단일판매ㆍ공급계약체결", "20260310"),
        ])
        sql = build_sql(rows)
        self.assertIn("insert into air.event_evidence", sql)
        self.assertIn("'correction'", sql)
        self.assertIn("insert into air.event_review_queue", sql)
        self.assertIn("correction_missing", sql)

    def test_never_deletes_or_updates_original(self):
        sql = build_sql(link_corrections([
            f("1", "005930", "현금ㆍ현물배당결정", "20260301"),
            f("2", "005930", "[기재정정]현금ㆍ현물배당결정", "20260310"),
        ]))
        self.assertNotIn("delete from", sql)
        self.assertNotIn("update air.event_facts", sql)
        self.assertIn("begin;", sql)
        self.assertTrue(sql.strip().endswith("commit;"))

    def test_chain_not_applied_when_originals_ambiguous(self):
        # 같은 종목·유형의 원공시가 둘이면, 앞선 정정이 있어도 사슬을 잇지 않는다
        rows = link_corrections([
            f("1", "005930", "단일판매ㆍ공급계약체결", "20260301"),
            f("2", "005930", "단일판매ㆍ공급계약체결", "20260302"),
            f("3", "005930", "[기재정정]단일판매ㆍ공급계약체결", "20260305"),
            f("4", "005930", "[기재정정]단일판매ㆍ공급계약체결", "20260310"),
        ])
        last = [r for r in rows if r["correction_rcept_no"] == "4"][0]
        self.assertEqual(last["confidence"], "ambiguous")
        self.assertEqual(last["target_rcept_no"], "")


if __name__ == "__main__":
    unittest.main(verbosity=2)

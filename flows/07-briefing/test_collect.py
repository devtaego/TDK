"""수집기 응답 → 행. 키움 응답 모양은 2026-12-08 14:00 실제 호출에서 옮겼다 (값 일부)."""
import unittest
from datetime import datetime, timedelta

import collect_news as cn
import collect_quotes as cq
from air_briefing.slots import KST

AT_1401 = datetime(2026, 12, 8, 14, 1, 30, tzinfo=KST)


class KrModeTest(unittest.TestCase):
    def test_windows(self):
        self.assertEqual(cq.kr_mode(AT_1401), "live")
        self.assertEqual(cq.kr_mode(datetime(2026, 12, 8, 15, 40, tzinfo=KST)), "close")
        self.assertIsNone(cq.kr_mode(datetime(2026, 12, 8, 16, 5, tzinfo=KST)))   # 애프터마켓 가격이 섞인다
        self.assertIsNone(cq.kr_mode(datetime(2026, 12, 8, 7, 20, tzinfo=KST)))
        self.assertIsNone(cq.kr_mode(datetime(2026, 12, 25, 12, 20, tzinfo=KST)))  # 휴장일


class KrRowsTest(unittest.TestCase):
    def test_index_prev_from_signed_change(self):
        r = cq.kr_index_row("KOSPI", {"cur_prc": "+5273.91", "pred_pre": "+49.97", "flu_rt": "+0.96"}, "live", AT_1401)
        self.assertEqual((r["price"], r["prev_close"], r["session"], r["is_provisional"]), (5273.91, 5223.94, "regular", True))
        self.assertEqual(r["as_of"], "2026-12-08T14:01:00+09:00")

    def test_close_row_is_final_at_1530_with_volume_ratio_base(self):
        r = cq.kr_quote_row("instrument", "034020", "-49300", "49550", 1186871.0, 2_000_000.0, "close",
                            datetime(2026, 12, 8, 15, 41, tzinfo=KST), "KRW")
        self.assertEqual((r["price"], r["prev_close"], r["session"], r["is_provisional"]), (49300.0, 49550.0, "close", False))
        self.assertEqual(r["as_of"], "2026-12-08T15:30:00+09:00")
        self.assertEqual(r["avg_volume_20d"], 2_000_000.0)

    def test_live_row_has_no_volume_ratio_base(self):
        r = cq.kr_quote_row("instrument", "005930", "185800", "185500", 8e6, 1.5e7, "live", AT_1401, "KRW")
        self.assertIsNone(r["avg_volume_20d"])

    def test_market_flows_in_100m(self):
        d = {"inds_netprps": [{"inds_cd": "001", "frgnr_netprps": "-8584", "orgn_netprps": "+3335", "ind_netprps": "-381"},
                              {"inds_cd": "002", "frgnr_netprps": "-8209"}]}
        rows = cq.kr_market_flows(d, "KOSPI", "001", AT_1401, True)
        self.assertEqual({r["investor"]: r["net_value"] for r in rows},
                         {"foreign": -8584.0, "institution": 3335.0, "individual": -381.0})

    def test_stock_flows_million_won_to_100m(self):
        # 16:12 실측 값 (백만원). 장 마감 뒤에만 부르므로 개인까지 셋 다 넣는다
        d = {"stk_invsr_orgn": [{"dt": "20261208", "frgnr_invsr": "-190597", "orgn": "-5487", "ind_invsr": "190709"},
                                {"dt": "20261207", "frgnr_invsr": "-136268", "orgn": "-39085", "ind_invsr": "154214"}]}
        rows = cq.kr_stock_flows(d, "005930", datetime(2026, 12, 8, 15, 41, tzinfo=KST), True)
        self.assertEqual({r["investor"]: r["net_value"] for r in rows},
                         {"foreign": -1905.97, "institution": -54.87, "individual": 1907.09})

    def test_avg_volume_skips_today(self):
        rows = [{"dt": "20261208", "trde_qty": "999"}] + [{"dt": f"202611{d:02d}", "trde_qty": "100"} for d in range(1, 21)]
        self.assertEqual(cq.avg_volume(rows, "20261208"), 100.0)


class UsRowsTest(unittest.TestCase):
    CHART = {"result_list": [
        {"dt": "20261208", "cur_prc": "132.9501", "pred_pre": "+2.0801", "flu_rt": "+1.56", "acc_trde_qty": "2512422"},
        {"dt": "20261207", "cur_prc": "130.8700", "pred_pre": "-7.9400", "flu_rt": "-6.07", "acc_trde_qty": "330566287"},
    ] + [{"dt": f"202611{d:02d}", "cur_prc": "140", "pred_pre": "0", "flu_rt": "0", "acc_trde_qty": "300000000"}
         for d in range(10, 30)]}

    def test_close_row_is_last_finished_regular_day(self):
        r = cq.us_close_row("instrument", "NVDA", self.CHART, AT_1401, "NASDAQ")
        self.assertEqual((r["price"], r["prev_close"], r["session"]), (130.87, 138.81, "close"))
        self.assertEqual(r["as_of"], "2026-12-08T06:00:00+09:00")   # 12/07 16:00 뉴욕
        self.assertEqual(r["avg_volume_20d"], 300000000.0)

    def test_live_row_session_from_clock(self):
        d = {"cur_prc": "+132.9600", "base_close_pric": "130.8700", "flu_rt": "+1.60", "acc_trde_qty": "2502153"}
        self.assertEqual(cq.us_live_row("instrument", "NVDA", d, AT_1401, "NASDAQ")["session"], "overnight")
        self.assertEqual(cq.us_live_row("instrument", "NVDA", d, datetime(2026, 12, 8, 22, 30, tzinfo=KST), "NASDAQ")["session"], "pre")
        self.assertEqual(cq.us_live_row("instrument", "NVDA", d, datetime(2026, 12, 9, 7, 20, tzinfo=KST), "NASDAQ")["session"], "after")

    def test_fred_skips_blank_days(self):
        text = "observation_date,DGS10,DGS2\n2026-12-03,5.08,4.86\n2026-12-04,5.01,4.79\n2026-12-07,,\n"
        rows = {r["subject_code"]: r for r in cq.fred_rows(text)}
        self.assertEqual((rows["UST10Y"]["price"], rows["UST10Y"]["prev_close"]), (5.01, 5.08))
        self.assertEqual(rows["UST2Y"]["as_of"], "2026-12-05T06:00:00+09:00")


class NewsTest(unittest.TestCase):
    SINCE = datetime(2026, 12, 7, 12, 0, tzinfo=KST)

    def item(self, title, url, when="Tue, 08 Dec 2026 10:15:00 +0900"):
        return {"title": title, "description": "<b>요약</b> 문장", "originallink": url, "link": url, "pubDate": when}

    def test_title_must_name_the_stock_and_be_korean(self):
        items = [self.item("<b>두산에너빌리티</b>, 체코 원전 기자재 수주", "https://a.kr/1"),
                 self.item("원전株 강세… 한전기술 급등", "https://a.kr/2"),
                 self.item("Doosan Enerbility wins order", "https://a.kr/3"),
                 self.item("두에빌 신고가", "https://a.kr/4"),
                 self.item("두산에너빌리티 옛 기사", "https://a.kr/5", "Sun, 06 Dec 2026 10:00:00 +0900")]
        got = cn.parse_items(items, cn.name_keys("두산에너빌리티", ["두에빌"]), self.SINCE)
        self.assertEqual([a["url"] for a in got], ["https://a.kr/1", "https://a.kr/4"])
        self.assertEqual(got[0]["title"], "두산에너빌리티, 체코 원전 기자재 수주")
        self.assertEqual(got[0]["description"], "요약 문장")
        self.assertEqual(got[0]["publisher"], "a.kr")

    def test_same_article_for_two_stocks_is_one_chunk(self):
        a = cn.parse_items([self.item("삼성전자·두산에너빌리티 동반 강세", "https://b.kr/1")],
                           cn.name_keys("삼성전자"), self.SINCE)[0]
        merged = cn.merge([(a, "id-sam", "issuer"), (a, "id-doo", "issuer"), (a, None, "market")])
        self.assertEqual(len(merged), 1)
        self.assertEqual((merged[0]["instrument_ids"], merged[0]["scope_kind"]), (["id-sam", "id-doo"], "issuer"))


class NewsContextTest(unittest.TestCase):
    def test_news_chunk_shown_as_report(self):
        import json
        from pathlib import Path
        from air_briefing.context import build_context
        from air_briefing.demo import U_DOOSAN, DemoRepository

        class Repo(DemoRepository):
            def search_chunks(self, q, emb, ids, since, cutoff, limit, include_market):
                if U_DOOSAN in (ids or []):
                    return [{"chunk_id": "c1", "document_id": "d1", "event_version_id": None, "source_kind": "news",
                             "type_code": None, "title": "두산에너빌리티, 원전 기자재 수주",
                             "body": "두산에너빌리티, 원전 기자재 수주 — 체코 원전에 들어갈 주기기 계약",
                             "canonical_url": "https://a.kr/1", "available_at": cutoff - timedelta(hours=2), "score": 1.0}]
                return []

        cfg = json.loads(Path(__file__).with_name("config.json").read_text(encoding="utf-8"))
        at = datetime(2026, 12, 8, 12, 30, tzinfo=KST)
        ctx = build_context(Repo(at.date()), "u1", "midday", at, cfg)
        doosan = next(h for h in ctx["holdings"] if h["symbol"] == "034020")
        f = ctx["facts"][doosan["fact_ids"]["docs"][0]]
        self.assertEqual(f["display"], "[보도 12/08 10:30] 두산에너빌리티, 원전 기자재 수주 — 체코 원전에 들어갈 주기기 계약")
        self.assertTrue(f["provisional"])


if __name__ == "__main__":
    unittest.main()

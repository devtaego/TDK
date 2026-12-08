"""컨텍스트 조립 → 검증 → 렌더. DB·네트워크 없이 가상 저장소로 돈다."""
import json
import unittest
from datetime import datetime
from pathlib import Path

from air_briefing.context import build_context, to_json
from air_briefing.demo import DemoRepository
from air_briefing.pipeline import generate
from air_briefing.render import fallback_output, render_text
from air_briefing.slots import KST
from air_briefing.verify import numbers_in, verify_output

CFG = json.loads((Path(__file__).with_name("config.json")).read_text(encoding="utf-8"))
NOON = datetime(2026, 12, 8, 12, 30, tzinfo=KST)


def ctx_at(slot="midday", at=NOON):
    return build_context(DemoRepository(at.date()), "u1", slot, at, CFG)


def fid_by(ctx, text):
    return next(i for i, f in ctx["facts"].items() if text in f["display"])


class ContextTest(unittest.TestCase):
    def test_midday_uses_intraday_quote_marked_provisional(self):
        ctx = ctx_at()
        samsung = next(h for h in ctx["holdings"] if h["symbol"] == "005930")
        first = ctx["facts"][samsung["fact_ids"]["quotes"][0]]
        self.assertEqual(first["session"], "regular")
        self.assertTrue(first["provisional"])
        self.assertIn("70,900원", first["display"])
        self.assertIn("(-1.25%)", first["display"])

    def test_future_rows_never_leak(self):
        # 07:30 에는 12:25 장중 시세가 보이면 안 된다
        ctx = ctx_at("morning", datetime(2026, 12, 8, 7, 30, tzinfo=KST))
        displays = " ".join(f["display"] for f in ctx["facts"].values())
        self.assertNotIn("70,900원", displays)
        self.assertIn("71,800원", displays)
        self.assertNotIn("계약금액", displays)  # 10:12 공시

    def test_missing_quote_is_reported_not_invented(self):
        ctx = ctx_at()
        self.assertTrue(any("앤트로픽(ANT) 시세 없음" in m for m in ctx["missing"]))
        ant = next(h for h in ctx["holdings"] if h["symbol"] == "ANT")
        self.assertEqual(ant["fact_ids"]["quotes"], [])

    def test_event_attached_to_holding_with_facts(self):
        ctx = ctx_at()
        doosan = next(h for h in ctx["holdings"] if h["symbol"] == "034020")
        ev = ctx["facts"][doosan["fact_ids"]["events"][0]]
        self.assertEqual(ev["kind"], "event")
        self.assertIn("계약금액 4,870억원", ev["display"])
        self.assertFalse(doosan["no_new_events"])

    def test_rate_shown_in_bp(self):
        ctx = ctx_at()
        self.assertIn("(전일 대비 -3bp)", ctx["facts"][fid_by(ctx, "국고채 3년")]["display"])

    def test_volume_ratio_precomputed(self):
        ctx = ctx_at()
        self.assertIn("거래량 20일 평균의 1.9배", ctx["facts"][fid_by(ctx, "두산에너빌리티 22,100원")]["display"])

    def test_no_quantity_means_no_pnl(self):
        self.assertIn("평가손익", ctx_at()["holding_basis"])

    def test_schedule_carries_holding_impact(self):
        ctx = ctx_at("close", datetime(2026, 12, 8, 16, 10, tzinfo=KST))
        samsung = next(h for h in ctx["holdings"] if h["symbol"] == "005930")
        sid = samsung["fact_ids"]["schedule"][0]
        self.assertIn("평소 대비 1.38배", ctx["facts"][sid]["links"]["005930"]["impact"])
        self.assertNotIn("별점", ctx["facts"][sid]["links"]["005930"]["impact"])
        out = {"headline": "장마감", "market": [], "watch": [], "holdings": [{"symbol": "005930", "lines": [
            {"text": "내일 GDP 발표, 삼성전자 업종은 과거 평소 대비 1.38배", "cite": [sid], "kind": "fact"}]}]}
        self.assertTrue(verify_output(out, ctx)["ok"])

    def test_serializable(self):
        json.loads(to_json(ctx_at()))


class VerifyTest(unittest.TestCase):
    def setUp(self):
        self.ctx = ctx_at()
        self.q_samsung = fid_by(self.ctx, "삼성전자 70,900원")
        self.q_doosan = fid_by(self.ctx, "두산에너빌리티 22,100원")
        self.e_doosan = fid_by(self.ctx, "계약금액")

    def out(self, holdings_lines, market=None, headline="점심 브리핑"):
        return {"headline": headline, "headline_cite": [], "market": market or [],
                "holdings": [{"symbol": s, "lines": l} for s, l in holdings_lines.items()], "watch": []}

    def test_good_output_passes(self):
        o = self.out({"005930": [{"text": "삼성전자 70,900원, -1.25%. 원인은 확인되지 않았다.",
                                  "cite": [self.q_samsung], "kind": "fact"}],
                      "034020": [{"text": "두산에너빌리티 22,100원(+3.03%), 4,870억원 공급계약 공시 영향으로 보인다.",
                                  "cite": [self.q_doosan, self.e_doosan], "kind": "interpretation"}]})
        r = verify_output(o, self.ctx)
        self.assertTrue(r["ok"], r["errors"])

    def test_invented_number_rejected(self):
        o = self.out({"005930": [{"text": "삼성전자 71,000원", "cite": [self.q_samsung], "kind": "fact"}]})
        r = verify_output(o, self.ctx)
        self.assertTrue(any(e.startswith("E4") for e in r["errors"]))

    def test_cause_without_evidence_rejected(self):
        o = self.out({"005930": [{"text": "외국인 매도 때문에 삼성전자가 내렸다",
                                  "cite": [self.q_samsung], "kind": "fact"}]})
        self.assertTrue(any(e.startswith("E5") for e in verify_output(o, self.ctx)["errors"]))

    def test_advice_rejected(self):
        o = self.out({"005930": [{"text": "지금이 기회, 매수하세요", "cite": [self.q_samsung], "kind": "fact"}]})
        self.assertTrue(any(e.startswith("E6") for e in verify_output(o, self.ctx)["errors"]))

    def test_unknown_cite_and_missing_cite(self):
        o = self.out({"005930": [{"text": "삼성전자 약세", "cite": ["Q999"], "kind": "fact"},
                                 {"text": "삼성전자 약세", "cite": [], "kind": "fact"}]})
        codes = {e[:2] for e in verify_output(o, self.ctx)["errors"]}
        self.assertTrue({"E2", "E3"} <= codes)

    def test_note_may_not_carry_numbers_but_symbol_is_ok(self):
        ok = self.out({"ANT": [{"text": "앤트로픽(ANT) 시세 데이터 없음", "cite": [], "kind": "note"}]})
        self.assertTrue(verify_output(ok, self.ctx)["ok"])
        bad = self.out({"ANT": [{"text": "앤트로픽 120달러 근처", "cite": [], "kind": "note"}]})
        self.assertTrue(any(e.startswith("E7") for e in verify_output(bad, self.ctx)["errors"]))

    def test_missing_holding_is_warning(self):
        r = verify_output(self.out({}), self.ctx)
        self.assertTrue(any(w.startswith("W1") for w in r["warnings"]))

    def test_number_normalisation(self):
        self.assertEqual(numbers_in("1,234.50원 -0.30%"), {"1234.5", "0.3"})


class RenderTest(unittest.TestCase):
    def test_fallback_is_valid_and_covers_every_holding(self):
        ctx = ctx_at()
        out = fallback_output(ctx)
        r = verify_output(out, ctx)
        self.assertTrue(r["ok"], r["errors"])
        self.assertEqual({h["symbol"] for h in out["holdings"]}, {"005930", "034020", "NVDA", "ANT"})

    def test_provisional_and_interpretation_tags(self):
        ctx = ctx_at()
        q = fid_by(ctx, "삼성전자 70,900원")
        out = {"headline": "점심", "market": [], "watch": [],
               "holdings": [{"symbol": "005930", "lines": [
                   {"text": "삼성전자 70,900원", "cite": [q], "kind": "fact"},
                   {"text": "오후 수급 확인 필요", "cite": [q], "kind": "interpretation"}]}]}
        text = render_text(out, ctx)
        self.assertIn("삼성전자 70,900원 (잠정)", text)
        self.assertIn("해석: 오후 수급 확인 필요", text)
        self.assertIn("※ 데이터 없음", text)

    def test_pipeline_without_llm_falls_back(self):
        res = generate(ctx_at(), writer=None)
        self.assertEqual(res["status"], "fallback")
        self.assertTrue(res["verification"]["final"]["ok"])

    def test_pipeline_retries_then_accepts(self):
        ctx = ctx_at()
        q = fid_by(ctx, "삼성전자 70,900원")

        class Writer:
            model = "fake"

            def __init__(self):
                self.calls = 0

            def write(self, system, messages):
                self.calls += 1
                price = "71,000원" if self.calls == 1 else "70,900원"
                return json.dumps({"headline": "점심 브리핑", "headline_cite": [], "market": [], "watch": [],
                                   "holdings": [{"symbol": "005930", "lines": [
                                       {"text": f"삼성전자 {price}", "cite": [q], "kind": "fact"}]}]},
                                  ensure_ascii=False)

        w = Writer()
        res = generate(ctx, w)
        self.assertEqual((res["status"], w.calls), ("verified", 2))



class AnomalySlotTest(unittest.TestCase):
    """2026-12-08 사용자 결정: 종가 판정은 밤 브리핑에만, 장중 판정은 브리핑에 넣지 않는다."""

    class Repo(DemoRepository):
        def __init__(self, day):
            super().__init__(day)
            self.scopes = []

        def anomalies(self, ids, since, cutoff, scope):
            self.scopes.append(scope)
            from air_briefing.demo import U_SAMSUNG
            return [{"signal_id": "s1", "instrument_id": U_SAMSUNG, "trade_date": cutoff.date(), "direction": "up",
                     "signal_kind": "price", "signal_scope": scope, "raw_return": 0.071, "excess_return": 0.052,
                     "index_code": "001", "z_score": 4.2, "judged_at": cutoff}]

    def run_slot(self, slot, hh, mm):
        at = datetime(2026, 12, 8, hh, mm, tzinfo=KST)
        repo = self.Repo(at.date())
        ctx = build_context(repo, "u1", slot, at, CFG)
        samsung = next(h for h in ctx["holdings"] if h["symbol"] == "005930")
        return repo.scopes, [ctx["facts"][f]["display"] for f in samsung["fact_ids"]["anomalies"]]

    def test_night_has_close_anomalies_only(self):
        scopes, shown = self.run_slot("night", 22, 30)
        self.assertEqual(scopes, ["close"])
        self.assertEqual(len(shown), 1)
        self.assertIn("종가 기준 이상 급등 판정", shown[0])

    def test_other_slots_have_none(self):
        for slot, hh, mm in [("morning", 7, 30), ("midday", 12, 30), ("close", 16, 10)]:
            scopes, shown = self.run_slot(slot, hh, mm)
            self.assertEqual((scopes, shown), ([], []), slot)


class EcosRateTest(unittest.TestCase):
    """실시간 시세가 없는 환율·국고채는 ECOS 일별 종가(economic_observations)로 채운다 (2026-12-08)."""

    def test_ktb10y_from_ecos_with_dates(self):
        ctx = ctx_at("midday")
        f = ctx["facts"][fid_by(ctx, "국고채 10년")]
        self.assertEqual(f["source"], "ECOS")
        self.assertIn("3.10% (전 거래일 대비 -2bp) · 12/07 종가 (비교 12/04) · 출처 한국은행 ECOS", f["display"])

    def test_realtime_quote_wins_over_ecos(self):
        ctx = ctx_at("midday")
        f = ctx["facts"][fid_by(ctx, "원·달러 환율")]
        self.assertEqual(f["source"], "demo")
        self.assertEqual(sum("원·달러 환율" in x["display"] for x in ctx["facts"].values()), 1)

    def test_morning_fx_from_ecos(self):
        ctx = ctx_at("morning", datetime(2026, 12, 8, 7, 30, tzinfo=KST))
        f = ctx["facts"][fid_by(ctx, "원·달러 환율")]
        self.assertIn("1,388.10원 (+0.47%) · 12/07 종가", f["display"])

    def test_ecos_value_not_used_before_its_day(self):
        # 12/07 값은 12/07 마감 전에는 없다 (12/04 값만, 비교 대상 없음)
        from air_briefing.context import ecos_quote_rows
        repo = DemoRepository(datetime(2026, 12, 8).date())
        rows = repo.daily_rates(["KR_USDKRW_CLOSE"], datetime(2026, 12, 6, 12, 0, tzinfo=KST))
        out = ecos_quote_rows(rows, {"KR_USDKRW_CLOSE": ("fx", "USDKRW")})
        self.assertEqual(out[0]["as_of"].date().isoformat(), "2026-12-04")
        self.assertIsNone(out[0]["prev_close"])


class DisclosureReactionTest(unittest.TestCase):
    """데이터팀 공시 반응 측정(마이그레이션 22·23)을 공시 사건에 붙인다."""

    def test_doosan_contract_gets_type_multiplier_and_history(self):
        ctx = ctx_at("close", datetime(2026, 12, 8, 16, 10, tzinfo=KST))
        doosan = next(h for h in ctx["holdings"] if h["symbol"] == "034020")
        impact = ctx["facts"][doosan["fact_ids"]["events"][0]]["links"]["034020"]["impact"]
        self.assertIn("공시 유형 '공급계약체결' 반영일 평소 대비 1.18배 (95% 구간 1.12~1.24, 4,986건", impact)
        self.assertIn("26/12/01 +2.8%, 26/10/01 -0.9% (전체 23건)", impact)

    def test_history_excludes_same_or_later_days(self):
        from datetime import date
        from air_briefing import disclosure_reaction as dr
        t = dr.ReactionTable(**DemoRepository().disclosure_reactions(["034020"]))
        hist, total = t.history("034020", "공급계약체결", date(2026, 12, 1))
        self.assertEqual(([str(r["effective_date"]) for r in hist], total), (["2026-10-01"], 22))

    def test_unmeasured_disclosure_gets_nothing(self):
        from datetime import date
        from air_briefing import disclosure_reaction as dr
        t = dr.ReactionTable(**DemoRepository().disclosure_reactions(["034020"]))
        self.assertIsNone(dr.display(t, "034020", "주권매매거래정지(단일판매공급계약)", date(2026, 12, 8)))
        self.assertIsNone(dr.display(t, "034020", "[기재정정]단일판매ㆍ공급계약체결", date(2026, 12, 8)))
        self.assertIsNone(dr.display(t, "NVDA", "단일판매ㆍ공급계약체결", date(2026, 12, 8)))

    def test_type_rules_match_data_team_module(self):
        import sys
        root = Path(__file__).resolve().parents[2] / "analysis" / "event-reaction"
        try:
            sys.path.insert(0, str(root))
            import analyze_disclosure_reaction as canon
        except Exception as e:  # numpy·pandas·duckdb 없으면 건너뜀
            self.skipTest(f"데이터팀 모듈을 불러오지 못함: {e}")
        finally:
            sys.path.remove(str(root))
        from air_briefing import disclosure_reaction as dr
        titles = ["연결재무제표기준영업(잠정)실적(공정공시)", "결산실적공시예고", "단일판매ㆍ공급계약체결",
                  "단일판매ㆍ공급계약해지", "현금ㆍ현물배당결정", "유상증자결정", "무상증자결정", "유무상증자결정",
                  "감자결정", "주요사항보고서(자기주식취득결정)", "자기주식처분결정", "자기주식취득신탁계약체결결정",
                  "자기주식취득신탁계약해지결정", "[기재정정]단일판매ㆍ공급계약체결", "투자판단관련주요경영사항",
                  "매출액또는손익구조30%(대규모법인은15%)이상변동", "영업실적등에대한전망(공정공시)", ""]
        self.assertEqual([dr.event_type(t) for t in titles], [canon.event_type(t) for t in titles])
        self.assertEqual(dr.EXCLUDE, canon.EXCLUDE)


class ScheduleImportanceTest(unittest.TestCase):
    def test_important_release_first_with_label(self):
        ctx = ctx_at("close", datetime(2026, 12, 8, 16, 10, tzinfo=KST))
        shown = [ctx["facts"][s]["display"] for s in ctx["schedule"]]
        self.assertIn("국내총생산", shown[0])            # ★3 GDP 08:00 이 ★없음 M2 07:00 보다 앞
        self.assertIn("달력 중요도 높음(★3)", shown[0])
        self.assertNotIn("★", shown[1])                  # M2 는 family 가 없다 (추측하지 않음)

    def test_unknown_indicator_is_none_not_error(self):
        from air_briefing import schedule_importance as si
        self.assertEqual(si.family_of("KR:BOK:PPI:2026-11:preliminary"), "PPI")
        self.assertIsNone(si.family_of("KR:MODS:LABOR:2026-11:release"))   # 흐름 2 가 아직 모르는 지표
        self.assertIsNone(si.family_of("005930:1:abc"))


class FlowNormTest(unittest.TestCase):
    def test_only_final_values_compared_to_yearly_distribution(self):
        from air_briefing.context import flow_norm_note
        norms = CFG["market_flow_norms"]["values"]
        row = {"subject_code": "KOSPI", "investor": "foreign", "net_value": -50000, "unit": "KRW_100M",
               "is_provisional": False}
        self.assertEqual(flow_norm_note(row, norms), "최근 1년 하루 순매수 분포의 하위 5%보다 큰 순매도")
        self.assertIsNone(flow_norm_note({**row, "is_provisional": True}, norms))
        self.assertIsNone(flow_norm_note({**row, "net_value": -4902}, norms))


if __name__ == "__main__":
    unittest.main()

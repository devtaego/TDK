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


if __name__ == "__main__":
    unittest.main()

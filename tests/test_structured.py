"""구조화 브리핑 (/v1/briefing/structured). 외부 API 는 고정 데이터로 바꿔 끼운다."""
import asyncio
import json
import os
from datetime import date, datetime, timedelta

os.environ.setdefault("DB_PATH", "test_air.db")

import pytest

from app import clock  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.schemas import IndexQuote, NewsItem  # noqa: E402
from app.services.market import market  # noqa: E402
from app.structured import build_structured_briefing, writer  # noqa: E402
from app.structured.facts import build_context  # noqa: E402
from app.structured.slots import KST, build_window, us_session_at  # noqa: E402
from app.structured.verify import numbers_in, verify_output  # noqa: E402
from tests.fixtures import install  # noqa: E402


def _weekday(base: date) -> date:
    while base.weekday() >= 5:
        base += timedelta(days=1)
    return base


DAY = _weekday(date.today())  # 고정 데이터(공시·일정)가 오늘 기준이라 가까운 평일로 맞춘다
NOON = datetime.combine(DAY, datetime.min.time(), KST).replace(hour=12, minute=30)
MORNING = NOON.replace(hour=7, minute=30)
CLOSE = NOON.replace(hour=16, minute=10)


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def data(monkeypatch):
    install(monkeypatch)

    async def kr_indices():
        return [IndexQuote(name="코스피", value=2839.48, change_rate=-0.41),
                IndexQuote(name="코스닥", value=797.3, change_rate=-0.6)]

    async def us_index_closes():
        old = (DAY - timedelta(days=4)).isoformat()
        return [IndexQuote(name="나스닥 종합", value=24186.78, change_rate=-2.37, as_of=old, prev=24773.02)]

    async def us_index_etfs():
        return [("S&P500", "SPY", IndexQuote(name="SPY", value=728.08, change_rate=-1.5))]

    async def fred_macro():
        return [("미국채 10년", "%", IndexQuote(name="미국채 10년", value=4.41, change_rate=0.6,
                                            as_of=(DAY - timedelta(days=1)).isoformat(), prev=4.38)),
                ("원·달러 환율", "KRW", IndexQuote(name="원·달러 환율", value=1385.2, change_rate=0.1,
                                              as_of=(DAY - timedelta(days=10)).isoformat(), prev=1383.8))]

    async def investor_flow(code):
        return [{"dt": DAY.strftime("%Y%m%d"), "ind": -50, "frgn": 12_000, "orgn": -4_000}] if code == "000660" else []

    async def timed_disclosures(codes):
        from app.analysis import disclosure_reaction as dr
        from tests.fixtures import dr_table
        return [dr.enrich(NewsItem(code="000660", source="disclosure", title="연결재무제표기준영업(잠정)실적(공정공시)",
                                   url="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=1", published=DAY.strftime("%Y%m%d"),
                                   posted_at=DAY.strftime("%Y%m%d") + "1012"), dr_table())]

    async def news(code, name):
        if code != "005930":
            return []
        return [NewsItem(code=code, source="news", title="삼성전자, 파운드리 신규 고객 확보",
                         published=NOON.replace(hour=10, minute=5).strftime("%a, %d %b %Y %H:%M:%S +0900")),
                NewsItem(code=code, source="news", title="삼성전자 지난주 기사",
                         published=(NOON - timedelta(days=6)).strftime("%a, %d %b %Y %H:%M:%S +0900"))]

    async def anomaly_signals(codes, days=3):
        return []


    for name, fn in dict(kr_indices=kr_indices, us_index_closes=us_index_closes, us_index_etfs=us_index_etfs,
                         fred_macro=fred_macro, investor_flow=investor_flow, timed_disclosures=timed_disclosures,
                         news=news, anomaly_signals=anomaly_signals).items():
        monkeypatch.setattr(market, name, fn)
    from app import storage
    storage.reset_delivered("demo")
    storage.save_settings("demo", storage.get_settings("demo").model_copy(update={"mode": "normal"}))
    yield


def fid(ctx, text):
    return next(i for i, f in ctx["facts"].items() if text in f["display"])


# ---------- 시간 창 ----------
def test_night_is_premarket_in_winter_and_regular_in_summer():
    assert us_session_at(datetime(2026, 12, 8, 22, 30, tzinfo=KST)) == "pre"
    assert us_session_at(datetime(2026, 7, 8, 22, 30, tzinfo=KST)) == "regular"


def test_monday_morning_looks_back_to_friday_close():
    assert build_window("morning", datetime(2026, 12, 7, 7, 30, tzinfo=KST)).events_from == \
        datetime(2026, 12, 4, 15, 30, tzinfo=KST)


# ---------- 사실 묶음 ----------
def test_lunch_context_has_market_holdings_and_watch():
    ctx = run(build_context("demo", "lunch", NOON))
    kospi = ctx["facts"][fid(ctx, "코스피 2,839.48")]
    assert kospi["provisional"] and "장중 잠정" in kospi["display"]
    assert {e["code"] for e in ctx["holdings"]} >= {"005930", "000660", "039490", "035420", "373220"}
    assert any("시장 전체 외국인·기관" in m for m in ctx["missing"])


def test_disclosure_has_posting_time_and_precedent():
    ctx = run(build_context("demo", "lunch", NOON))
    d = ctx["facts"][fid(ctx, "[공시] SK하이닉스")]
    assert "10:12 게시" in d["display"]
    h = next(e for e in ctx["holdings"] if e["code"] == "000660")
    assert h["fact_ids"]["precedent"], "고정 데이터의 과거 잠정실적 19건(최근 3건)으로 과거 반응이 나와야 한다"
    disp = ctx["facts"][h["fact_ids"]["precedent"][0]]["display"]
    assert "과거 '잠정실적' 공시 19건" in disp and "시장조정 초과수익률" in disp and "평소 대비 1.82배" in disp


def test_flow_and_local_anomaly_fallback_are_labelled():
    ctx = run(build_context("demo", "lunch", NOON))
    assert "외국인 +120억원 · 기관 -40억원" in ctx["facts"][fid(ctx, "외국인 +120억원")]["display"]
    # 장중에는 자체 판정을 하지 않는다 (12-08: 자체 장중 판정 끔)
    assert not [f for f in ctx["facts"].values() if f["kind"] == "anomaly"]
    ctx = run(build_context("demo", "close", CLOSE))
    a = ctx["facts"][fid(ctx, "자체 판정")]
    assert a["subject"] == "000660" and "데이터팀 판정 없음" in a["display"] and not a["provisional"]
    assert "자체" not in a["speech"]  # 자체 판정은 화면에만, 음성으로는 말하지 않는다 (12-08)


def test_morning_quote_speech_says_previous_trading_day():
    """장 전 키움 등락률은 직전 거래일 값이다. 화면 라벨(직전 종가)뿐 아니라 말하는 문장에도 거래일을 붙인다."""
    morning = datetime.combine(DAY, datetime.min.time(), KST).replace(hour=7, minute=30)
    ctx = run(build_context("demo", "morning", morning))
    q = ctx["facts"][fid(ctx, "삼성전자 71,300원")]
    assert "직전 종가" in q["display"] and clock.move_word(morning) in q["speech"]
    noon = run(build_context("demo", "lunch", NOON))
    assert "오늘" not in noon["facts"][fid(noon, "삼성전자 71,300원")]["speech"]


def test_team_signal_replaces_local_anomaly(monkeypatch):
    async def sig(codes, days=3):
        return [{"symbol": "000660", "signal_id": "s9", "trade_date": DAY, "direction": "up", "signal_scope": "intraday",
                 "bar_time": "10:35", "z_score": 6.1, "raw_return": 0.068, "stock_return": 0.041, "excess_return": 0.037,
                 "index_code": "001", "index_return": 0.01, "beta": 0.9, "threshold_on": 4.99}]
    monkeypatch.setattr(market, "anomaly_signals", sig)
    # 장중(5분봉) 판정은 브리핑에 넣지 않는다 — 실시간 알림으로만 (12-08)
    ctx = run(build_context("demo", "lunch", NOON))
    assert not [f for f in ctx["facts"].values() if f["kind"] == "anomaly"]

    async def close_sig(codes, days=3):
        return [{"symbol": "000660", "signal_id": "s8", "trade_date": DAY, "direction": "up", "signal_scope": "close",
                 "bar_time": None, "z_score": 4.2, "raw_return": 0.068, "stock_return": 0.0658, "excess_return": 0.051,
                 "index_code": "001", "index_return": 0.012, "beta": 0.9, "threshold_on": 3.5}]
    monkeypatch.setattr(market, "anomaly_signals", close_sig)
    ctx = run(build_context("demo", "close", CLOSE))
    a = [f for f in ctx["facts"].values() if f["kind"] == "anomaly" and f["subject"] == "000660"]
    assert len(a) == 1 and a[0]["source"] == "데이터팀 흐름 5·6" and "자체 판정" not in a[0]["display"]


def test_news_outside_window_is_dropped():
    ctx = run(build_context("demo", "lunch", NOON))
    shown = " ".join(f["display"] for f in ctx["facts"].values())
    assert "파운드리 신규 고객" in shown and "지난주 기사" not in shown


def test_morning_flags_stale_fred_and_drops_week_old_fx():
    ctx = run(build_context("demo", "morning", MORNING))
    assert ctx["facts"][fid(ctx, "나스닥 종합")]["stale"]
    assert "(전일 대비 +3bp)" in ctx["facts"][fid(ctx, "미국채 10년")]["display"]
    assert any(m.startswith("원·달러 환율: FRED 최신값이") for m in ctx["missing"])
    assert "S&P500 추종 ETF(SPY)" in ctx["facts"][fid(ctx, "SPY")]["display"]


def test_schedule_links_follow_ready_first_rule():
    ctx = run(build_context("demo", "weekend", CLOSE))  # 고정 데이터의 CPI 는 5일 뒤라 7일 창(주말)으로 본다
    cpi = next(f for f in ctx["facts"].values() if f["kind"] == "schedule" and "소비자물가" in f["display"])
    assert "평소의 1.4배 · 표본 25회 · 측정 근거 있음" in cpi["links"]["000660"]["impact"]
    assert "측정 기록 부족" in cpi["links"]["035420"]["impact"]  # research_prior 는 숫자 없이


# ---------- 검증 ----------
def _out(lines, code="005930"):
    return {"headline": "점심 브리핑", "market": [], "watch": [], "holdings": [{"code": code, "lines": lines}]}


def test_verify_accepts_grounded_and_rejects_invented():
    ctx = run(build_context("demo", "lunch", NOON))
    q = fid(ctx, "삼성전자 71,300원")
    ok = _out([{"text": "삼성전자 71,300원, +1.20%", "speech": "삼성전자 7만 1천300 원, 1.2% 올랐어요", "cite": [q], "kind": "fact"}])
    assert verify_output(ok, ctx)["ok"]
    bad = _out([{"text": "삼성전자 72,000원", "speech": "7만 2천 원", "cite": [q], "kind": "fact"}])
    assert {e.split()[0] for e in verify_output(bad, ctx)["errors"]} >= {"E4", "E4s"}


def test_verify_cause_needs_evidence_and_precedent_is_not_evidence():
    ctx = run(build_context("demo", "lunch", NOON))
    q, h = fid(ctx, "SK하이닉스 212,000원"), fid(ctx, "과거 '잠정실적'")
    r = verify_output(_out([{"text": "과거 공시 때문에 올랐어요", "speech": "과거 공시 때문에 올랐어요",
                             "cite": [q, h], "kind": "interpretation"}], "000660"), ctx)
    assert any(e.startswith("E5") for e in r["errors"])
    d = fid(ctx, "[공시] SK하이닉스")
    r2 = verify_output(_out([{"text": "잠정실적 공시 영향으로 보여요", "speech": "잠정 실적 공시 영향으로 보여요",
                              "cite": [q, d], "kind": "interpretation"}], "000660"), ctx)
    assert r2["ok"], r2["errors"]


def test_number_normalisation():
    assert numbers_in("1,234.50원 -0.30%") == {"1234.5", "0.3"}


# ---------- 생성 ----------
def test_rules_briefing_passes_own_verification():
    res = run(build_structured_briefing("demo", "lunch", mark=False, use_llm=False, now=NOON))
    assert res.generator == "rules" and res.verification["final"]["ok"], res.verification
    assert res.script.startswith("키바의 점심 브리핑입니다.")
    assert res.holdings[-1].role == "watch"


def test_llm_retry_then_accept(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "fake")
    ctx = run(build_context("demo", "lunch", NOON))
    q = fid(ctx, "삼성전자 71,300원")
    calls = []

    async def fake(system, history):
        calls.append(history)
        price = "72,000원" if len(calls) == 1 else "71,300원"
        return json.dumps({"headline": "점심 브리핑", "market": [], "watch": [], "holdings": [
            {"code": "005930", "lines": [{"text": f"삼성전자 {price}", "speech": "삼성전자 1.2% 올랐어요",
                                          "cite": [q], "kind": "fact"}]}]}, ensure_ascii=False)

    monkeypatch.setattr(writer, "_call_llm", fake)
    res = run(writer.write(ctx))
    assert res["generator"] == "llm" and len(calls) == 2 and "E4" in calls[1][-1]["content"]
    assert len(res["holdings"]) == len(ctx["holdings"])


def test_llm_failure_falls_back(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "fake")

    async def boom(system, history):
        raise RuntimeError("down")
    monkeypatch.setattr(writer, "_call_llm", boom)
    res = run(writer.write(run(build_context("demo", "close", CLOSE))))
    assert res["generator"] == "rules" and res["verification"]["final"]["ok"]


def test_endpoint_and_dedup_marking():
    client = TestClient(app)
    r = client.get("/v1/briefing/structured", params={"slot": "lunch", "llm": "false", "mark": "false"})
    assert r.status_code == 200 and r.json()["facts"]
    # 전달 기록은 시각을 고정해서 본다 (실행 시각에 따라 공시가 창 밖으로 나가지 않게)
    shown = lambda b: any("[공시] SK하이닉스" in f.display for f in b.facts)  # noqa: E731
    first = run(build_structured_briefing("demo", "lunch", mark=True, use_llm=False, now=NOON))
    second = run(build_structured_briefing("demo", "lunch", mark=True, use_llm=False, now=NOON))
    assert shown(first) and not shown(second)


# ---------- 환율·국고채 (ECOS 일별, pipeline/ecos_market) ----------
def _ecos(as_of: date):
    async def kr_market_rates():
        d = as_of.isoformat()
        return [("원·달러 환율", "KRW", IndexQuote(name="원·달러 환율", value=1314.4, change_rate=-0.6312, as_of=d, prev=1322.7)),
                ("국고채 3년", "%", IndexQuote(name="국고채 3년", value=3.704, change_rate=-0.99, as_of=d, prev=3.741))]
    return kr_market_rates


def test_morning_uses_ecos_fx_and_ktb_instead_of_fred_fx(monkeypatch):
    from app.market_calendar import prev_trading_day
    monkeypatch.setattr(market, "kr_market_rates", _ecos(prev_trading_day(DAY)))
    ctx = run(build_context("demo", "morning", MORNING))
    fx = ctx["facts"][fid(ctx, "원·달러 환율 1,314.4원")]
    assert fx["source"] == "ECOS" and "15:30 종가" in fx["display"] and "1천314 원" in fx["speech"]
    ktb = ctx["facts"][fid(ctx, "국고채 3년 3.70%")]
    assert "(전일 대비 -4bp)" in ktb["display"]
    assert not any(m.startswith("원·달러 환율: FRED") for m in ctx["missing"])  # FRED 환율은 쓰지 않는다
    assert sum(f["subject"] == "원·달러 환율" for f in ctx["facts"].values()) == 1
    out = {"headline": "아침 브리핑", "holdings": [], "watch": [],
           "market": [{"text": fx["display"], "speech": fx["speech"], "cite": [fid(ctx, "원·달러 환율 1,314.4원")], "kind": "fact"}]}
    assert verify_output(out, ctx)["ok"], verify_output(out, ctx)["errors"]


def test_stale_ecos_goes_to_missing_and_fred_fx_rule_still_applies(monkeypatch):
    monkeypatch.setattr(market, "kr_market_rates", _ecos(DAY - timedelta(days=12)))
    ctx = run(build_context("demo", "morning", MORNING))
    assert any(m.startswith("원·달러 환율: ECOS 최신값이") for m in ctx["missing"])
    assert any(m.startswith("원·달러 환율: FRED 최신값이") for m in ctx["missing"])

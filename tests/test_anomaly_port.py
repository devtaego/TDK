"""backend 브랜치에서 옮긴 것 (2026-12-09): 데이터팀 판정 우선 + β·평소 변동폭 3.5배 자체 판정, 환율·국고채,
회사별 공시 조회, 상장폐지 회사 제외, 투자자 방식 손실 부호."""
import asyncio
from datetime import date

import httpx

from app import briefing
from app.analysis import anomaly, team_anomaly
from app.clients import air_db, dart
from app.config import settings
from app.schemas import IndexQuote
from app.services.market import MarketService, market
from app.speech import market_rates_speech
from tests.fixtures import install

BASE = {"beta": 1.2, "sigma_daily": 0.01, "daily_median": 0.0}  # 평소 하루 초과 변동폭 1%


def test_detect_beta_removes_market_by_beta():
    # 시장 +5%, β 1.2 → 시장 몫 약 +6%. 종목 +6.5% 는 초과 0.4%p 남짓이라 이상 아님
    a = anomaly.detect_beta(BASE, 6.5, 5.0)
    assert a.adjusted and not a.is_anomaly
    # 시장 그대로인데 혼자 −5%: 평소의 5배 → 이상
    b = anomaly.detect_beta(BASE, -5.0, 0.0)
    assert b.is_anomaly and b.z < -3.5 and round(b.excess, 1) == -5.1
    # 초과는 크지만 등락 3% 미만이면 울리지 않는다
    assert not anomaly.detect_beta(BASE, 2.5, -2.0).is_anomaly


def _local(monkeypatch, base, index_rate):
    install(monkeypatch)
    monkeypatch.setattr(settings, "air_database_url", "postgres://test")

    async def market_code(code):
        return "001"

    async def index_for(code):
        return IndexQuote(name="코스피", value=2500, change_rate=index_rate)

    async def baseline(dsn, code, day):
        return base
    monkeypatch.setattr(market, "market_code", market_code)
    monkeypatch.setattr(market, "index_for", index_for)
    monkeypatch.setattr(air_db, "anomaly_baseline", baseline)
    monkeypatch.setattr(market, "local_anomaly", MarketService.local_anomaly.__get__(market))
    for k in [k for k in market.cache._d if k.startswith("baseline:")]:
        market.cache.drop(k)


def test_local_anomaly_uses_team_beta(monkeypatch):
    _local(monkeypatch, BASE, 0.1)
    a = asyncio.run(market.local_anomaly("000660", 6.8, [100.0] * 20))
    assert a.adjusted and a.is_anomaly and abs(a.z) >= anomaly.TEAM_THRESHOLD


def test_briefing_prefers_team_signal_and_team_judged_means_quiet(monkeypatch):
    install(monkeypatch)
    row = {"symbol": "000660", "signal_id": "s1", "trade_date": date.today(), "direction": "up",
           "signal_scope": "close", "bar_time": None, "z_score": 4.2, "threshold_on": 3.5,
           "raw_return": 0.068, "excess_return": 0.051, "beta": 1.1}

    async def signals(codes, days=5):
        return [row]

    async def judged(code):
        return True  # 팀이 판정을 마쳤다: 행이 없는 종목은 이상 없음
    monkeypatch.setattr(market, "anomaly_signals", signals)
    monkeypatch.setattr(market, "team_judged", judged)
    monkeypatch.setattr(briefing.clock, "move_day", lambda now: date.today())
    found = asyncio.run(briefing.find_anomalies([("000660", 6.8), ("035420", -3.9)]))
    assert list(found) == ["000660"] and found["000660"] is row
    b = asyncio.run(briefing.build_briefing("team-sig", "close", mark=False))
    a = next(i for i in b.items if i.kind == "anomaly")
    assert a.data["source"] == "team" and "시장 흐름을 빼고 봐도" in a.speech
    assert a.score == team_anomaly.score(row)


def test_market_rates_speech_and_briefing_macro(monkeypatch):
    rows = [{"label": "원·달러 환율", "value": 1432.5, "unit": "KRW", "period_end": date(2026, 12, 8)},
            {"label": "국고채 3년", "value": 2.905, "unit": "%", "period_end": date(2026, 12, 8)}]
    assert market_rates_speech(rows) == "원·달러 환율 1,432.5원, 국고채 3년 2.9%."
    assert market_rates_speech(rows, "easy").startswith("1달러는 1,43")
    install(monkeypatch)

    async def rates():
        return rows
    monkeypatch.setattr(market, "market_rates", rates)
    b = asyncio.run(briefing.build_briefing("rates", "morning", mark=False))
    m = next(i for i in b.items if i.kind == "macro")
    assert "국고채 3년" in m.speech and m.data["rates"][0]["period_end"] == "2026-12-08"


def test_dart_queries_by_company_when_corp_code_known(monkeypatch):
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        if request.url.params.get("corp_code") == "00126380":
            return httpx.Response(200, json={"status": "000", "total_page": 1, "list": [
                {"stock_code": "005930", "report_nm": "기업설명회(IR)개최", "rcept_no": "1", "rcept_dt": "20261209"}]})
        return httpx.Response(200, json={"status": "000", "total_page": 1, "list": [
            {"stock_code": "000660", "report_nm": "단일판매ㆍ공급계약체결", "rcept_no": "2", "rcept_dt": "20261209"}]})
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    items = asyncio.run(dart.recent_disclosures("k", ["005930", "000660"], {"005930": "00126380"}))
    assert sorted(i.code for i in items) == ["000660", "005930"]
    assert any(p.get("corp_code") == "00126380" for p in seen) and any("corp_code" not in p for p in seen)


def test_delisted_companies_are_not_recognized(monkeypatch, tmp_path):
    """DART 목록의 상장폐지 회사 '도움'은 KRX 목록에 없으면 뺀다. KRX 목록을 못 받으면 DART 목록을 그대로 쓴다."""
    from app.clients import krx
    from app.services import market as m
    monkeypatch.setattr(settings, "dart_api_key", "k")
    monkeypatch.setattr(settings, "krx_api_key", "k")
    monkeypatch.setattr(m, "LISTED_CACHE", str(tmp_path / "listed.json"))
    monkeypatch.setattr(dart, "listed_names", lambda _key: {"도움": "078610", "삼성전자": "005930"})
    for krx_names, expected in (({"삼성전자": "005930", "삼성전자우": "005935"}, {"삼성전자", "삼성전자우"}),
                                ({}, {"도움", "삼성전자"})):
        monkeypatch.setattr(krx, "latest_listed_names", lambda _key, v=krx_names: v)
        monkeypatch.setattr(m, "_listed", None)
        (tmp_path / "listed.json").unlink(missing_ok=True)
        assert set(m._listed_names()) == expected


def test_investor_mode_keeps_loss_sign():
    a = anomaly.Anomaly(z=-4.0, daily_vol=1.0, is_anomaly=True, adjusted=True, excess=-4.2)
    s = briefing.anomaly_speech("investor", "NAVER", -3.9, a, -120_000, False)
    assert "마이너스 4.2%" in s and "손익 기여 마이너스" in s
    assert "마이너스" in briefing.impact_speech("investor", "NAVER", -3.9, -120_000, 0.1)

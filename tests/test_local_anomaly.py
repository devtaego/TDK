"""키바 자체 이상 변동 판정: 장 마감 뒤 종가로만, 시장 지수 등락을 빼고 (2026-12-08 결정)."""
import asyncio
import os
from datetime import date, datetime

os.environ.setdefault("DB_PATH", "test_air.db")

from app import briefing, clock  # noqa: E402
from app.analysis import anomaly  # noqa: E402
from app.schemas import IndexQuote  # noqa: E402
from app.services.market import MarketService, market  # noqa: E402
from tests.fixtures import install  # noqa: E402

DAYS = [f"202611{d:02d}" for d in range(2, 30)]  # 날짜 이름만 쓰므로 주말이 섞여도 상관없다


def _series(stock_moves, index_moves):
    s, i, sv, iv = [], {}, 100.0, 1000.0
    for d, a, b in zip(DAYS, stock_moves, index_moves):
        sv *= 1 + a / 100
        iv *= 1 + b / 100
        s.append((d, sv))
        i[d] = iv
    return s, i


def test_market_move_alone_is_not_an_anomaly():
    # 평소: 종목이 지수와 거의 같이 움직인다 (초과 등락 ±0.3%)
    idx = [1.0, -1.2, 0.8, -0.5, 1.5, -0.9, 0.4, -1.1, 0.7, 0.2] * 2
    stk = [m + (0.3 if k % 2 else -0.3) for k, m in enumerate(idx)]
    s, i = _series(stk, idx)
    crash = anomaly.detect_adjusted(s, i, -6.0, -5.8)       # 시장 −5.8% 날 −6.0%: 초과 −0.2%
    assert crash.adjusted and not crash.is_anomaly
    alone = anomaly.detect_adjusted(s, i, -4.0, 0.1)        # 시장은 그대로인데 혼자 −4%
    assert alone.is_anomaly and round(alone.excess, 1) == -4.1
    small = anomaly.detect_adjusted(s, i, -2.5, 0.5)        # 초과는 크지만 3% 미만
    assert not small.is_anomaly
    assert anomaly.detect_adjusted(s[:4], i, -4.0, 0.0) is None  # 표본 부족


def _patch(monkeypatch, mc="001"):
    install(monkeypatch)
    idx = [1.0, -1.2, 0.8, -0.5, 1.5, -0.9, 0.4, -1.1, 0.7, 0.2] * 2
    s, i = _series([m + (0.3 if k % 2 else -0.3) for k, m in enumerate(idx)], idx)

    async def market_code(code):
        return mc

    async def dated(code):
        return s + [("20261208", s[-1][1] * 1.07)]  # 오늘 행은 빼고 본다

    async def index_daily(m):
        return i

    async def index_for(code):
        return IndexQuote(name="코스피", value=2500, change_rate=6.5)  # 시장도 +6.5%
    for k, f in dict(market_code=market_code, dated_closes=dated, index_daily=index_daily, index_for=index_for).items():
        monkeypatch.setattr(market, k, f)
    monkeypatch.setattr(market, "local_anomaly", MarketService.local_anomaly.__get__(market))


def test_local_anomaly_uses_index_and_falls_back_without_it(monkeypatch):
    _patch(monkeypatch)
    a = asyncio.run(market.local_anomaly("000660", 6.8, [100.0] * 20, date(2026, 12, 8)))
    assert a.adjusted and not a.is_anomaly          # 시장이 6.5% 오른 날 6.8%: 시장 흐름
    _patch(monkeypatch, mc=None)                      # 시장 구분을 모르면 지수를 빼지 않은 규칙
    hist = [100 * (1.01 if k % 2 else 0.99) for k in range(20)]
    a = asyncio.run(market.local_anomaly("000660", 6.8, hist, date(2026, 12, 8)))
    assert not a.adjusted and a.is_anomaly


def test_briefing_says_market_removed_and_skips_intraday(monkeypatch):
    _patch(monkeypatch)

    async def index_for(code):
        return IndexQuote(name="코스피", value=2500, change_rate=0.2)  # 시장은 조용, 종목만 +6.8%
    monkeypatch.setattr(market, "index_for", index_for)
    b = asyncio.run(briefing.build_briefing("local-adj", "close", mark=False))
    a = next(i for i in b.items if i.kind == "anomaly")
    assert "시장 움직임을 빼고 봐도" in a.speech and "시장 지수 차감" in a.speech
    assert a.data["cause"] != "market"
    # 장중(10:30)에는 자체 판정을 하지 않는다
    monkeypatch.setattr(clock, "now_kst", lambda: datetime.combine(date.today(), datetime.min.time(), clock.KST)
                        .replace(hour=10, minute=30))
    if date.today().weekday() < 5:
        b = asyncio.run(briefing.build_briefing("local-adj2", "lunch", mark=False))
        assert not [i for i in b.items if i.kind == "anomaly"]
        assert not [x for x in asyncio.run(briefing.build_alerts("local-adj2", mark=False)) if x.kind == "anomaly"]

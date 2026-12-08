"""주간 자산 변화: 지난주 마지막 종가 → 이번 주 마지막 종가 (주 경계 기준, 미국 종목은 달러끼리)."""
import asyncio
import os
from datetime import date

os.environ.setdefault("DB_PATH", "test_air.db")

from app import briefing  # noqa: E402
from app.schemas import Holding  # noqa: E402
from app.services.market import market  # noqa: E402
from tests.fixtures import install  # noqa: E402

SAT = date(2026, 12, 12)
SER = [("20261203", 90.0), ("20261204", 100.0),  # 지난주 목·금
       ("20261207", 104.0), ("20261208", 103.0), ("20261211", 110.0)]  # 이번 주 (10일은 휴장 가정)


def test_week_change_uses_last_week_close_as_base():
    assert round(briefing.week_change(SER, SAT), 6) == 10.0
    assert round(briefing.week_change(SER, date(2026, 12, 8)), 6) == 3.0  # 화요일엔 화요일까지
    assert briefing.week_change(SER, date(2026, 12, 14)) is None          # 새 주 월요일 장 전: 이번 주 종가 없음
    assert briefing.week_change(SER[2:], SAT) is None                     # 지난주 종가가 없으면 만들지 않는다
    assert briefing.week_change([], SAT) is None


def test_weekly_item_uses_dated_closes_and_dollar_series(monkeypatch):
    install(monkeypatch)
    hs = [Holding(code="005930", name="삼성전자", qty=10, avg_price=60_000, price=66_000, change_rate=1.0),
          Holding(code="NVDA", name="엔비디아", qty=2, avg_price=180_000, price=200_000, change_rate=0.0),  # 원화 환산 현재가
          Holding(code="035420", name="NAVER", qty=1, avg_price=1, price=1, change_rate=0.0)]
    today = date.today()
    mon = date.fromordinal(today.toordinal() - today.weekday())
    last_fri = date.fromordinal(mon.toordinal() - 3).strftime("%Y%m%d")
    this = today.strftime("%Y%m%d") if today.weekday() < 5 else date.fromordinal(mon.toordinal() + 4).strftime("%Y%m%d")
    series = {"005930": [(last_fri, 60_000.0), (this, 66_000.0)],   # +10%
              "NVDA": [(last_fri, 150.0), (this, 135.0)],           # 달러 기준 -10%
              "035420": []}                                         # 시세 없음 → 빼고 말한다

    async def holdings():
        return hs

    async def dated(code):
        return series[code]
    monkeypatch.setattr(market, "holdings", holdings)
    monkeypatch.setattr(market, "dated_closes", dated)
    r = asyncio.run(briefing.build_briefing("weekly-test", "weekend"))
    w = next(i for i in r.items if i.kind == "weekly")
    assert w.data["rates"] == {"005930": 10.0, "NVDA": -10.0}
    # 삼성 660,000 × 0.1/1.1 = 60,000, 엔비디아 400,000 × (-0.1/0.9) = -44,444
    assert round(w.data["weekly_delta"]) == 60_000 - 44_444
    assert "삼성전자" in w.speech and "엔비디아" in w.speech
    assert "NAVER는 이번 주 시세를 받지 못해 빼고 계산했어요" in w.speech

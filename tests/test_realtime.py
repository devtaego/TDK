"""실시간 체결(키움 웹소켓 0B) 파싱과 장중 이상 변동 알림."""
import asyncio
import os

os.environ.setdefault("DB_PATH", "test_air.db")

from app.services.realtime import Realtime, intraday_alert, parse_real  # noqa: E402


def test_parse_real_0b():
    msg = {"trnm": "REAL", "data": [
        {"type": "0B", "name": "주식체결", "item": "005930", "values": {"10": "+72000", "11": "+800", "12": "+1.12", "20": "101530"}},
        {"type": "0B", "item": "000660_NX", "values": {"10": "-212000", "12": "-0.47", "20": "101531"}},
        {"type": "0D", "item": "005930", "values": {"41": "+72100"}},
    ]}
    ticks = parse_real(msg)
    assert ticks == [
        {"code": "005930", "price": 72000.0, "change_rate": 1.12, "time": "10:15:30"},
        {"code": "000660", "price": 212000.0, "change_rate": -0.47, "time": "10:15:31"},
    ]
    assert parse_real({"trnm": "PING"}) == []


def test_intraday_alert_threshold():
    assert intraday_alert("SK하이닉스", 6.8, 2.0) == ("SK하이닉스가 지금 6.8% 올랐어요. 평소 하루 변동폭의 약 3.4배로 크게 움직이고 있어요. "
                                                    "데이터팀 판정이 없는 종목이라 키바 자체 기준(최근 20일 변동폭)으로 본 거예요.")
    assert intraday_alert("삼성전자", -2.0, 0.5) is None  # 3% 미만
    assert intraday_alert("NAVER", 3.5, 2.0) is None  # 평소의 1.75배


def test_alert_once_per_direction_per_day():
    async def run():
        rt = Realtime()
        rt.names["000660"], rt.vol["000660"] = "SK하이닉스", 2.0
        q = rt.subscribe()
        for r in (1.0, 5.5, 6.0, -0.5):
            rt.on_tick({"code": "000660", "price": 200000, "change_rate": r, "time": ""})
        events = []
        while not q.empty():
            events.append(q.get_nowait())
        return events
    ev = asyncio.run(run())
    assert [e for e, _ in ev].count("quote") == 4
    alerts = [d for e, d in ev if e == "alert"]
    assert len(alerts) == 1 and alerts[0]["z"] == 2.8 and "5.5% 올랐어요" in alerts[0]["speech"]

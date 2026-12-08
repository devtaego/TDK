"""실시간 체결(키움 웹소켓 0B) 파싱과 장중 이상 변동 알림."""
import asyncio
import os

os.environ.setdefault("DB_PATH", "test_air.db")

from app.services.realtime import Realtime, parse_real  # noqa: E402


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


def test_no_local_intraday_alert():
    """데이터팀 장중 판정이 없는 종목은 장중 알림을 내지 않는다 (12-08: 자체 장중 판정 끔). 시세만 흘려보낸다."""
    async def run():
        rt = Realtime()
        rt.names["000660"] = "SK하이닉스"
        q = rt.subscribe()
        for r in (1.0, 5.5, 9.0, -6.0):
            rt.on_tick({"code": "000660", "price": 200000, "change_rate": r, "time": ""})
        events = []
        while not q.empty():
            events.append(q.get_nowait())
        return events
    ev = asyncio.run(run())
    assert [e for e, _ in ev] == ["quote"] * 4
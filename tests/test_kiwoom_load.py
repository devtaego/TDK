"""키움 요청 줄이기: 잔고 등락률은 30초 안에 받은 시세를 다시 쓰고, 오래 쓰는 값의 실패는 2분 캐시."""
import asyncio

from app.clients.kiwoom import KiwoomClient
from app.services.market import market


def test_balance_reuses_recent_quote(monkeypatch):
    calls = []

    async def fake_post(self, path, api_id, body):
        calls.append(api_id)
        if api_id == "kt00018":
            return {"acnt_evlt_remn_indv_tot": [{"stk_cd": "A005930", "stk_nm": "삼성전자", "rmnd_qty": "3", "pur_pric": "70000", "cur_prc": "71000"}]}
        return {"stk_nm": "삼성전자", "cur_prc": "71000", "flu_rt": "+1.00"}

    monkeypatch.setattr(KiwoomClient, "_post", fake_post)
    k = KiwoomClient.__new__(KiwoomClient)
    asyncio.run(k.stock_info("005930"))
    hs = asyncio.run(k.balance())
    assert calls == ["ka10001", "kt00018"]  # 잔고 때 ka10001을 다시 부르지 않음
    assert hs[0].change_rate == 1.0


def test_long_lived_failure_cached_longer():
    async def boom():
        raise RuntimeError("x")

    async def run():
        await market._cached("hist:TESTFAIL", 600, boom, [])
        await market._cached("quote:TESTFAIL", 10, boom, None)
    asyncio.run(run())
    d = market.cache._d
    assert d["hist:TESTFAIL"][0] - d["quote:TESTFAIL"][0] > 60  # 일봉 실패는 2분, 시세 실패는 10초
    market.cache.drop("hist:TESTFAIL")
    market.cache.drop("quote:TESTFAIL")


def test_cached_same_key_fetches_once():
    """같은 키를 동시에 찾으면 키움에는 한 번만 묻는다 (대기열이 꽉 차지 않게)."""
    calls = []

    async def real():
        calls.append(1)
        await asyncio.sleep(0.05)
        return [1]

    async def run():
        key = f"test:inflight:{id(calls)}"
        return await asyncio.gather(*[market._cached(key, 60, real, []) for _ in range(8)])

    res = asyncio.run(run())
    assert calls == [1] and all(r == [1] for r in res)

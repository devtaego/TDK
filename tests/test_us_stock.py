import asyncio

from app import chat
from app.services import market as market_mod
from app.services.market import market, IndexQuote


def test_resolve_us_by_korean_and_english_names():
    assert market.resolve_us("테슬라 가격 얼마야") == "TSLA"
    assert market.resolve_us("엔비디아 주가") == "NVDA"
    assert market.resolve_us("NVDA 시세") == "NVDA"
    assert market.resolve_us("삼성전자 시세") is None  # 국내 종목은 미국 매핑에 걸리지 않는다


def test_us_ticker_is_routed_like_domestic_stock(monkeypatch):
    from app.clients.kiwoom import KiwoomClient
    from app.services import market as m

    assert market.resolve_code("엔비디아") == "NVDA"  # 국내 종목과 같은 resolve_code 경로
    assert m.is_us("NVDA") and not m.is_us("005930")

    assert asyncio.run(market.disclosures(["NVDA"])) == []  # 미국 종목은 DART로 보내지 않는다

    async def fake_us_quote(self, code, exchange=None):
        return IndexQuote(name="엔비디아", value=137.05, change_rate=-1.27)

    monkeypatch.setattr(KiwoomClient, "us_quote", fake_us_quote)
    monkeypatch.setattr(market, "kiwoom", KiwoomClient("k", "s"))
    q = asyncio.run(market.quote("NVDA"))
    assert q.currency == "USD" and q.price == 137.05


def test_us_daily_closes_parses_result_list(monkeypatch):
    from app.clients.kiwoom import KiwoomClient

    rows = [{"dt": "20261205", "cur_prc": "137.00"}, {"dt": "20261204", "cur_prc": "135.50"},
            {"dt": "20261207", "cur_prc": "999"}]  # 오늘(12-07) 행은 제외

    async def fake_post(self, path, api_id, body):
        assert api_id == "usa06012" and path == "/api/us/chart" and body["stk_cd"] == "NVDA"
        return {"result_list": rows}

    monkeypatch.setattr(KiwoomClient, "_post", fake_post)
    monkeypatch.setattr("app.clients.kiwoom.date", _FakeDate)
    closes = asyncio.run(KiwoomClient("k", "s").us_daily_closes("NVDA", 20))
    assert closes == [135.5, 137.0]  # 오래된 것 → 최근


class _FakeDate:
    @staticmethod
    def today():
        import datetime as dt
        return dt.date(2026, 12, 7)


def test_price_text_reads_dollars():
    from app.speech import price_text
    assert price_text(410.08, "USD") == "410.08달러"
    assert price_text(212000, "KRW").endswith("원")


def test_rule_based_answers_us_stock_price(monkeypatch):
    async def fake_quote(ticker):
        return IndexQuote(name="테슬라", value=410.08, change_rate=-0.14)

    monkeypatch.setattr(market, "us_quote", fake_quote)
    monkeypatch.setattr(market, "quote", lambda code: _q(code, fake_quote))
    reply, tools = asyncio.run(chat.rule_based("테슬라 가격 얼마야", "normal"))
    assert "410.08달러" in reply
    assert tools == ["get_quote"]


async def _q(code, fq):
    from app.schemas import Quote
    iq = await fq(code)
    return Quote(code=code, name=iq.name, price=iq.value, change_rate=iq.change_rate, currency="USD")


def test_us_exchange_auto_detect(monkeypatch):
    import asyncio
    from app.clients.kiwoom import KiwoomClient, KiwoomError
    tried = []

    async def fake_post(self, path, api_id, body):
        tried.append(body["stex_tp"])
        if body["stex_tp"] != "NY":
            raise KiwoomError("[1903] 종목 없음")
        return {"stk_nm": "Coca-Cola", "cur_prc": "+61.20", "flu_rt": "+0.5"}

    monkeypatch.setattr(KiwoomClient, "_post", fake_post)
    k = KiwoomClient("k", "s")
    q = asyncio.run(k.us_quote("KO"))
    assert q.value == 61.2 and tried == ["ND", "NY"]
    asyncio.run(k.us_quote("KO"))
    assert tried == ["ND", "NY", "NY"]  # 찾은 거래소를 기억

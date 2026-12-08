import asyncio

from app import chat
from app.schemas import ChatRequest, Quote
from app.services.market import market


def test_resolve_us_by_korean_and_english_names():
    assert market.resolve_code("테슬라 가격 얼마야") == "TSLA"
    assert market.resolve_code("엔비디아 주가") == "NVDA"
    assert market.resolve_code("NVDA 시세") == "NVDA"
    assert market.resolve_code("삼성전자 시세") == "005930"  # 국내 종목은 미국 매핑에 걸리지 않는다


def test_us_ticker_is_routed_like_domestic_stock(monkeypatch):
    from app.clients.kiwoom import KiwoomClient
    from app.services import market as m

    assert market.resolve_code("엔비디아") == "NVDA"  # 국내 종목과 같은 resolve_code 경로
    assert m.is_us("NVDA") and not m.is_us("005930") and not m.is_us("0001A0")
    assert m._mentions("엔비디아, 신제품 발표", "NVDA", "NVDA") is True
    assert m._mentions("테슬라 신차 공개", "NVDA", "NVDA") is False

    assert asyncio.run(market.disclosures(["NVDA"])) == []  # 미국 종목은 DART로 보내지 않는다

    async def fake_us_quote(self, code):
        return Quote(code=code, name="엔비디아", price=137.05, change_rate=-1.27, currency="USD")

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
    async def fake_quote(code):
        return Quote(code=code, name="테슬라", price=410.08, change_rate=-0.14, currency="USD")

    async def no_holdings():
        return []

    monkeypatch.setattr(market, "quote", fake_quote)
    monkeypatch.setattr(market, "holdings", no_holdings)
    r = asyncio.run(chat.handle_chat(ChatRequest(message="테슬라 가격 얼마야")))
    assert "410.08달러" in r.reply
    assert r.tools_used == ["get_quote"]


def test_everyday_us_names():
    for text, code in (("스타벅스 얼마야", "SBUX"), ("유튜브 주가", "GOOGL"), ("비자 주가", "V"), ("tsmc 뉴스", "TSM"),
                       ("미국 소비자물가 발표 언제야", None), ("메타버스가 뭐야", None)):
        assert market.resolve_code(text) == code, text


def test_longer_domestic_name_beats_us_name(monkeypatch):
    monkeypatch.setattr(market, "names", lambda: {"인텔리안테크": "189300"})
    assert market.resolve_code("인텔리안테크 얼마야") == "189300"
    assert market.resolve_code("인텔 얼마야") == "INTC"


def test_us_stock_is_called_by_its_everyday_name(monkeypatch):
    from app.clients.kiwoom import KiwoomClient
    from app.services.market import MarketService

    async def us_quote(self, code):
        return Quote(code=code, name="나이키 B", price=34.2, change_rate=0.03, currency="USD")

    monkeypatch.setattr(KiwoomClient, "us_quote", us_quote)
    m = MarketService()
    m.kiwoom = KiwoomClient("k", "s")
    assert asyncio.run(m.quote("NKE")).name == "나이키"

from app.services import market as m

NAMES = {"삼성에스디에스": "018260", "LG화학": "051910", "삼성전자": "005930", "삼성SDI": "006400"}


def test_acronym_matches_spoken_form_both_ways():
    assert m._find("삼성sds얼마야", NAMES) == "018260"
    assert m._find("삼성에스디에스왜올랐어", NAMES) == "018260"
    assert m._find("엘지화학얼마", NAMES) == "051910"
    assert m._find("삼성에스디아이", NAMES) == "006400"


def test_preferred_stock_guard_kept():
    assert not m._find("삼성전자우", NAMES)


def test_fuzzy_listed_name():
    from app.services.market import _fuzzy
    names = {"제이콘텐트리": "036420", "한미사이언스": "008930", "삼성전자": "005930"}
    assert _fuzzy("제이컨텐츠리가격알려줘", names) == "036420"
    assert _fuzzy("한미싸이언스얼마", names) == "008930"
    assert _fuzzy("오늘날씨어때", names) is None
    assert _fuzzy("내수익률알려줘", names) is None


def test_old_names_and_fuzzy_resolve():
    from app.services.market import MarketService
    m = MarketService()
    assert m.resolve_code("제이콘텐트리 얼마야") == "036420"
    assert m.resolve_code("제이컨텐츠리 가격 알려 줘") == "036420"
    assert m.resolve_code("포스코 얼마야") == "005490"
    assert m.resolve_code("오늘 날씨 어때") is None


def test_prefix_before_fuzzy():
    from app.services import market as mk
    m = mk.MarketService()
    mk._listed, old = {"선바이오": "067370", "삼성바이오로직스": "207940", "콘텐트리중앙": "036420"}, mk._listed
    try:
        assert m.resolve_code("삼성바이오 얼마야") == "207940"
        assert m.resolve_code("콘텐트리 얼마야") == "036420"
    finally:
        mk._listed = old


def test_short_name_needs_boundary():
    from app.services import market as mk
    m = mk.MarketService()
    mk._listed, old = {"테스": "095610", "삼성전자": "005930"}, mk._listed
    try:
        assert m.resolve_code("아무말 테스트 문장입니다") is None
        assert m.resolve_code("테스 얼마야") == "095610"
        assert m.resolve_code("테스얼마야") == "095610"
        assert m.resolve_code("삼전 얼마야") == "005930"
    finally:
        mk._listed = old


def test_stocks_resolve_endpoint(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main as m
    from app.schemas import Quote

    async def fake_quote(code):
        return Quote(code=code, name="제이콘텐트리", price=15000, change_rate=1.2)

    monkeypatch.setattr(m.market, "quote", fake_quote)
    monkeypatch.setattr(m.settings, "api_token", "", raising=False)
    c = TestClient(m.app)
    j = c.get("/v1/stocks/resolve", params={"q": "제이콘텐트리 3주 사 줘"}).json()
    assert j.get("code") == "036420" and j.get("price") == 15000
    assert c.get("/v1/stocks/resolve", params={"q": "오늘 날씨 어때"}).json() == {}


def test_stock_info_prefers_consistent_price(monkeypatch):
    import asyncio
    from app.clients.kiwoom import KiwoomClient

    async def fake_post(self, path, api_id, body):
        return {"stk_nm": "삼성전자", "cur_prc": "186200", "base_pric": "186300", "pred_pre": "+700", "flu_rt": "+0.38"}

    monkeypatch.setattr(KiwoomClient, "_post", fake_post)
    k = KiwoomClient.__new__(KiwoomClient)
    q = asyncio.run(k.stock_info("005930"))
    assert q.price == 187000 and q.change_rate == 0.38


def test_stocks_resolve_order_words_and_spoken_abbreviation(monkeypatch):
    """12/9 21:55 '삼성SDS 3주 사줄래'에서 주문 화면이 안 열리던 문제: 키움 이름은 '삼성에스디에스'라 문장에 그대로 없고
    '사줄래'·'살래'가 주문 말 목록에 없었다. 영문 약자는 읽는 소리로 비교하고, 주문 말은 engine.js ORDV 와 맞춘다."""
    from fastapi.testclient import TestClient
    from app import main as m
    from app.schemas import Quote
    from app.services import market as mk

    async def fake_quote(code):
        return Quote(code=code, name="삼성에스디에스", price=150000, change_rate=0.5)

    monkeypatch.setattr(m.market, "quote", fake_quote)
    monkeypatch.setattr(m.settings, "api_token", "", raising=False)
    monkeypatch.setattr(mk, "_listed", {"삼성에스디에스": "018260", "삼성전자": "005930"})
    c = TestClient(m.app)
    for q in ("뭐 했어? 삼성SDS 3주 사줄래? 응", "삼성SDS 세 주 살래", "삼성SDS 세주 사줘", "삼성SDS 얼마야"):
        assert c.get("/v1/stocks/resolve", params={"q": q}).json().get("code") == "018260", q
    assert m.order_intent.wants_order("삼성SDS 세 주 살래") and not m.order_intent.wants_order("삼성SDS 얼마야")

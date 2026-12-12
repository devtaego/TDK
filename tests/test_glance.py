import asyncio

from app.analysis import glance
from app.services.market import market

KOSPI = [{"cur_prc": "+5294.72", "flu_rt": "+1.35", "rising": "708", "stdns": "22", "fall": "180"}]
THEMES = [{"thema_nm": "보안_인터넷", "stk_num": "4", "flu_rt": "+8.27", "main_stk": "윈스테크넷, 이스트소프트"},
          {"thema_nm": "합성수지", "stk_num": "6", "flu_rt": "+7.13", "main_stk": "LG화학, 롯데케미칼"}]
FLOW = [{"for_netslmt_stk_nm": "SK하이닉스", "for_netprps_stk_nm": "삼성전자우",
         "orgn_netslmt_stk_nm": "KODEX 코스닥150레버리지", "orgn_netprps_stk_nm": "KODEX 200선물인버스2X"},
        {"orgn_netslmt_stk_nm": "SK하이닉스", "orgn_netprps_stk_nm": "삼성에스디에스"}]


def G():
    return {"kospi": glance.breadth(KOSPI, "코스피"), "themes": glance.top_themes(THEMES), "flow": glance.flow_top(FLOW)}


def test_glance_parsing_filters_small_themes_and_etf():
    g = G()
    assert g["kospi"]["up"] == 708 and g["kospi"]["down"] == 180
    assert g["themes"][0]["name"] == "합성수지"  # 종목 4개짜리 테마는 뺌
    assert g["flow"]["orgn_buy"] == "삼성에스디에스"  # ETF는 건너뜀
    assert glance.spoken_name("삼성전자우") == "삼성전자 우선주" and glance.spoken_name("대우") == "대우"


def test_glance_speech_facts_only():
    normal = glance.glance_speech(G(), "normal", {"SK하이닉스"})
    assert "708개" in normal and "합성수지가 7.1%" in normal and "갖고 계신 SK하이닉스를" in normal
    easy = glance.glance_speech(G(), "easy")
    assert "%" not in easy and "훨씬 많았어요" in easy
    for bad in ("사세요", "추천", "오를 거"):
        assert bad not in normal + easy


def test_market_question_uses_glance(monkeypatch):
    from tests.fixtures import install
    from app.chat import rule_based
    install(monkeypatch)

    async def fake():
        return G()
    monkeypatch.setattr(market, "market_glance", fake)
    reply, tools = asyncio.run(rule_based("오늘 시장 어때", "normal"))
    assert tools == ["get_market_glance"] and "오른 종목이 708개" in reply


def test_stock_search_for_watchlist(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "dart_api_key", "")
    monkeypatch.setattr(settings, "krx_api_key", "")
    items = asyncio.run(market.search("엔비"))
    assert any(x["code"] == "NVDA" for x in items)
    items = asyncio.run(market.search("삼성"))
    assert items and all("삼성" in x["name"] or x["code"].isdigit() for x in items)

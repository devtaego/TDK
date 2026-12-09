import asyncio
from datetime import date

from app.clients import dart, fred
from app.config import settings
from app.schemas import NewsItem
from app.services.market import MarketService, _find


def test_preferred_share_is_not_mapped_to_common_stock():
    names = {"삼성전자": "005930"}
    assert _find("삼성전자우얼마야", names) is None  # 우선주는 보통주로 잘못 잡지 않는다
    assert _find("삼성전자얼마야", names) == "005930"


def test_longest_name_wins():
    names = {"카카오": "035720", "카카오뱅크": "323410"}  # 별칭 '카카오'가 '카카오뱅크'를 가로채지 않는다
    assert _find("카카오뱅크주가", names) == "323410"
    assert _find("카카오주가", names) == "035720"


def test_failed_lookup_is_cached_briefly():
    calls = []

    async def fail():
        calls.append(1)
        raise RuntimeError

    async def twice():
        m = MarketService()
        return [await m._cached("k", 300, fail, None) for _ in range(2)]

    assert asyncio.run(twice()) == [None, None] and len(calls) == 1


def test_same_disclosure_title_is_read_once(monkeypatch):
    async def filings(_key, _codes, _corp=None):
        return [NewsItem(code="005930", source="disclosure", title="소유상황보고서") for _ in range(3)]

    monkeypatch.setattr(settings, "dart_api_key", "k")
    monkeypatch.setattr(dart, "corp_codes", lambda _key: {})
    monkeypatch.setattr(dart, "recent_disclosures", filings)
    assert len(asyncio.run(MarketService().disclosures(["005930"]))) == 1


def test_fed_schedule_survives_fred_failure(monkeypatch):
    async def fail(_key):
        raise RuntimeError

    monkeypatch.setattr(settings, "fred_api_key", "k")
    monkeypatch.setattr(fred, "release_dates", fail)
    monkeypatch.setattr(fred, "FOMC_DECISIONS", [date.today()])
    assert len(asyncio.run(MarketService().schedule())) == 1

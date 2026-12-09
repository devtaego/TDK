"""briefing-legacy 에서 backend 구조로 옮긴 것 (2026-12-09)."""
import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime

from app.clients import dart, krx, news
from app.config import settings
from app.schemas import NewsItem, UserSettings
from app.services import market as market_module
from app.services.market import MarketService


def _article(title: str) -> NewsItem:
    when = format_datetime(datetime.now(timezone.utc) - timedelta(hours=1))
    return NewsItem(code="005930", source="news", title=title, published=when)


def test_english_articles_are_not_read(monkeypatch):
    async def found(*_a):
        return [_article("Samsung Electronics shares rise on HBM deal"), _article("삼성전자, HBM 공급 계약")]

    monkeypatch.setattr(settings, "naver_client_id", "id")
    monkeypatch.setattr(settings, "naver_client_secret", "secret")
    monkeypatch.setattr(news, "search_news", found)
    titles = [i.title for i in asyncio.run(MarketService().news("005930", "삼성전자"))]
    assert titles == ["삼성전자, HBM 공급 계약"]


def test_korean_title_with_english_terms_is_kept():
    assert market_module._korean("SK하이닉스, HBM4 양산 시작")
    assert not market_module._korean("SK Hynix starts HBM4 mass production")


def test_listed_names_are_saved_for_the_day_and_reused(monkeypatch):
    calls = []

    def listed(_key):
        calls.append(1)
        return {"삼성전자": "005930"}

    monkeypatch.setattr(settings, "dart_api_key", "k")
    monkeypatch.setattr(settings, "krx_api_key", "")
    monkeypatch.setattr(dart, "listed_names", listed)
    assert market_module._listed_names() == {"삼성전자": "005930"}
    saved = json.load(open(market_module.LISTED_CACHE, encoding="utf-8"))
    assert saved == {"day": date.today().isoformat(), "names": {"삼성전자": "005930"}}

    monkeypatch.setattr(market_module, "_listed", None)  # 서버를 다시 켠 것처럼
    assert market_module._listed_names() == {"삼성전자": "005930"} and len(calls) == 1


def test_yesterdays_listed_cache_is_not_used(monkeypatch):
    with open(market_module.LISTED_CACHE, "w", encoding="utf-8") as f:
        json.dump({"day": (date.today() - timedelta(days=1)).isoformat(), "names": {"옛이름": "000000"}}, f)
    monkeypatch.setattr(settings, "dart_api_key", "")  # .env 키로 실제 DART 를 부르지 않게
    monkeypatch.setattr(settings, "krx_api_key", "k")
    monkeypatch.setattr(krx, "latest_listed_names", lambda _key: {"새이름": "111111"})
    assert market_module._listed_names() == {"새이름": "111111"}


def test_screen_settings_are_kept():
    s = UserSettings.model_validate({"handsfree": False, "wake_word": True, "work_quiet": False,
                                     "work_hours": ["10:00", "19:00"]})
    assert (s.handsfree, s.wake_word, s.work_quiet, s.work_hours) == (False, True, False, ["10:00", "19:00"])
    assert UserSettings().work_hours == ["09:00", "18:00"]

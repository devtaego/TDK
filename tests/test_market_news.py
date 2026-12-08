import asyncio
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

from app.clients import news
from app.config import settings
from app.schemas import NewsItem
from app.services.market import MarketService, _is_recent, _mentions


def test_news_title_must_mention_stock_or_alias():
    assert _mentions("SK하이닉스, HBM 공급 소식에 강세", "000660", "SK하이닉스")
    assert _mentions("하이닉스 실적 개선 기대", "000660", "SK하이닉스")  # 별칭
    assert not _mentions("한국경제연구원, 내년 경제 성장 전망", "000660", "SK하이닉스")


def test_common_words_are_not_mistaken_for_us_companies():
    assert _mentions("메타, 새 AI 모델 공개", "META", "메타")
    assert not _mentions("메타빌드, 방위사업청 사업 수주", "META", "메타")
    assert _mentions("비자·마스터카드 수수료 합의", "V", "비자")
    assert not _mentions("美 비자발급 지연", "V", "비자")


def test_old_article_is_not_read():
    now = datetime.now(timezone.utc)
    assert _is_recent(format_datetime(now - timedelta(days=1)))
    assert not _is_recent(format_datetime(now - timedelta(days=8)))
    assert _is_recent("")


def test_us_news_is_searched_as_stock_news_without_forecasts(monkeypatch):
    seen = []

    async def search(_id, _secret, code, query, limit):
        seen.append((query, limit))
        return [NewsItem(code=code, source="news", title=t) for t in ("나이키 목표 주가 80달러", "나이키 매출 감소")]

    monkeypatch.setattr(settings, "naver_client_id", "i")
    monkeypatch.setattr(settings, "naver_client_secret", "s")
    monkeypatch.setattr(news, "search_news", search)
    assert [n.title for n in asyncio.run(MarketService().news("NKE", "나이키"))] == ["나이키 매출 감소"]
    assert seen == [("나이키 주가", 100)]

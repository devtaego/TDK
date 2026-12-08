import asyncio
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

from app.clients import news
from app.config import settings
from app.schemas import NewsItem
from app.services.market import MarketService, _is_recent, _mentions, _says_move


def test_news_title_must_mention_stock_or_alias():
    assert _mentions("SK하이닉스, HBM 공급 소식에 강세", "000660", "SK하이닉스")
    assert not _mentions("이마트24 우수업소 선정", "139480", "이마트")  # 다른 회사
    assert _mentions("삼성 전자 3분기 실적", "005930", "삼성전자")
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

    async def search(_id, _secret, code, query):
        seen.append(query)
        return [NewsItem(code=code, source="news", title=t) for t in ("나이키 목표 주가 80달러", "나이키 매출 감소")]

    monkeypatch.setattr(settings, "naver_client_id", "i")
    monkeypatch.setattr(settings, "naver_client_secret", "s")
    monkeypatch.setattr(news, "search_news", search)
    assert [n.title for n in asyncio.run(MarketService().news("NKE", "나이키"))] == ["나이키 매출 감소"]
    assert seen == ["나이키 주가"]


def test_title_must_say_this_stock_moved():
    up = lambda title, code, name: _says_move(title, code, name, True)
    assert up("이마트·경방 5%대 상승…잠자던 부동산 자산주 다시 움직이나", "139480", "이마트")
    assert up("[마감시황]코스닥 729.53 마감…에코프로비엠 11.83% 급등", "247540", "에코프로비엠")
    assert up("LG가 5% 상승", "003550", "LG")
    for title in ("공장 재가동 LG엔솔 7% 급등", "LG이노텍 급등", "LG전자 강세", "LG, 채용 확대…코스피 2% 상승", "LG 하락 딛고 상승"):
        assert not up(title, "003550", "LG"), title
    assert not up("삼전닉스 의존도 두 배↑", "005930", "삼성전자")

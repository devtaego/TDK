from app.services.market import _mentions


def test_news_title_must_mention_stock_or_alias():
    assert _mentions("SK하이닉스, HBM 공급 소식에 강세", "000660", "SK하이닉스")
    assert _mentions("하이닉스 실적 개선 기대", "000660", "SK하이닉스")  # 별칭
    assert not _mentions("한국경제연구원, 내년 경제 성장 전망", "000660", "SK하이닉스")

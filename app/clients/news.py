"""네이버 뉴스 검색 API."""
import html
import re

import httpx

from ..schemas import NewsItem

URL = "https://naverapihub.apigw.ntruss.com/search/v1/news"  # NAVER API HUB (NCP 키)
_TAG = re.compile(r"<[^>]+>")


# HTML 태그와 특수문자 제거
def _clean(s: str) -> str:
    return html.unescape(_TAG.sub("", s or "")).strip()


# 네이버 뉴스 검색 결과를 받음
async def search_news(client_id: str, client_secret: str, code: str, query: str) -> list[NewsItem]:
    async with httpx.AsyncClient(timeout=10) as http:
        r = await http.get(
            URL,
            # 본문에만 이름이 나오는 기사가 많아 한 번에 받을 수 있는 최대로 받는다
            params={"query": query, "display": 100, "sort": "date"},
            headers={"X-NCP-APIGW-API-KEY-ID": client_id, "X-NCP-APIGW-API-KEY": client_secret},
        )
        r.raise_for_status()
        items = r.json().get("items", [])
    return [
        NewsItem(
            code=code,
            source="news",
            title=_clean(i.get("title")),
            url=i.get("originallink") or i.get("link", ""),
            published=i.get("pubDate", ""),
        )
        for i in items
    ]

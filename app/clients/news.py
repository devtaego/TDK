"""네이버 뉴스 검색 API."""
import html
import re

import httpx

from ..schemas import NewsItem

URL = "https://naverapihub.apigw.ntruss.com/search/v1/news"  # NAVER API HUB (NCP 키)
_TAG = re.compile(r"<[^>]+>")


def _clean(s: str) -> str:
    return html.unescape(_TAG.sub("", s or "")).strip()


def _keys(name: str) -> list[str]:
    """제목에 이 중 하나라도 있어야 그 종목 기사로 본다. 'SK하이닉스' → ['sk하이닉스', '하이닉스']"""
    n = name.replace(" ", "").lower()
    keys = [n]
    for pre in ("sk", "lg", "kt", "cj", "gs", "hd", "ls"):
        if n.startswith(pre) and len(n) - len(pre) >= 3 and not n[len(pre)].isascii():
            keys.append(n[len(pre):])
    return keys


def _korean(title: str) -> bool:
    """영문 기사(같은 내용의 영어판)는 귀로 듣기 어려워 뺀다. 한글이 글자의 절반이 안 되면 영문으로 본다."""
    letters = [c for c in title if c.isalpha()]
    hangul = sum(1 for c in letters if "가" <= c <= "힣")
    return bool(letters) and hangul * 2 >= len(letters)


def relevant(title: str, name: str) -> bool:
    t = title.replace(" ", "").lower()
    return _korean(title) and any(k in t for k in _keys(name))


async def search_news(client_id: str, client_secret: str, code: str, name: str, limit: int = 5) -> list[NewsItem]:
    async with httpx.AsyncClient(timeout=10) as http:
        r = await http.get(
            URL,
            # 본문에만 종목이 스치듯 나온 기사(다른 종목 기사)가 섞여서, 넉넉히 받아 제목에 종목명이 있는 것만 쓴다
            params={"query": name, "display": max(limit * 4, 20), "sort": "date"},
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
            summary=_clean(i.get("description"))[:300],
        )
        for i in items
        if relevant(_clean(i.get("title")), name)
    ][:limit]

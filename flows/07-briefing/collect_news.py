"""뉴스 수집기 (흐름 7). 네이버 뉴스 검색 → air.source_documents + air.briefing_chunks (RAG 조각).

뉴스에서 사건을 뽑아 events 로 만드는 흐름(흐름 1)은 2026-12-07 에 없앴다. 이것은 그것과 다르다:
**기사 제목·요약을 그대로 RAG 조각으로만 넣는다.** 사건·숫자를 뽑지 않고, 브리핑 숫자의 근거로도 쓰지 않는다.
브리핑에서는 kind='doc'(source_kind='news', 잠정) 사실로 들어가고, 프롬프트가 "…라는 보도가 있었다" 로만 쓰게 한다.

무엇을 찾나
  - 종목: 보유·관심 종목(사용자 모두)의 이름. 제목에 종목명(또는 약칭)이 있는 한국어 기사만 (앱 news.relevant 와 같은 거름)
  - 시장: config.json 의 news_market_queries (예: 코스피, 뉴욕증시). 제목에 그 말이 있는 기사만
  - 최근 --hours 시간 (기본 36) 안에 나온 것만. 같은 기사(URL)는 한 번만, 여러 종목에 걸리면 종목을 합친다

키: 앱과 같은 네이버 키. 환경변수 NAVER_CLIENT_ID·NAVER_CLIENT_SECRET, 없으면 `shared/news/.env`.
  AIR_NAVER_API=ncp (기본, 앱과 같은 NAVER API HUB·NCP 키) | developers (developers.naver.com 키)
적재: AIR_BRIEFING_DATABASE_URL. VOYAGE_API_KEY 가 있으면 임베딩도 넣는다.

    python collect_news.py --names "삼성전자=005930,두산에너빌리티=034020" --out out\\news.json   # 받기만
    python collect_news.py --publish
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from air_briefing.slots import KST  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
ENDPOINTS = {
    "ncp": ("https://naverapihub.apigw.ntruss.com/search/v1/news", "X-NCP-APIGW-API-KEY-ID", "X-NCP-APIGW-API-KEY"),
    "developers": ("https://openapi.naver.com/v1/search/news.json", "X-Naver-Client-Id", "X-Naver-Client-Secret"),
}
_TAG = re.compile(r"<[^>]+>")


def clean(s: str) -> str:
    return html.unescape(_TAG.sub("", s or "")).strip()


def korean(title: str) -> bool:
    letters = [c for c in title if c.isalpha()]
    return bool(letters) and sum(1 for c in letters if "가" <= c <= "힣") * 2 >= len(letters)


def name_keys(name: str, aliases: list[str] | None = None) -> list[str]:
    """제목에 이 중 하나라도 있어야 그 종목 기사. 'SK하이닉스' → sk하이닉스·하이닉스 (앱 news._keys 와 같음) + 약칭."""
    n = name.replace(" ", "").lower()
    keys = [n]
    for pre in ("sk", "lg", "kt", "cj", "gs", "hd", "ls"):
        if n.startswith(pre) and len(n) - len(pre) >= 3 and not n[len(pre)].isascii():
            keys.append(n[len(pre):])
    keys += [a.replace(" ", "").lower() for a in (aliases or []) if len(a.replace(" ", "")) >= 2]
    return keys


def matches(title: str, keys: list[str]) -> bool:
    t = title.replace(" ", "").lower()
    return korean(title) and any(k in t for k in keys)


def parse_items(items: list[dict], keys: list[str], since: datetime) -> list[dict]:
    out = []
    for i in items:
        title = clean(i.get("title"))
        if not matches(title, keys):
            continue
        try:
            pub = parsedate_to_datetime(i.get("pubDate", "")).astimezone(KST)
        except (TypeError, ValueError):
            continue
        if pub <= since:
            continue
        url = i.get("originallink") or i.get("link") or ""
        if not url:
            continue
        out.append({"title": title, "description": clean(i.get("description")), "url": url,
                    "naver_link": i.get("link") or "", "published_at": pub,
                    "publisher": urllib.parse.urlparse(url).netloc.removeprefix("www.")})
    return out


def merge(found: list[tuple[dict, str | None, str]]) -> list[dict]:
    """(기사, instrument_id 또는 None, scope) → URL 별 하나. 종목은 합치고, 종목이 하나라도 있으면 scope=issuer."""
    by_url: dict[str, dict] = {}
    for art, iid, scope in found:
        a = by_url.setdefault(art["url"], {**art, "instrument_ids": [], "scope_kind": scope})
        if iid and iid not in a["instrument_ids"]:
            a["instrument_ids"].append(iid)
        if scope == "issuer":
            a["scope_kind"] = "issuer"
    return sorted(by_url.values(), key=lambda a: a["published_at"], reverse=True)


def load_keys() -> tuple[str, str]:
    env = {}
    path = Path(os.environ.get("AIR_NEWS_ENV", ROOT / "shared" / "news" / ".env"))
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    cid = os.environ.get("NAVER_CLIENT_ID") or env.get("NAVER_CLIENT_ID")
    sec = os.environ.get("NAVER_CLIENT_SECRET") or env.get("NAVER_CLIENT_SECRET")
    if not cid or not sec:
        raise SystemExit(f"네이버 키가 없습니다: {path} 에 NAVER_CLIENT_ID·NAVER_CLIENT_SECRET (앱 .env 와 같은 값)")
    return cid, sec


def search(query: str, keys: tuple[str, str], display: int = 40) -> list[dict]:
    url, h_id, h_secret = ENDPOINTS[os.environ.get("AIR_NAVER_API", "ncp")]
    q = urllib.parse.urlencode({"query": query, "display": display, "sort": "date"})
    req = urllib.request.Request(f"{url}?{q}", headers={h_id: keys[0], h_secret: keys[1]})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8")).get("items", [])


TARGETS_SQL = """
with latest as (
  select distinct on (user_id) snapshot_id from air.portfolio_snapshots order by user_id, as_of desc
), ids as (
  select p.instrument_id from latest join air.positions p using (snapshot_id)
   where p.instrument_id is not null and (p.quantity is null or p.quantity > 0)
  union select wi.instrument_id from air.watchlist_items wi
  union select i.instrument_id from air.user_settings us
    cross join lateral jsonb_array_elements_text(
      case when jsonb_typeof(us.data->'watchlist') = 'array' then us.data->'watchlist' else '[]'::jsonb end) s
    join air.instruments i on i.symbol = s and i.listing_venue = 'KRX' and i.active_to is null
)
select ids.instrument_id::text, i.symbol, pr.name_ko, coalesce(pr.aliases, '{}') as aliases
from ids join air.instruments i using (instrument_id)
left join air.instrument_profiles pr using (instrument_id)
"""

DOC_SQL = """
insert into air.source_documents (provider, source_kind, publisher, external_id, payload_hash, canonical_url, title,
  published_at, time_precision, source_timezone, observed_at)
values ('NAVER_NEWS', 'news', %(publisher)s, %(url)s, %(payload_hash)s, %(url)s, %(title)s, %(published_at)s,
  'second', 'Asia/Seoul', now())
on conflict (provider, external_id, payload_hash) do update set observed_at = air.source_documents.observed_at
returning document_id::text
"""

CHUNK_SQL = """
insert into air.briefing_chunks (document_id, chunk_no, source_kind, scope_kind, title, body, canonical_url,
  available_at, known_from, instrument_ids, content_hash, embedding, embed_model)
values (%(document_id)s, 0, 'news', %(scope_kind)s, %(title)s, %(body)s, %(url)s, %(published_at)s, now(),
  %(instrument_ids)s::uuid[], %(content_hash)s, %(embedding)s::extensions.vector, %(embed_model)s)
on conflict (content_hash) do update set
  instrument_ids = (select array(select distinct unnest(air.briefing_chunks.instrument_ids || excluded.instrument_ids)))
"""


def body_of(a: dict) -> str:
    return f"{a['title']} — {a['description']}".strip(" —")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="뉴스 수집 (네이버 검색 → RAG 조각)")
    ap.add_argument("--names", help="'이름=instrument_id 또는 코드' 를 쉼표로. 없으면 DB 의 보유·관심 종목")
    ap.add_argument("--hours", type=int, default=36)
    ap.add_argument("--out", help="받은 기사를 JSON 으로 남길 경로")
    ap.add_argument("--publish", action="store_true")
    args = ap.parse_args(argv)

    cfg = json.loads((Path(__file__).with_name("config.json")).read_text(encoding="utf-8"))
    now = datetime.now(KST)
    since = now - timedelta(hours=args.hours)
    conn = None
    if args.publish or not args.names:
        from air_briefing.repository import connect
        conn = connect()
    try:
        if args.names:
            targets = [{"instrument_id": None, "symbol": v.strip(), "name_ko": k.strip(), "aliases": []}
                       for k, _, v in (x.partition("=") for x in args.names.split(",") if x.strip())]
        else:
            with conn.cursor() as cur:
                cur.execute(TARGETS_SQL)
                targets = [r for r in cur.fetchall() if r["name_ko"]]
        keys = load_keys()
        found: list[tuple[dict, str | None, str]] = []
        for t in targets:
            arts = parse_items(search(t["name_ko"], keys), name_keys(t["name_ko"], t["aliases"]), since)
            found += [(a, t["instrument_id"], "issuer") for a in arts]
            print(f"  {t['name_ko']}({t['symbol']}): {len(arts)}건")
        for q in cfg.get("news_market_queries", []):
            arts = parse_items(search(q["query"], keys), q["title_keys"], since)
            found += [(a, None, "market") for a in arts[: q.get("limit", 10)]]
            print(f"  시장 '{q['query']}': {min(len(arts), q.get('limit', 10))}건")
        articles = merge(found)
        print(f"기사 {len(articles)}건 ({since:%m/%d %H:%M} 이후)")
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(json.dumps(articles, ensure_ascii=False, default=str, indent=1), encoding="utf-8")
        if not args.publish:
            return 0

        from air_briefing.llm import embedder_from_env
        embed = embedder_from_env()
        vecs = embed([body_of(a) for a in articles], "document") if (embed and articles) else None
        model = getattr(embed, "model", None) if vecs else None
        with conn.transaction(), conn.cursor() as cur:
            for n, a in enumerate(articles):
                payload = hashlib.sha256(f"{a['title']}|{a['description']}".encode()).hexdigest()
                cur.execute(DOC_SQL, {**a, "payload_hash": payload})
                doc_id = cur.fetchone()["document_id"]
                cur.execute(CHUNK_SQL, {**a, "document_id": doc_id, "body": body_of(a),
                                        "content_hash": hashlib.sha256(f"news:{a['url']}".encode()).hexdigest(),
                                        "embedding": None if not vecs else "[" + ",".join(f"{x:.7f}" for x in vecs[n]) + "]",
                                        "embed_model": model})
        print("적재 완료")
        return 0
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())

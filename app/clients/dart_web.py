"""DART 웹 '최근공시' 목록에서 공시 게시 시각(분 단위)을 받는다.

OpenDART list.json 은 접수일만 준다. 데이터팀은 공시 시각의 정본을 DART 웹 목록으로 정했다
(data_analysis shared/disclosure/collect_dart_web_time.py, 2026-12-07). 요청·파싱은 그 파일을 옮겼다.

  - 시각은 접수 시각이 아니라 **목록에 게시된 시각**이다. 전날 저녁 접수분이 다음 날 07:30 에 올라온다
  - 접수번호(rcept_no)로 OpenDART 결과에 붙인다. 못 찾으면 시각을 지어내지 않는다 ("시각 미상")
  - 쉬지 않고 보내면 DART 가 302 와 빈 본문을 준다 → 쪽 사이에 쉬고, 막히면 거기서 멈춘다 (받은 만큼만 쓴다)
  - 회사 고유번호(textCrpCik)를 주면 그 회사 목록만 온다 (2026-12-08 사용자 PC 에서 확인: 삼성전자 12/04 → 2건,
    전체 764건). 앱은 내 종목만 필요하므로 회사별 한 번씩만 부른다
데이터팀은 이 시각을 로컬 DuckDB 에 쌓고 Supabase 에는 아직 올리지 않는다. 올라오면 이 파일 대신 그것을 읽는다.
"""
from __future__ import annotations

import asyncio
import html
import logging
import math
import re
from datetime import date, datetime, time

import httpx

log = logging.getLogger("air.dart_web")

URL = "https://dart.fss.or.kr/dsac001/search.ax"
REFERER = "https://dart.fss.or.kr/dsac001/mainAll.do"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
PAGE_SIZE = 100
MAX_PAGES = 30
PAUSE = 0.6  # 쪽 사이 쉬는 시간(초)

TOTAL_RE = re.compile(r'id="txtCB">\s*([\d,]+)\s*<')
SHOWN_DAY_RE = re.compile(r"\((\d{4})년\s*(\d{2})월\s*(\d{2})일\)")
TR_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
TD_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
TIME_RE = re.compile(r"^\s*(\d{2}):(\d{2})\s*$")
RCP_RE = re.compile(r'id="r_(\d{14})"')
TAG_RE = re.compile(r"<[^>]+>")


class Throttled(RuntimeError):
    pass


def _text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(TAG_RE.sub(" ", s))).strip()


def parse_page(body: str, day: date) -> tuple[int, dict[str, datetime]]:
    """(화면의 전체 건수, {접수번호: 게시 시각}). 다른 날짜 화면이면 ValueError."""
    m = TOTAL_RE.search(body)
    if not m:
        raise Throttled(f"전체 건수 표시 없음 ({len(body)}바이트)")
    total = int(m.group(1).replace(",", ""))
    sd = SHOWN_DAY_RE.search(body)
    if sd and date(*map(int, sd.groups())) != day:
        raise ValueError(f"요청 {day} / 응답 {sd.group(0)} — 날짜가 다르다")
    out: dict[str, datetime] = {}
    for tr in TR_RE.findall(body):
        rm = RCP_RE.search(tr)
        if not rm:
            continue
        tds = TD_RE.findall(tr)
        tm = TIME_RE.match(_text(tds[0])) if tds else None
        if not tm:
            continue
        out.setdefault(rm.group(1), datetime.combine(day, time(int(tm.group(1)), int(tm.group(2)))))
    return total, out


async def _page(http: httpx.AsyncClient, day: date, page: int, corp_code: str = "") -> str:
    r = await http.post(URL, data={
        "currentPage": page, "maxResults": PAGE_SIZE, "maxLinks": 10, "sort": "", "series": "",
        "pageGrouping": "A", "mdayCnt": 0, "selectDate": day.strftime("%Y.%m.%d"), "textCrpCik": corp_code,
    }, headers={"Referer": REFERER, "User-Agent": UA,
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"})
    if r.status_code in (302, 403, 429, 503):
        raise Throttled(f"HTTP {r.status_code}")
    r.raise_for_status()
    return r.text


async def posted_times(day: date, corp_code: str = "") -> dict[str, datetime]:
    """그 날짜 목록의 {접수번호: 게시 시각 (KST, 시간대 없음)}. corp_code 를 주면 그 회사만.
    막히면 받은 쪽까지만 돌려준다."""
    out: dict[str, datetime] = {}
    async with httpx.AsyncClient(timeout=20, follow_redirects=False) as http:
        try:
            total, first = parse_page(await _page(http, day, 1, corp_code), day)
        except (Throttled, httpx.HTTPError, ValueError) as e:
            log.warning("DART 웹 %s 1쪽 실패: %s", day, e)
            return out
        out.update(first)
        for p in range(2, min(MAX_PAGES, max(1, math.ceil(total / PAGE_SIZE))) + 1):
            await asyncio.sleep(PAUSE)
            try:
                _, more = parse_page(await _page(http, day, p, corp_code), day)
            except (Throttled, httpx.HTTPError, ValueError) as e:
                log.warning("DART 웹 %s %d쪽에서 멈춤: %s", day, p, e)
                break
            out.update(more)
    return out


def rcept_no(url: str) -> str | None:
    m = re.search(r"rcpNo=(\d{14})", url or "")
    return m.group(1) if m else None

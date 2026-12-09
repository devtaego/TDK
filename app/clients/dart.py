import re
"""OpenDART 공시 검색 (list.json).

최근 공시는 종목코드→고유번호(corp_code) 표가 있으면 회사별로 조회한다 (backend 브랜치에서 옮김, 2026-12-09).
표에 없는 종목만 날짜 범위의 전체 공시를 받아 stock_code 로 거른다.
"""
import asyncio
import io
import logging
import threading
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, timedelta

import httpx

from ..market_calendar import prev_trading_day
from ..schemas import NewsItem

log = logging.getLogger("air.dart")

URL = "https://opendart.fss.or.kr/api/list.json"
CORP_URL = "https://opendart.fss.or.kr/api/corpCode.xml"


_corp_xml: dict = {}
_corp_lock = threading.Lock()


def _corp_root(api_key: str):
    """corpCode.xml(약 3초)을 프로세스당 한 번만 받아 종목 목록과 고유번호 표가 같이 쓴다. 동시에 부르면 먼저 받는 쪽을 기다린다."""
    with _corp_lock:
        if api_key not in _corp_xml:
            r = httpx.get(CORP_URL, params={"crtfc_key": api_key}, timeout=60)
            r.raise_for_status()
            z = zipfile.ZipFile(io.BytesIO(r.content))
            _corp_xml[api_key] = ET.fromstring(z.read(z.namelist()[0]))
        return _corp_xml[api_key]


def corp_codes(api_key: str) -> dict[str, str]:
    """종목코드 → DART 고유번호(corp_code). 회사별로 3개월 넘게 조회하려면 필요하다."""
    root = _corp_root(api_key)
    return {(row.findtext("stock_code") or "").strip(): (row.findtext("corp_code") or "").strip()
            for row in root.findall("list") if (row.findtext("stock_code") or "").strip()}


async def company_disclosures(api_key: str, corp_code: str, years: int = 3) -> list[tuple[str, str]]:
    """한 회사의 최근 N년 정기·주요 공시 [(접수일 YYYYMMDD, 제목)]. 과거 비슷한 공시 찾기용."""
    end = date.today()
    begin = end - timedelta(days=365 * years)
    out: list[tuple[str, str]] = []
    async with httpx.AsyncClient(timeout=15) as http:
        for page in range(1, 11):
            r = await http.get(URL, params={
                "crtfc_key": api_key, "corp_code": corp_code,
                "bgn_de": begin.strftime("%Y%m%d"), "end_de": end.strftime("%Y%m%d"),
                "page_no": page, "page_count": 100,
            })
            r.raise_for_status()
            data = r.json()
            if data.get("status") != "000":
                break
            out += [(i.get("rcept_dt", ""), i.get("report_nm", "").strip()) for i in data.get("list", [])]
            if page >= int(data.get("total_page", 1)):
                break
    return out


def listed_names(api_key: str) -> dict[str, str]:
    """상장사 회사명→종목코드 (전체 법인 중 종목코드가 있는 것만)."""
    root = _corp_root(api_key)
    out = {}
    for row in root.findall("list"):
        code = (row.findtext("stock_code") or "").strip()
        if code:
            out[(row.findtext("corp_name") or "").strip()] = code
    return out


def eng_norm(n: str) -> str:
    """영문 회사명 비교용: 소문자·영숫자만, 'co., ltd.'·'corp'·'inc' 같은 꼬리는 뺌."""
    t = re.sub(r"[^a-z0-9]", "", (n or "").lower())
    for tail in ("coltd", "corporation", "corp", "inc", "ltd", "co"):
        if t.endswith(tail) and len(t) > len(tail) + 3:
            t = t[: -len(tail)]
    return t


def listed_eng(api_key: str) -> dict[str, str]:
    """상장사 영문명(정리한 것)→종목코드. 받아쓰기가 종목명을 영어로 적은 경우(Contentree → 콘텐트리중앙)에 씀."""
    root = _corp_root(api_key)
    out = {}
    for row in root.findall("list"):
        code = (row.findtext("stock_code") or "").strip()
        e = eng_norm(row.findtext("corp_eng_name") or "")
        if code and len(e) >= 4:
            out.setdefault(e, code)
    return out


async def recent_disclosures(api_key: str, codes: list[str], corp_codes: dict[str, str] | None = None) -> list[NewsItem]:
    """오늘과 바로 전 거래일부터의 공시, 최근 것부터. 일요일·월요일·연휴 다음 날에도 직전 거래일 공시를 놓치지 않는다
    (휴장일 달력 market_calendar: 주말·공휴일·연말 휴장).
    corp_codes(종목코드→고유번호)에 있는 종목은 회사별로 받고, 없는 종목만 전체 목록에서 거른다."""
    end = date.today()
    begin = prev_trading_day(end)
    wanted = set(codes)
    corp_codes = corp_codes or {}
    by_corp = sorted({corp_codes[c] for c in codes if corp_codes.get(c)})
    rest = [c for c in codes if not corp_codes.get(c)]
    sem = asyncio.Semaphore(4)  # OpenDART 에 한꺼번에 몰리지 않게

    async def pages(http: httpx.AsyncClient, extra: dict, max_pages: int, keep: set[str]) -> list[NewsItem]:
        """한 조회의 모든 쪽 중 keep 종목 공시. DART 는 최근 접수부터 준다."""
        got: list[NewsItem] = []
        for page in range(1, max_pages + 1):
            async with sem:
                r = await http.get(URL, params={
                    "crtfc_key": api_key, "bgn_de": begin.strftime("%Y%m%d"), "end_de": end.strftime("%Y%m%d"),
                    "page_no": page, "page_count": 100, **extra,
                })
            r.raise_for_status()
            data = r.json()
            if data.get("status") != "000":  # 013 = 데이터 없음
                return got
            for item in data.get("list", []):
                if item.get("stock_code") in keep:
                    got.append(NewsItem(
                        code=item["stock_code"], source="disclosure", title=item.get("report_nm", "").strip(),
                        url=f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={item.get('rcept_no')}",
                        published=item.get("rcept_dt", ""),
                    ))
            if page >= int(data.get("total_page", 1)):
                return got
        if not extra:
            log.warning("DART 전체 공시 목록이 %d쪽에서 잘렸다. 고유번호 없는 종목 %s 의 공시가 빠질 수 있다", max_pages, rest)
        return got

    async with httpx.AsyncClient(timeout=10) as http:
        jobs = [pages(http, {"corp_code": corp}, 3, wanted) for corp in by_corp]
        if rest:
            jobs.append(pages(http, {}, 50, set(rest)))  # 최대 5,000건. 보통 total_page 에서 먼저 멈춘다
        found = await asyncio.gather(*jobs)
    return [i for got in found for i in got]

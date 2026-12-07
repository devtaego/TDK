"""OpenDART 공시 검색 (list.json).

종목코드→고유번호(corp_code) 변환표로 **종목별로** 조회한다. 변환표가 없을 때만 날짜 범위의
전체 공시를 받아 stock_code 로 거르는데, 이 방식은 쪽 상한에서 잘려 공시가 빠질 수 있다.
"""
import asyncio
import io
import logging
import threading
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, timedelta

import httpx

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


async def recent_disclosures(api_key: str, codes: list[str], days: int = 1,
                             corp_codes: dict[str, str] | None = None) -> list[NewsItem]:
    """최근 days일(오늘 포함) 공시. corp_codes(종목코드→DART 고유번호)를 주면 **종목별로** 조회한다.

    전 종목 목록을 받아 거르면 하루 공시가 약 1,000건(데이터팀 dart_all: 5년 123만 건)이라
    쪽 상한(5쪽 × 100건)에서 잘려 내 종목 공시가 빠진다. 고유번호를 모르는 종목만 전체 목록으로 대신한다.
    """
    end = date.today()
    begin = end - timedelta(days=days)
    wanted = set(codes)
    corp_codes = corp_codes or {}
    by_corp = {c: corp_codes[c] for c in codes if c in corp_codes}
    rest = [c for c in codes if c not in by_corp]
    out: list[NewsItem] = []
    sem = asyncio.Semaphore(4)

    async def pages(http: httpx.AsyncClient, extra: dict, max_pages: int) -> None:
        for page in range(1, max_pages + 1):
            async with sem:
                r = await http.get(URL, params={
                    "crtfc_key": api_key, "bgn_de": begin.strftime("%Y%m%d"), "end_de": end.strftime("%Y%m%d"),
                    "page_no": page, "page_count": 100, **extra,
                })
            r.raise_for_status()
            data = r.json()
            if data.get("status") != "000":  # 013 = 데이터 없음
                return
            for item in data.get("list", []):
                if item.get("stock_code") in wanted:
                    out.append(NewsItem(
                        code=item["stock_code"], source="disclosure", title=item.get("report_nm", "").strip(),
                        url=f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={item.get('rcept_no')}",
                        published=item.get("rcept_dt", ""),
                    ))
            if page >= int(data.get("total_page", 1)):
                return
            if extra == {} and page == max_pages:
                log.warning("DART 전체 공시 목록이 %d쪽에서 잘렸다 — 고유번호 없는 종목 %s 의 공시가 빠질 수 있다",
                            max_pages, rest)

    async with httpx.AsyncClient(timeout=10) as http:
        jobs = [pages(http, {"corp_code": corp}, 3) for corp in by_corp.values()]
        if rest:
            jobs.append(pages(http, {}, 5))
        await asyncio.gather(*jobs)
    seen: set[str] = set()
    uniq = []
    for i in out:
        if i.url not in seen:
            seen.add(i.url)
            uniq.append(i)
    return sorted(uniq, key=lambda i: i.url, reverse=True)  # 접수번호 내림차순 = 최근 것부터

import re
"""OpenDART 공시 검색 (list.json).

corp_code 없이 날짜 범위로 전체 공시를 받은 뒤, 응답의 stock_code로 내 종목만 거른다.
(종목코드→corp_code 변환표를 받지 않아도 되는 간단한 방식)
"""
import io
import threading
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, timedelta

import httpx

from ..schemas import NewsItem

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


async def recent_disclosures(api_key: str, codes: list[str], days: int = 1) -> list[NewsItem]:
    end = date.today()
    begin = end - timedelta(days=days)
    wanted = set(codes)
    out: list[NewsItem] = []
    async with httpx.AsyncClient(timeout=10) as http:
        for page in range(1, 6):  # 하루 공시가 많아도 최대 500건까지만
            r = await http.get(
                URL,
                params={
                    "crtfc_key": api_key,
                    "bgn_de": begin.strftime("%Y%m%d"),
                    "end_de": end.strftime("%Y%m%d"),
                    "page_no": page,
                    "page_count": 100,
                },
            )
            r.raise_for_status()
            data = r.json()
            if data.get("status") != "000":  # 013 = 데이터 없음
                break
            for item in data.get("list", []):
                if item.get("stock_code") in wanted:
                    out.append(
                        NewsItem(
                            code=item["stock_code"],
                            source="disclosure",
                            title=item.get("report_nm", "").strip(),
                            url=f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={item.get('rcept_no')}",
                            published=item.get("rcept_dt", ""),
                        )
                    )
            if page >= int(data.get("total_page", 1)):
                break
    return out

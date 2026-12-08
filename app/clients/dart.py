"""OpenDART 공시 검색 (list.json).

corp_code 없이 날짜 범위로 전체 공시를 받은 뒤, 응답의 stock_code로 내 종목만 거른다.
(종목코드→corp_code 변환표를 받지 않아도 되는 간단한 방식)
"""
import io
import threading
import xml.etree.ElementTree as ET
import zipfile
from datetime import date

import httpx

from ..market_calendar import prev_trading_day
from ..schemas import NewsItem

URL = "https://opendart.fss.or.kr/api/list.json"
CORP_URL = "https://opendart.fss.or.kr/api/corpCode.xml"


_corp_xml: dict = {}
_corp_lock = threading.Lock()


# corpCode.xml 을 프로세스당 한 번만 받아 상장사 목록과 고유번호 표가 같이 쓴다
def _corp_root(api_key: str):
    with _corp_lock:
        if api_key not in _corp_xml:
            r = httpx.get(CORP_URL, params={"crtfc_key": api_key}, timeout=60)
            r.raise_for_status()
            z = zipfile.ZipFile(io.BytesIO(r.content))
            _corp_xml[api_key] = ET.fromstring(z.read(z.namelist()[0]))
        return _corp_xml[api_key]


# 종목코드 → DART 고유번호(corp_code). 공시 게시 시각(DART 웹 목록)을 회사별로 받을 때 쓴다
def corp_codes(api_key: str) -> dict[str, str]:
    root = _corp_root(api_key)
    return {(row.findtext("stock_code") or "").strip(): (row.findtext("corp_code") or "").strip()
            for row in root.findall("list") if (row.findtext("stock_code") or "").strip()}


# DART 상장사 목록(종목명→코드)을 받음
def listed_names(api_key: str) -> dict[str, str]:
    """상장사 회사명→종목코드 (전체 법인 중 종목코드가 있는 것만)."""
    root = _corp_root(api_key)
    out = {}
    for row in root.findall("list"):
        code = (row.findtext("stock_code") or "").strip()
        if code:
            out[(row.findtext("corp_name") or "").strip()] = code
    return out


# 최근 공시를 종목 코드 기준으로 가져옴
async def recent_disclosures(api_key: str, codes: list[str]) -> list[NewsItem]:
    """오늘과 바로 전 거래일부터의 공시. 일요일·월요일·연휴 다음 날에도 직전 거래일 공시를 놓치지 않는다
    (휴장일 달력 market_calendar: 주말·공휴일·연말 휴장)."""
    end = date.today()
    begin = prev_trading_day(end)
    wanted = set(codes)
    out: list[NewsItem] = []
    async with httpx.AsyncClient(timeout=10) as http:
        for page in range(1, 51):  # 보통 total_page에서 먼저 멈춘다. 최대 5,000건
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

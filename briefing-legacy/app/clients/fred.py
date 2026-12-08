"""FRED(세인트루이스 연준): 미국 지수 종가와 경제지표 발표 일정. 연준 금리 결정일도 여기 둔다.

backend 브랜치 app/clients/fred.py 와 같은 파일 (2026-12-09 합침: briefing 의 index_fred.py + calendar.py).
backend 와 다른 점은 아래 '브리핑 추가분' 뿐이다.

지수: 키움 REST에는 해외 지수 TR이 확인되지 않아서 FRED 일간 종가를 쓴다.
      며칠 늦거나 지수마다 날짜가 다를 수 있어서 as_of에 기준 날짜를 담는다.
일정: sort_order=desc로 받으면 미래 날짜가 먼저 오고, include_release_dates_with_no_data=true여야 미래 일정이 포함된다.
"""
from datetime import date

import httpx

from ..schemas import IndexQuote

URL = "https://api.stlouisfed.org/fred"
# (음성에 읽을 이름, FRED 시리즈 ID)
SERIES = [("나스닥 종합", "NASDAQCOM"), ("나스닥100", "NASDAQ100"), ("S&P500", "SP500"), ("다우", "DJIA")]
# FRED release_id → 음성에 읽을 이름 (50 = Employment Situation, 10 = Consumer Price Index: 실제 응답으로 확인함)
WATCH = {50: "미국 고용보고서 발표", 10: "미국 소비자물가 발표"}
# 연준 금리 결정 발표일 (회의 마지막 날). 연준 공식 일정표(federalreserve.gov/monetarypolicy/fomccalendars.htm)에서 옮김.
# 2027년은 원문에 발표일이 없어서 회의 마지막 날로 가정 (잠정 일정: 연준이 전 회의에서 확정)
FOMC_DECISIONS = [
    date(2026, 1, 28), date(2026, 3, 18), date(2026, 4, 29), date(2026, 6, 17),
    date(2026, 7, 29), date(2026, 9, 16), date(2026, 10, 28), date(2026, 12, 9),
    date(2027, 1, 27), date(2027, 3, 17), date(2027, 4, 28), date(2027, 6, 9),
    date(2027, 7, 28), date(2027, 9, 15), date(2027, 10, 27), date(2027, 11, 17),
]

# ----- 브리핑 추가분 -----
# 브리핑 '미국 증시' 는 나스닥만 FRED 실지수 종가로, S&P500·다우는 추종 ETF(SPY·DIA) 시세로 말한다
# (market._us_indices). FRED 의 S&P500·다우는 하루 늦은 종가라 ETF 의 오늘 방향과 섞지 않는다
NASDAQ_SERIES = SERIES[:2]
# 원·달러 환율 대체값: 1달러당 원화, 전 영업일 기준 (주 1회 공표라 며칠 늦다). 정본은 팀 DB 의 ECOS 종가
FX_SERIES = ("원·달러 환율", "DEXKOUS")


# FRED 관측치에서 최신 종가와 등락률 계산
def parse_latest(name: str, observations: list[dict]) -> IndexQuote:
    """최신 두 관측치로 종가와 전일 대비 등락률을 만든다. '.'(휴장·결측)은 건너뛴다.
    as_of 에 최신 관측일, prev 에 직전 값 (브리핑이 '밤사이' 값인지·금리 bp 변화를 볼 때 쓴다)."""
    obs = [o for o in observations if o.get("value") not in (None, ".")]
    if len(obs) < 2:
        raise ValueError(f"{name}: 관측치가 부족합니다")
    last, prev = float(obs[0]["value"]), float(obs[1]["value"])  # sort_order=desc 이므로 첫 값이 최신
    return IndexQuote(name=name, value=last, change_rate=(last / prev - 1) * 100, as_of=obs[0].get("date"), prev=prev)


# FRED에서 지수 종가를 받아 IndexQuote로 만듦
async def fetch_index(name: str, series_id: str, api_key: str) -> IndexQuote:
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(URL + "/series/observations", params={
            "series_id": series_id, "api_key": api_key, "file_type": "json", "sort_order": "desc", "limit": 10})
    r.raise_for_status()
    return parse_latest(name, r.json().get("observations", []))


# FRED에서 발표 일정을 가져옴
async def release_dates(api_key: str) -> list[tuple[date, str]]:
    params = {
        "api_key": api_key, "file_type": "json", "sort_order": "desc", "limit": 1000,
        "include_release_dates_with_no_data": "true",
    }
    async with httpx.AsyncClient(timeout=10) as http:
        r = await http.get(URL + "/releases/dates", params=params)
        r.raise_for_status()
    out = []
    for item in r.json().get("release_dates", []):
        if item.get("release_id") in WATCH:
            out.append((date.fromisoformat(item["date"]), WATCH[item["release_id"]]))
    return out

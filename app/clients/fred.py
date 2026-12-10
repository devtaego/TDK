"""FRED(세인트루이스 연준): 미국 지수 종가와 경제지표 발표 일정. 연준 금리 결정일도 여기 둔다.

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
# 연준 금리 결정 발표일 (회의 둘째 날). 연준 공식 일정표(federalreserve.gov/monetarypolicy/fomccalendars.htm)에서 옮김.
# 2027년 이후는 2026-11-12 수정 발표(monetary20261112a) 기준. 2027-10-26~27 회의는 통화정책 전략만 논의하고
# 금리 결정을 하지 않아 뺐다. 잠정 일정이라 연준이 바로 앞 회의에서 확정한다 (바뀌면 여기를 고친다)
FOMC_DECISIONS = [
    date(2026, 1, 28), date(2026, 3, 18), date(2026, 4, 29), date(2026, 6, 17),
    date(2026, 7, 29), date(2026, 9, 16), date(2026, 10, 28), date(2026, 12, 9),
    date(2027, 1, 27), date(2027, 3, 17), date(2027, 4, 28), date(2027, 6, 9),
    date(2027, 7, 28), date(2027, 9, 15), date(2027, 11, 17),
    date(2028, 1, 26),
]


Z_WINDOW = 60  # 평소 변동폭을 재는 등락 개수 (12-10 측정과 같은 창)
Z_MIN = 20  # 이보다 적으면 평소 변동폭을 말하지 않는다
FETCH = Z_WINDOW + 15  # 휴장('.') 몫을 더해 받는다


# FRED 관측치에서 최신 종가와 등락률, 평소 대비 크기 계산
def parse_latest(name: str, observations: list[dict]) -> IndexQuote:
    """최신 두 관측치로 종가와 전일 대비 등락률을 만든다. '.'(휴장·결측)은 건너뛴다.
    z = 오늘 등락 ÷ 그 앞 최대 60개 등락의 표준편차. 등락이 Z_MIN 개보다 적으면 None."""
    obs = [o for o in observations if o.get("value") not in (None, ".")]
    if len(obs) < 2:
        raise ValueError(f"{name}: 관측치가 부족합니다")
    vals = [float(o["value"]) for o in obs]  # sort_order=desc 이므로 첫 값이 최신
    rets = [vals[i] / vals[i + 1] - 1 for i in range(len(vals) - 1)]
    past = rets[1:Z_WINDOW + 1]
    z = None
    if len(past) >= Z_MIN:
        m = sum(past) / len(past)
        sd = (sum((r - m) ** 2 for r in past) / (len(past) - 1)) ** 0.5
        z = round(rets[0] / sd, 2) if sd > 0 else None
    return IndexQuote(name=name, value=vals[0], change_rate=rets[0] * 100, as_of=obs[0]["date"], z=z)


# FRED에서 지수 종가를 받아 IndexQuote로 만듦
async def fetch_index(name: str, series_id: str, api_key: str) -> IndexQuote:
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(URL + "/series/observations", params={
            "series_id": series_id, "api_key": api_key, "file_type": "json", "sort_order": "desc", "limit": FETCH})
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

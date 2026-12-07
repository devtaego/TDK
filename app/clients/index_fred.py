"""미국 지수 종가. FRED(세인트루이스 연준)의 일간 종가 시리즈를 쓴다.

키움 REST에는 해외 지수 TR이 확인되지 않아서 여기서 가져온다. FRED 키는 이미 설정돼 있다.
값은 전 영업일 종가이고, 보통 장 마감 후 하루 뒤에 올라온다.
"""
import httpx

from ..schemas import IndexQuote

URL = "https://api.stlouisfed.org/fred/series/observations"
# (음성에 읽을 이름, FRED 시리즈 ID)
SERIES = [("나스닥 종합", "NASDAQCOM"), ("나스닥100", "NASDAQ100")]


# 구조화 브리핑의 미국 지수 종가. S&P500·다우는 /v1/briefing 에서 ETF(SPY·DIA) 가격으로 대신하는데
# ETF 가격(예: 728달러)은 지수 값이 아니다. 종가는 FRED 실지수로, 장중 방향만 ETF 로 본다.
CLOSE_SERIES = SERIES + [("S&P500", "SP500"), ("다우", "DJIA")]
# 브리핑 '시장 전체' 거시 시리즈 (이름, ID, 단위). 금 가격은 FRED 에서 2022년에 내려가 없다
MACRO_SERIES = [("미국채 10년", "DGS10", "%"), ("미국채 2년", "DGS2", "%"), ("WTI 유가", "DCOILWTICO", "USD/bbl")]


def parse_latest(name: str, observations: list[dict]) -> IndexQuote:
    """최신 두 관측치로 종가와 전일 대비 등락률을 만든다. '.'(휴장·결측)은 건너뛴다.
    as_of 에 최신 관측일을 넣는다 — 브리핑이 '밤사이' 값인지(공표 지연) 판단할 때 쓴다."""
    obs = [o for o in observations if o.get("value") not in (None, ".")]
    if len(obs) < 2:
        raise ValueError(f"{name}: 관측치가 부족합니다")
    last, prev = float(obs[0]["value"]), float(obs[1]["value"])  # sort_order=desc 이므로 첫 값이 최신
    return IndexQuote(name=name, value=last, change_rate=(last / prev - 1) * 100, as_of=obs[0].get("date"), prev=prev)


async def fetch_index(name: str, series_id: str, api_key: str) -> IndexQuote:
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(URL, params={"series_id": series_id, "api_key": api_key,
                                     "file_type": "json", "sort_order": "desc", "limit": 10})
    r.raise_for_status()
    return parse_latest(name, r.json().get("observations", []))


FX_SERIES = ("원·달러 환율", "DEXKOUS")  # 1달러당 원화, 전 영업일 기준 (보통 하루 늦게 올라옴)

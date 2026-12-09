"""미국 지수 종가. FRED(세인트루이스 연준)의 일간 종가 시리즈를 쓴다.

키움 REST에는 해외 지수 TR이 확인되지 않아서 여기서 가져온다. FRED 키는 이미 설정돼 있다.
값은 전 영업일 종가이고, 보통 장 마감 후 하루 뒤에 올라온다.
"""
import httpx

from ..schemas import IndexQuote

URL = "https://api.stlouisfed.org/fred/series/observations"
# (음성에 읽을 이름, FRED 시리즈 ID)
SERIES = [("나스닥 종합", "NASDAQCOM"), ("나스닥100", "NASDAQ100")]


def parse_latest(name: str, observations: list[dict]) -> IndexQuote:
    """최신 두 관측치로 종가와 전일 대비 등락률을 만든다. '.'(휴장·결측)은 건너뛴다."""
    vals = [float(o["value"]) for o in observations if o.get("value") not in (None, ".")]
    if len(vals) < 2:
        raise ValueError(f"{name}: 관측치가 부족합니다")
    last, prev = vals[0], vals[1]  # sort_order=desc 이므로 첫 값이 최신
    return IndexQuote(name=name, value=last, change_rate=(last / prev - 1) * 100)


async def fetch_index(name: str, series_id: str, api_key: str) -> IndexQuote:
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(URL, params={"series_id": series_id, "api_key": api_key,
                                     "file_type": "json", "sort_order": "desc", "limit": 10})
    r.raise_for_status()
    return parse_latest(name, r.json().get("observations", []))


FX_SERIES = ("원·달러 환율", "DEXKOUS")  # 1달러당 원화, 전 영업일 기준 (보통 하루 늦게 올라옴)


# 엔·유로는 FRED에 원화 직접 시리즈가 없어서 달러 기준 두 시리즈로 계산: 100엔당 원 = 원/달러 ÷ 엔/달러 × 100, 1유로당 원 = 원/달러 × 달러/유로
FX_CROSS = {"jpy": ("원·엔 환율(100엔당)", "DEXJPUS", "div100"), "eur": ("원·유로 환율", "DEXUSEU", "mul")}


async def fetch_cross(kind: str, api_key: str) -> IndexQuote:
    name, sid, how = FX_CROSS[kind]
    krw = await fetch_index("krw", FX_SERIES[1], api_key)
    other = await fetch_index("x", sid, api_key)
    prev_k, prev_o = krw.value / (1 + krw.change_rate / 100), other.value / (1 + other.change_rate / 100)
    f = (lambda k, o: k / o * 100) if how == "div100" else (lambda k, o: k * o)
    now, prev = f(krw.value, other.value), f(prev_k, prev_o)
    return IndexQuote(name=name, value=now, change_rate=(now / prev - 1) * 100)

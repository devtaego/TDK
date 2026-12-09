"""테스트 전용 고정 데이터. 앱 코드에는 목업이 없고, 테스트에서만 MarketService 메서드를 이 값으로 바꿔 끼운다.

SK하이닉스는 '평소보다 크게 움직인 종목', NAVER는 '중요 공시가 나온 종목'으로 설정해
이상 변동 감지·공시 선별 로직을 테스트에서 확인할 수 있게 했다.
"""
import random
from datetime import date

from app.config import settings
from app.schemas import Holding, IndexQuote, NewsItem, Quote, ScheduleEvent
from app.services.market import market

# code: (이름, 현재가, 등락률, 평소 일간 변동성)
QUOTES: dict[str, tuple[str, float, float, float]] = {
    "005930": ("삼성전자", 71_300, 1.2, 0.015),
    "000660": ("SK하이닉스", 212_000, 6.8, 0.020),
    "039490": ("키움증권", 131_500, -0.8, 0.017),
    "035420": ("NAVER", 196_500, -3.9, 0.018),
    "373220": ("LG에너지솔루션", 352_000, 2.1, 0.022),
    "005380": ("현대차", 248_000, 0.4, 0.014),
    "035720": ("카카오", 41_250, -1.1, 0.019),
}

# code: (수량, 평균단가)
HOLDINGS: dict[str, tuple[int, float]] = {
    "005930": (50, 68_000),
    "000660": (10, 180_000),
    "039490": (15, 120_000),
    "035420": (8, 210_000),
}

NEWS: dict[str, list[str]] = {
    "000660": ["SK하이닉스, 차세대 HBM 대규모 공급계약 체결 소식에 강세", "외국인, 반도체 대형주 사흘 연속 순매수"],
    "035420": ["네이버, 해외 광고 매출 둔화 우려에 약세"],
    "005930": ["삼성전자, 파운드리 신규 고객사 확보 기대감"],
    "039490": ["증권주, 거래대금 감소에 숨 고르기"],
}

DISCLOSURES = [
    ("035420", "타법인주식및출자증권취득결정"),
    ("000660", "단일판매ㆍ공급계약체결"),
    ("005930", "기업설명회(IR)개최(안내공시)"),
]


def _quote(code: str) -> Quote | None:
    if code not in QUOTES:
        return None
    name, price, rate, _ = QUOTES[code]
    return Quote(code=code, name=name, price=price, change_rate=rate)


async def holdings() -> list[Holding]:
    out = []
    for code, (qty, avg) in HOLDINGS.items():
        q = _quote(code)
        out.append(Holding(code=code, name=q.name, qty=qty, avg_price=avg, price=q.price, change_rate=q.change_rate))
    return out


async def quote(code: str) -> Quote | None:
    return _quote(code)


async def history(code: str, before: date | None = None) -> list[float]:
    """오늘을 제외한 과거 종가(오래된 것 → 최근). 종목별로 항상 같은 값이 나오도록 시드 고정."""
    if code not in QUOTES:
        return []
    _, price, rate, vol = QUOTES[code]
    rng = random.Random(int(code))
    c = price / (1 + rate / 100)  # 어제 종가
    closes = [c]
    for _ in range(19):
        c = c / (1 + rng.gauss(0, vol))
        closes.append(c)
    return list(reversed(closes))


async def news(code: str, name: str, price: bool = False) -> list[NewsItem]:
    today = date.today().strftime("%Y%m%d")
    return [NewsItem(code=code, source="news", title=t, published=today) for t in NEWS.get(code, [])]


async def disclosures(codes: list[str]) -> list[NewsItem]:
    today = date.today().strftime("%Y%m%d")
    items = [NewsItem(code=c, source="disclosure", title=t, published=today) for c, t in DISCLOSURES]
    return [i for i in items if i.code in codes]


OVERSEAS = [("나스닥100", 654.41, -2.64), ("S&P500", 728.08, -1.5), ("다우", 507.56, -0.81)]


async def overseas() -> list[IndexQuote]:
    return [IndexQuote(name=n, value=v, change_rate=r, as_of="2026-12-04") for n, v, r in OVERSEAS]


async def domestic() -> list[IndexQuote]:
    return [IndexQuote(name="코스피", value=5328.41, change_rate=2.0), IndexQuote(name="코스닥", value=729.53, change_rate=-3.15)]


async def schedule(days: int = 7, codes: list[str] | None = None) -> list[ScheduleEvent]:
    later = [ScheduleEvent(date="1월 14일", title="한국은행 기준금리 결정"), ScheduleEvent(date="1월 27일", title="미국 연준 기준금리 결정")]
    return [ScheduleEvent(date="12월 10일", title="미국 고용보고서 발표")] + (later if days > 30 else [])


# 데이터팀 공시 반응 측정 표를 본뜬 값 (briefing 브랜치 테스트에서 가져옴)
DR_CELLS = [  # (유형, 섹터, 규모, 배수, 구간 하단) — 2026-12-08 sector_shrunk.csv 값
    {"type": t, "sector": sec, "size": z, "relative": r, "ci_low": lo, "ci_high": r * 1.2, "n": 100}
    for t, sec, z, r, lo in [
        ("잠정실적", "013", "전체", 1.82, 1.40), ("잠정실적", "", "전체", 1.64, 1.25),
        ("공급계약체결", "", "전체", 1.177, 1.12), ("유상증자", "", "전체", 2.464, 2.191),
        ("실적예고", "", "전체", 1.024, 0.941),
        ("자사주취득", "", "대형", 1.188, 0.589), ("자사주취득", "", "중형", 1.633, 0.843),
        ("자사주취득", "", "소형", 3.463, 2.836)]]
DR_PROFILES = [{"stock_code": "000660", "sector": "013", "size": "대형", "as_of": "2026-10-28"},
               {"stock_code": "005930", "sector": "013", "size": "대형", "as_of": "2026-10-30"}]
# SK하이닉스는 예전에도 잠정실적을 냈다 (최근 3건만 돌려주고 전체 건수는 19건)
DR_HISTORY = {("000660", "잠정실적"): ([
    {"effective_date": date(2026, 10, 28), "ar1": 0.031, "overlapped": False},
    {"effective_date": date(2026, 7, 24), "ar1": -0.012, "overlapped": False},
    {"effective_date": date(2026, 4, 24), "ar1": 0.008, "overlapped": True}], 19)}


def dr_table():
    from app.analysis import disclosure_reaction as dr
    return dr.build_table(DR_CELLS, DR_PROFILES)



async def precedent(code: str, title: str, today: str | None = None):
    from app.analysis import precedent as prec
    cat = prec.category(title)
    if not cat:
        return None
    rows, total = DR_HISTORY.get((code, cat), ([], 0))
    return prec.build(cat, rows, total, dr_table().cell(cat, code))


def install(monkeypatch) -> None:
    """외부 API 호출을 고정 데이터로 바꾸고, 키를 비워 실제 네트워크 호출이 나가지 않게 한다."""
    for attr in ("holdings", "quote", "history", "news", "disclosures", "overseas", "domestic", "schedule"):
        monkeypatch.setattr(market, attr, globals()[attr])
    # 시각을 오늘 18시(장 마감 뒤)로 고정: 실행 시각에 따라 문장의 날짜 말이 달라지지 않게
    from datetime import datetime, time
    from app import clock
    monkeypatch.setattr(clock, "now_kst", lambda: datetime.combine(date.today(), time(18), clock.KST))
    for key in ("kiwoom_appkey", "kiwoom_secretkey", "dart_api_key", "krx_api_key",
                "naver_client_id", "naver_client_secret", "anthropic_api_key", "supabase_key"):
        monkeypatch.setattr(settings, key, "")

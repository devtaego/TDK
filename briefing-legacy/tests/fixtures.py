"""테스트 전용 고정 데이터. 앱 코드에는 목업이 없고, 테스트에서만 MarketService 메서드를 이 값으로 바꿔 끼운다.

SK하이닉스는 '평소보다 크게 움직인 종목', NAVER는 '중요 공시가 나온 종목'으로 설정해
이상 변동 감지·공시 선별 로직을 테스트에서 확인할 수 있게 했다.
"""
import random
from datetime import date, datetime, time

from app import clock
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
    ("000660", "연결재무제표기준영업(잠정)실적(공정공시)"),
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


async def history(code: str, days: int = 20) -> list[float]:
    """오늘을 제외한 과거 종가(오래된 것 → 최근). 종목별로 항상 같은 값이 나오도록 시드 고정."""
    if code not in QUOTES:
        return []
    _, price, rate, vol = QUOTES[code]
    rng = random.Random(int(code))
    c = price / (1 + rate / 100)  # 어제 종가
    closes = [c]
    for _ in range(days - 1):
        c = c / (1 + rng.gauss(0, vol))
        closes.append(c)
    return list(reversed(closes))


async def news(code: str, name: str) -> list[NewsItem]:
    today = date.today().strftime("%Y%m%d")
    return [NewsItem(code=code, source="news", title=t, published=today) for t in NEWS.get(code, [])]


def now_kst() -> datetime:
    """테스트 시각: 오늘 16:10 (KST, 장 마감 브리핑 시각). 등락률이 오늘(주말이면 직전 금요일) 종가를 가리킨다.
    장이 끝난 뒤라 자체 이상 변동 판정(종가)도 돈다."""
    return datetime.combine(date.today(), time(16, 10), clock.KST)


def disc_day() -> date:
    return clock.move_day(now_kst())


async def disclosures(codes: list[str]) -> list[NewsItem]:
    """OpenDART 목록처럼 게시 시각 없이 접수일만."""
    from app.analysis import disclosure_reaction as dr
    day = disc_day().strftime("%Y%m%d")
    items = [NewsItem(code=c, source="disclosure", title=t, published=day) for c, t in DISCLOSURES]
    return [dr.enrich(i, dr_table()) for i in items if i.code in codes]


async def timed_disclosures(codes: list[str]) -> list[NewsItem]:
    """DART 웹 게시 시각까지 붙인 것. 모두 그 거래일 오전 10:12 에 나왔다고 둔다."""
    return [i.model_copy(update={"posted_at": i.published + "1012"}) for i in await disclosures(codes)]


KR_INDICES = [("코스피", 2_480.5, 0.4), ("코스닥", 690.2, -0.3)]
KOSDAQ = {"039490"}  # 테스트용: 키움증권만 코스닥으로 둔다 (실제와 다름)


async def index_for(code: str) -> IndexQuote | None:
    name = "코스닥" if code in KOSDAQ else "코스피"
    return next(IndexQuote(name=n, value=v, change_rate=r) for n, v, r in KR_INDICES if n == name)


OVERSEAS = [("나스닥100", 654.41, -2.64), ("S&P500", 728.08, -1.5), ("다우", 507.56, -0.81)]


async def overseas() -> list[IndexQuote]:
    return [IndexQuote(name=n, value=v, change_rate=r) for n, v, r in OVERSEAS]


async def schedule() -> list[ScheduleEvent]:
    return [ScheduleEvent(date="12월 10일", title="미국 고용보고서 발표")]


def _trading_days(n: int) -> list[str]:
    """오늘 전까지 평일 n개 (오래된 것 → 최근)."""
    from datetime import timedelta
    d, out = date.today(), []
    while len(out) < n:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            out.append(d.strftime("%Y%m%d"))
    return list(reversed(out))


async def series(code: str) -> list[tuple[str, float]]:
    """과거 공시 반응 분석용 (거래일, 종가). 종목별로 항상 같은 값."""
    if code not in QUOTES:
        return []
    _, price, _, vol = QUOTES[code]
    rng = random.Random(int(code) + 7)
    days = _trading_days(120)
    c, closes = price, []
    for _ in days:
        closes.append(c)
        c = c / (1 + rng.gauss(0, vol))
    return list(zip(days, reversed(closes)))


# 데이터팀 공시 반응 측정 표를 본뜬 값 (air.disclosure_reaction_cells·stocks·recent, 2026-12-08 값과 비슷하게)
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


async def disclosure_table(codes):
    return dr_table()


async def precedent(code: str, title: str, today: str | None = None):
    from app.analysis import precedent as prec
    cat = prec.category(title)
    if not cat:
        return None
    rows, total = DR_HISTORY.get((code, cat), ([], 0))
    return prec.build(cat, rows, total, dr_table().cell(cat, code))


# 팀 AIR DB(2026-12-07 조회값)를 본뜬 국내 일정. 날짜만 오늘 기준으로 옮긴다
def _kr_events() -> list[dict]:
    from datetime import timedelta
    from app.clients.supabase import attach_calendar, group_events
    t = date.today()
    rows = [
        (t + timedelta(days=1), "KR:BOK:BOP:2026-10:preliminary", "2026년 10월 국제수지(잠정)", None, None, None, None, 0, None),
        (t + timedelta(days=5), "KR:MODS:CPI:2026-12:release", "2026년 12월 및 연간 소비자물가동향", "000660", "전기/전자 (거래소)", 2.5, "ready", 25, 1.376173),
        (t + timedelta(days=5), "KR:MODS:CPI:2026-12:release", "2026년 12월 및 연간 소비자물가동향", "005930", "전기/전자 (거래소)", 2.5, "ready", 25, 1.376173),
        (t + timedelta(days=5), "KR:MODS:CPI:2026-12:release", "2026년 12월 및 연간 소비자물가동향", "035420", "IT 서비스 (거래소)", 3, "research_prior", 1, 1.163),
        (t + timedelta(days=20), "KR:BOK:RATE_DECISION:2027-01-14", "한국은행 기준금리 결정 (2027-01-14)", "039490", "증권 (거래소)", 3, "ready", 12, 2.829877),
        (t + timedelta(days=20), "KR:BOK:RATE_DECISION:2027-01-14", "한국은행 기준금리 결정 (2027-01-14)", "000660", "전기/전자 (거래소)", 2, "ready", 14, 1.105083),
    ]
    keys = ("d", "case_key", "title", "symbol", "sector", "impact_score", "estimate_status", "sample_count", "relative_reaction")
    cal = {"RATE": {"stars": 3, "proxy": False}, "CPI": {"stars": 3, "proxy": False}, "BOP": {"stars": 2, "proxy": False}}
    return attach_calendar(group_events([{**dict(zip(keys, r)), "type_code": "", "mean_signed_car_bps": None} for r in rows]), cal)


async def kr_schedule(codes: list[str], days: int = 45) -> list[dict]:
    evs = _kr_events()
    for e in evs:
        e["impacts"] = [i for i in e["impacts"] if not codes or i["code"] in codes]
    return evs


async def base_rate() -> dict | None:
    return {"rate": 3.25, "asof": date.today(), "before": 3.0, "since": date(2026, 11, 26)}


def install(monkeypatch) -> None:
    """외부 API 호출을 고정 데이터로 바꾸고, 키를 비워 실제 네트워크 호출이 나가지 않게 한다."""
    monkeypatch.setattr(clock, "now_kst", now_kst)
    for attr in ("holdings", "quote", "history", "news", "disclosures", "timed_disclosures", "index_for", "disclosure_table", "precedent", "overseas", "schedule", "series", "kr_schedule", "base_rate"):
        monkeypatch.setattr(market, attr, globals()[attr])
    for key in ("kiwoom_appkey", "kiwoom_secretkey", "dart_api_key", "krx_api_key",
                "naver_client_id", "naver_client_secret", "anthropic_api_key"):
        monkeypatch.setattr(settings, key, "")

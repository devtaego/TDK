"""데이터 소스를 한곳에 모은 서비스. 키가 없거나 호출이 실패하면 빈 값을 돌려준다 (목업 없음)."""
import asyncio
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import httpx

from ..clients import dart, fred, krx, news, supabase
from ..clients.kiwoom import KiwoomClient
from ..config import settings
from ..schemas import Holding, IndexQuote, NewsItem, Quote, ScheduleEvent
from ..speech import spoken_date

log = logging.getLogger("air.market")

# 말로 부르는 별칭 → 코드. 나머지 상장사 이름은 _listed_names()에서 받는다.
NAME_TO_CODE = {
    "삼성전자": "005930", "삼전": "005930",
    "sk하이닉스": "000660", "하이닉스": "000660",
    "키움증권": "039490", "키움": "039490",
    "naver": "035420", "네이버": "035420",
    "lg에너지솔루션": "373220", "엘지에너지솔루션": "373220", "엘지엔솔": "373220", "엔솔": "373220",
    "현대차": "005380", "현대자동차": "005380",
    "카카오": "035720",
}
# 음성 이름 → 미국 티커. 일상에서 자주 부르는 30개만 둔다. 종목마다 맨 앞 이름을 소리 내어 읽는다
US_STOCKS = {
    "테슬라": "TSLA", "tesla": "TSLA", "tsla": "TSLA",
    "엔비디아": "NVDA", "nvidia": "NVDA", "nvda": "NVDA",
    "애플": "AAPL", "apple": "AAPL", "aapl": "AAPL",
    "마이크로소프트": "MSFT", "microsoft": "MSFT", "msft": "MSFT",
    "아마존": "AMZN", "amazon": "AMZN", "amzn": "AMZN",
    "구글": "GOOGL", "알파벳": "GOOGL", "googl": "GOOGL", "유튜브": "GOOGL",
    "메타": "META", "페이스북": "META", "인스타그램": "META",
    "넷플릭스": "NFLX", "스타벅스": "SBUX", "코스트코": "COST", "월마트": "WMT", "펩시": "PEP",
    "에어비앤비": "ABNB", "어도비": "ADBE", "인텔": "INTC", "AMD": "AMD", "팔란티어": "PLTR",
    "코카콜라": "KO", "맥도날드": "MCD", "나이키": "NKE", "디즈니": "DIS", "쿠팡": "CPNG",
    "비자": "V", "마스터카드": "MA", "우버": "UBER", "스포티파이": "SPOT", "로블록스": "RBLX",
    "화이자": "PFE", "보잉": "BA", "TSMC": "TSM",
}
# 이름이 흔한 낱말이라 뉴스가 섞이는 종목 (메타버스, 여행 비자): 코드 → (검색어, 제목에 있어야 하는 말)
NEWS_FILTER = {
    "META": ("메타플랫폼", re.compile(r"메타\s?플랫폼|(?<![가-힣])메타(?![가-힣])")),
    "V": ("비자카드", re.compile(r"비자\s?카드|비자[·,]\s?마스터")),
}
# 투자 추천이나 주가 예측으로 들리는 기사 제목은 읽지 않는다
FORECAST = re.compile(r"목표가|목표주가|적정주가|투자의견|매수로|매수의견|추천|유망주|상승여력|주가전망|뛴다|오른다|반등할")

_listed: dict[str, str] | None = None


# 로그에 남길 실패 이유
def _reason(e: BaseException) -> str:
    """HTTP 오류 문구에는 주소에 든 API 키가 그대로 나오므로 상태 코드만 남긴다."""
    return f"HTTP {e.response.status_code}" if isinstance(e, httpx.HTTPStatusError) else f"{type(e).__name__} {e}"


# 상장사 이름 목록을 한 번만 받아 캐시
def _listed_names() -> dict[str, str]:
    """DART 상장사 + KRX 종목 목록을 합쳐서 프로세스당 한 번만 받는다 (DART 우선)."""
    global _listed
    if _listed is None:
        _listed = {}
        if settings.dart_enabled:
            try:
                _listed.update(dart.listed_names(settings.dart_api_key))
            except Exception as e:  # shortcut: 실패하면 재시작 전까지 빈 목록 유지, 재시도 간격 두기로 upgrade
                log.warning("DART 상장사 목록 로드 실패: %s", _reason(e))
        if settings.krx_enabled:
            try:
                for name, code in krx.latest_listed_names(settings.krx_api_key).items():
                    _listed.setdefault(name, code)  # DART에 있으면 DART 값을 유지
            except Exception as e:
                log.warning("KRX 종목 목록 로드 실패: %s", _reason(e))
    return _listed


# 미국 티커인지 확인 (국내 코드는 숫자로 시작)
def is_us(code: str) -> bool:
    """국내 코드는 '0001A0'처럼 영문이 섞여도 숫자로 시작하고, 미국 티커는 영문으로 시작한다."""
    return not code[:1].isdigit()


# 뉴스 제목에 종목명이 들어 있는지 확인
def _mentions(title: str, code: str, name: str) -> bool:
    """기사 제목에 종목 이름이나 별칭(예: 'SK하이닉스' → '하이닉스')이 들어 있는지."""
    if code in NEWS_FILTER:
        return bool(NEWS_FILTER[code][1].search(title))
    t = title.replace(" ", "").lower()
    names = {name} | {alias for alias, c in {**NAME_TO_CODE, **US_STOCKS}.items() if c == code}
    return any(n.replace(" ", "").lower() in t for n in names if n)


# 일주일 안에 나온 기사인지 확인
def _is_recent(published: str) -> bool:
    """published: 네이버 날짜 'Tue, 08 Dec 2026 13:00:00 +0900'. 읽을 수 없으면 거르지 않는다."""
    try:
        return datetime.now(timezone.utc) - parsedate_to_datetime(published) < timedelta(days=7)
    except (ValueError, TypeError):
        return True


# 문장에서 종목명을 찾아 코드 반환 (우선주 제외)
def _find(t: str, names: dict[str, str]) -> str | None:
    """긴 이름부터 찾되, 이름 바로 뒤에 '우'가 붙으면(우선주 '삼성전자우') 보통주로 잘못 잡지 않는다.
    한 글자 이름('원', '젬')은 '원달러 환율' 같은 말에 잡히므로 찾지 않는다 (종목코드로는 조회된다)."""
    for name in sorted(names, key=len, reverse=True):
        key = name.replace(" ", "").lower()
        i = t.find(key) if len(key) > 1 else -1
        if i >= 0 and not t[i + len(key):].startswith("우"):
            return names[name]
    return None


# 데이터 소스 창구 (캐시, 실패 시 빈 값)
class MarketService:
    def __init__(self):
        self.kiwoom = (
            KiwoomClient(settings.kiwoom_appkey, settings.kiwoom_secretkey, settings.kiwoom_use_mock_server)
            if settings.kiwoom_enabled
            else None
        )
        self.cache: dict[str, tuple[float, object]] = {}  # 키 → (만료 시각, 값)

    async def _cached(self, key: str, ttl: float, real, empty):
        """실데이터만 쓴다. 키가 없거나 호출이 실패하면 empty(빈 값)를 돌려준다."""
        hit = self.cache.get(key)
        if hit and hit[0] > time.time():  # 실패해서 None인 값도 캐시로 인정한다
            return hit[1]
        value, failed = None, False
        if real is not None:
            try:
                value = await real()
            except Exception as e:  # 실패해도 서비스가 멈추지 않도록
                failed = True
                log.warning("%s 실데이터 조회 실패: %s", key, _reason(e))
        if value is None:
            value = empty
        # 실패 결과는 최대 30초만 캐시해서, API가 복구되면 곧 다시 받도록 한다
        self.cache[key] = (time.time() + (min(ttl, 30) if failed else ttl), value)
        return value

    # ----- 종목 -----
    def resolve_code(self, text: str) -> str | None:
        t = text.replace(" ", "").lower()
        if t.isdigit() and len(t) == 6:
            return t
        for word in ("코스피", "코스닥", "소비자", "메타버스"):  # 종목 '스피어', '비자', '메타'로 잡히지 않게
            t = t.replace(word, "")
        return _find(t, {**self.names(), **US_STOCKS})

    def names(self) -> dict[str, str]:
        """국내 종목 이름 → 코드. 별칭과 상장사 목록을 합쳐서 가장 긴 이름이 이기게 한다 (별칭 '카카오' vs '카카오뱅크')."""
        listed = _listed_names() if settings.dart_enabled or settings.krx_enabled else {}
        return {**listed, **NAME_TO_CODE}

    async def holdings(self) -> list[Holding]:
        real = self._all_holdings if self.kiwoom else None
        return await self._cached("holdings", 15, real, [])

    async def quote(self, code: str) -> Quote | None:
        real = (lambda: self._quote(code)) if self.kiwoom else None
        return await self._cached(f"quote:{code}", 300 if is_us(code) else 10, real, None)

    async def _quote(self, code: str) -> Quote:
        if not is_us(code):
            return await self.kiwoom.stock_info(code)
        q = await self.kiwoom.us_quote(code)
        q.name = next((n for n, c in US_STOCKS.items() if c == code), q.name)  # '나이키 B' 대신 '나이키'
        return q

    async def history(self, code: str) -> list[float]:
        """최근 20일 종가 (오늘 제외, 오래된 것 → 최근)."""
        real = None
        if self.kiwoom:
            closes = self.kiwoom.us_daily_closes if is_us(code) else self.kiwoom.daily_closes
            real = lambda: closes(code)  # noqa: E731
        return await self._cached(f"hist:{code}", 600, real, [])

    async def _all_holdings(self) -> list[Holding]:
        """국내 + 미국 보유 종목. 미국 조회가 실패해도 국내 잔고는 보여준다."""
        out = await self.kiwoom.balance()
        try:
            out += await self.kiwoom.us_balance()
        except Exception as e:
            log.warning("미국 잔고 조회 실패: %s", _reason(e))
        return out

    # ----- 뉴스·공시 -----
    async def news(self, code: str, name: str) -> list[NewsItem]:
        query, limit = name, 20
        if is_us(code):  # '스타벅스'만 찾으면 신메뉴·광고 기사가 대부분이라 주가 기사로 좁히고 넉넉히 받는다
            query, limit = (NEWS_FILTER[code][0] if code in NEWS_FILTER else name) + " 주가", 100
        real = (
            (lambda: news.search_news(settings.naver_client_id, settings.naver_client_secret, code, query, limit))
            if settings.naver_enabled
            else None
        )
        items = await self._cached(f"news:{code}", 300, real, [])
        # 종목과 무관하거나, 일주일이 넘었거나, 추천·예측인 기사는 음성으로 읽지 않는다
        return [i for i in items if _mentions(i.title, code, name) and _is_recent(i.published)
                and not FORECAST.search(i.title.replace(" ", ""))]

    async def disclosures(self, codes: list[str]) -> list[NewsItem]:
        codes = [c for c in codes if not is_us(c)]  # 미국 종목 공시(SEC)는 아직 연결하지 않았다
        if not codes:
            return []
        key = "disc:" + ",".join(sorted(codes))
        real = (lambda: dart.recent_disclosures(settings.dart_api_key, codes)) if settings.dart_enabled else None
        items = await self._cached(key, 300, real, [])
        newest: dict[tuple[str, str], NewsItem] = {}  # 임원마다 따로 낸 같은 제목의 공시는 최신 것 하나만
        for i in items:
            newest.setdefault((i.code, i.title), i)
        return list(newest.values())

    async def news_for(self, codes_names: list[tuple[str, str]]) -> list[NewsItem]:
        results = await asyncio.gather(*(self.news(c, n) for c, n in codes_names))
        return list({i.title: i for r in results for i in r}.values())  # 두 종목이 함께 나온 기사는 한 번만

    # ----- 코스피·코스닥 -----
    async def domestic(self) -> list[IndexQuote]:
        return await self._cached("domestic", 10, self.kiwoom.indices if self.kiwoom else None, [])

    # ----- 해외 지수: 전부 FRED 일간 종가 (실지수) -----
    async def overseas(self) -> list[IndexQuote]:
        real = self._us_indices if settings.fred_enabled else None
        return await self._cached("overseas", 300, real, [])

    async def _us_indices(self) -> list[IndexQuote]:
        res = await asyncio.gather(*(fred.fetch_index(n, s, settings.fred_api_key) for n, s in fred.SERIES),
                                   return_exceptions=True)
        out = []
        for (_, s), r in zip(fred.SERIES, res):
            if isinstance(r, IndexQuote):  # 한 지수가 실패해도 나머지는 보여준다
                out.append(r)
            else:
                log.warning("%s(FRED) 조회 실패: %s", s, _reason(r))
        return out

    # ----- 한국 거시 지표와 경제 일정 -----
    async def macro(self) -> list[tuple[str, float]]:
        return await self._cached("macro", 6 * 3600, supabase.latest_macro if settings.supabase_enabled else None, [])

    async def schedule(self) -> list[ScheduleEvent]:
        return await self._cached("schedule", 3600, self._upcoming_events, [])

    async def _upcoming_events(self) -> list[ScheduleEvent]:
        """앞으로 7일 안의 일정: 연준 금리 결정 + 미국 지표 발표(FRED) + 한국 발표(Supabase)."""
        today = date.today()
        end = today + timedelta(days=7)
        found = [(d, "미국 연준 기준금리 결정") for d in fred.FOMC_DECISIONS]
        sources = []
        if settings.fred_enabled:
            sources.append(fred.release_dates(settings.fred_api_key))
        if settings.supabase_enabled:
            sources.append(supabase.scheduled_events(today, end))
        for r in await asyncio.gather(*sources, return_exceptions=True):
            if isinstance(r, BaseException):  # 한쪽이 실패해도 나머지 일정은 보여준다
                log.warning("발표 일정 조회 실패: %s", _reason(r))
            else:
                found += r
        found = sorted((f for f in found if today <= f[0] <= end), key=lambda f: f[0])  # 같은 날이면 연준이 먼저
        return [ScheduleEvent(date=spoken_date(d), title=t) for d, t in found]


market = MarketService()

"""데이터 소스를 한곳에 모은 서비스. 키가 없거나 호출이 실패하면 빈 값을 돌려준다 (목업 없음)."""
import asyncio
import logging
import time

from ..clients import calendar, dart, index_fred, krx, macro, news
from ..clients.kiwoom import KiwoomClient
from ..config import settings
from ..schemas import Holding, IndexQuote, NewsItem, Quote, ScheduleEvent

log = logging.getLogger("air.market")

# 음성 질문의 종목명 → 코드. 실서비스에선 키움 종목 마스터 전체로 바꿀 것.
NAME_TO_CODE = {
    "삼성전자": "005930", "삼전": "005930",
    "sk하이닉스": "000660", "하이닉스": "000660",
    "키움증권": "039490", "키움": "039490",
    "naver": "035420", "네이버": "035420",
    "lg에너지솔루션": "373220", "엘지에너지솔루션": "373220", "엘지엔솔": "373220", "엔솔": "373220",
    "현대차": "005380", "현대자동차": "005380",
    "카카오": "035720",
}


# (음성에 읽을 이름, ETF 티커, 키움 거래소 코드) — 키움 usa20100으로 조회 확인 완료
US_INDEX_ETFS = [("S&P500", "SPY", "NY"), ("다우", "DIA", "NY")]  # 나스닥은 index_fred 실지수로 바꿨다

# 음성 이름 → 미국 티커. 아래 종목은 모두 나스닥(ND) 상장이라 거래소를 따로 두지 않는다.
US_STOCKS = {
    "테슬라": "TSLA", "tesla": "TSLA", "tsla": "TSLA",
    "엔비디아": "NVDA", "nvidia": "NVDA", "nvda": "NVDA",
    "애플": "AAPL", "apple": "AAPL", "aapl": "AAPL",
    "마이크로소프트": "MSFT", "microsoft": "MSFT", "msft": "MSFT",
    "아마존": "AMZN", "amazon": "AMZN", "amzn": "AMZN",
    "구글": "GOOGL", "알파벳": "GOOGL", "googl": "GOOGL",
}

_listed: dict[str, str] | None = None


def _listed_names() -> dict[str, str]:
    """DART 상장사 + KRX 종목 목록을 합쳐서 프로세스당 한 번만 받는다 (DART 우선)."""
    global _listed
    if _listed is None:
        _listed = {}
        if settings.dart_enabled:
            try:
                _listed.update(dart.listed_names(settings.dart_api_key))
            except Exception as e:  # shortcut: 실패하면 재시작 전까지 빈 목록 유지, 재시도 간격 두기로 upgrade
                log.warning("DART 상장사 목록 로드 실패: %s", e)
        if settings.krx_enabled:
            try:
                for name, code in krx.latest_listed_names(settings.krx_api_key).items():
                    _listed.setdefault(name, code)  # DART에 있으면 DART 값을 유지
            except Exception as e:
                log.warning("KRX 종목 목록 로드 실패: %s", e)
    return _listed


class _TTLCache:
    def __init__(self):
        self._d: dict = {}

    def get(self, key):
        v = self._d.get(key)
        if v and v[0] > time.time():
            return v[1]
        return None

    def set(self, key, value, ttl: float):
        self._d[key] = (time.time() + ttl, value)


def is_us(code: str) -> bool:
    """국내 종목코드는 숫자 6자리, 미국 티커는 영문이다."""
    return not code.isdigit()


def _mentions(title: str, code: str, name: str) -> bool:
    """기사 제목에 종목 이름이나 별칭(예: 'SK하이닉스' → '하이닉스')이 들어 있는지."""
    t = title.replace(" ", "").lower()
    names = {name} | {alias for alias, c in {**NAME_TO_CODE, **US_STOCKS}.items() if c == code}
    return any(n.replace(" ", "").lower() in t for n in names if n)


def _find(t: str, names: dict[str, str]) -> str | None:
    """긴 이름부터 찾되, 이름 바로 뒤에 '우'가 붙으면(우선주 '삼성전자우') 보통주로 잘못 잡지 않는다."""
    for name in sorted(names, key=len, reverse=True):
        key = name.replace(" ", "").lower()
        i = t.find(key) if key else -1
        if i >= 0 and not t[i + len(key):].startswith("우"):
            return names[name]
    return None


class MarketService:
    def __init__(self):
        self.kiwoom = (
            KiwoomClient(settings.kiwoom_appkey, settings.kiwoom_secretkey, settings.kiwoom_use_mock_server)
            if settings.kiwoom_enabled
            else None
        )
        self.cache = _TTLCache()

    async def _cached(self, key: str, ttl: float, real, empty):
        """실데이터만 쓴다. 키가 없거나 호출이 실패하면 empty(빈 값)를 돌려준다."""
        hit = self.cache.get(key)
        if hit is not None:
            return hit
        value, failed = None, False
        if real is not None:
            try:
                value = await real()
            except Exception as e:  # 실패해도 서비스가 멈추지 않도록
                failed = True
                log.warning("%s 실데이터 조회 실패: %s", key, e)
        if value is None:
            value = empty
        # 실패 결과는 최대 30초만 캐시해서, API가 복구되면 곧 다시 받도록 한다
        self.cache.set(key, value, min(ttl, 30) if failed else ttl)
        return value

    # ----- 종목 -----
    def resolve_code(self, text: str) -> str | None:
        t = text.replace(" ", "").lower()
        if t.isdigit() and len(t) == 6:
            return t
        us = self.resolve_us(text)
        if us:
            return us
        names = dict(NAME_TO_CODE)
        if settings.dart_enabled or settings.krx_enabled:  # 별칭과 상장사 목록을 합쳐서 가장 긴 이름이 이기게 (별칭 '카카오' vs '카카오뱅크')
            names = {**_listed_names(), **NAME_TO_CODE}
        return _find(t, names)

    def resolve_us(self, text: str) -> str | None:
        """음성 문장에서 미국 종목 티커를 찾는다. 없으면 None."""
        return _find(text.replace(" ", "").lower(), US_STOCKS)

    async def us_quote(self, ticker: str) -> IndexQuote | None:
        real = (lambda: self.kiwoom.us_quote(ticker, "ND")) if self.kiwoom else None
        return await self._cached(f"usq:{ticker}", 300, real, None)

    async def holdings(self) -> list[Holding]:
        real = self._all_holdings if self.kiwoom else None
        return await self._cached("holdings", 15, real, [])

    async def quote(self, code: str) -> Quote | None:
        if is_us(code):
            iq = await self.us_quote(code)
            return Quote(code=code, name=iq.name, price=iq.value, change_rate=iq.change_rate, currency="USD") if iq else None
        real = (lambda: self.kiwoom.stock_info(code)) if self.kiwoom else None
        return await self._cached(f"quote:{code}", 10, real, None)

    async def history(self, code: str, days: int = 20) -> list[float]:
        if is_us(code):
            real = (lambda: self.kiwoom.us_daily_closes(code, days)) if self.kiwoom else None
            return await self._cached(f"hist:{code}", 600, real, [])
        real = (lambda: self.kiwoom.daily_closes(code, days)) if self.kiwoom else None
        return await self._cached(f"hist:{code}", 600, real, [])

    async def _all_holdings(self) -> list[Holding]:
        """국내 + 미국 보유 종목. 미국 조회가 실패해도 국내 잔고는 보여준다."""
        out = await self.kiwoom.balance()
        try:
            out += await self.kiwoom.us_balance()
        except Exception as e:
            log.warning("미국 잔고 조회 실패: %s", e)
        return out

    # ----- 뉴스·공시 -----
    async def news(self, code: str, name: str) -> list[NewsItem]:
        real = (
            (lambda: news.search_news(settings.naver_client_id, settings.naver_client_secret, code, name))
            if settings.naver_enabled
            else None
        )
        items = await self._cached(f"news:{code}", 300, real, [])
        return [i for i in items if _mentions(i.title, code, name)]  # 종목과 무관한 기사는 음성으로 읽지 않는다

    async def disclosures(self, codes: list[str]) -> list[NewsItem]:
        codes = [c for c in codes if not is_us(c)]  # 미국 종목 공시(SEC)는 아직 연결하지 않았다
        if not codes:
            return []
        key = "disc:" + ",".join(sorted(codes))
        real = (lambda: dart.recent_disclosures(settings.dart_api_key, codes)) if settings.dart_enabled else None
        return await self._cached(key, 300, real, [])

    async def news_for(self, codes_names: list[tuple[str, str]]) -> list[NewsItem]:
        results = await asyncio.gather(*(self.news(c, n) for c, n in codes_names))
        return [i for r in results for i in r]

    # ----- 해외 지수: 나스닥은 FRED 종가(실지수), S&P500·다우는 추종 ETF 시세 -----
    async def overseas(self) -> list[IndexQuote]:
        real = self._us_indices if (self.kiwoom or settings.fred_enabled) else None
        return await self._cached("overseas", 300, real, [])

    async def _us_indices(self) -> list[IndexQuote]:
        out: list[IndexQuote] = []
        if settings.fred_enabled:
            res = await asyncio.gather(*(index_fred.fetch_index(n, s, settings.fred_api_key) for n, s in index_fred.SERIES),
                                       return_exceptions=True)
            for (n, s), r in zip(index_fred.SERIES, res):
                if isinstance(r, IndexQuote):
                    out.append(r)
                else:
                    log.warning("%s(FRED) 조회 실패: %s", s, r)
        if self.kiwoom:
            out += await self._us_etfs()
        return out

    async def _us_etfs(self) -> list[IndexQuote]:
        res = await asyncio.gather(*(self.kiwoom.us_quote(code, ex) for _, code, ex in US_INDEX_ETFS), return_exceptions=True)
        out = []
        for (name, code, _), r in zip(US_INDEX_ETFS, res):
            if isinstance(r, IndexQuote):
                out.append(IndexQuote(name=name, value=r.value, change_rate=r.change_rate))
            else:  # 한 종목이 실패해도 나머지는 보여준다
                log.warning("%s 미국 ETF 조회 실패: %s", code, r)
        return out

    # ----- 거시 지표: Supabase 키가 있을 때만 -----
    async def macro(self) -> list[tuple[str, float]]:
        return await self._cached("macro", 6 * 3600, macro.latest_macro if settings.supabase_enabled else None, [])

    async def schedule(self) -> list[ScheduleEvent]:
        return await self._cached("schedule", 6 * 3600, lambda: calendar.upcoming_events(settings.fred_api_key), [])


market = MarketService()

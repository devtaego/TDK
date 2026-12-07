"""데이터 소스를 한곳에 모은 서비스. 키가 없거나 호출이 실패하면 빈 값을 돌려준다 (목업 없음)."""
import asyncio
import logging
import time

from ..clients import calendar, dart, krx, macro, news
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
US_INDEX_ETFS = [("나스닥100", "QQQ", "ND"), ("S&P500", "SPY", "NY"), ("다우", "DIA", "NY")]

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


def _mentions(title: str, code: str, name: str) -> bool:
    """기사 제목에 종목 이름이나 별칭(예: 'SK하이닉스' → '하이닉스')이 들어 있는지."""
    t = title.replace(" ", "").lower()
    names = {name} | {alias for alias, c in NAME_TO_CODE.items() if c == code}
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
        names = dict(NAME_TO_CODE)
        if settings.dart_enabled or settings.krx_enabled:  # 별칭과 상장사 목록을 합쳐서 가장 긴 이름이 이기게 (별칭 '카카오' vs '카카오뱅크')
            names = {**_listed_names(), **NAME_TO_CODE}
        return _find(t, names)

    async def holdings(self) -> list[Holding]:
        real = self.kiwoom.balance if self.kiwoom else None
        return await self._cached("holdings", 15, real, [])

    async def quote(self, code: str) -> Quote | None:
        real = (lambda: self.kiwoom.stock_info(code)) if self.kiwoom else None
        return await self._cached(f"quote:{code}", 10, real, None)

    async def history(self, code: str, days: int = 20) -> list[float]:
        real = (lambda: self.kiwoom.daily_closes(code, days)) if self.kiwoom else None
        return await self._cached(f"hist:{code}", 600, real, [])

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
        key = "disc:" + ",".join(sorted(codes))
        real = (lambda: dart.recent_disclosures(settings.dart_api_key, codes)) if settings.dart_enabled else None
        return await self._cached(key, 300, real, [])

    async def news_for(self, codes_names: list[tuple[str, str]]) -> list[NewsItem]:
        results = await asyncio.gather(*(self.news(c, n) for c, n in codes_names))
        return [i for r in results for i in r]

    # ----- 해외 지수: 지수 추종 ETF 시세로 대신함 (지수 값이 아니라 ETF 가격·등락률이다) -----
    async def overseas(self) -> list[IndexQuote]:
        real = self._us_etfs if self.kiwoom else None
        return await self._cached("overseas", 300, real, [])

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

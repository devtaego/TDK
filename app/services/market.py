"""데이터 소스를 한곳에 모은 서비스. 키가 없거나 호출이 실패하면 빈 값을 돌려준다 (목업 없음)."""
import asyncio
import json
import logging
import re
import threading
import time
from datetime import date, timedelta

from ..clients import air_db, calendar, dart, dart_web, index_fred, krx, news
from .. import clock
from ..analysis import anomaly, disclosure_reaction as dr, precedent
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
    "하닉": "000660", "에스케이하이닉스": "000660",
    "한미사이언스": "008930", "한미약품": "128940",
    "삼성바이오로직스": "207940", "삼바": "207940",
    "셀트리온": "068270", "셀트": "068270",
}


# (음성에 읽을 이름, ETF 티커, 키움 거래소 코드) — 키움 usa20100으로 조회 확인 완료
US_INDEX_ETFS = [("나스닥100", "QQQ", "ND"), ("S&P500", "SPY", "NY"), ("다우", "DIA", "NY")]  # FRED 키가 있으면 나스닥은 실지수로 바꿈

# 음성 이름 → 미국 티커 (팀 backend 브랜치 e78f224). 모두 나스닥(ND) 상장
US_STOCKS = {
    "테슬라": "TSLA", "tesla": "TSLA", "tsla": "TSLA",
    "엔비디아": "NVDA", "nvidia": "NVDA", "nvda": "NVDA",
    "애플": "AAPL", "apple": "AAPL", "aapl": "AAPL",
    "마이크로소프트": "MSFT", "마소": "MSFT", "microsoft": "MSFT", "msft": "MSFT",
    "아마존": "AMZN", "amazon": "AMZN", "amzn": "AMZN",
    "구글": "GOOGL", "알파벳": "GOOGL", "googl": "GOOGL",
}


def is_us(code: str) -> bool:
    """국내 종목코드는 숫자 6자리, 미국 티커는 영문이다."""
    return bool(code) and not code.isdigit()

_listed: dict[str, str] | None = None
_listed_lock = threading.Lock()
_held_names: dict[str, str] = {}  # 보유 종목 이름 → 코드 (잔고를 받을 때마다 채움, 종목 목록이 없어도 바로 찾게)
LISTED_CACHE = "listed_names.json"  # 종목 목록 디스크 캐시 (하루 유효). KRX 목록은 처음 받는 데 15초쯤 걸림


_corp: dict[str, str] | None = None
_corp_lock = threading.Lock()


def _corp_codes() -> dict[str, str]:
    """종목코드 → DART corp_code, 프로세스당 한 번만 받는다."""
    with _corp_lock:
        return _corp_codes_locked()


def _corp_codes_locked() -> dict[str, str]:
    global _corp
    if _corp is None:
        try:
            _corp = dart.corp_codes(settings.dart_api_key)
        except Exception as e:
            log.warning("DART 고유번호 목록 로드 실패: %s", e)
            return {}
    return _corp


def _load_listed_cache() -> dict[str, str] | None:
    try:
        with open(LISTED_CACHE, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("day") == date.today().isoformat() and d.get("names"):
            return d["names"]
    except (OSError, ValueError):
        pass
    return None


def _listed_names() -> dict[str, str]:
    """DART 상장사 + KRX 종목 목록을 합쳐서 하루 한 번만 받는다 (DART 우선). 받은 목록은 파일에 저장해 재시작에도 다시 쓴다."""
    global _listed
    with _listed_lock:
        if _listed is not None:
            return _listed
        names = _load_listed_cache()
        if names is None:
            names = {}
            if settings.dart_enabled:
                try:
                    names.update(dart.listed_names(settings.dart_api_key))
                except Exception as e:
                    log.warning("DART 상장사 목록 로드 실패: %s", e)
            if settings.krx_enabled:
                try:
                    for name, code in krx.latest_listed_names(settings.krx_api_key).items():
                        names.setdefault(name, code)  # DART에 있으면 DART 값을 유지
                except Exception as e:
                    log.warning("KRX 종목 목록 로드 실패: %s", e)
            if names:
                try:
                    with open(LISTED_CACHE, "w", encoding="utf-8") as f:
                        json.dump({"day": date.today().isoformat(), "names": names}, f, ensure_ascii=False)
                except OSError as e:
                    log.warning("종목 목록 캐시 저장 실패: %s", e)
        _listed = names
        return _listed


def warm_up() -> None:
    """서버 시작 때 백그라운드에서 종목 목록과 DART 고유번호를 미리 받아 첫 질문이 느리지 않게 한다."""
    if settings.dart_enabled:  # '왜 내렸어'가 바로 쓰는 고유번호 표부터 (종목 목록은 받는 중에도 보유 종목으로 찾을 수 있음)
        _corp_codes()
    if settings.dart_enabled or settings.krx_enabled:
        _listed_names()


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

    def drop(self, key):
        self._d.pop(key, None)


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
        # 'A 말고 B', 'A 아니고 B'는 고쳐 말한 B를 먼저 찾는다
        m = re.search(r"(?:말고|아니고|아니라)\s*(.+)$", text or "")
        if m:
            hit = self._resolve(m.group(1))
            if hit:
                return hit
        return self._resolve(text) or self._held_prefix(text)

    def _held_prefix(self, text: str) -> str | None:
        """'삼성 얼마야'처럼 이름 앞부분만 말했을 때, 보유 종목 중 그 말로 시작하는 게 하나뿐이면 그 종목."""
        for w in re.findall(r"[가-힣A-Za-z]{2,}", text or ""):
            w = w.lower()
            hits = {c for n, c in _held_names.items() if n.replace(" ", "").lower().startswith(w)}
            if len(hits) == 1:
                return hits.pop()
        return None

    def _resolve(self, text: str) -> str | None:
        t = text.replace(" ", "").lower()
        if t.isdigit() and len(t) == 6:
            return t
        us = self.resolve_us(text)
        if us:
            return us
        names = {**_held_names, **NAME_TO_CODE}
        if _listed is not None:  # 별칭과 상장사 목록을 합쳐서 가장 긴 이름이 이기게 (별칭 '카카오' vs '카카오뱅크')
            names = {**_listed, **names}
        elif settings.dart_enabled or settings.krx_enabled:
            # 목록을 아직 받는 중이면 기다리지 않는다 (서버 전체가 15초 멈추던 문제). 보유 종목·별칭에 없을 때만 받는다
            hit = _find(t, names)
            if hit:
                return hit
            names = {**_listed_names(), **names}
        return _find(t, names)

    def resolve_us(self, text: str) -> str | None:
        """음성 문장에서 미국 종목 티커를 찾는다. 없으면 None."""
        return _find(text.replace(" ", "").lower(), US_STOCKS)

    async def us_quote(self, ticker: str) -> IndexQuote | None:
        real = (lambda: self.kiwoom.us_quote(ticker, "ND")) if self.kiwoom else None
        return await self._cached(f"usq:{ticker}", 60, real, None)

    async def _all_holdings(self) -> list[Holding]:
        """국내 + 미국 보유 종목. 미국 조회가 실패해도 국내 잔고는 보여준다."""
        out = await self.kiwoom.balance()
        try:
            out += await self.kiwoom.us_balance()
        except Exception as e:
            log.warning("미국 잔고 조회 실패: %s", e)
        return out

    async def holdings(self) -> list[Holding]:
        real = self._all_holdings if self.kiwoom else None
        hs = await self._cached("holdings", 4, real, [])
        # 키움 잔고 조회가 잠깐 실패하면 빈 잔고 대신 마지막으로 받은 잔고를 씀 (화면 금액이 왔다 갔다 하지 않게)
        if hs:
            self._last_holdings = hs
        elif getattr(self, "_last_holdings", None):
            self.cache.drop("holdings")
            hs = self._last_holdings
        for h in hs:
            if h.name:
                _held_names[h.name] = h.code
            # 잔고에 들어 있는 현재가로 시세 캐시를 채워 둠 → "삼성전자 얼마야"가 키움을 다시 부르지 않고 바로 답함
            if h.price and not is_us(h.code) and self.cache.get(f"quote:{h.code}") is None:
                self.cache.set(f"quote:{h.code}", Quote(code=h.code, name=h.name, price=h.price, change_rate=h.change_rate), 10)
        return hs

    async def quote(self, code: str) -> Quote | None:
        if is_us(code):
            iq = await self.us_quote(code)
            name = next((k for k, v in US_STOCKS.items() if v == code and not k.isascii()), iq.name if iq else code)
            return Quote(code=code, name=name, price=iq.value, change_rate=iq.change_rate, currency="USD") if iq else None
        real = (lambda: self.kiwoom.stock_info(code)) if self.kiwoom else None
        return await self._cached(f"quote:{code}", 10, real, None)

    async def investor_flow(self, code: str) -> list[dict]:
        """외국인·기관·개인 일자별 순매수 금액(백만원), 최신 → 과거."""
        if is_us(code):
            return []
        real = (lambda: self.kiwoom.investor_flow(code)) if self.kiwoom else None
        return await self._cached(f"flow:{code}", 120, real, [])

    async def history(self, code: str, days: int = 20) -> list[float]:
        if is_us(code):
            real = (lambda: self.kiwoom.us_daily_closes(code, days)) if self.kiwoom else None
            return await self._cached(f"hist:{code}", 600, real, [])
        real = (lambda: self.kiwoom.daily_closes(code, days)) if self.kiwoom else None
        return await self._cached(f"hist:{code}", 600, real, [])

    async def series(self, code: str) -> list[tuple[str, float]]:
        """(거래일, 종가) 긴 시계열. 과거 공시 반응 분석용이라 하루 한 번 정도만 받는다."""
        real = (lambda: self.kiwoom.daily_series(code)) if self.kiwoom else None
        return await self._cached(f"series:{code}", 6 * 3600, real, [])

    async def avg_trade_value(self, code: str, days: int = 60) -> float | None:
        """하루 평균 거래대금(원), 오늘을 뺀 최근 days 거래일. 수급 문장 기준용 (analysis/flow.py). 모르면 None."""
        if is_us(code) or not self.kiwoom:
            return None

        async def real():
            today = date.today().strftime("%Y%m%d")
            vals = [v for d, v in await self.kiwoom.daily_amounts(code) if d != today and v > 0][-days:]
            return sum(vals) / len(vals) * 1_000_000 if len(vals) >= 20 else None
        return await self._cached(f"avgval:{code}", 6 * 3600, real, None)

    async def dated_closes(self, code: str) -> list[tuple[str, float]]:
        """(거래일 YYYYMMDD, 종가) — 국내는 원, 미국은 달러. 주간 변화처럼 날짜 기준이 필요한 계산용."""
        if not is_us(code):
            return await self.series(code)
        real = (lambda: self.kiwoom.us_daily_series(code)) if self.kiwoom else None
        return await self._cached(f"usseries:{code}", 6 * 3600, real, [])

    async def precedent(self, code: str, title: str, today: str | None = None):
        """오늘 공시(title)와 같은 유형의 과거 측정 사건(최근 3건)과 칸 전형값. 측정 안 된 유형·표 없음이면 None.
        today 'YYYYMMDD': 반영일이 이 날보다 앞선 사건만 (오늘 공시 자신은 빠진다)."""
        cat = precedent.category(title)
        if not cat or is_us(code) or not settings.air_db_enabled:
            return None
        before = date(int(today[:4]), int(today[4:6]), int(today[6:8])) if today and len(today) >= 8 else date.today()

        async def real():
            (rows, total), table = await asyncio.gather(
                air_db.disclosure_history(settings.air_database_url, code, cat, before),
                self.disclosure_table([code]))
            return precedent.build(cat, rows, total, table.cell(cat, code))
        return await self._cached(f"prec:{code}:{cat}:{before}", 6 * 3600, real, None)

    async def disclosure_table(self, codes: list[str]) -> dr.Table:
        """공시 반응 칸 표 + 종목 최근 섹터·규모. 칸 표는 6시간, 종목 정보는 종목마다 6시간 재사용.
        DB 연결이 없거나 표가 비었으면 빈 Table (중요도는 키워드 표로 대신한다)."""
        if not settings.air_db_enabled:
            return dr.Table()
        cells = await self._cached("dr:cells", 6 * 3600,
                                   lambda: air_db.disclosure_cells(settings.air_database_url), [])
        if not cells:  # 표가 아직 비었다(적재 전): 10분 뒤 다시 본다
            self.cache.set("dr:cells", [], 600)
            return dr.Table()
        codes = sorted({c for c in codes if c.isdigit()})
        miss = [c for c in codes if self.cache.get(f"dr:prof:{c}") is None]
        if miss:
            try:
                rows = await air_db.disclosure_profiles(settings.air_database_url, miss)
            except Exception as e:
                log.warning("공시 반응 종목 정보 조회 실패: %s", e)
                rows = []
            got = {r["stock_code"]: r for r in rows}
            for c in miss:  # 없는 종목도 '없음'으로 기억한다 (공시 측정 사건이 없던 종목)
                self.cache.set(f"dr:prof:{c}", got.get(c, {}), 6 * 3600)
        profiles = [{"stock_code": c, **self.cache.get(f"dr:prof:{c}")} for c in codes if self.cache.get(f"dr:prof:{c}")]
        return dr.build_table(cells, profiles)

    # ----- 뉴스·공시 -----
    async def news(self, code: str, name: str) -> list[NewsItem]:
        real = (
            (lambda: news.search_news(settings.naver_client_id, settings.naver_client_secret, code, name))
            if settings.naver_enabled
            else None
        )
        return await self._cached(f"news:{code}", 300, real, [])

    async def disclosures(self, codes: list[str]) -> list[NewsItem]:
        codes = [c for c in codes if not is_us(c)]  # 미국 종목 공시(SEC)는 아직 연결하지 않았다
        if not codes:
            return []
        key = "disc:" + ",".join(sorted(codes))

        async def real():
            corp = await asyncio.to_thread(_corp_codes)
            # 직전 거래일까지 본다 (월요일·연휴 다음 날 아침에 직전 거래일 장 마감 뒤 공시를 놓치지 않게)
            back = (date.today() - clock.prev_trading_day(date.today())).days
            return await dart.recent_disclosures(settings.dart_api_key, codes, back, corp)
        items = await self._cached(key, 300, real if settings.dart_enabled else None, [])
        return await self.with_reaction(items)

    async def with_reaction(self, items: list[NewsItem]) -> list[NewsItem]:
        """공시마다 측정 유형·칸 별점·전형값을 붙인다 (analysis/disclosure_reaction.enrich)."""
        if not items:
            return items
        table = await self.disclosure_table([i.code for i in items])
        return [dr.enrich(i, table) for i in items]

    async def posted_times(self, day: date, corp_code: str) -> dict:
        """DART 웹 목록의 {접수번호: 게시 시각} (한 회사, 하루). 오늘은 10분, 지난 날은 하루 재사용."""
        if not settings.dart_web_time or not corp_code:
            return {}
        ttl = 600 if day >= date.today() else 24 * 3600
        return await self._cached(f"dartweb:{corp_code}:{day}", ttl, lambda: dart_web.posted_times(day, corp_code), {})

    async def timed_disclosures(self, codes: list[str]) -> list[NewsItem]:
        """disclosures() + 게시 시각(posted_at). 회사·날짜마다 DART 웹 목록을 한 번씩 본다.
        전날 저녁 접수분은 다음 날 07:30 에 게시되므로 접수일과 그다음 날 목록을 함께 본다."""
        items = await self.disclosures(codes)
        if not items or not settings.dart_web_time:
            return items
        corp = await asyncio.to_thread(_corp_codes)
        pairs = set()
        for i in items:
            if len(i.published) == 8 and corp.get(i.code):
                d = date(int(i.published[:4]), int(i.published[4:6]), int(i.published[6:8]))
                pairs |= {(corp[i.code], d), (corp[i.code], d + timedelta(days=1))}
        pairs = sorted(p for p in pairs if p[1] <= date.today())
        times: dict = {}
        for c, d in pairs:  # 한 번에 하나씩 (DART 웹은 몰아서 부르면 막힌다)
            for k, v in (await self.posted_times(d, c)).items():
                times.setdefault(k, v)
        out = []
        for i in items:
            t = times.get(dart_web.rcept_no(i.url) or "")
            out.append(i.model_copy(update={"posted_at": t.strftime("%Y%m%d%H%M")}) if t else i)
        return out

    async def news_for(self, codes_names: list[tuple[str, str]]) -> list[NewsItem]:
        results = await asyncio.gather(*(self.news(c, n) for c, n in codes_names))
        return [i for r in results for i in r]

    # ----- 해외 지수: 지수 추종 ETF 시세로 대신함 (지수 값이 아니라 ETF 가격·등락률이다) -----
    async def overseas(self) -> list[IndexQuote]:
        real = self._us_indices if (self.kiwoom or settings.fred_enabled) else None
        return await self._cached("overseas", 300, real, [])

    async def _us_indices(self) -> list[IndexQuote]:
        """나스닥은 FRED 실지수 종가(키가 있을 때), S&P500·다우는 추종 ETF 시세."""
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
            etfs = await self._us_etfs()
            out += [e for e in etfs if not (out and e.name.startswith("나스닥"))]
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

    async def kr_indices(self) -> list[IndexQuote]:
        """코스피·코스닥 지수 (키움 ka20001). 1분 동안 재사용."""
        if not self.kiwoom:
            return []

        async def real():
            res = await asyncio.gather(self.kiwoom.sector_index("0", "001", "코스피"),
                                       self.kiwoom.sector_index("1", "101", "코스닥"), return_exceptions=True)
            out = [r for r in res if isinstance(r, IndexQuote) and r.value]
            for r in res:
                if not isinstance(r, IndexQuote):
                    log.warning("국내 지수 조회 실패: %s", r)
            return out or None
        return await self._cached("kr_indices", 60, real, [])

    async def kosdaq_codes(self) -> set[str]:
        """코스닥 종목코드 (키움 ka10099 mrkt_tp=10). 하루 재사용. 실패하면 빈 집합."""
        real = (lambda: self.kiwoom.market_codes("10")) if self.kiwoom else None
        return await self._cached("kosdaq_codes", 24 * 3600, real, set())

    async def market_code(self, code: str) -> str | None:
        """'001' 코스피 / '101' 코스닥. 코스닥 목록을 못 받으면 None (코스피라고 넘겨짚지 않는다)."""
        if is_us(code):
            return None
        kosdaq = await self.kosdaq_codes()
        if not kosdaq:
            return None
        return "101" if code in kosdaq else "001"

    async def index_for(self, code: str) -> IndexQuote | None:
        """그 종목이 속한 시장 지수 (코스피/코스닥). 시장을 모르거나 지수를 못 받으면 None — 추측하지 않는다."""
        mc, idx = await asyncio.gather(self.market_code(code), self.kr_indices())
        if mc is None:
            return None
        name = "코스닥" if mc == "101" else "코스피"
        return next((i for i in idx if i.name == name), None)

    async def index_daily(self, market_code: str) -> dict[str, float]:
        """지수 일봉 {거래일: 종가} (키움 ka20006). 6시간 재사용."""
        async def real():
            return dict(await self.kiwoom.index_daily(market_code)) or None
        return await self._cached(f"idxd:{market_code}", 6 * 3600, real if self.kiwoom else None, {})

    async def local_anomaly(self, code: str, rate: float, hist: list[float] | None = None,
                            day: date | None = None) -> anomaly.Anomaly:
        """키바 자체 이상 변동 판정 (analysis/anomaly.py). 지수를 뺀 규칙이 정본이고,
        지수·날짜 붙은 종가를 못 받으면 지수를 빼지 않은 같은 규칙으로 대신한다 (adjusted=False)."""
        day = day or clock.move_day(clock.now_kst())
        if not is_us(code):
            mc = await self.market_code(code)
            if mc:
                ser, idx, quote = await asyncio.gather(self.dated_closes(code), self.index_daily(mc), self.index_for(code))
                before = day.strftime("%Y%m%d")
                if ser and idx and quote:
                    a = anomaly.detect_adjusted([x for x in ser if x[0] < before], idx, rate, quote.change_rate)
                    if a:
                        return a
        if hist is None:
            hist = await self.history(code)
        return anomaly.detect(hist, rate)

    async def kr_market_rates(self) -> list[tuple[str, str, IndexQuote]]:
        """(이름, 단위, 값): 원·달러 15:30 종가·국고채 3년·10년 (ECOS 일별 → 팀 DB). as_of = 그 거래일. 30분 재사용."""
        real = (lambda: air_db.market_rates(settings.air_database_url)) if settings.air_db_enabled else None
        return await self._cached("kr_market_rates", 1800, real, [])

    async def fx(self) -> IndexQuote | None:
        """원·달러 환율. 팀 DB 의 ECOS 15:30 종가(직전 거래일)가 정본이고, 없으면 FRED DEXKOUS
        (주 1회 공표라 며칠 늦다). as_of 에 기준일. 1시간 동안 재사용."""
        rates = await self.kr_market_rates()
        ecos = next((q for name, _, q in rates if name == index_fred.FX_SERIES[0]), None)
        if ecos:
            return ecos
        if not settings.fred_enabled:
            return None
        n, sid = index_fred.FX_SERIES
        return await self._cached("fx", 3600, lambda: index_fred.fetch_index(n, sid, settings.fred_api_key), None)

    # ----- 구조화 브리핑용 (FRED 관측일 포함) -----
    async def us_index_closes(self) -> list[IndexQuote]:
        """나스닥 종합·나스닥100·S&P500·다우 종가 (FRED). as_of = 관측일. 30분 재사용."""
        if not settings.fred_enabled:
            return []

        async def real():
            res = await asyncio.gather(*(index_fred.fetch_index(n, sid, settings.fred_api_key)
                                         for n, sid in index_fred.CLOSE_SERIES), return_exceptions=True)
            return [r for r in res if isinstance(r, IndexQuote)]
        return await self._cached("us_index_closes", 1800, real, [])

    async def us_index_etfs(self) -> list[tuple[str, str, IndexQuote]]:
        """(지수 이름, ETF 티커, ETF 시세). ETF 가격이지 지수 값이 아니다."""
        if not self.kiwoom:
            return []

        async def real():
            res = await asyncio.gather(*(self.kiwoom.us_quote(code, ex) for _, code, ex in US_INDEX_ETFS),
                                       return_exceptions=True)
            return [(n, code, r) for (n, code, _), r in zip(US_INDEX_ETFS, res) if isinstance(r, IndexQuote)]
        return await self._cached("us_index_etfs", 120, real, [])

    async def fred_macro(self) -> list[tuple[str, str, IndexQuote]]:
        """(이름, 단위, 값): 미국채·WTI·원달러 (FRED). 공표가 늦다 — as_of 로 판단한다."""
        if not settings.fred_enabled:
            return []
        series = index_fred.MACRO_SERIES + [(index_fred.FX_SERIES[0], index_fred.FX_SERIES[1], "KRW")]

        async def real():
            res = await asyncio.gather(*(index_fred.fetch_index(n, sid, settings.fred_api_key) for n, sid, _ in series),
                                       return_exceptions=True)
            return [(n, u, r) for (n, _, u), r in zip(series, res) if isinstance(r, IndexQuote)]
        return await self._cached("fred_macro", 1800, real, [])

    async def schedule(self) -> list[ScheduleEvent]:
        return await self._cached("schedule", 6 * 3600, lambda: calendar.upcoming_events(settings.fred_api_key), [])

    # ----- 팀 AIR DB: 국내 경제 일정 × 내 종목 업종 반응, 기준금리, 이상치 판정 -----
    async def kr_schedule(self, codes: list[str], days: int = 45) -> list[dict]:
        """앞으로 days일 안의 국내 경제 발표 일정과, 내 종목(codes)이 속한 업종의 과거 반응."""
        today = date.today()
        key = f"krsched:{today}:{days}:" + ",".join(sorted(codes))
        real = (lambda: air_db.upcoming_events(settings.air_database_url, codes, today, today + timedelta(days=days))) \
            if settings.air_db_enabled else None
        return await self._cached(key, 1800, real, [])

    async def base_rate(self) -> dict | None:
        real = (lambda: air_db.base_rate(settings.air_database_url)) if settings.air_db_enabled else None
        return await self._cached("baserate", 3600, real, None)

    async def macro(self) -> list[dict]:
        """국내 주요 지표(기준금리, 실업률, 경제성장률) 최신값."""
        real = (lambda: air_db.macro(settings.air_database_url)) if settings.air_db_enabled else None
        return await self._cached("macro", 3 * 3600, real, [])

    async def anomaly_signals(self, codes: list[str], days: int = 3) -> list[dict]:
        """데이터팀 이상치 판정: 흐름 5(장마감, signal_scope='close') + 흐름 6(장중 5분봉, 'intraday').
        장중 알림이 봉마다 들어오므로 1분만 재사용한다. 아직 적재 전이면 빈 목록."""
        codes = [c for c in codes if not is_us(c)]
        if not codes:
            return []
        since = date.today() - timedelta(days=days)
        real = (lambda: air_db.anomalies(settings.air_database_url, codes, since)) if settings.air_db_enabled else None
        return await self._cached(f"anom:{days}:" + ",".join(sorted(codes)), 60, real, [])


market = MarketService()

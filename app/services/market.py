"""데이터 소스를 한곳에 모은 서비스. 키가 없거나 호출이 실패하면 빈 값을 돌려준다 (목업 없음)."""
import asyncio
import logging
import re
import time
from collections import defaultdict
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import httpx

from .. import clock
from ..analysis import anomaly
from ..analysis import disclosure_reaction as dr, precedent
from ..clients import dart, dart_web, fred, krx, news, supabase
from ..clients.kiwoom import KiwoomClient
from ..config import settings
from ..market_calendar import prev_trading_day
from ..schemas import Holding, IndexQuote, NewsItem, Quote, ScheduleEvent
from ..speech import spoken_date

log = logging.getLogger("air.market")

# 키움 업종 지수 코드 (ka20001 inds_cd). 업종명은 ka10099 upName 과 같다 (data_analysis sector_names.json)
SECTOR_INDEX = {
    "001": {"음식료/담배": "005", "섬유/의류": "006", "종이/목재": "007", "화학": "008", "제약": "009", "비금속": "010",
            "금속": "011", "기계/장비": "012", "전기/전자": "013", "의료/정밀기기": "014", "운송장비/부품": "015",
            "유통": "016", "전기/가스": "017", "건설": "018", "운송/창고": "019", "통신": "020", "금융": "021",
            "증권": "024", "보험": "025", "일반서비스": "026", "제조": "027", "부동산": "028", "IT 서비스": "029",
            "오락/문화": "030"},
    "101": {"일반서비스": "103", "제조": "106", "건설": "107", "유통": "108", "운송/창고": "110", "금융": "111",
            "음식료/담배": "115", "섬유/의류": "116", "종이/목재": "117", "출판/매체복제": "118", "화학": "119",
            "제약": "120", "비금속": "121", "금속": "122", "기계/장비": "123", "전기/전자": "124",
            "의료/정밀기기": "125", "운송장비/부품": "126", "기타제조": "127", "통신": "128", "IT 서비스": "129",
            "오락/문화": "141"},
}
SIZE_INDEX = {"대형주": "002", "중형주": "003", "소형주": "004"}  # 코스피만. 코스닥은 코스닥 지수 자체가 중소형주 흐름에 가깝다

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

# 기사 제목이 말하는 주가 방향
UP_WORD = re.compile(r"급등|상승|강세|반등|오름|올라|올랐|상한가|신고가|%대?↑")
DOWN_WORD = re.compile(r"급락|하락|약세|내림|내려|내렸|떨어|하한가|신저가|폭락|%대?↓")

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
                if listed := krx.latest_listed_names(settings.krx_api_key):
                    codes = set(listed.values())  # DART에는 상장폐지된 회사('도움', '기린')도 있어 뺀다 (backend f6ff783)
                    _listed = listed | {n: c for n, c in _listed.items() if c in codes}
            except Exception as e:
                log.warning("KRX 종목 목록 로드 실패: %s", _reason(e))
    return _listed


# 미국 티커인지 확인 (국내 코드는 숫자로 시작)
def is_us(code: str) -> bool:
    """국내 코드는 '0001A0'처럼 영문이 섞여도 숫자로 시작하고, 미국 티커는 영문으로 시작한다."""
    return not code[:1].isdigit()


# 기사에서 종목을 부르는 이름들 (예: 'SK하이닉스', '하이닉스')
def _aliases(code: str, name: str) -> set[str]:
    return {name} | {alias for alias, c in {**NAME_TO_CODE, **US_STOCKS}.items() if c == code}


# 제목이 이 종목의 상승(하락)을 말하는지 확인
def _says_move(title: str, code: str, name: str, up: bool) -> bool:
    """종목 이름과 방향이 같은 토막에 있어야 한다. 'LG'에 'LG전자 급등'이나 'LG엔솔 급등'을 쓰지 않도록
    이름 뒤에는 조사만 허용하고, 반대 방향이 섞인 제목은 쓰지 않는다."""
    want, other = (UP_WORD, DOWN_WORD) if up else (DOWN_WORD, UP_WORD)
    said = re.compile(r"(?<![가-힣a-z])(?:" + "|".join(map(re.escape, _aliases(code, name)))
                      + r")(?:[은는이가도의와과](?![가-힣])|(?![가-힣a-z0-9]))", re.IGNORECASE)
    return not other.search(title) and any(said.search(p) and want.search(p) for p in re.split(r"…|\.{2,}|[\[\]]", title))


# 뉴스 제목에 종목명이 들어 있는지 확인
def _mentions(title: str, code: str, name: str) -> bool:
    """기사 제목에 종목 이름이나 별칭(예: 'SK하이닉스' → '하이닉스')이 들어 있는지."""
    if code in NEWS_FILTER:
        return bool(NEWS_FILTER[code][1].search(title))
    # 이름 바로 뒤가 숫자면 다른 회사다 ('이마트24'). '삼성전자 3분기'처럼 띄어 쓴 숫자는 괜찮다
    return any(re.search(r"\s*".join(map(re.escape, n.replace(" ", ""))) + r"(?!\d)", title, re.IGNORECASE) for n in _aliases(code, name) if n)


# 며칠 안에 나온 기사인지 확인 (기본 일주일)
def _is_recent(published: str, days: int = 7) -> bool:
    """published: 네이버 날짜 'Tue, 08 Dec 2026 13:00:00 +0900'. 읽을 수 없으면 거르지 않는다."""
    try:
        return datetime.now(timezone.utc) - parsedate_to_datetime(published) < timedelta(days=days)
    except (ValueError, TypeError):
        return True


# 문장에 있는 종목을 모두 찾음 (우선주 제외)
def _find_all(t: str, names: dict[str, str]) -> Iterator[tuple[int, int, str]]:
    """긴 이름부터 찾되, 이름 바로 뒤에 '우'가 붙으면(우선주 '삼성전자우') 보통주로 잘못 잡지 않는다.
    한 글자 이름('원', '젬')은 '원달러 환율' 같은 말에 잡히므로 찾지 않는다 (종목코드로는 조회된다).
    (시작, 끝, 코드)를 긴 이름부터 준다. 찾은 자리는 지워서 '카카오뱅크' 안의 '카카오'를 또 잡지 않는다."""
    for name in sorted(names, key=len, reverse=True):
        key = name.replace(" ", "").lower()
        i = t.find(key) if len(key) > 1 else -1
        if i >= 0 and not t[i + len(key):].startswith("우"):
            yield i, i + len(key), names[name]
            t = t[:i] + "\0" * len(key) + t[i + len(key):]


# 문장에서 가장 긴 종목명 하나의 코드
def _find(t: str, names: dict[str, str]) -> str | None:
    return next((code for _, _, code in _find_all(t, names)), None)


# 종목을 찾기 전에 문장 다듬기
def _searchable(text: str) -> str:
    t = re.sub(r"\s", "", text).lower()
    for word in ("코스피", "코스닥", "소비자", "메타버스"):  # 종목 '스피어', '비자', '메타'로 잡히지 않게
        t = t.replace(word, "")
    return t


# 데이터 소스 창구 (캐시, 실패 시 빈 값)
class MarketService:
    def __init__(self):
        self.kiwoom = (
            KiwoomClient(settings.kiwoom_appkey, settings.kiwoom_secretkey, settings.kiwoom_use_mock_server)
            if settings.kiwoom_enabled
            else None
        )
        self.cache: dict[str, tuple[float, object]] = {}  # 키 → (만료 시각, 값)
        self._locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def _cached(self, key: str, ttl: float, real, empty):
        """실데이터만 쓴다. 키가 없거나 호출이 실패하면 empty(빈 값)를 돌려준다."""
        async with self._locks[key]:  # 같은 값을 동시에 물으면 한 번만 조회하고 나눠 쓴다
            return await self._load(key, ttl, real, empty)

    async def _load(self, key: str, ttl: float, real, empty):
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
        return _find(_searchable(text), {**self.names(), **US_STOCKS})

    def resolve_codes(self, text: str) -> list[str]:
        """'현대차랑 기아'처럼 나란히 말한 종목 전부 (말한 순서). 떨어져 있는 이름은 흔한 낱말('대상')일 수 있어 넣지 않는다."""
        first = self.resolve_code(text)
        t = _searchable(text)
        group: list[str] = []
        end = None
        for i, j, code in sorted(_find_all(t, {**self.names(), **US_STOCKS})):
            if end is not None and not re.fullmatch(r"(?:이랑|랑|하고|와|과|및|그리고|[,·])*", t[end:i]):
                if first in group:
                    break
                group = []
            group.append(code)
            end = j
        return list(dict.fromkeys(group)) if first in group else [first] if first else []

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

    async def stats(self, code: str) -> dict[str, float]:
        """PER, 시가총액, 250일 최고·최저가 등. 국내 종목만 된다."""
        real = (lambda: self.kiwoom.stock_stats(code)) if self.kiwoom and not is_us(code) else None
        return await self._cached(f"stats:{code}", 60, real, {})

    async def history(self, code: str, before: date | None = None) -> list[float]:
        """before 전날까지 41일 종가 (자체 판정 40개 등락용. 비우면 오늘 제외, 오래된 것 → 최근)."""
        real = None
        if self.kiwoom:
            closes = self.kiwoom.us_daily_closes if is_us(code) else self.kiwoom.daily_closes
            real = lambda: closes(code, days=anomaly.WINDOW + 1, before=before)  # noqa: E731
        return await self._cached(f"hist:{code}:{before}", 600, real, [])

    async def dated_closes(self, code: str) -> list[tuple[str, float]]:
        """(거래일 YYYYMMDD, 종가), 오래된 것부터. 국내 종목만 (지수를 뺀 이상 변동 판정용). 6시간 재사용."""
        real = (lambda: self.kiwoom.daily_series(code)) if self.kiwoom and not is_us(code) else None
        return await self._cached(f"series:{code}", 6 * 3600, real, [])

    # ----- 이상 변동: 데이터팀 판정이 정본, 없으면 자체 판정 (briefing 브랜치에서 가져옴) -----
    async def anomaly_signals(self, codes: list[str], days: int = 5) -> list[dict]:
        """데이터팀 이상치 판정(air.anomaly_signals) 최근 days 일. 1분 재사용 (장중 판정이 5분마다 들어온다)."""
        codes = sorted(c for c in codes if not is_us(c))
        since = date.today() - timedelta(days=days)
        real = (lambda: supabase.anomalies(codes, since)) if settings.supabase_enabled and codes else None
        return await self._cached(f"anom:{','.join(codes)}:{since}", 60, real, [])

    async def kosdaq_codes(self) -> set[str]:
        """코스닥 종목코드 (키움 ka10099 mrkt_tp=10). 하루 재사용. 실패하면 빈 집합."""
        real = (lambda: self.kiwoom.market_codes("10")) if self.kiwoom else None
        return await self._cached("kosdaq_codes", 24 * 3600, real, set())

    async def market_code(self, code: str) -> str | None:
        """'001' 코스피 / '101' 코스닥. 코스닥 목록을 못 받으면 None (코스피라고 넘겨짚지 않는다)."""
        if is_us(code):
            return None
        kosdaq = await self.kosdaq_codes()
        return ("101" if code in kosdaq else "001") if kosdaq else None

    async def listing(self, market_code: str) -> dict[str, tuple[str, str]]:
        """{종목코드: (업종명, 규모)} (키움 ka10099). 하루 재사용. 실패하면 빈 값."""
        tp = "10" if market_code == "101" else "0"
        real = (lambda: self.kiwoom.market_listing(tp)) if self.kiwoom else None
        return await self._cached(f"listing:{market_code}", 24 * 3600, real, {})

    async def group_indices(self, code: str) -> list[IndexQuote]:
        """그 종목이 속한 업종 지수와 (코스피면) 규모 지수. 원인 설명에서 '업종·중소형주 전반의 흐름' 을 보는 데 쓴다.
        팀 판정은 코스피 지수 하나만 빼므로 중소형주·업종이 함께 움직인 날(2026-06-29: 코스피 −0.2%, 코스닥 +8.1%,
        코스피 종목 230개가 함께 상승)은 알림이 나도 이유를 못 댔다 (12-10). 모르면 빈 목록 — 추측하지 않는다."""
        mc = await self.market_code(code)
        if mc is None:
            return []
        sector, size = (await self.listing(mc)).get(code, ("", ""))
        want = []
        if (sc := SECTOR_INDEX[mc].get(sector)):
            want.append((f"{sector.replace('/', '·')} 업종", sc))
        if mc == "001" and (zc := SIZE_INDEX.get(size)):
            want.append((f"코스피 {size}", zc))
        tp = "1" if mc == "101" else "0"

        async def one(name: str, ic: str) -> IndexQuote | None:  # 못 받으면 None (_cached 가 실패를 삼킨다)
            real = (lambda: self.kiwoom.index_quote(name, tp, ic)) if self.kiwoom else None
            return await self._cached(f"idx:{mc}:{ic}", 60, real, None)
        return [q for q in await asyncio.gather(*(one(n, ic) for n, ic in want)) if q]

    async def team_universe(self) -> set[str]:
        """데이터팀 이상치 판정 대상 종목 (air.anomaly_universe). 하루 재사용. 못 읽으면 빈 집합."""
        real = supabase.anomaly_universe if settings.supabase_enabled else None
        return await self._cached("team_universe", 24 * 3600, real, set())

    async def close_judgment(self, day: date) -> dict | None:
        """그 거래일 데이터팀 종가 판정 실행 기록·보류 종목 (air.anomaly_runs·holds). 5분 재사용. 못 읽으면 None."""
        real = (lambda: supabase.close_judgment(day)) if settings.supabase_enabled else None
        return await self._cached(f"close_judgment:{day}", 300, real, None)

    async def team_judges(self, code: str) -> bool:
        """데이터팀이 이상 변동을 판정하는 종목인가 (흐름 5 종가 791종목·흐름 6 장중 757종목 = 코스피 보통주).
        이 종목은 팀 판정이 정본이라 그날 팀 판정이 없으면 '이상 없음'으로 보고 자체 판정을 하지 않는다 (2026-12-09 결정).
        예외는 briefing._team_missed (데이터팀 보류 종목·판정이 돌지 않은 날, 12-10).
        서버는 β(종목별 250일 회귀)를 받을 곳이 없어 흐름 5 와 같은 판정을 할 수 없다.
        팀 판정을 읽을 수 없으면(Supabase 미연결·권한 없음) False — 그때는 자체 판정으로 대신한다.
        대상 목록은 air.anomaly_universe. 그 표를 못 읽으면 '코스피 + 코드 끝자리 0(보통주)' 으로 근사한다
        (근사하면 코스피 ETF·스팩·리츠도 대상으로 잡힌다)."""
        if is_us(code) or not settings.supabase_enabled or not supabase.anomalies_readable():
            return False
        if universe := await self.team_universe():
            return code in universe
        return code.endswith("0") and await self.market_code(code) == "001"

    async def index_for(self, code: str) -> IndexQuote | None:
        """그 종목이 속한 시장 지수 (코스피/코스닥). 모르면 None — 추측하지 않는다."""
        mc = await self.market_code(code)
        if mc is None:
            return None
        name = "코스닥" if mc == "101" else "코스피"
        return next((i for i in await self.domestic() if i.name == name), None)

    async def index_daily(self, market_code: str) -> dict[str, float]:
        """지수 일봉 {거래일: 종가} (키움 ka20006). 6시간 재사용."""
        async def real():
            return dict(await self.kiwoom.index_daily(market_code)) or None
        return await self._cached(f"idxd:{market_code}", 6 * 3600, real if self.kiwoom else None, {})

    async def regular_rate(self, code: str, day: date) -> float | None:
        """그 거래일의 정규장 종가(15:30) 등락률(%) = 그날 15:30 종가 / 직전 거래일 15:30 종가 − 1.
        5분봉에 둘 중 하나라도 없으면 None (20:00 값으로 채우지 않는다. 데이터팀 흐름 5 와 같은 보류). 10분 재사용."""
        if not self.kiwoom:
            return None
        closes = await self._cached(f"regular:{code}", 600, lambda: self.kiwoom.regular_closes(code), {})
        now, prev = closes.get(day.strftime("%Y%m%d")), closes.get(prev_trading_day(day).strftime("%Y%m%d"))
        return (now / prev - 1) * 100 if now and prev else None

    async def local_anomaly(self, code: str, rate: float, hist: list[float] | None = None) -> anomaly.Anomaly:
        """키바 자체 이상 변동 판정. 시장 지수 등락을 뺀 규칙(detect_adjusted)이 정본이고,
        지수·날짜 붙은 종가를 못 받으면(미국 종목 포함) 지수를 빼지 않은 같은 규칙(detect)으로 대신한다.
        국내 종목의 그날 등락은 키움 현재가 등락(16:00~20:00 애프터마켓까지 움직임)이 아니라 정규장 종가(15:30)로 다시 잰다
        (12-10, 지수는 정규장 종가라 시각을 맞춘다). 정규장 종가를 못 구하면 판정하지 않는다(보류)."""
        if not is_us(code) and self.kiwoom:
            reg = await self.regular_rate(code, clock.move_day(clock.now_kst()))
            if reg is None:
                return anomaly.Anomaly(z=0.0, daily_vol=0.0, is_anomaly=False)
            rate = reg
        if not is_us(code) and (mc := await self.market_code(code)):
            ser, idx, quote = await asyncio.gather(self.dated_closes(code), self.index_daily(mc), self.index_for(code))
            before = clock.move_day(clock.now_kst()).strftime("%Y%m%d")
            if ser and idx and quote:
                a = anomaly.detect_adjusted([x for x in ser if x[0] < before], idx, rate, quote.change_rate)
                if a:
                    return a
        return anomaly.detect(hist if hist is not None else await self.history(code), rate)

    async def _all_holdings(self) -> list[Holding]:
        """국내 + 미국 보유 종목. 미국 조회가 실패해도 국내 잔고는 보여준다."""
        out = await self.kiwoom.balance()
        try:
            out += await self.kiwoom.us_balance()
        except Exception as e:
            log.warning("미국 잔고 조회 실패: %s", _reason(e))
        return out

    # ----- 뉴스·공시 -----
    async def news(self, code: str, name: str, price: bool = False) -> list[NewsItem]:
        """price: 주가 기사로 좁혀 찾는다."""
        query = name
        if price or is_us(code):  # '스타벅스'만 찾으면 신메뉴·광고 기사가 대부분이라 주가 기사로 좁힌다
            query = (NEWS_FILTER[code][0] if code in NEWS_FILTER else name) + " 주가"
        real = (
            (lambda: news.search_news(settings.naver_client_id, settings.naver_client_secret, code, query))
            if settings.naver_enabled
            else None
        )
        items = await self._cached(f"news:{code}:{query}", 300, real, [])
        # 종목과 무관하거나, 일주일이 넘었거나, 추천·예측인 기사는 음성으로 읽지 않는다
        return [i for i in items if _mentions(i.title, code, name) and _is_recent(i.published)
                and not FORECAST.search(i.title.replace(" ", ""))]

    async def move_news(self, code: str, name: str, up: bool) -> NewsItem | None:
        """이 종목이 오른(내린) 것을 다룬 최근 하루 안의 기사."""
        return next((n for n in await self.news(code, name, price=True)
                     if _is_recent(n.published, 1) and _says_move(n.title, code, name, up)), None)

    async def disclosures(self, codes: list[str]) -> list[NewsItem]:
        codes = [c for c in codes if not is_us(c)]  # 미국 종목 공시(SEC)는 아직 연결하지 않았다
        if not codes:
            return []
        key = "disc:" + ",".join(sorted(codes))

        async def real():
            # 고유번호를 아는 종목은 회사별로 받는다 (전체 목록을 20쪽 넘게 받지 않게)
            return await dart.recent_disclosures(settings.dart_api_key, codes, await self.corp_codes())
        items = await self._cached(key, 300, real if settings.dart_enabled else None, [])
        newest: dict[tuple[str, str], NewsItem] = {}  # 임원마다 따로 낸 같은 제목의 공시는 최신 것 하나만
        for i in items:
            newest.setdefault((i.code, i.title), i)
        return await self.with_reaction(list(newest.values()))

    async def with_reaction(self, items: list[NewsItem]) -> list[NewsItem]:
        """공시마다 측정 유형·반응 크기·전형값을 붙인다 (disclosure_reaction.enrich). 중요도가 이 값을 쓴다."""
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

    async def corp_codes(self) -> dict[str, str]:
        """종목코드 → DART 고유번호. 하루 재사용."""
        real = (lambda: asyncio.to_thread(dart.corp_codes, settings.dart_api_key)) if settings.dart_enabled else None
        return await self._cached("corp_codes", 24 * 3600, real, {})

    async def timed_disclosures(self, codes: list[str]) -> list[NewsItem]:
        """disclosures() + 게시 시각(posted_at, DART 웹). '왜 움직였나' 는 움직임보다 먼저 나온 공시만 근거로 쓴다.
        전날 저녁 접수분은 다음 날 07:30 에 게시되므로 접수일과 그다음 날 목록을 함께 본다."""
        items = await self.disclosures(codes)
        if not items or not settings.dart_web_time:
            return items
        corp = await self.corp_codes()
        pairs = set()
        for i in items:
            if len(i.published) == 8 and corp.get(i.code):
                d = date(int(i.published[:4]), int(i.published[4:6]), int(i.published[6:8]))
                pairs |= {(corp[i.code], d), (corp[i.code], d + timedelta(days=1))}
        times: dict = {}
        for c, d in sorted(p for p in pairs if p[1] <= date.today()):  # 한 번에 하나씩 (DART 웹은 몰아서 부르면 막힌다)
            for k, v in (await self.posted_times(d, c)).items():
                times.setdefault(k, v)
        out = []
        for i in items:
            t = times.get(dart_web.rcept_no(i.url) or "")
            out.append(i.model_copy(update={"posted_at": t.strftime("%Y%m%d%H%M")}) if t else i)
        return out

    async def precedent(self, code: str, title: str, today: str | None = None):
        """오늘 공시(title)와 같은 유형의 과거 측정 사건(최근 3건)과 칸 전형값. 측정 안 된 유형·연결 없음이면 None.
        today 'YYYYMMDD': 반영일이 이 날보다 앞선 사건만 (오늘 공시 자신은 빠진다)."""
        cat = precedent.category(title)
        if not cat or is_us(code) or not settings.supabase_enabled:
            return None
        before = date(int(today[:4]), int(today[4:6]), int(today[6:8])) if today and len(today) >= 8 else date.today()

        async def real():
            (rows, total), table = await asyncio.gather(supabase.disclosure_history(code, cat, before),
                                                        self.disclosure_table([code]))
            return precedent.build(cat, rows, total, table.cell(cat, code))
        return await self._cached(f"prec:{code}:{cat}:{before}", 6 * 3600, real, None)

    async def news_for(self, codes_names: list[tuple[str, str]]) -> list[NewsItem]:
        results = await asyncio.gather(*(self.news(c, n) for c, n in codes_names))
        return list({i.title: i for r in results for i in r}.values())  # 두 종목이 함께 나온 기사는 한 번만

    async def cause_news(self, codes_names: list[tuple[str, str]]) -> list[NewsItem]:
        """이상 변동의 관련 보도 후보: 종목 이름 검색 + '이름 주가' 검색(특징주 기사가 잘 잡힌다)."""
        results = await asyncio.gather(*(self.news(c, n, price=p) for c, n in codes_names for p in (False, True)))
        return list({(i.code, i.title): i for r in results for i in r}.values())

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

    async def market_rates(self) -> list[tuple[str, float, str]]:
        """원·달러 환율·국고채 3년·10년 (ECOS 거래일 종가, Supabase). 하루 두 번 갱신되므로 30분 재사용."""
        return await self._cached("market_rates", 1800,
                                  supabase.latest_market_rates if settings.supabase_enabled else None, [])

    async def schedule(self, days: int = 7, codes: list[str] | None = None) -> list[ScheduleEvent]:
        """codes: 보유 종목. 그 종목의 공시 일정(유상증자·주총·IR)도 넣는다. 없으면 거시·미국 일정만."""
        key = f"schedule:{days}:" + ",".join(sorted(codes or []))
        return await self._cached(key, 3600, lambda: self._upcoming_events(days, codes), [])

    async def _upcoming_events(self, days: int = 7, codes: list[str] | None = None) -> list[ScheduleEvent]:
        """앞으로 days일 안의 일정: 연준 금리 결정 + 미국 지표 발표(FRED) + 한국 발표(Supabase).
        codes(보유 종목)를 주면 그 종목의 공시 일정(유상증자·주총·IR)도 넣는다."""
        today = date.today()
        end = today + timedelta(days=days)
        found = [(d, "미국 연준 기준금리 결정") for d in fred.FOMC_DECISIONS]
        sources = []
        if settings.fred_enabled:
            sources.append(fred.release_dates(settings.fred_api_key))
        if settings.supabase_enabled:
            sources.append(supabase.scheduled_rows(today, end, codes))
        stars = await self.calendar_stars()
        rows_kr: list[dict] = []
        # (날짜, 제목) → 공시 일정의 유형·내 종목, 거시 일정의 달력 별. 연준 결정은 팀 DB 달력에 없어 별 3개로 둔다 (backend f6ff783)
        extra: dict[tuple, dict] = {f: {"stars": 3} for f in found}
        for r in await asyncio.gather(*sources, return_exceptions=True):
            if isinstance(r, BaseException):  # 한쪽이 실패해도 나머지 일정은 보여준다
                log.warning("발표 일정 조회 실패: %s", _reason(r))
                continue
            for x in r:
                if isinstance(x, dict):
                    rows_kr.append(x)
                    found.append((x["date"], x["title"]))
                    if x["codes"]:
                        extra[(x["date"], x["title"])] = {"type_code": x["type_code"], "codes": x["codes"]}
                    elif stars.get(x.get("family")):
                        extra[(x["date"], x["title"])] = {"stars": stars[x["family"]]}
                else:
                    found.append(x)
        macro = [x for x in rows_kr if not x["codes"] and x.get("version_id") and today <= x["date"] <= end]
        if codes and macro:
            try:
                reacts = await supabase.sector_reactions([x["version_id"] for x in macro], codes)
            except Exception as e:  # 업종 반응을 못 읽어도 일정은 말한다
                log.warning("업종 반응 조회 실패: %s", _reason(e))
                reacts = {}
            for x in macro:
                if reacts.get(x["version_id"]):
                    extra.setdefault((x["date"], x["title"]), {})["impacts"] = reacts[x["version_id"]]
        found = sorted((f for f in found if today <= f[0] <= end), key=lambda f: f[0])  # 같은 날이면 연준이 먼저
        return [ScheduleEvent(date=spoken_date(d), title=t, **extra.get((d, t), {})) for d, t in found]

    async def calendar_stars(self) -> dict[str, int]:
        """발표 family → 달력 별 1~3. 거의 바뀌지 않아 6시간 재사용. 못 읽으면 빈 값 (일정은 그대로 말한다)."""
        return await self._cached("calendar_stars", 6 * 3600,
                                  supabase.calendar_stars if settings.supabase_enabled else None, {})

    async def disclosure_table(self, codes: list[str]):
        """공시 반응 칸 표 + 종목 최근 섹터·규모 (6시간 재사용). 연결이 없으면 빈 표."""
        if not settings.supabase_enabled:
            return dr.Table()
        cells = await self._cached("dr:cells", 6 * 3600, supabase.disclosure_cells, [])
        codes = sorted({c for c in codes if c.isdigit()})
        profs = await self._cached("dr:prof:" + ",".join(codes), 6 * 3600,
                                   lambda: supabase.disclosure_profiles(codes), []) if (cells and codes) else []
        return dr.build_table(cells, profs)

market = MarketService()

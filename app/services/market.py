"""데이터 소스를 한곳에 모은 서비스. 키가 없거나 호출이 실패하면 빈 값을 돌려준다 (목업 없음)."""
import asyncio
import json
import logging
import re
import threading
import time
from datetime import date, timedelta

from .. import clock
from ..clients import air_db, calendar, dart, index_fred, krx, news
from ..analysis import anomaly, precedent
from ..clients.kiwoom import KiwoomClient
from ..config import settings
from ..schemas import Holding, IndexQuote, NewsItem, Quote, ScheduleEvent

log = logging.getLogger("air.market")

# 음성 질문의 종목명 → 코드. 실서비스에선 키움 종목 마스터 전체로 바꿀 것.
NAME_TO_CODE = {
    "다우기술": "023590", "다우데이타": "032190",
    "삼성전자": "005930", "삼전": "005930",
    "sk하이닉스": "000660", "하이닉스": "000660",
    "키움증권": "039490", "키움": "039490",
    "naver": "035420", "네이버": "035420",
    "lg에너지솔루션": "373220", "엘지에너지솔루션": "373220", "엘지엔솔": "373220", "엔솔": "373220",
    "현대차": "005380", "현대자동차": "005380",
    "카카오": "035720",
    "하닉": "000660", "에스케이하이닉스": "000660",
    "한미사이언스": "008930", "한미약품": "128940",
    "삼성바이오로직스": "207940", "삼바": "207940", "삼성바이오": "207940",
    "셀트리온": "068270", "셀트": "068270",
    # 아이폰 받아쓰기가 영문 약자를 한글 발음으로 적는 경우 (에스케이·케이티·앤지)와 줄임말
    "sk바이오팜": "326030", "에스케이바이오팜": "326030", "바이오팜": "326030", "바팜": "326030", "sk바팜": "326030", "에스케이바팜": "326030",
    # 이름이 바뀐 종목의 옛 이름 (사람들이 아직 옛 이름으로 부름)
    "제이콘텐트리": "036420", "콘텐트리": "036420",  # → 콘텐트리중앙
    "포스코": "005490", "포스코홀딩스": "005490",  # → POSCO홀딩스
    "삼성엔지니어링": "028050",  # → 삼성E&A
    "두산중공업": "034020",  # → 두산에너빌리티
    "대우조선해양": "042660", "대우조선": "042660",  # → 한화오션
    "현대중공업": "329180",  # → HD현대중공업
    "현대중공업지주": "267250",  # → HD현대
    "kt&g": "033780", "ktng": "033780", "케이티앤지": "033780", "케이티엔지": "033780", "키티앤지": "033780", "케이티앤드지": "033780", "kt앤지": "033780",
}


# (음성에 읽을 이름, ETF 티커, 키움 거래소 코드) — 키움 usa20100으로 조회 확인 완료
US_INDEX_ETFS = [("나스닥100", "QQQ", "ND"), ("S&P500", "SPY", "NY"), ("다우", "DIA", "NY")]  # FRED 키가 있으면 나스닥은 실지수로 바꿈

# 음성 이름 → 미국 티커 (팀 backend 브랜치 e78f224). 모두 나스닥(ND) 상장
US_STOCKS = {
    "테슬라": "TSLA", "tesla": "TSLA", "tsla": "TSLA", "테슬": "TSLA",
    "엔비디아": "NVDA", "nvidia": "NVDA", "nvda": "NVDA", "엔비": "NVDA",
    "애플": "AAPL", "apple": "AAPL", "aapl": "AAPL",
    "마이크로소프트": "MSFT", "마소": "MSFT", "microsoft": "MSFT", "msft": "MSFT",
    "아마존": "AMZN", "amazon": "AMZN", "amzn": "AMZN",
    "구글": "GOOGL", "알파벳": "GOOGL", "googl": "GOOGL", "유튜브": "GOOGL",
    # 팀 backend 브랜치의 30개 목록 (거래소는 kiwoom._us_post가 자동으로 찾음)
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
# 투자 추천이나 주가 예측으로 들리는 기사 제목은 읽지 않는다 (팀 backend 브랜치)
FORECAST = re.compile(r"목표가|목표주가|적정주가|투자의견|매수로|매수의견|매도의견|추천|유망주|상승여력|주가전망|뛴다|오른다|오를까|반등할|사야|팔아야")


def _mentions(title: str, code: str, name: str) -> bool:
    """기사 제목에 종목 이름이나 별칭(예: 'SK하이닉스' → '하이닉스')이 들어 있는지."""
    if code in NEWS_FILTER:
        return bool(NEWS_FILTER[code][1].search(title))
    t = title.replace(" ", "").lower()
    names = {name} | {a for a, c in {**NAME_TO_CODE, **US_STOCKS}.items() if c == code}
    return any(n.replace(" ", "").lower() in t for n in names if n and len(n) >= 2)


def news_ok(title: str, code: str, name: str) -> bool:
    """음성으로 읽을 기사: 종목이 제목에 나오고, 추천·예측으로 들리지 않는 것."""
    return _mentions(title, code, name) and not FORECAST.search(title.replace(" ", ""))



KR_CODE = re.compile(r"^\d[0-9A-Z]{5}$")  # 국내 종목코드: 6자리, 새 코드는 영문이 섞임 (0010S0)


def is_kr(code: str) -> bool:
    return bool(KR_CODE.match(code or ""))


def is_us(code: str) -> bool:
    """국내 종목코드는 숫자로 시작하는 6자리(새 코드는 영문 섞임), 미국 티커는 영문이다."""
    return bool(code) and not is_kr(code)

_listed: dict[str, str] | None = None
_eng: dict[str, str] | None = None  # 상장사 영문명 → 코드 (영어로 받아쓴 종목명용, 처음 쓸 때 한 번 받음)
_listed_lock = threading.Lock()
_held_names: dict[str, str] = {}  # 보유 종목 이름 → 코드 (잔고를 받을 때마다 채움, 종목 목록이 없어도 바로 찾게)
def _us_open_now() -> bool:
    from datetime import datetime as _dt
    from zoneinfo import ZoneInfo
    ny = _dt.now(ZoneInfo("America/New_York"))
    m = ny.hour * 60 + ny.minute
    return ny.weekday() < 5 and 570 <= m < 960


US_CLOSE_CACHE = "us_close.json"  # 미국 지수 마지막 정규장 값 (장이 닫힌 동안 같은 값으로 말하게)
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
            log.warning("DART 고유번호 목록 로드 실패: %r", e)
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


# 코스닥 종목코드: 종목 마스터를 받을 때 같이 채움 (kosdaq_codes가 ka10099 여러 쪽을 또 부르지 않게)
KOSDAQ_CODES: set[str] | None = None


async def load_kiwoom_master(kiwoom) -> int:
    """키움 종목 마스터(ka10099: 코스피·코스닥·ETF·ETN, 우선주 포함, 지금 상장된 것만)로 종목 목록을 바꾼다.
    DART 목록은 상장폐지 회사·옛 이름이 섞이고 ETF·우선주가 없어서, 키움 목록을 받으면 그걸 쓴다. 하루 한 번, 파일 캐시."""
    global _listed, KOSDAQ_CODES
    try:
        with open(LISTED_CACHE, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("day") == date.today().isoformat() and d.get("src") == "kiwoom" and d.get("names"):
            with _listed_lock:
                _listed = d["names"]
            if len(d.get("kosdaq") or []) > 500:
                KOSDAQ_CODES = set(d["kosdaq"])
            return len(_listed)
    except (OSError, ValueError):
        pass
    names: dict[str, str] = {}
    kosdaq: set[str] = set()
    for tp in ("0", "10", "8", "60"):
        try:
            for row in await kiwoom.stock_list(tp):
                code, name = str(row.get("code") or "").strip(), str(row.get("name") or "").strip()
                code = code[1:] if code[:1].isalpha() else code
                if code and name:
                    names.setdefault(name, code)
                if tp == "10" and code:
                    kosdaq.add(code)
        except Exception as e:
            log.warning("키움 종목 목록(%s) 실패: %r", tp, e)
    if len(names) < 1000:  # 일부만 받았으면 기존 목록 유지
        return 0
    with _listed_lock:
        _listed = names
    if len(kosdaq) > 500:  # 같은 ka10099 응답으로 코스닥 목록도 채워 둠 (따로 또 받지 않게)
        KOSDAQ_CODES = kosdaq
    try:
        with open(LISTED_CACHE, "w", encoding="utf-8") as f:
            json.dump({"day": date.today().isoformat(), "src": "kiwoom", "names": names,
                       "kosdaq": sorted(KOSDAQ_CODES or [])}, f, ensure_ascii=False)
    except OSError as e:
        log.warning("종목 목록 캐시 저장 실패: %r", e)
    return len(names)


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
                    log.warning("DART 상장사 목록 로드 실패: %r", e)
            if settings.krx_enabled:
                try:
                    if listed := krx.latest_listed_names(settings.krx_api_key):
                        # DART에는 상장폐지된 회사('도움', '기린')도 있어 KRX 목록에 있는 코드만 남긴다 (backend 브랜치 수정)
                        codes = set(listed.values())
                        names = listed | {n: c for n, c in names.items() if c in codes}
                except Exception as e:
                    log.warning("KRX 종목 목록 로드 실패: %r", e)
            if names:
                try:
                    with open(LISTED_CACHE, "w", encoding="utf-8") as f:
                        json.dump({"day": date.today().isoformat(), "names": names}, f, ensure_ascii=False)
                except OSError as e:
                    log.warning("종목 목록 캐시 저장 실패: %r", e)
        _listed = names
        return _listed


def warm_up() -> None:
    """서버 시작 때 백그라운드에서 종목 목록과 DART 고유번호를 미리 받아 첫 질문이 느리지 않게 한다."""
    if settings.dart_enabled:  # '왜 떨어졌어'가 바로 쓰는 고유번호 표부터 (종목 목록은 받는 중에도 보유 종목으로 찾을 수 있음)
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


# 영문 약자를 읽는 소리로: "삼성SDS" = "삼성에스디에스", "LG화학" = "엘지화학", "KT&G" = "케이티앤지".
# 받아쓰기·상장사 목록이 서로 다르게 적어도 같은 이름으로 찾게 양쪽을 이 소리로 바꿔 비교한다
_LETTER = dict(zip("abcdefghijklmnopqrstuvwxyz", "에이 비 씨 디 이 에프 지 에이치 아이 제이 케이 엘 엠 엔 오 피 큐 알 에스 티 유 브이 더블유 엑스 와이 지".split()))
_spk_cache: dict[str, str] = {}


def spoken(s: str) -> str:
    """소문자·공백 없는 이름의 영문 글자를 한글 읽기로 (한글·숫자는 그대로)."""
    r = _spk_cache.get(s)
    if r is None:
        r = "".join(_LETTER.get(ch, "앤" if ch == "&" else ch) for ch in s)
        if len(_spk_cache) < 20000:
            _spk_cache[s] = r
    return r


_AFTER_OK = re.compile(r"^(은|는|이|가|량|수량|평단|평균|을|를|도|의|랑|이랑|하고|만|에|와|과|주|얼마|왜|어때|어떄|뉴스|공시|주가|가격|시세|현재가|지금|오늘|요즘|몇|좀|전망|차트|사|팔|매수|매도|수익|$)")


_ETF_KO = [("코덱스", "KODEX"), ("타이거", "TIGER"), ("케이비스타", "KBSTAR"), ("하나로", "HANARO"), ("라이즈", "RISE"), ("에이스", "ACE"),
           ("아리랑", "ARIRANG"), ("에스앤피", "S&P"), ("에스엔피", "S&P"), ("에센피", "S&P")]
_ETF_BRAND = re.compile(r"(?i)\b(kodex|tiger|kbstar|hanaro|rise|ace|sol|plus|arirang|kosef|timefolio|koact)\b")


def _etf_spoken(text: str) -> str:
    """ETF 브랜드를 한글로 받아쓴 경우(코덱스 200 → KODEX 200). 브랜드 뒤 '쏠·플러스'는 ETF 말일 때만 바꿈."""
    t = text or ""
    for ko, en in _ETF_KO:
        t = t.replace(ko, en)
    if re.search(r"(?i)kodex|tiger|kbstar|hanaro|rise|ace|arirang", t) is None:
        t = re.sub(r"^쏠\s|(?<=\s)쏠\s", "SOL ", t)
        t = re.sub(r"^플러스\s|(?<=\s)플러스\s(?=[가-힣A-Z0-9])", "PLUS ", t)
    return t


def _find(t: str, names: dict[str, str], raw: str | None = None) -> str | None:
    """긴 이름부터 찾되, 이름 바로 뒤에 '우'가 붙으면(우선주 '삼성전자우') 보통주로 잘못 잡지 않는다.
    글자 그대로 못 찾으면 영문 약자를 읽는 소리로 바꿔 한 번 더 찾는다 (삼성SDS ↔ 삼성에스디에스)."""
    order = sorted(names, key=len, reverse=True)
    pref: list[tuple[int, int]] = []  # '…우'(우선주)라서 건너뛴 자리: 그 안의 더 짧은 이름(LG화학우 → LG)으로도 잡지 않음
    for name in order:
        key = name.replace(" ", "").lower()
        i = t.find(key) if key else -1
        if i >= 0 and t[i + len(key):].startswith("우"):
            pref.append((i, i + len(key) + 1))
            continue
        if i >= 0 and any(a <= i < b for a, b in pref):
            continue
        if i >= 0:
            # 두 글자 한글 이름('테스')은 뒤에 다른 글자가 붙어 있으면 다른 낱말('테스트')이므로 건너뜀
            if raw is not None and len(key) <= 2 and re.fullmatch(r"[가-힣]+", key):
                rr = re.sub(r"\s+", " ", raw.lower())
                ok = any(_AFTER_OK.match(rr[m.end():].lstrip()) or rr[m.end():m.end() + 1] in (" ", "", ",", "?", ".")
                         for m in re.finditer(re.escape(key), rr))
                if not ok:
                    continue
            return names[name]
    if pref:
        return ""  # 우선주를 말했는데 목록에 없으면 보통주로 바꾸지 않음 (엉뚱한 종목 주문 화면 방지). 빈 글자 = 더 찾지 말라는 뜻
    ts = spoken(t)
    for name in sorted(names, key=lambda n: len(spoken(n.replace(" ", "").lower())), reverse=True):
        key = spoken(name.replace(" ", "").lower())
        if len(key) < 3:
            continue
        i = ts.find(key)
        if i >= 0 and not ts[i + len(key):].startswith("우"):
            return names[name]
    return None


_CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
_JONG = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"
_JM: dict[str, str] = {}


def _jamo(w: str) -> str:
    r = _JM.get(w)
    if r is None:
        out = []
        for ch in w:
            c = ord(ch) - 0xAC00
            if 0 <= c < 11172:
                out.append(_CHO[c // 588] + _JUNG[c % 588 // 28] + _JONG[c % 28].strip())
            else:
                out.append(ch)
        r = _JM[w] = "".join(out)
    return r


def _lev(a: str, b: str, cap: int) -> int:
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, y in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y))
        if min(cur) > cap:
            return cap + 1
        prev = cur
    return prev[-1]


def _fuzzy(t: str, names: dict[str, str], starts: set[int] | None = None) -> str | None:
    """받아쓰기가 이름을 조금 틀리게 적은 경우 (제이컨텐츠리 → 제이콘텐트리): 네 글자 이상 한글 이름만, 자모로 비교해 거의 같을 때만.
    첫 글자 초성이 같고 길이가 ±1인 구간만 비교한다."""
    best: tuple[float, int, str] | None = None
    for name, code in names.items():
        k = name.replace(" ", "")
        if len(k) < 4 or not all("가" <= ch <= "힣" for ch in k):
            continue
        kj = _jamo(k)
        cap = max(1, round(len(kj) * 0.17))
        c0, c1 = kj[0], _jamo(k[1])[0]  # 앞 두 글자 초성은 같아야 함 (엉뚱한 말이 이름으로 잡히지 않게)
        for i in range(len(t)):
            if (starts is not None and i not in starts) or not ("가" <= t[i] <= "힣") or _jamo(t[i])[0] != c0 or i + 1 >= len(t) or _jamo(t[i + 1])[0] != c1:
                continue
            for L in (len(k), len(k) + 1, len(k) - 1):
                w = t[i:i + L]
                if len(w) != L:
                    continue
                d = _lev(_jamo(w), kj, cap)
                if d <= cap:
                    score = (d / len(kj), -len(k), code)
                    if best is None or score < best:
                        best = score
    return best[2] if best else None


class MarketService:
    def __init__(self):
        self.kiwoom = (
            KiwoomClient(settings.kiwoom_appkey, settings.kiwoom_secretkey, settings.kiwoom_use_mock_server)
            if settings.kiwoom_enabled
            else None
        )
        self.cache = _TTLCache()

    async def _cached(self, key: str, ttl: float, real, empty, stale: float = 0):
        """실데이터만 쓴다. 키가 없거나 호출이 실패하면 empty(빈 값)를 돌려준다.
        stale초: 유효 시간이 지났어도 그 안에 받은 좋은 값이 있으면 바로 돌려주고 뒤에서 새로 받는다 (화면이 기다리지 않게)."""
        hit = self.cache.get(key)
        if hit is not None:
            return hit
        if stale and real is not None:
            good = getattr(self, "_good", {}).get(key)
            if good and time.monotonic() - good[0] < stale:
                bg = getattr(self, "_bg", None)
                if bg is None:
                    bg = self._bg = {}
                if not bg.get(key) or bg[key].done():
                    async def refresh():
                        try:
                            await self._cached(key, ttl, real, empty)
                        except Exception:
                            pass
                    bg[key] = asyncio.create_task(refresh())
                return good[1]
        if real is None:
            return empty
        # 같은 값을 동시에 여러 곳에서 찾을 때(브리핑이 종목마다 지수를 찾는 등) 키움에 한 번만 묻고 결과를 나눠 씀.
        # 예전엔 캐시가 비어 있으면 동시에 들어온 수만큼 줄을 서서 키움 대기열이 꽉 찼음 (12/10 로그: ka20001 대기 초과)
        fl = self.__dict__.setdefault("_inflight", {})
        t = fl.get(key)
        if t is None or t.done():
            t = asyncio.ensure_future(self._fetch(key, ttl, real, empty))
            fl[key] = t
            t.add_done_callback(lambda _t, k=key: fl.pop(k, None) if fl.get(k) is _t else None)
        return await asyncio.shield(t)

    async def _fetch(self, key: str, ttl: float, real, empty):
        value, failed = None, False
        if real is not None:
            try:
                value = await real()
            except Exception as e:  # 실패해도 서비스가 멈추지 않도록
                failed = True
                log.warning("%s 실데이터 조회 실패: %s", key, e)
        if value is None:
            value = empty
        # 실패 결과는 잠깐만 캐시해서, API가 복구되면 곧 다시 받도록 한다.
        # 오래 쓰는 값(일봉·긴 시계열·종목 목록, 10분 이상)은 2분: 키움이 밀릴 때 30초마다 다시 줄 서서 더 밀리지 않게
        self.cache.set(key, value, (120 if ttl >= 600 else min(ttl, 30)) if failed else ttl)
        if not failed and value not in (None, {}, []):
            if not hasattr(self, "_good"):
                self._good = {}
            self._good[key] = (time.monotonic(), value)
        return value

    # ----- 종목 -----
    def name_of(self, code: str) -> str:
        """종목코드 → 읽을 이름 (시세를 못 받아도 '000660' 대신 이름을 말하려고)."""
        for src in (_held_names, NAME_TO_CODE, US_STOCKS):
            for n, c in src.items():
                if c == code and not n.isascii():
                    return n
        try:
            for n, c in (_listed or {}).items():
                if c == code:
                    return n
        except Exception:
            pass
        return code

    def resolve_code(self, text: str, fuzzy: bool = True) -> str | None:
        # 'A 말고 B', 'A 아니고 B'는 고쳐 말한 B를 먼저 찾는다
        m = re.search(r"(?:말고|아니고|아니라)\s*(.+)$", text or "")
        if m:
            hit = self._resolve(m.group(1))
            if hit:
                return hit
        r = self._resolve(text)
        if r == "":
            return None
        return r or self._held_prefix(text) or (self._resolve_fuzzy(text) if fuzzy else None) or (self._resolve_eng(text) if fuzzy else None)

    def _resolve_eng(self, text: str) -> str | None:
        """받아쓰기가 국내 종목명을 영어로 적은 경우 (Contentree 중앙 → 콘텐트리중앙): DART 영문명 앞부분으로 찾음."""
        ws = re.findall(r"[a-z][a-z0-9&]{3,}", (text or "").lower())
        if not ws or not settings.dart_enabled:
            return None
        global _eng
        if _eng is None:
            try:
                _eng = dart.listed_eng(settings.dart_api_key)
            except Exception as e:
                log.warning("DART 영문명 목록 로드 실패: %r", e)
                _eng = {}
        joined = re.sub(r"[^a-z0-9]", "", (text or "").lower())
        for w in sorted(ws, key=len, reverse=True):
            for key in (joined, w):
                hits = sorted((n for n in _eng if n.startswith(key) or (len(key) >= 6 and key.startswith(n))), key=len)
                if hits and key:
                    return _eng[hits[0]]
        return None

    def _resolve_fuzzy(self, text: str) -> str | None:
        """마지막 수단: 받아쓰기가 이름을 조금 틀리게 적은 경우 (제이컨텐츠리 → 제이콘텐트리). 종목 목록이 이미 있을 때만."""
        words = re.findall(r"[가-힣a-z0-9&]+", (text or "").lower())
        names = {**(_listed or {}), **_held_names, **NAME_TO_CODE}
        # 이름 앞부분만 말한 경우 ("삼성바이오" → 삼성바이오로직스): 상장사 이름이 그 말로 시작하면 가장 짧은 이름 (별칭·보유 종목 우선)
        for w in sorted(words, key=len, reverse=True):
            if len(w) < 4 or not re.fullmatch(r"[가-힣]+", w):
                continue
            pre = sorted((n for n in names if n.replace(" ", "").lower().startswith(w)), key=lambda n: (n not in NAME_TO_CODE and n not in _held_names, len(n)))
            if pre:
                return names[pre[0]]
        # 비슷한 이름은 낱말 시작에서만 비교 ("삼성바이오"의 '성바이오'가 '선바이오'로 잡히지 않게)
        t, starts = "", set()
        for w in words:
            starts.add(len(t)); t += w
        return _fuzzy(t, names, starts)

    def _held_prefix(self, text: str) -> str | None:
        """'삼성 얼마야'처럼 이름 앞부분만 말했을 때, 보유 종목 중 그 말로 시작하는 게 하나뿐이면 그 종목."""
        for w in re.findall(r"[가-힣A-Za-z]{2,}", text or ""):
            w = w.lower()
            hits = {c for n, c in _held_names.items() if n.replace(" ", "").lower().startswith(w)}
            if len(hits) == 1:
                return hits.pop()
        return None

    def _resolve(self, text: str) -> str | None:
        text = _etf_spoken(text)
        t = text.replace(" ", "").lower()
        if is_kr(t.upper()):
            return t.upper()
        us = self.resolve_us(text)
        if us:
            return us
        names = {**_held_names, **NAME_TO_CODE}
        if _listed is not None:  # 별칭과 상장사 목록을 합쳐서 가장 긴 이름이 이기게 (별칭 '카카오' vs '카카오뱅크')
            names = {**_listed, **names}
        elif settings.dart_enabled or settings.krx_enabled:
            # 목록을 아직 받는 중이면 기다리지 않는다 (서버 전체가 15초 멈추던 문제). 보유 종목·별칭에 없을 때만 받는다
            hit = _find(t, names, text)
            if hit:
                return hit
            names = {**_listed_names(), **names}
        return _find(t, names, text)

    async def search(self, q: str, n: int = 8) -> list[dict]:
        """관심 종목 추가용 이름 검색: 상장사 목록·별칭·보유 종목·미국 주요 종목에서 이름에 q가 들어간 것 (앞부분 일치 먼저)."""
        t = (q or "").replace(" ", "").lower()
        if not t:
            return []
        listed = _listed if _listed is not None else ((await asyncio.to_thread(_listed_names)) if (settings.dart_enabled or settings.krx_enabled) else {})
        pool = {**(listed or {}), **NAME_TO_CODE, **_held_names, **{k: v for k, v in US_STOCKS.items() if not k.isascii()}}
        best: dict[str, tuple] = {}
        for name, code in pool.items():
            k = name.replace(" ", "").lower()
            if t not in k and t != str(code).lower():
                continue
            rank = (0 if k == t or str(code).lower() == t else 1 if k.startswith(t) else 2, len(name))
            if code not in best or rank < best[code][0]:
                best[code] = (rank, self.name_of(code) if self.name_of(code) != code else name)
        out = sorted(best.items(), key=lambda x: x[1][0])[:n]
        return [{"code": c, "name": nm, "us": is_us(c)} for c, (_, nm) in out]

    def resolve_us(self, text: str) -> str | None:
        """음성 문장에서 미국 종목 티커를 찾는다. 없으면 None."""
        return _find(text.replace(" ", "").lower(), US_STOCKS)

    async def us_quote(self, ticker: str) -> IndexQuote | None:
        real = (lambda: self.kiwoom.us_quote(ticker)) if self.kiwoom else None
        # 미국 장이 닫혀 있으면 값이 거의 안 바뀌니 30분마다만 새로 조회 (usa20100 '대기 초과' 몰림 줄이기, 12/9 20:25)
        return await self._cached(f"usq:{ticker}", 60 if _us_open_now() else 1800, real, None, stale=1800)  # 키움 해외 조회가 줄 서서 8초 대기 초과가 잦음(12/9): 30분 안 값은 바로 주고 뒤에서 갱신

    async def _all_holdings(self) -> list[Holding]:
        """국내 + 미국 보유 종목. 미국 조회가 실패해도 국내 잔고는 보여준다."""
        out = await self.kiwoom.balance()
        try:
            out += await self.kiwoom.us_balance()
        except Exception as e:
            log.warning("미국 잔고 조회 실패: %r", e)
        return out

    async def holdings(self, stale_ok: float = 0) -> list[Holding]:
        """보유 종목. 키움 호출(잔고 + 종목별 등락률)이 몇 초 걸리므로
        - 동시에 여러 곳에서 불러도 키움은 한 번만 부른다 (앱을 열 때 잔고·일정·브리핑이 겹침)
        - stale_ok초 안에 받은 잔고가 있으면 그걸 바로 돌려주고 뒤에서 새로 받는다 (앱 첫 화면용)"""
        last = getattr(self, "_last_holdings", None)
        age = time.monotonic() - getattr(self, "_holdings_at", 0.0)
        if stale_ok and last and age < stale_ok and self.cache.get("holdings") is None:
            if not getattr(self, "_holdings_bg", None) or self._holdings_bg.done():
                self._holdings_bg = asyncio.create_task(self.holdings())
            return last
        if not hasattr(self, "_holdings_lock"):
            self._holdings_lock = asyncio.Lock()
        async with self._holdings_lock:  # 앞선 호출이 받는 중이면 기다렸다가 그 결과(캐시)를 씀
            hs = await self._holdings_fetch()
        return hs

    async def _holdings_fetch(self) -> list[Holding]:
        real = self._all_holdings if self.kiwoom else None
        fresh = self.cache.get("holdings") is None
        hs = await self._cached("holdings", 4, real, [])
        # 키움 잔고 조회가 잠깐 실패하면 빈 잔고 대신 마지막으로 받은 잔고를 씀 (화면 금액이 왔다 갔다 하지 않게)
        if hs:
            self._last_holdings = hs
            if fresh:
                self._holdings_at = time.monotonic()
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

    async def prefetch_quotes(self, codes: list[str]) -> None:
        """보유 종목 시세를 미리 받아 30초 캐시 (첫 '얼마야' 3.5초 → 즉시). 실패는 무시."""
        if not self.kiwoom:
            return
        for c in codes:
            if is_us(c):
                continue
            try:
                v = await self.kiwoom.stock_info(c)
                if v:
                    self.cache.set(f"quote:{c}", v, 30)
            except Exception:
                pass

    async def cash(self) -> dict:
        """예수금·D+2·주문 가능 금액 (원). 키 없거나 실패하면 빈 dict."""
        real = self.kiwoom.cash if self.kiwoom else None
        return await self._cached("cash", 10, real, {}) or {}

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

    async def ohlc(self, code: str, period: str = "d", n: int = 60) -> list[list]:
        """차트용 봉 (국내만): d 일봉, w 주봉, m 월봉. 일봉 한 번(최대 600거래일)을 받아 주·월로 묶는다. 10분 캐시."""
        if is_us(code):
            return []
        real = (lambda: self.kiwoom.daily_ohlc(code, 600)) if self.kiwoom else None
        rows = await self._cached(f"ohlc:{code}", 600, real, [])
        if period not in ("w", "m"):
            return rows[-n:]
        out: list[list] = []
        for r in rows:
            d = str(r[0])
            try:
                key = d[:6] if period == "m" else "%d-%02d" % date(int(d[:4]), int(d[4:6]), int(d[6:8])).isocalendar()[:2]
            except ValueError:
                continue
            if out and out[-1][6] == key:
                b = out[-1]
                b[2], b[3], b[4], b[5], b[0] = max(b[2], r[2]), min(b[3], r[3]), r[4], b[5] + r[5], r[0]
            else:
                out.append([r[0], r[1], r[2], r[3], r[4], r[5], key])
        return [b[:6] for b in out][-n:]

    async def series(self, code: str) -> list[tuple[str, float]]:
        """(거래일, 종가) 긴 시계열. 과거 공시 반응 분석용이라 하루 한 번 정도만 받는다."""
        real = (lambda: self.kiwoom.daily_series(code)) if self.kiwoom else None
        return await self._cached(f"series:{code}", 6 * 3600, real, [])

    async def past_disclosures(self, code: str) -> list[tuple[str, str]]:
        """한 종목의 최근 3년 공시 [(접수일, 제목)]."""
        async def real():
            corp = (await asyncio.to_thread(_corp_codes)).get(code)
            return await dart.company_disclosures(settings.dart_api_key, corp) if corp else []
        return await self._cached(f"pastdisc:{code}", 6 * 3600, real if settings.dart_enabled else None, [])

    async def precedent(self, code: str, title: str, today: str | None = None):
        """오늘 공시(title)와 같은 유형의 과거 공시 뒤 3거래일 주가 반응. 사례가 부족하면 None."""
        cat = precedent.category(title)
        if not cat or is_us(code):
            return None
        past, ser = await asyncio.gather(self.past_disclosures(code), self.series(code))
        return precedent.summarize(cat, precedent.reactions(past, ser, cat, exclude_date=today))

    # ----- 뉴스·공시 -----
    async def news(self, code: str, name: str) -> list[NewsItem]:
        query = name
        if is_us(code):  # 미국 종목은 이름만 찾으면 신메뉴·광고 기사가 많아 주가 기사로 좁힘
            query = (NEWS_FILTER[code][0] if code in NEWS_FILTER else name) + " 주가"
        real = (
            (lambda: news.search_news(settings.naver_client_id, settings.naver_client_secret, code, query, 50 if is_us(code) else 15))
            if settings.naver_enabled
            else None
        )
        items = await self._cached(f"news:{code}", 300, real, [])
        return [i for i in items if news_ok(i.title, code, name)]

    async def disclosures(self, codes: list[str]) -> list[NewsItem]:
        codes = [c for c in codes if not is_us(c)]  # 미국 종목 공시(SEC)는 아직 연결하지 않았다
        if not codes:
            return []
        key = "disc:" + ",".join(sorted(codes))
        async def real():  # 고유번호를 아는 종목은 회사별로 받는다 (전체 목록은 하루 20쪽이 넘는다)
            return await dart.recent_disclosures(settings.dart_api_key, codes, await asyncio.to_thread(_corp_codes))
        return await self._cached(key, 300, real if settings.dart_enabled else None, [])

    async def news_for(self, codes_names: list[tuple[str, str]]) -> list[NewsItem]:
        results = await asyncio.gather(*(self.news(c, n) for c, n in codes_names))
        return [i for r in results for i in r]

    # ----- 해외 지수: 지수 추종 ETF 시세로 대신함 (지수 값이 아니라 ETF 가격·등락률이다) -----
    async def overseas(self) -> list[IndexQuote]:
        real = self._us_indices if (self.kiwoom or settings.fred_enabled) else None
        if not self.kiwoom:
            return await self._cached("overseas", 300, real, [], stale=1800)
        # 미국 장이 닫혀 있으면 마지막 정규장 값으로 고정 (12/9 20:34 '대체로 올랐어요' → 20:36 '떨어졌어요': 장 전 거래·일부 ETF 실패로 흔들림)
        from datetime import datetime as _dt
        from zoneinfo import ZoneInfo
        ny = _dt.now(ZoneInfo("America/New_York"))
        m = ny.hour * 60 + ny.minute
        open_ = ny.weekday() < 5 and 570 <= m < 960
        d = ny.date() if (ny.weekday() < 5 and m >= 570) else ny.date() - timedelta(days=1)
        while d.weekday() >= 5:
            d -= timedelta(days=1)
        key = d.isoformat()  # 지금 보여 줄(또는 진행 중인) 정규장 날짜
        try:
            with open(US_CLOSE_CACHE, encoding="utf-8") as f:
                snap = json.load(f)
        except Exception:
            snap = {}
        if not open_ and snap.get("key") == key and snap.get("items"):
            return [IndexQuote(**x) for x in snap["items"]]  # 고정값이 있으면 키움에 묻지도 않음
        res = await self._cached("overseas", 300, real, [], stale=1800)
        if res and len(res) >= len(US_INDEX_ETFS):  # 셋 다 받았을 때만 기록 (일부 실패한 묶음으로 고정하지 않게)
            try:
                with open(US_CLOSE_CACHE, "w", encoding="utf-8") as f:
                    json.dump({"key": key, "items": [r.model_dump() for r in res]}, f, ensure_ascii=False)
            except Exception:
                pass
        return res

    async def _us_indices(self) -> list[IndexQuote]:
        """미국 지수: 추종 ETF 시세(나스닥100·S&P500·다우, 같은 시각 기준). ETF를 못 받으면 FRED 실지수 종가."""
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
            # 같은 시각 기준으로 맞춤: ETF 시세가 있으면 ETF로 (FRED 종가는 하루 늦을 수 있어 S&P·다우와 날짜가 어긋남)
            if any(e.name.startswith("나스닥") for e in etfs):
                out = [o for o in out if not o.name.startswith("나스닥")]
            out += etfs
        return out

    async def _us_etfs(self) -> list[IndexQuote]:
        res = await asyncio.gather(*(self.kiwoom.us_quote(code, ex) for _, code, ex in US_INDEX_ETFS), return_exceptions=True)
        out = []
        for (name, code, _), r in zip(US_INDEX_ETFS, res):
            last = getattr(self, "_etf_last", None)
            if last is None:
                last = self._etf_last = {}
            if isinstance(r, IndexQuote):
                q = IndexQuote(name=name, value=r.value, change_rate=r.change_rate)
                last[name] = (time.monotonic(), q)
                out.append(q)
            else:  # 한 종목이 실패해도 나머지는 보여준다. 30분 안에 받은 값이 있으면 그 값으로 (서버를 켠 직후 대기 초과 등)
                log.warning("%s 미국 ETF 조회 실패: %r", code, r)
                if name in last and time.monotonic() - last[name][0] < 1800:
                    out.append(last[name][1])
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

    async def market_glance(self) -> dict:
        """오늘의 시장 한눈에 재료 (키움 ka20003·ka90001·ka90009). 3분 동안 재사용. 키가 없거나 실패하면 {}."""
        if not self.kiwoom:
            return {}
        from ..analysis import glance

        async def real():
            kp, kq, th, fl = await asyncio.gather(self.kiwoom.all_sector_index("001"), self.kiwoom.all_sector_index("101"),
                                                  self.kiwoom.theme_groups(), self.kiwoom.foreign_inst_top("001"),
                                                  return_exceptions=True)
            ok = lambda x: x if isinstance(x, list) else []
            for x in (kp, kq, th, fl):
                if isinstance(x, Exception):
                    log.warning("시장 한눈에 조회 실패: %r", x)
            g = {"kospi": glance.breadth(ok(kp), "코스피"), "kosdaq": glance.breadth(ok(kq), "코스닥"),
                 "themes": glance.top_themes(ok(th)), "flow": glance.flow_top(ok(fl))}
            return g if (g["kospi"] or g["themes"] or g["flow"]) else None
        return await self._cached("market_glance", 180, real, {}, stale=1800)

    async def fx(self) -> IndexQuote | None:
        """원·달러 환율 (FRED DEXKOUS, 전 영업일 기준). 1시간 동안 재사용."""
        if not settings.fred_enabled:
            return None
        n, sid = index_fred.FX_SERIES
        return await self._cached("fx", 3600, lambda: index_fred.fetch_index(n, sid, settings.fred_api_key), None)

    async def fx_cross(self, kind: str) -> IndexQuote | None:
        """원·엔(100엔당)·원·유로 환율 (FRED, 전 영업일 기준). kind: jpy | eur"""
        if not settings.fred_enabled or kind not in index_fred.FX_CROSS:
            return None
        return await self._cached("fx:" + kind, 3600, lambda: index_fred.fetch_cross(kind, settings.fred_api_key), None)

    async def schedule(self) -> list[ScheduleEvent]:
        return await self._cached("schedule", 6 * 3600, lambda: calendar.upcoming_events(settings.fred_api_key), [])

    # ----- 팀 AIR DB: 국내 경제 일정 × 내 종목 업종 반응, 기준금리, 이상치 판정 -----
    async def kr_schedule(self, codes: list[str], days: int = 45) -> list[dict]:
        """앞으로 days일 안의 국내 경제 발표 일정과, 내 종목(codes)이 속한 업종의 과거 반응."""
        today = date.today()
        key = f"krsched:{today}:{days}:" + ",".join(sorted(codes))
        real = (lambda: air_db.upcoming_events(settings.air_database_url, codes, today, today + timedelta(days=days))) \
            if settings.air_db_enabled else None
        evs = await self._cached(key, 1800, real, [])
        # 다른 회사의 유상증자 납입일·상장·청약 같은 일정은 빼고, 경제 발표와 내 종목 일정만 (12/10: 홈·대화·브리핑 어디서나)
        held = [self.name_of(c) for c in codes]
        corp = re.compile(r"유상증자|무상증자|납입|상장|청약|공모|배정|감자|합병|분할|주주총회|주총")
        return [e for e in evs if not corp.search(e.get("title", "")) or any(n and n in e.get("title", "") for n in held)]

    async def base_rate(self) -> dict | None:
        real = (lambda: air_db.base_rate(settings.air_database_url)) if settings.air_db_enabled else None
        return await self._cached("baserate", 3600, real, None)

    async def macro(self) -> list[dict]:
        """국내 주요 지표(기준금리, 실업률, 경제성장률) 최신값."""
        real = (lambda: air_db.macro(settings.air_database_url)) if settings.air_db_enabled else None
        return await self._cached("macro", 3 * 3600, real, [])

    async def market_rates(self) -> list[dict]:
        """원·달러 환율(서울 외환시장 종가)·국고채 3년·10년 최신값 (팀 AIR DB, ECOS). 30분 재사용."""
        real = (lambda: air_db.market_rates(settings.air_database_url)) if settings.air_db_enabled else None
        return await self._cached("market_rates", 1800, real, [])

    # ----- 이상 변동: 데이터팀 판정이 정본, 없으면 자체 판정 (backend 브랜치에서 옮김, 2026-12-09) -----
    async def anomaly_signals(self, codes: list[str], days: int = 5) -> list[dict]:
        """데이터팀 이상치 판정(air.anomaly_signals) 최근 days 일. 1분 재사용 (장중 판정이 5분마다 들어온다)."""
        codes = sorted(c for c in codes if not is_us(c))
        since = date.today() - timedelta(days=days)
        real = (lambda: air_db.anomalies(settings.air_database_url, codes, since)) \
            if settings.air_db_enabled and codes else None
        return await self._cached(f"anom:{','.join(codes)}:{since}", 60, real, [])

    async def team_judged(self, code: str) -> bool:
        """데이터팀이 이 종목의 지금 등락을 이미 판정했나. 그러면 판정 행이 없는 것은 '이상 없음'이다.
        대상 목록에 있어도 그날 팀 결과가 올라오지 않았으면 False (서버가 직접 계산한다)."""
        if is_us(code) or not settings.air_db_enabled:
            return False
        dsn = settings.air_database_url
        if code not in await self._cached("team_universe", 24 * 3600, lambda: air_db.anomaly_universe(dsn), set()):
            return False
        now = clock.now_kst()
        day, scope = clock.move_day(now), "intraday" if clock.kr_session_at(now) == "regular" else "close"
        return await self._cached(f"team_ran:{day}:{scope}", 60, lambda: air_db.anomaly_ran(dsn, day, scope), False)

    async def kosdaq_codes(self) -> set[str]:
        """코스닥 종목코드 (키움 ka10099 mrkt_tp=10). 하루 재사용. 실패하면 빈 집합."""
        if KOSDAQ_CODES:
            return KOSDAQ_CODES
        real = (lambda: self.kiwoom.market_codes("10")) if self.kiwoom else None
        return await self._cached("kosdaq_codes", 24 * 3600, real, set())

    async def market_code(self, code: str) -> str | None:
        """'001' 코스피 / '101' 코스닥. 코스닥 목록을 못 받으면 None (코스피라고 넘겨짚지 않는다)."""
        if is_us(code):
            return None
        kosdaq = await self.kosdaq_codes()
        return ("101" if code in kosdaq else "001") if kosdaq else None

    async def index_for(self, code: str) -> IndexQuote | None:
        """그 종목이 속한 시장 지수 (코스피/코스닥). 모르면 None."""
        mc = await self.market_code(code)
        if mc is None:
            return None
        name = "코스닥" if mc == "101" else "코스피"
        return next((i for i in await self.kr_indices() if i.name == name), None)

    async def index_daily(self, market_code: str) -> dict[str, float]:
        """지수 일봉 {거래일: 종가} (키움 ka20006). 6시간 재사용."""
        async def real():
            return dict(await self.kiwoom.index_daily(market_code)) or None
        return await self._cached(f"idxd:{market_code}", 6 * 3600, real if self.kiwoom else None, {})

    async def local_anomaly(self, code: str, rate: float, hist: list[float] | None = None) -> anomaly.Anomaly:
        """키바 자체 이상 변동 판정. 데이터팀 β·평소 변동폭이 있으면 β 로 시장 영향을 빼고 3.5배 기준(detect_beta),
        없으면 지수 등락을 그대로 빼고(detect_adjusted), 지수·날짜 붙은 종가를 못 받으면(미국 종목 포함) 지수를 빼지 않고(detect) 본다."""
        if not is_us(code) and (mc := await self.market_code(code)):
            day = clock.move_day(clock.now_kst())
            real = (lambda: air_db.anomaly_baseline(settings.air_database_url, code, day)) if settings.air_db_enabled else None
            base, quote = await asyncio.gather(self._cached(f"baseline:{code}:{day}", 3600, real, None), self.index_for(code))
            if base and quote and base.get("sigma_daily"):
                return anomaly.detect_beta(base, rate, quote.change_rate)
            ser, idx = await asyncio.gather(self.series(code), self.index_daily(mc))
            before = day.strftime("%Y%m%d")
            if ser and idx and quote:
                a = anomaly.detect_adjusted([x for x in ser if x[0] < before], idx, rate, quote.change_rate)
                if a:
                    return a
        return anomaly.detect(hist if hist is not None else await self.history(code), rate)

market = MarketService()

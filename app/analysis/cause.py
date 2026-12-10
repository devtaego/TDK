"""'왜 움직였나' 설명.

등락 원인을 확정할 수는 없어서, 확인된 근거 중 가장 가까운 것 하나를 골라 "~로 보여요"로 말한다.
우선순위: 그 움직임 전에 나온 공시 > 관련 뉴스 > 시장 전체 흐름 > 업종·규모 흐름 > (보통 크게 안 움직이는 공시) > 평소 범위 안
          > 확인된 이유 없음

어떤 공시를 원인 후보로 보나: 중요도(importance.base_score) 0.7 이상 = 데이터팀 공시 반응 측정에서 평소보다
  확실히 크게(1.3배 이상) 움직이는 유형 (잠정실적·증자·감자·자사주취득 소형 등) 또는 합병·거래정지 같은 회사 상태 변화.
  공급계약·배당처럼 측정상 보통 평소 대비 1.2배 안팎이거나 평소와 구분되지 않는 공시는 원인으로 말하지 않고,
  다른 근거가 없을 때 "공시가 있었지만 보통 크게 움직이는 종류는 아니다" 라고 사실만 말한다 (disclosure_weak).
  원인 후보라도 과거 자료로 본 '원인일 확률' 이 70% 아래인 유형(전환사채 58%)은 "~공시 영향일 수 있어요" 로 낮춰 말한다
  (disclosure_reaction.HEDGED_TYPES, 12-10).

'시장 전체 흐름' 은 그 종목이 속한 시장 지수(코스피/코스닥, 키움 ka20001)로 본다.
  지수가 같은 방향으로 1% 이상 움직였고, 지수 등락이 종목 등락의 절반 이상이면 시장 흐름으로 말한다.
  (β 는 1 로 둔다. 데이터팀 흐름 5 판정이나 지수를 뺀 자체 판정이 있는 종목은 이미 시장 영향을 빼고도 크게
  움직인 것이라 시장 흐름으로 말하지 않는다)

'업종·규모 흐름' (12-10): 그 종목의 업종 지수(키움 업종 지수, 예: 전기/전자)와 코스피 종목이면 규모 지수(대형·중형·소형주)를
  시장 지수와 같은 기준(같은 방향 1% 이상, 종목 등락의 절반 이상)으로 본다. 팀 판정·자체 판정이 빼는 건 시장 지수 하나라,
  중소형주나 한 업종이 함께 움직인 날은 판정 뒤에도 남는다 (2026-06-29: 코스피 −0.2% 인데 코스피 종목 230개가 함께 올라
  알림이 났고, 이유를 못 댔다). 그래서 market_removed 여도 이 흐름은 말한다. 판정 기준 자체는 바꾸지 않는다.

공시가 그 움직임의 근거가 되려면 **움직임보다 먼저** 나와야 한다 (데이터팀 반응 분석의 반영일 규칙과 같다).
  움직인 거래일(move_day)의 창 = (직전 거래일 15:30, move_day 15:30] 과 지금 중 이른 쪽
  - 게시 시각(posted_at, DART 웹)이 창 안이면 근거로 쓴다. "어제 장 마감 뒤 나온 …" 처럼 시각을 말한다
  - 게시 시각을 모르면 근거로 단정하지 않는다. 접수일이 그날이면 "공시가 있었어요(시각 미확인)" 로 사실만 말한다

관련 보도 (related_news): 원인을 확정하지 않고 "관련해서 이런 보도가 있었어요" 로 제안만 한다.
  - 시간 창: 직전 거래일 15:30 뒤 ~ 다음 장 시작(09:00) 전과 지금 중 이른 쪽. 네이버 발행 시각(pubDate)으로 본다.
    움직이는 중·뒤에 나온 특징주 기사("○○, 수주 소식에 급등")도 기자가 정리한 이유라 쓴다. 시각을 모르는 기사는 쓰지 않는다
    (미국 종목은 국내 장 시각과 맞지 않아 지금부터 36시간 안)
  - 이유가 없는 시세 기사("○○ 3% 하락 마감")와 반대 방향을 말하는 기사는 뺀다
  - 같은 보도자료를 옮긴 기사는 제목이 비슷한 것끼리 묶어 한 건으로 센다
  - 이유 단서가 없는 기사("○○ 채용 설명회")는 쓰지 않는다 (12-10. 원인으로 들려서)
  - 순서: 이유 + 같은 방향 움직임을 함께 말하는 기사 > 이유 단서가 있는 기사, 같으면 묶인 기사 수가 많은 쪽
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
import re

from .. import clock
from ..schemas import IndexQuote, NewsItem
from ..speech import disclosure_title, headline
from . import disclosure_reaction as dr, importance


@dataclass
class Cause:
    kind: str  # disclosure / disclosure_untimed / news / market / disclosure_weak / normal / unknown
    text: str  # 이유 문장 (종목명 없이)
    item: NewsItem | None = None
    related: list[NewsItem] | None = None  # 함께 보여 줄 관련 보도 (최대 2건, 화면용)

    @property
    def short(self) -> str:
        """여러 종목을 하나로 묶은 알림에 종목마다 붙이는 짧은 이유. 공시·보도처럼 그 종목만의 근거가 있을 때만."""
        if self.item is None:
            return ""
        if self.kind == "disclosure":
            return f"{_label(self.item)} 공시가 먼저 나왔어요"
        if self.kind == "disclosure_untimed":
            return f"{_label(self.item)} 공시가 있었어요"
        if self.kind == "news":
            return f"{headline(self.item.title)}, 이런 보도가 있었어요"
        return ""


def _clean(title: str) -> str:
    return disclosure_title(title)


def _label(d: NewsItem) -> str:
    """측정 유형이면 그 이름("잠정 실적"), 아니면 공시 제목."""
    return dr.SPOKEN.get(d.reaction_type or dr.event_type(d.title) or "") or _clean(d.title)


def posted(item: NewsItem) -> datetime | None:
    if not item.posted_at:
        return None
    return datetime.strptime(item.posted_at, "%Y%m%d%H%M").replace(tzinfo=clock.KST)


def window(move_day: date, now: datetime) -> tuple[datetime, datetime]:
    start = datetime.combine(clock.prev_trading_day(move_day), clock.MARKET_CLOSE, clock.KST)
    end = datetime.combine(move_day, clock.MARKET_CLOSE, clock.KST)
    return start, min(end, now.astimezone(clock.KST))


def before_move(item: NewsItem, move_day: date, now: datetime) -> bool:
    """게시 시각이 그 거래일 움직임의 창 안인가. 시각을 모르면 False (단정하지 않는다)."""
    t = posted(item)
    if t is None:
        return False
    start, end = window(move_day, now)
    return start < t <= end


def when_text(t: datetime, today: date) -> str:
    """'어제 장 마감 뒤(18시 21분)' / '오늘 오전 10시 12분'"""
    day = clock.spoken_day(t.date(), today)
    hm = f"{t.hour}시" + (f" {t.minute}분" if t.minute else "")
    if t.time() >= clock.MARKET_CLOSE:
        return f"{day} 장 마감 뒤({hm})"
    if t.time() < clock.MARKET_OPEN:
        return f"{day} 장 시작 전({hm})"
    return f"{day} {'오전' if t.hour < 12 else '오후'} {hm}"


# ----- 관련 보도 -----
UP = re.compile(r"급등|상승|강세|반등|오름|올라|올랐|상한가|신고가|치솟|뛰었|껑충|%대?↑")
DOWN = re.compile(r"급락|하락|약세|내림|내려|내렸|떨어|하한가|신저가|폭락|추락|%대?↓")
# 이유를 말하는 단서. '~소식에', '~기대에' 같은 말이나 사건 낱말
REASON = re.compile(
    r"소식|기대|우려|영향|효과|덕분|덕에|탓|때문|에\s*(급등|급락|강세|약세|상승|하락|반등)|"
    r"수주|계약|실적|어닝|인수|합병|매각|증자|감자|분할|자사주|배당|소송|승인|허가|임상|출시|공급|협력|제휴|"
    r"규제|제재|리콜|화재|사고|파업|조사|압수수색|횡령|상장폐지|거래정지|최대주주|경영권")
PRICE_ONLY = re.compile(r"마감|장중|출발|개장|시총|시가총액|거래대금|외국인|기관|개인|순매수|순매도|\d+(\.\d+)?%")
US_LOOKBACK = timedelta(hours=36)
SIMILAR = 0.5  # 제목 글자 두 개씩 겹치는 비율이 이 이상이면 같은 기사로 본다


def news_time(item: NewsItem) -> datetime | None:
    """네이버 pubDate('Tue, 08 Dec 2026 13:00:00 +0900') 또는 'YYYYMMDDHHMM'. 모르면 None."""
    try:
        return parsedate_to_datetime(item.published).astimezone(clock.KST)
    except (TypeError, ValueError, IndexError):
        pass
    for v in (item.posted_at, item.published):
        if v and len(v) == 12 and v.isdigit():
            return datetime.strptime(v, "%Y%m%d%H%M").replace(tzinfo=clock.KST)
    return None


def news_window(code: str, move_day: date, now: datetime) -> tuple[datetime, datetime]:
    now = now.astimezone(clock.KST)
    if not code[:1].isdigit():  # 미국 종목
        return now - US_LOOKBACK, now
    start = datetime.combine(clock.prev_trading_day(move_day), clock.MARKET_CLOSE, clock.KST)
    nxt = move_day + timedelta(days=1)
    while not clock.is_trading_day(nxt):
        nxt += timedelta(days=1)
    return start, min(datetime.combine(nxt, clock.MARKET_OPEN, clock.KST), now)


def _bigrams(title: str) -> set[str]:
    t = re.sub(r"^\s*(\[[^\]]{1,12}\]|【[^】]{1,12}】)\s*", "", title)
    t = re.sub(r"[^0-9A-Za-z가-힣]", "", t).lower()
    return {t[i:i + 2] for i in range(len(t) - 1)}


def same_story(a: str, b: str) -> bool:
    x, y = _bigrams(a), _bigrams(b)
    return bool(x and y) and len(x & y) / min(len(x), len(y)) >= SIMILAR


def _tier(title: str, up: bool) -> int | None:
    """2: 이유와 같은 방향 움직임 / 1: 이유 단서 / 0: 그 밖의 종목 기사 / None: 쓰지 않는다."""
    want, other = (UP, DOWN) if up else (DOWN, UP)
    if other.search(title) and not want.search(title):
        return None  # 반대 방향을 말하는 기사
    reason, moved = bool(REASON.search(title)), bool(want.search(title))
    if not reason and (moved or PRICE_ONLY.search(title)):
        return None  # 이유 없는 시세 기사
    return 2 if reason and moved else 1 if reason else 0


def related_news(news: list[NewsItem], rate: float, move_day: date, now: datetime,
                 limit: int = 2) -> list[tuple[NewsItem, int]]:
    """(대표 기사, 묶인 기사 수) 를 고른 순서대로. 대표 기사는 묶음에서 가장 먼저 나온 것."""
    if not news:
        return []
    start, end = news_window(news[0].code, move_day, now)
    groups: list[list[tuple[NewsItem, datetime, int]]] = []
    for n in news:
        t = news_time(n)
        tier = _tier(n.title, rate > 0)
        if t is None or not tier or not (start < t <= end):  # tier 0 (이유 단서 없는 종목 기사)도 뺀다 (12-10)
            continue
        g = next((g for g in groups if same_story(g[0][0].title, n.title)), None)
        (g.append((n, t, tier)) if g else groups.append([(n, t, tier)]))
    ranked = sorted(groups, key=lambda g: (-max(x[2] for x in g), -len(g), min(x[1] for x in g)))
    out = []
    for g in ranked[:limit]:
        best = max(x[2] for x in g)
        rep = min((x for x in g if x[2] == best), key=lambda x: x[1])[0]
        out.append((rep, len(g)))
    return out


MARKET_MIN = 1.0     # 지수가 이만큼(%) 움직여야 '시장 흐름' 이라 부른다
MARKET_SHARE = 0.5   # 지수 등락이 종목 등락의 이 비율 이상이어야 한다


def group_scope(name: str) -> str:
    """'전기·전자 업종' → '같은 업종', '코스피 소형주' → '소형주'."""
    return "같은 업종" if name.endswith("업종") else name.split()[-1]


def market_explains(rate: float, index: IndexQuote | None) -> bool:
    if index is None or rate == 0:
        return False
    r = index.change_rate
    return (r > 0) == (rate > 0) and abs(r) >= MARKET_MIN and abs(r) >= abs(rate) * MARKET_SHARE


def explain(rate: float, z: float, discs: list[NewsItem], news: list[NewsItem],
            index: IndexQuote | None = None, move_day: date | None = None, now: datetime | None = None,
            market_removed: bool = False, groups: list[IndexQuote] | None = None) -> Cause:
    """rate: 그 거래일 등락률(%), z: 평소 변동폭 대비 배수, index: 그 종목 시장 지수(코스피/코스닥).
    move_day: 등락률이 가리키는 거래일 (기본: 지금 기준 clock.move_day).
    market_removed: 데이터팀 판정처럼 시장 영향을 이미 뺀 값으로 '이상' 이 나온 경우 True.
    groups: 그 종목의 업종·규모 지수 (market.group_indices). 시장 지수만 빼는 판정에 남는 흐름이라 market_removed 와 무관하게 본다."""
    now = now or clock.now_kst()
    move_day = move_day or clock.move_day(now)
    timed = [d for d in discs if before_move(d, move_day, now) and importance.base_score(d) >= 0.7]
    if timed:
        d = max(timed, key=importance.base_score)
        hedged = (d.reaction_type or dr.event_type(d.title)) in dr.HEDGED_TYPES and importance.base_score(d) < 1.0
        tail = "공시 영향일 수 있어요" if hedged else "공시 영향으로 보여요"
        return Cause("disclosure", f"{when_text(posted(d), now.date())} 나온 {_label(d)} {tail}", d)
    untimed = [d for d in discs if not d.posted_at and d.published == move_day.strftime("%Y%m%d")
               and importance.base_score(d) >= 0.7]
    if untimed:
        d = max(untimed, key=importance.base_score)
        day = clock.spoken_day(move_day, now.date())
        return Cause("disclosure_untimed",
                     f"{day} {_label(d)} 공시가 있었는데, 게시 시각을 확인하지 못해 움직임과의 앞뒤는 알 수 없어요", d)
    rel = related_news(news, rate, move_day, now)
    if rel:
        n, count = rel[0]
        when = when_text(news_time(n), now.date())
        many = f" 같은 내용 기사가 {count}건 나왔어요." if count >= 3 else ""
        return Cause("news", f"관련해서 {when}에 {headline(n.title)}, 이런 보도가 있었어요.{many}".rstrip("."),
                     n, [x for x, _ in rel])
    if not market_removed and market_explains(rate, index):
        return Cause("market", f"{index.name}도 {index.change_rate:+.1f}% 움직여서, 개별 이슈보다는 "
                               "시장 전체 흐름을 따라 움직인 것으로 보여요")
    fit = [g for g in groups or [] if market_explains(rate, g)]
    if fit:
        g = max(fit, key=lambda x: abs(x.change_rate))
        return Cause("group", f"{g.name} 지수도 {g.change_rate:+.1f}% 움직여서, 개별 이슈보다는 "
                              f"{group_scope(g.name)} 전반의 흐름을 따라 움직인 것으로 보여요")
    if abs(z) < 1.5:
        return Cause("normal", "평소 움직이는 범위 안이라 특별한 이유를 찾기는 어려워요")
    weak = [d for d in discs if before_move(d, move_day, now) and d.reaction_level in ("weak", "none")]
    if weak:
        d = weak[0]
        return Cause("disclosure_weak", f"{when_text(posted(d), now.date())} {_label(d)} 공시가 있었지만, "
                                        "이런 공시는 보통 주가를 크게 움직이지 않아서 이것만으로 설명하긴 어려워요", d)
    return Cause("unknown", "평소보다 크게 움직였는데, 확인된 공시나 뉴스는 아직 없어요")

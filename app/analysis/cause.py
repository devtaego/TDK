"""'왜 움직였나' 설명.

등락 원인을 확정할 수는 없어서, 확인된 근거 중 가장 가까운 것 하나를 골라 "~로 보여요"로 말한다.
우선순위: 그 움직임 전에 나온 공시 > 관련 뉴스 > 시장 전체 흐름 > (보통 크게 안 움직이는 공시) > 평소 범위 안 > 확인된 이유 없음

어떤 공시를 원인 후보로 보나: 중요도(importance.base_score) 0.7 이상 = 데이터팀 공시 반응 측정에서 평소보다
  확실히 크게(1.3배 이상) 움직이는 유형 (잠정실적·증자·감자·자사주취득 소형 등) 또는 합병·거래정지 같은 회사 상태 변화.
  공급계약·배당처럼 측정상 보통 평소 대비 1.2배 안팎이거나 평소와 구분되지 않는 공시는 원인으로 말하지 않고,
  다른 근거가 없을 때 "공시가 있었지만 보통 크게 움직이는 종류는 아니다" 라고 사실만 말한다 (disclosure_weak).

'시장 전체 흐름' 은 그 종목이 속한 시장 지수(코스피/코스닥, 키움 ka20001)로 본다.
  지수가 같은 방향으로 1% 이상 움직였고, 지수 등락이 종목 등락의 절반 이상이면 시장 흐름으로 말한다.
  (β 는 1 로 둔다. 데이터팀 흐름 5 판정이 있는 종목은 이미 시장 영향(β·지수)을 빼고도 크게 움직인 것이라 시장 흐름으로 말하지 않는다)
예전에는 '다른 보유 종목' 이 같은 방향인지로 봤는데, 보유 종목 몇 개는 시장을 대표하지 못한다.

공시가 그 움직임의 근거가 되려면 **움직임보다 먼저** 나와야 한다 (데이터팀 반응 분석의 반영일 규칙과 같다).
  움직인 거래일(move_day)의 창 = (직전 거래일 15:30, move_day 15:30] 과 지금 중 이른 쪽
  - 게시 시각(posted_at, DART 웹)이 창 안이면 근거로 쓴다. "어제 장 마감 뒤 나온 …" 처럼 시각을 말한다
  - 게시 시각을 모르면 근거로 단정하지 않는다. 접수일이 그날이면 "공시가 있었어요(시각 미확인)" 로 사실만 말한다
예전에는 이틀 치 공시를 모두 '오늘 나온 공시' 라 부르고, 장 마감 뒤 공시로 그날 움직임을 설명했다.
"""
from dataclasses import dataclass
from datetime import date, datetime

from .. import clock
from ..schemas import IndexQuote, NewsItem
from ..speech import headline
from . import disclosure_reaction as dr, importance


@dataclass
class Cause:
    kind: str  # disclosure / disclosure_untimed / news / market / disclosure_weak / normal / unknown
    text: str  # 이유 문장 (종목명 없이)
    item: NewsItem | None = None


def _clean(title: str) -> str:
    return title.replace("ㆍ", " ").replace("(", " ").replace(")", " ").replace("  ", " ").strip()


def _label(d: NewsItem) -> str:
    """측정 유형이면 그 이름("잠정 실적"), 아니면 공시 제목."""
    return dr.SPOKEN.get(d.reaction_type) or _clean(d.title)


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


MARKET_MIN = 1.0     # 지수가 이만큼(%) 움직여야 '시장 흐름' 이라 부른다
MARKET_SHARE = 0.5   # 지수 등락이 종목 등락의 이 비율 이상이어야 한다


def market_explains(rate: float, index: IndexQuote | None) -> bool:
    if index is None or rate == 0:
        return False
    r = index.change_rate
    return (r > 0) == (rate > 0) and abs(r) >= MARKET_MIN and abs(r) >= abs(rate) * MARKET_SHARE


def explain(rate: float, z: float, discs: list[NewsItem], news: list[NewsItem],
            index: IndexQuote | None = None, move_day: date | None = None, now: datetime | None = None,
            market_removed: bool = False) -> Cause:
    """rate: 그 거래일 등락률(%), z: 평소 변동폭 대비 배수, index: 그 종목 시장 지수(코스피/코스닥).
    move_day: 등락률이 가리키는 거래일 (기본: 지금 기준 clock.move_day).
    market_removed: 데이터팀 판정처럼 시장 영향을 이미 뺀 값으로 '이상' 이 나온 경우 True."""
    now = now or clock.now_kst()
    move_day = move_day or clock.move_day(now)
    timed = [d for d in discs if before_move(d, move_day, now) and importance.base_score(d) >= 0.7]
    if timed:
        d = max(timed, key=importance.base_score)
        return Cause("disclosure", f"{when_text(posted(d), now.date())} 나온 {_label(d)} 공시 영향으로 보여요", d)
    untimed = [d for d in discs if not d.posted_at and d.published == move_day.strftime("%Y%m%d")
               and importance.base_score(d) >= 0.7]
    if untimed:
        d = max(untimed, key=importance.base_score)
        day = clock.spoken_day(move_day, now.date())
        return Cause("disclosure_untimed",
                     f"{day} {_label(d)} 공시가 있었는데, 게시 시각을 확인하지 못해 움직임과의 앞뒤는 알 수 없어요", d)
    if news:
        n = max(news, key=importance.base_score)
        return Cause("news", f"관련해서 {headline(n.title)}, 이런 보도가 있었어요", n)
    if not market_removed and market_explains(rate, index):
        return Cause("market", f"{index.name}도 {index.change_rate:+.1f}% 움직여서, 개별 이슈보다는 "
                               "시장 전체 흐름을 따라 움직인 것으로 보여요")
    if abs(z) < 1.5:
        return Cause("normal", "평소 움직이는 범위 안이라 특별한 이유를 찾기는 어려워요")
    weak = [d for d in discs if before_move(d, move_day, now) and d.reaction_level in ("weak", "none")]
    if weak:
        d = weak[0]
        return Cause("disclosure_weak", f"{when_text(posted(d), now.date())} {_label(d)} 공시가 있었지만, "
                                        "이런 공시는 보통 주가를 크게 움직이지 않아서 이것만으로 설명하긴 어려워요", d)
    return Cause("unknown", "평소보다 크게 움직였는데, 확인된 공시나 뉴스는 아직 없어요")

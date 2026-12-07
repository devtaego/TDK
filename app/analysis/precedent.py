"""과거 비슷한 공시 뒤 주가 반응.

오늘 '공급계약' 공시가 나왔다면, 같은 회사가 지난 3년간 낸 공급계약 공시마다
공시 전날 종가 → 공시일 포함 3거래일째 종가 수익률을 구해 평균·상승 횟수로 요약한다.
예측이 아니라 지나간 사실만 말한다 (문장에도 "앞으로도 그렇다는 뜻은 아니에요"를 붙인다).

반영일 규칙은 데이터팀 반응 분석과 같다 (data_analysis analysis/event-reaction/sector_disclosure.py
effective_trading_day, 2026-12-07):
  게시 시각이 15:30 전이면 게시일의 거래일, 15:30 이후이거나 **시각을 모르면 접수일 다음 거래일**.
OpenDART list.json 은 접수일만 주므로 과거 공시는 모두 다음 거래일 반영이다. 예전 코드는 접수일 당일을
반영일로 봐서, 장 마감 뒤 공시의 경우 공시 전 움직임까지 반응으로 셌다.
수익률은 시장 움직임을 빼지 않은 단순 수익률이다 (팀 분석은 시장모형 초과수익률을 쓴다 — 남은 차이).
"""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass

from .importance import DISCLOSURE_HIGH, DISCLOSURE_MID

HOLD_DAYS = 3  # 반영일 포함 3거래일
MARKET_CLOSE = "1530"
MIN_CASES = 2  # 사례가 이보다 적으면 말하지 않는다


@dataclass
class Precedent:
    category: str  # 공시 유형 키워드 (예: 공급계약)
    n: int  # 사례 수
    avg: float  # 평균 수익률(%)
    ups: int  # 오른 횟수
    best: float
    worst: float


def category(title: str) -> str | None:
    t = title.replace(" ", "").replace("ㆍ", "")
    for k in DISCLOSURE_HIGH + DISCLOSURE_MID:
        if k.replace("ㆍ", "") in t:
            return "공급계약" if k == "판매ㆍ공급" else k
    return None


def effective_index(dates: list[str], rcept_dt: str, posted_at: str | None = None) -> int:
    """반영 거래일의 위치. posted_at = 'YYYYMMDDHHMM' (DART 웹 게시 시각). 없으면 접수일 다음 거래일."""
    if posted_at and len(posted_at) >= 12:
        day, hm = posted_at[:8], posted_at[8:12]
        return bisect_left(dates, day) if hm < MARKET_CLOSE else bisect_right(dates, day)
    return bisect_right(dates, rcept_dt)


def reactions(past: list[tuple], series: list[tuple[str, float]], cat: str,
              exclude_date: str | None = None) -> list[float]:
    """past: [(접수일 YYYYMMDD, 제목[, 게시시각 YYYYMMDDHHMM])], series: [(거래일 YYYYMMDD, 종가)] 오래된 것부터."""
    dates = [d for d, _ in series]
    out = []
    seen = set()
    for row in past:
        d, title = row[0], row[1]
        posted = row[2] if len(row) > 2 else None
        if d == exclude_date or category(title) != cat or d in seen:
            continue
        seen.add(d)  # 같은 날 여러 건은 한 번만
        i = effective_index(dates, d, posted)
        j = i + HOLD_DAYS - 1
        if i == 0 or j >= len(series):
            continue
        base = series[i - 1][1]
        if base:
            out.append((series[j][1] / base - 1) * 100)
    return out


def summarize(cat: str, rets: list[float]) -> Precedent | None:
    if len(rets) < MIN_CASES:
        return None
    return Precedent(category=cat, n=len(rets), avg=sum(rets) / len(rets), ups=sum(r > 0 for r in rets),
                     best=max(rets), worst=min(rets))


def speech(p: Precedent, mode: str = "normal") -> str:
    a = f"{abs(p.avg):.1f}%"
    avg = f"평균 {a} {'올랐' if p.avg >= 0 else '내렸'}어요"
    if mode == "investor":
        return (f"과거 동일 유형 공시 {p.n}건, 3거래일 평균 {'+' if p.avg >= 0 else '-'}{a}, "
                f"상승 {p.ups}건, 범위 {p.worst:+.1f}~{p.best:+.1f}%.")
    if mode == "easy":
        return (f"예전에 이 회사가 비슷한 공시를 {p.n}번 냈을 때, 사흘 뒤 주가는 {p.ups}번 올랐고 {avg}. "
                f"앞으로도 그렇다는 뜻은 아니에요.")
    return (f"지난 3년간 같은 종류의 공시가 {p.n}번 있었는데, 3거래일 동안 {p.ups}번 올랐고 {avg}. "
            f"참고용 과거 기록이에요.")

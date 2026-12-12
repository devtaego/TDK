"""과거 비슷한 공시 뒤 주가 반응.

오늘 '공급계약' 공시가 나왔다면, 같은 회사가 지난 3년간 낸 공급계약 공시마다
공시 전날 종가 → 공시일 포함 3거래일째 종가 수익률을 구해 평균·상승 횟수로 요약한다.
예측이 아니라 지나간 사실만 말한다 (문장에도 "앞으로도 그렇다는 뜻은 아니에요"를 붙인다).
"""
from bisect import bisect_left
from dataclasses import dataclass

from .importance import DISCLOSURE_HIGH, DISCLOSURE_MID

HOLD_DAYS = 3  # 공시일 포함 3거래일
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


def reactions(past: list[tuple[str, str]], series: list[tuple[str, float]], cat: str,
              exclude_date: str | None = None) -> list[float]:
    """past: [(공시일 YYYYMMDD, 제목)], series: [(거래일 YYYYMMDD, 종가)] 오래된 것부터."""
    dates = [d for d, _ in series]
    out = []
    seen = set()
    for d, title in past:
        if d == exclude_date or category(title) != cat or d in seen:
            continue
        seen.add(d)  # 같은 날 여러 건은 한 번만
        i = bisect_left(dates, d)  # 공시일(장 마감 뒤면 다음 거래일)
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
    avg = f"평균 {a} {'올랐' if p.avg >= 0 else '떨어졌'}어요"
    if mode == "investor":
        return (f"과거 동일 유형 공시 {p.n}건, 3거래일 평균 {'+' if p.avg >= 0 else '-'}{a}, "
                f"상승 {p.ups}건, 범위 {p.worst:+.1f}~{p.best:+.1f}%.")
    if mode == "easy":
        return (f"예전에 이 회사가 비슷한 발표를 {p.n}번 했을 때, 사흘 뒤 주가는 {p.n}번 중 {p.ups}번 올랐어요. "
                f"앞으로도 그렇다는 뜻은 아니에요.")
    return (f"지난 3년간 같은 종류의 공시가 {p.n}번 있었는데, 3거래일 동안 {p.ups}번 올랐고 {avg}. "
            f"참고용 과거 기록이에요.")

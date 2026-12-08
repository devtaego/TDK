"""과거 비슷한 공시 뒤 주가 반응 — 데이터팀 공시 반응 측정(disclosure-precedent-v1)을 읽는다.

오늘 '잠정실적' 공시가 나왔다면
  1. 이 회사가 예전에 낸 같은 유형 공시 (반영일이 오늘 전, 최근 3건): 반영일 하루 시장조정 초과수익률(AR)
  2. 그 유형(× 섹터 × 규모) 칸의 전형값: 보통 평소의 몇 배 움직였나
를 말한다. 같은 종목 사례는 한두 건이라 예측이 아니라 지나간 예시로만 쓴다.
반영일 규칙(DART 웹 게시 시각 15:30 기준)과 시장모형 β 는 데이터팀 측정이 정본이다.
"""
from dataclasses import dataclass, field
from datetime import date

from . import disclosure_reaction as dr


def category(title: str) -> str | None:
    """측정한 12개 유형 중 하나. 측정하지 않은 공시는 None (과거 반응을 말하지 않는다)."""
    return dr.event_type(title)


@dataclass
class Case:
    day: date  # 반영 거래일
    ar: float  # 그날 시장조정 초과수익률 (소수, 0.012 = +1.2%)
    overlapped: bool  # 그날 같은 종목 다른 주가영향 공시가 겹쳤나


@dataclass
class Precedent:
    category: str
    total: int  # 같은 종목·유형 과거 측정 사건 수
    cases: list[Case] = field(default_factory=list)  # 최근 것부터 최대 3건
    typical: float | None = None  # 칸 전형값 (평소 대비 배수)
    level: str = ""  # strong / weak / none

    @property
    def n(self) -> int:
        return self.total


def build(cat: str, rows: list[dict], total: int, cell: dr.Cell | None) -> Precedent | None:
    """사례도 칸 값도 없으면 None."""
    cases = [Case(r["effective_date"], r["ar1"], bool(r.get("overlapped")))
             for r in rows if r.get("ar1") is not None and r.get("effective_date")]
    typical = cell.relative if cell else None
    if not cases and not cell:
        return None
    return Precedent(cat, total, cases, typical, cell.level if cell else "")


def _pct(ar: float) -> str:
    return f"{ar * 100:+.1f}%"


def _day(d: date) -> str:
    return f"{d.year % 100}년 {d.month}월"


def _cases_text(p: Precedent) -> str:
    parts = [f"{_day(c.day)} {_pct(c.ar)}" + (" (다른 공시와 겹침)" if c.overlapped else "") for c in p.cases]
    return ", ".join(parts)


def _overlap_note(p: Precedent) -> str:
    """겹친 날은 괄호 대신 따로 한 문장으로 (TTS 는 괄호를 읽지 않거나 어색하게 읽는다)."""
    days = [_day(c.day) for c in p.cases if c.overlapped]
    return f"{'·'.join(days)}은 다른 공시와 겹친 날이에요." if days else ""


def _cases_spoken(p: Precedent, investor: bool) -> str:
    """귀로 듣는 사례 목록. '+3.1%' 처럼 부호를 쓰지 않는다 (TTS 가 '플러스'·'하이픈' 으로 읽음)."""
    if investor:
        return ", ".join(f"{_day(c.day)} {'플러스' if c.ar > 0 else '마이너스' if c.ar < 0 else ''} {abs(c.ar) * 100:.1f}%"
                         .replace("  ", " ") for c in p.cases)
    parts = [f"{_day(c.day)} {abs(c.ar) * 100:.1f}% {'올랐고' if c.ar >= 0 else '내렸고'}" for c in p.cases]
    return ", ".join(parts)[: -len("고")] + "어요" if parts else ""


def speech(p: Precedent, mode: str = "normal") -> str:
    typ = dr.typical_speech(p.level, p.typical, mode)
    note = _overlap_note(p)
    if mode == "investor":
        head = (f"동일 유형 과거 {p.total}건, 최근 반영일 시장조정 AR {_cases_spoken(p, True)}." if p.cases else "")
        return " ".join(x for x in (head, note, typ) if x)
    if not p.cases:
        return typ + (" 참고용 과거 기록이에요." if mode != "easy" else " 앞으로도 그렇다는 뜻은 아니에요.")
    if mode == "easy":
        ups = sum(c.ar > 0 for c in p.cases)
        n = len(p.cases)
        head = (f"예전에 이 회사가 같은 종류의 공시를 {p.total}번 냈는데, 최근 {n}번 중 {ups}번은 "
                f"그날 시장보다 더 올랐어요.")
        return " ".join(x for x in (head, typ, "앞으로도 그렇다는 뜻은 아니에요.") if x)
    head = (f"이 회사가 같은 종류의 공시를 낸 게 {p.total}번 있었는데, 최근에는 시장 움직임을 빼고 보면 그날 "
            f"{_cases_spoken(p, False)}.")
    return " ".join(x for x in (head, note, typ, "참고용 과거 기록이에요.") if x)


def display(p: Precedent, name: str) -> str:
    """화면용 한 줄 (구조화 브리핑 사실)."""
    parts = [f"{name} 과거 '{p.category}' 공시 {p.total}건"]
    if p.cases:
        parts.append("최근 반영일 시장조정 초과수익률 " + _cases_text(p))
    if p.typical is not None:
        parts.append(f"유형 전형값 평소 대비 {p.typical:.2f}배")
    return " · ".join(parts) + " (데이터팀 공시 반응 측정, 지난 기록)"

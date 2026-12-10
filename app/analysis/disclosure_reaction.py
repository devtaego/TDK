"""공시 반응 측정 (데이터팀 disclosure-reaction-v1 / disclosure-sector-v1 / disclosure-precedent-v1).

데이터팀이 5년치 공시 29,081건마다 그 종목의 시장조정 초과수익률(AR)을 재고, (공시 유형 × 섹터 × 규모) 칸으로
모아 '평소 대비 몇 배 움직이나'(relative)와 95% 구간(ci_low·ci_high)을 냈다. 별점은 매기지 않는다
(데이터팀 마이그레이션 23: 경계 1.2·1.5배를 넘나들며 별이 바뀌는 문제). 운영 DB 에는 앱이 바로 쓰는 값만 있다 (마이그레이션 22, 분석 결과 전체는 데이터팀 로컬).
  air.disclosure_reaction_cells   칸 전형값·구간·표본 수 (약 60행)
  air.disclosure_reaction_stocks  종목의 최근 섹터·규모
  air.disclosure_reaction_recent  같은 종목·유형 최근 3건의 시장조정 AR + 전체 건수

앱에서 쓰는 곳
  - 공시 중요도(importance.base_score): 키워드 상/중 대신 칸의 반응 크기 (아래 level)
  - 과거 공시 반응(precedent): 같은 회사 시장조정 없는 3일 수익률 대신 측정된 AR 과 칸 전형값

유형 분류는 데이터팀 analyze_disclosure_reaction.event_type 과 글자 하나까지 같아야 한다 (아래 TYPE_RULES).
측정하지 않은 공시(합병·최대주주변경 등)는 이 모듈이 None 을 돌려주고, 호출하는 쪽이 따로 다룬다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


# analyze_disclosure_reaction.py EXCLUDE / event_type (2026-12-07) 그대로
EXCLUDE = ("정정", "결과보고서", "자회사의주요경영사항", "종속회사의주요경영사항", "매매거래정지", "연장결정", "전망")
TYPE_RULES = [
    ("영업(잠정)실적", "잠정실적"), ("결산실적공시예고", "실적예고"), ("공급계약체결", "공급계약체결"),
    ("공급계약해지", "공급계약해지"), ("배당결정", "배당"), ("유무상증자", None), ("유상증자결정", "유상증자"),
    ("무상증자결정", "무상증자"), ("감자결정", "감자"), ("자기주식취득결정", "자사주취득"),
    ("자기주식처분결정", "자사주처분"), ("신탁계약체결결정", "자사주신탁체결"), ("신탁계약해지결정", "자사주신탁해지"),
    # 2026-12-10 데이터팀 측정에 추가 (disclosure-v2): 전환사채 1.51 strong, 시설투자 1.30 weak, BW 구간이 1 을 포함해 none
    ("전환사채권발행결정", "전환사채발행"), ("신주인수권부사채권발행결정", "신주인수권부사채발행"), ("신규시설투자", "신규시설투자"),
]
# 말할 때 이름 ("연결재무제표기준영업(잠정)실적(공정공시)" 대신 "잠정 실적")
SPOKEN = {"잠정실적": "잠정 실적", "실적예고": "실적 발표 예고", "공급계약체결": "공급계약", "공급계약해지": "공급계약 해지",
          "배당": "배당", "유상증자": "유상증자", "무상증자": "무상증자", "감자": "감자", "자사주취득": "자사주 취득",
          "자사주처분": "자사주 처분", "자사주신탁체결": "자사주 신탁 계약", "자사주신탁해지": "자사주 신탁 해지",
          "전환사채발행": "전환사채 발행", "신주인수권부사채발행": "신주인수권부사채 발행", "신규시설투자": "신규 시설투자"}
# 원인일 확률이 70% 아래인 strong 유형: 원인 설명을 "~영향으로 보여요" 대신 "~영향일 수 있어요" 로 낮춘다.
# 원인일 확률 = (RR−1)/RR, RR = 단독 공시 날 |초과수익| 이 평소 변동폭의 5.2배(z≈3.5)를 넘은 비율 ÷ 위약일(T−10) 비율.
# 2026-12-10 disclosure-v2 로 계산: 감자 91% 무상증자 89% 자사주취득 88% 자사주신탁체결 87% 잠정실적 80% 유상증자 78%,
# 전환사채 58%. (공급계약 47%·배당 49% 는 strong 이 아니라 원인으로 말하지 않는다)
HEDGED_TYPES = ("전환사채발행",)
SIZE_TYPES = ("자사주취득", "자사주신탁체결")  # 규모 축이 있는 유형 (analyze_disclosure_sector.SIZE_TYPES)
SECTOR_TYPES = ("잠정실적",)  # 섹터별 값이 다른 유형. 나머지는 섹터와 무관하게 유형 평균


def _normalize(name: str) -> str:
    return re.sub(r"\s+", "", str(name or ""))


def excluded(title: str) -> bool:
    n = _normalize(title)
    return any(k in n for k in EXCLUDE)


def event_type(title: str) -> str | None:
    n = _normalize(title)
    if any(k in n for k in EXCLUDE):
        return None
    for key, typ in TYPE_RULES:
        if key in n:
            return typ
    return None


# 앱의 판단 기준 (제품 규칙, 2026-12-08). 데이터 값이 아니라 앱이 알림·원인 설명을 고르는 선이다.
#   strong: 평소보다 확실히 크고(ci_low > 1) 평소의 1.3배 이상 → 알림·원인 후보
#   weak  : 평소보다 확실히 크지만 1.3배 미만 (공급계약 1.18·배당 1.16·자사주처분 1.19)
#   none  : 평소와 구분되지 않는다 (ci_low ≤ 1: 실적예고·신탁해지·자사주 대형 등)
# 1.3 은 측정값의 빈 구간(1.19 자사주처분 ~ 1.46 잠정실적 제약)의 가운데라, 재계산으로 값이 조금 움직여도 갈리지 않는다.
STRONG_RELATIVE = 1.3
LEVEL_RANK = {"none": 0, "weak": 1, "strong": 2}


def level_of(relative: float, ci_low: float) -> str:
    if ci_low <= 1:
        return "none"
    return "strong" if relative >= STRONG_RELATIVE else "weak"


@dataclass
class Cell:
    type: str
    sector: str
    size: str
    relative: float | None  # 평소 대비 배수 (1일). 규모를 몰라 칸을 못 고르면 None
    level: str  # strong / weak / none
    basis: str  # cell / no_sector / no_size
    ci_low: float | None = None
    n: int | None = None


@dataclass
class Profile:
    sector: str | None
    size: str | None
    as_of: str | None = None


@dataclass
class Table:
    cells: dict[tuple[str, str, str], dict] = field(default_factory=dict)  # (type, sector, size) → 1일 행
    profiles: dict[str, Profile] = field(default_factory=dict)  # 종목코드 → 최근 섹터·규모

    def __bool__(self) -> bool:
        return bool(self.cells)

    def cell(self, typ: str, code: str) -> Cell | None:
        """그 종목의 지금 공시가 들어갈 칸. 섹터를 모르면 유형 평균(sector=''),
        규모를 모르면(자사주 두 유형) 규모별 칸 중 가장 약한 것의 판단만 쓰고 배수는 말하지 않는다."""
        if not self.cells:
            return None
        p = self.profiles.get(code) or Profile(None, None)
        sector = p.sector if (typ in SECTOR_TYPES and p.sector) else ""
        if typ in SIZE_TYPES:
            if p.size:
                return self._pick(typ, sector, p.size)
            cands = [self._pick(typ, "", z) for z in ("대형", "중형", "소형")]
            cands = [c for c in cands if c]
            if not cands:
                return None
            weakest = min(cands, key=lambda c: (LEVEL_RANK[c.level], c.relative))
            return Cell(typ, "", "", None, weakest.level, "no_size")
        return self._pick(typ, sector, "전체")

    def _pick(self, typ: str, sector: str, size: str) -> Cell | None:
        r = self.cells.get((typ, sector, size))
        basis = "cell" if sector else "no_sector"
        if r is None and sector:
            r, basis = self.cells.get((typ, "", size)), "no_sector"
        if r is None or r.get("relative") is None or r.get("ci_low") is None:
            return None
        rel, lo = float(r["relative"]), float(r["ci_low"])
        return Cell(typ, sector, size, rel, level_of(rel, lo), basis, lo, r.get("n"))


def build_table(cell_rows: list[dict], profile_rows: list[dict]) -> Table:
    """DB 행 → Table."""
    cells = {(r["type"], r.get("sector") or "", r["size"]): r for r in cell_rows}
    profiles = {r["stock_code"]: Profile(r.get("sector"), r.get("size"), str(r.get("as_of") or "") or None)
                for r in profile_rows}
    return Table(cells, profiles)


def enrich(item, table: Table):
    """공시 NewsItem 에 유형·별점·전형값을 붙인 사본. 측정 안 된 공시는 유형만 비운다."""
    if item.source != "disclosure":
        return item
    typ = event_type(item.title)
    c = table.cell(typ, item.code) if (typ and table) else None
    return item.model_copy(update={
        "reaction_type": typ or "", "reaction_level": c.level if c else "",
        "typical": round(c.relative, 3) if c and c.relative is not None else None,
        "reaction_basis": c.basis if c else ("unmeasured" if not typ else "table_missing"),
    })


def level_score(cell: Cell) -> float:
    """칸의 반응 크기 → 공시 중요도 0~1 (briefing importance.base_score 와 같은 값).
    strong = 0.7 + 0.1 × (배수 − 1), 최대 1.0 · weak 0.5 · none 0.3"""
    if cell.level == "strong":
        return round(min(1.0, 0.7 + 0.1 * ((cell.relative or STRONG_RELATIVE) - 1)), 3)
    return {"weak": 0.5, "none": 0.3}[cell.level]


def times_text(x: float) -> str:
    """1.64 → '1.6배'"""
    return f"{x:.1f}배"


def typical_speech(level: str, typical: float | None, mode: str = "normal") -> str:
    """'이런 공시는 보통 …' 한 문장. 칸 값이 없으면 빈 문자열."""
    if not level:
        return ""
    if mode == "investor":
        return f"유형 평균 반응 평소 대비 {times_text(typical)}." if typical is not None else ""
    if level == "strong":
        return (f"이런 공시가 나오면 보통 주가가 평소보다 {times_text(typical)} 크게 움직였어요." if typical is not None
                else "이런 공시가 나오면 보통 주가가 평소보다 크게 움직였어요.")
    if level == "weak":
        return "이런 공시가 나오면 보통 평소보다 조금 더 움직였지만, 차이는 크지 않았어요."
    return "이런 공시는 보통 주가를 평소보다 크게 움직이지 않았어요."

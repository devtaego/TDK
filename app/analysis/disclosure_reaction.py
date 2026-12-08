"""공시 반응 측정 (데이터팀 disclosure-reaction-v1 / disclosure-sector-v1 / disclosure-precedent-v1).

데이터팀이 5년치 공시 29,081건마다 그 종목의 시장조정 초과수익률(AR)을 재고, (공시 유형 × 섹터 × 규모) 칸으로
모아 '평소 대비 몇 배 움직이나'(relative)와 별점(stars-v1)을 냈다. 운영 DB 의 두 테이블(마이그레이션 22)을 읽는다.
  air.disclosure_reaction_cells   칸 전형값·별점
  air.disclosure_reaction_events  사건별 AR (같은 종목의 과거 사례)
  air.disclosure_reaction_stock_latest  종목의 최근 섹터·규모

앱에서 쓰는 곳
  - 공시 중요도(importance.base_score): 키워드 상/중 대신 칸 별점
  - 과거 공시 반응(precedent): 같은 회사 시장조정 없는 3일 수익률 대신 측정된 AR 과 칸 전형값

유형 분류는 데이터팀 analyze_disclosure_reaction.event_type 과 글자 하나까지 같아야 한다 (아래 TYPE_RULES).
측정하지 않은 공시(합병·최대주주변경 등)는 이 모듈이 None 을 돌려주고, 호출하는 쪽이 따로 다룬다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

CELLS_VERSION = "disclosure-sector-v1"
EVENTS_VERSION = "disclosure-precedent-v1"

# analyze_disclosure_reaction.py EXCLUDE / event_type (2026-12-07) 그대로
EXCLUDE = ("정정", "결과보고서", "자회사의주요경영사항", "종속회사의주요경영사항", "매매거래정지", "연장결정", "전망")
TYPE_RULES = [
    ("영업(잠정)실적", "잠정실적"), ("결산실적공시예고", "실적예고"), ("공급계약체결", "공급계약체결"),
    ("공급계약해지", "공급계약해지"), ("배당결정", "배당"), ("유무상증자", None), ("유상증자결정", "유상증자"),
    ("무상증자결정", "무상증자"), ("감자결정", "감자"), ("자기주식취득결정", "자사주취득"),
    ("자기주식처분결정", "자사주처분"), ("신탁계약체결결정", "자사주신탁체결"), ("신탁계약해지결정", "자사주신탁해지"),
]
# 말할 때 이름 ("연결재무제표기준영업(잠정)실적(공정공시)" 대신 "잠정 실적")
SPOKEN = {"잠정실적": "잠정 실적", "실적예고": "실적 발표 예고", "공급계약체결": "공급계약", "공급계약해지": "공급계약 해지",
          "배당": "배당", "유상증자": "유상증자", "무상증자": "무상증자", "감자": "감자", "자사주취득": "자사주 취득",
          "자사주처분": "자사주 처분", "자사주신탁체결": "자사주 신탁 계약", "자사주신탁해지": "자사주 신탁 해지"}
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


@dataclass
class Cell:
    type: str
    sector: str
    size: str
    relative: float | None  # 평소 대비 배수 (1일). 규모를 몰라 칸을 못 고르면 None
    stars: int
    basis: str  # cell / no_sector / no_size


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
        """그 종목의 지금 공시가 들어갈 칸. 섹터를 모르면 유형 평균(sector=''), 규모를 모르면 규모별 중 가장 낮은 별점."""
        if not self.cells:
            return None
        p = self.profiles.get(code) or Profile(None, None)
        sector = p.sector if (typ in SECTOR_TYPES and p.sector) else ""
        if typ in SIZE_TYPES:
            if p.size:
                return self._pick(typ, sector, p.size)
            rows = [r for (t, s, z), r in self.cells.items() if t == typ and s == ""]
            if not rows:
                return None
            return Cell(typ, "", "", None, min(int(r["stars"]) for r in rows), "no_size")
        return self._pick(typ, sector, "전체")

    def _pick(self, typ: str, sector: str, size: str) -> Cell | None:
        r = self.cells.get((typ, sector, size))
        basis = "cell" if sector else "no_sector"
        if r is None and sector:
            r, basis = self.cells.get((typ, "", size)), "no_sector"
        if r is None or r.get("stars") is None:
            return None
        return Cell(typ, sector, size, float(r["relative"]), int(r["stars"]), basis)


def build_table(cell_rows: list[dict], profile_rows: list[dict]) -> Table:
    """DB 행 → Table. cell_rows 는 horizon=1, rule_version=CELLS_VERSION 만."""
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
        "reaction_type": typ or "", "stars": c.stars if c else None,
        "typical": round(c.relative, 3) if c and c.relative is not None else None,
        "reaction_basis": c.basis if c else ("unmeasured" if not typ else "table_missing"),
    })


def times_text(x: float) -> str:
    """1.64 → '1.6배'"""
    return f"{x:.1f}배"


def typical_speech(stars: int | None, typical: float | None, mode: str = "normal") -> str:
    """'이런 공시는 보통 …' 한 문장. 칸 값이 없으면 빈 문자열."""
    if typical is None:
        return ""
    if mode == "investor":
        return f"유형 평균 반응 평소 대비 {times_text(typical)} (별점 {stars})."
    if stars and stars >= 3:
        return f"이런 공시가 나오면 보통 주가가 평소보다 {times_text(typical)} 크게 움직였어요."
    if stars == 2:
        return f"이런 공시가 나오면 보통 평소보다 조금 더({times_text(typical)}) 움직였어요."
    return "이런 공시는 보통 주가를 평소보다 크게 움직이지 않았어요."

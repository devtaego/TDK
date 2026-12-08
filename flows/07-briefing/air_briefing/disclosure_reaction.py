"""공시 반응 측정 (데이터팀 disclosure-reaction-v1 / disclosure-sector-v1, 마이그레이션 22·23).

운영 DB 의 세 표를 읽어 공시 사건 한 줄에 "이런 공시가 나오면 평소 대비 몇 배 움직였나" 를 붙인다.
  air.disclosure_reaction_cells   (유형 × 섹터 × 규모) 칸의 배수·95% 구간·표본 수
  air.disclosure_reaction_stocks  종목의 최근 섹터·규모
  air.disclosure_reaction_recent  같은 종목·유형 최근 사건의 반영일 시장조정 AR(1일)

별점은 없다 (마이그레이션 23). 배수와 구간을 그대로 보여 주고, 판단 문구는 앱과 같은 선을 쓴다
(strong: ci_low > 1 이고 1.3배 이상 / weak: ci_low > 1 / none: 평소와 구분 안 됨).

유형 분류는 ``analysis/event-reaction/analyze_disclosure_reaction.event_type`` 과 **글자 하나까지 같아야** 한다.
그 모듈은 numpy·pandas·duckdb 를 불러서 여기서 직접 import 하지 않고 규칙을 옮겨 왔다.
같은지는 test_briefing.DisclosureReactionTest 가 원본과 대조한다.
"""
from __future__ import annotations

import re
from datetime import date

# analyze_disclosure_reaction.py EXCLUDE / event_type (2026-12-08 data_analysis) 그대로
EXCLUDE = ("정정", "결과보고서", "자회사의주요경영사항", "종속회사의주요경영사항", "매매거래정지", "연장결정", "전망")
TYPE_RULES = (
    ("영업(잠정)실적", "잠정실적"), ("결산실적공시예고", "실적예고"), ("공급계약체결", "공급계약체결"),
    ("공급계약해지", "공급계약해지"), ("배당결정", "배당"), ("유무상증자", None), ("유상증자결정", "유상증자"),
    ("무상증자결정", "무상증자"), ("감자결정", "감자"), ("자기주식취득결정", "자사주취득"),
    ("자기주식처분결정", "자사주처분"), ("신탁계약체결결정", "자사주신탁체결"), ("신탁계약해지결정", "자사주신탁해지"),
)
SIZE_TYPES = ("자사주취득", "자사주신탁체결")   # analyze_disclosure_sector.SIZE_TYPES
SECTOR_TYPES = ("잠정실적",)                    # analyze_disclosure_sector.SECTOR_TYPES
STRONG_RELATIVE = 1.3                           # 앱과 같은 제품 규칙 (2026-12-08)
LEVEL_KO = {"strong": "평소보다 크게 움직이는 유형", "weak": "평소보다 조금 더 움직이는 유형",
            "none": "보통 크게 움직이는 유형은 아님"}


def _normalize(name: str) -> str:
    return re.sub(r"\s+", "", str(name or ""))


def event_type(title: str) -> str | None:
    n = _normalize(title)
    if any(k in n for k in EXCLUDE):
        return None
    for key, typ in TYPE_RULES:
        if key in n:
            return typ
    return None


def level_of(relative: float, ci_low: float) -> str:
    if ci_low <= 1:
        return "none"
    return "strong" if relative >= STRONG_RELATIVE else "weak"


class ReactionTable:
    """DB 세 표 → 조회. 표가 비어 있으면(마이그레이션 22 전) 아무것도 붙이지 않는다."""

    def __init__(self, cells: list[dict], stocks: list[dict], recent: list[dict]):
        self.cells = {(r["type"], r.get("sector") or "", r["size"]): r for r in cells}
        self.stocks = {r["stock_code"]: r for r in stocks}
        self.recent: dict[tuple[str, str], list[dict]] = {}
        for r in sorted(recent, key=lambda r: r["effective_date"], reverse=True):
            self.recent.setdefault((r["stock_code"], r["type"]), []).append(r)

    def __bool__(self) -> bool:
        return bool(self.cells)

    def cell(self, typ: str, code: str) -> dict | None:
        """앱 analysis/disclosure_reaction.Table.cell 과 같은 칸 고르기. 규모를 모르면 배수를 말하지 않는다."""
        prof = self.stocks.get(code) or {}
        sector = prof.get("sector") if (typ in SECTOR_TYPES and prof.get("sector")) else ""
        size = prof.get("size") if typ in SIZE_TYPES else "전체"
        if typ in SIZE_TYPES and not size:
            return None
        r = self.cells.get((typ, sector, size)) or (self.cells.get((typ, "", size)) if sector else None)
        if not r or r.get("relative") is None or r.get("ci_low") is None:
            return None
        return r

    def history(self, code: str, typ: str, before: date, limit: int = 3) -> tuple[list[dict], int]:
        """같은 종목·유형의 반영일이 before 보다 앞선 최근 사건과 그 전체 건수 (before 이후는 건수에서도 뺀다)."""
        rows = self.recent.get((code, typ), [])
        if not rows:
            return [], 0
        keep = [r for r in rows if r["effective_date"] < before]
        return keep[:limit], int(rows[0]["n_total"]) - (len(rows) - len(keep))


def display(table: ReactionTable, code: str, title: str, occurred: date) -> str | None:
    """공시 사건 한 줄에 덧붙일 문구. 측정하지 않은 공시·표 없음이면 None."""
    if not table or not code.isdigit():
        return None
    typ = event_type(title)
    if not typ:
        return None
    parts = []
    c = table.cell(typ, code)
    if c:
        rel, lo, hi = float(c["relative"]), float(c["ci_low"]), float(c["ci_high"])
        where = f"{c['size']} " if typ in SIZE_TYPES else ""
        parts.append(f"공시 유형 '{typ}' {where}반영일 평소 대비 {rel:.2f}배 "
                     f"(95% 구간 {lo:.2f}~{hi:.2f}, {int(c['n']):,}건, {LEVEL_KO[level_of(rel, lo)]})")
    hist, total = table.history(code, typ, occurred)
    if hist:
        # overlapped: 그 반영일에 같은 종목의 다른 주가영향 공시가 겹쳤다 → 이 공시만의 반응이 아니다
        cases = ", ".join(f"{r['effective_date']:%y/%m/%d} {float(r['ar1']) * 100:+.1f}%"
                          + ("(다른 공시와 겹침)" if r.get("overlapped") else "") for r in hist)
        parts.append(f"이 종목 같은 유형 과거 반영일 시장 대비 수익률 {cases} (전체 {total}건)")
    return " · ".join(parts) or None

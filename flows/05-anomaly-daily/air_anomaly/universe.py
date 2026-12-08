"""판정 대상 종목 (유니버스).

config 의 "universe" 값
  "kospi_common"  코스피 보통주 (2026-12-08~). 흐름 6 장중 판정과 같은 규칙
                  = stock_universe_flags.csv 에서 시장 0, ETF·ETN·스팩·리츠·인프라펀드(fund_other)·기본 제외 종목 빼고,
                    코드 끝자리 0 (보통주), hist_min5/NONE 에 5분봉 파일이 있는 종목
                  5분봉이 없으면 2026-09-14 이후 정규장 종가가 없어 판정이 보류되므로 같은 조건을 둔다
  "stocks"        config 의 "stocks" 목록 그대로 (파일럿 10종목)
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

RULES = ("kospi_common", "stocks")
INDEX_OF_MARKET = {"0": "001", "10": "101"}


def _true(s: pd.Series) -> pd.Series:
    return s.fillna("").astype(str).str.strip().str.lower().isin(["true", "1", "y"])


def kospi_common(data_dir: Path, market_code: str = "0") -> list[dict]:
    F = pd.read_csv(Path(data_dir) / "stock_universe_flags.csv", dtype=str, encoding="utf-8-sig")
    keep = (F.market_code == market_code) & ~_true(F.etf_etn) & ~_true(F.spac) & ~_true(F.fund_other) \
        & ~_true(F.excluded_default) & (F.code.str[-1] == "0")
    have = {p.stem for p in (Path(data_dir) / "hist_min5" / "NONE").glob("*.parquet")}
    rows = F[keep & F.code.isin(have)].sort_values("code")
    return [{"code": r.code, "name": r.name, "index": INDEX_OF_MARKET[market_code]} for r in rows.itertuples()]


def stock_list(cfg: dict, data_dir: Path) -> list[dict]:
    rule = cfg.get("universe", "stocks")
    if rule not in RULES:
        raise SystemExit(f"config universe 는 {RULES} 중 하나여야 합니다: {rule}")
    if rule == "stocks":
        return list(cfg["stocks"])
    return kospi_common(data_dir)

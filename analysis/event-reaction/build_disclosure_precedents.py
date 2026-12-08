"""과거 공시 반응 사례 표 (브리핑용) — 2026-12-08.

앱 브리핑의 '과거 공시 반응'(같은 회사 2건 이상, 시장조정 없는 3거래일 단순 수익률)을 바꾸기 위한 원료.
v1 events.parquet 의 측정 사건마다 시장조정 AR/CAR, 평소 대비 배율, 칸의 전형값(sector_shrunk.csv)을 붙인다.

브리핑 조회 순서 (제안):
  1. 같은 종목·같은 유형의 과거 사건 (effective_date < 오늘, 최근 3건) — 날짜와 시장조정 수익률을 그대로 말한다
  2. 칸의 전형값 (유형 × 섹터[잠정실적] × 규모[자사주 두 유형]) — '이런 공시는 보통 평소의 N배 움직였다'
같은 종목 사례는 한두 건이라 예측이 아니라 예시로만 쓴다.
별점은 싣지 않는다 (2026-12-08, 마이그레이션 23). 전형값은 배수와 95% 구간으로만.
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
import numpy as np, pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from analyze_disclosure_sector import attach_sector, SIZE_TYPES, SECTOR_TYPES  # noqa: E402

RULE_VERSION = "disclosure-precedent-v1"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", required=True); ap.add_argument("--shrunk", required=True)
    ap.add_argument("--stock-list", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args()
    ev = attach_sector(pd.read_parquet(a.events), Path(a.stock_list))
    sl = pd.read_csv(a.stock_list, dtype=str, encoding="utf-8-sig")[["code", "name"]]
    ev = ev.merge(sl, left_on="stock_code", right_on="code", how="left").drop(columns="code").rename(columns={"name": "stock_name"})
    m = ev[ev.status == "measured"].copy()
    m["cell_size"] = np.where(m.type.isin(SIZE_TYPES), m["size"], "전체")
    sh = pd.read_csv(a.shrunk, dtype={"sector": str}, keep_default_na=False, na_values={"relative": [""]})
    sh = sh[sh.horizon.astype(int) == 1][["type", "sector", "size", "relative", "ci_low", "ci_high", "basis"]].rename(
        columns={"size": "cell_size", "relative": "typical_relative", "ci_low": "typical_ci_low",
                 "ci_high": "typical_ci_high", "basis": "typical_basis"})
    # 섹터가 없는 종목(업종명 미연결 756건)은 sector='' 행(유형(×규모) 평균, 예측 구간)을 받는다
    m["sector_key"] = m.sector.fillna("")
    m = m.merge(sh.rename(columns={"sector": "sector_key"}), on=["type", "sector_key", "cell_size"], how="left")
    m = m.drop(columns="sector_key")
    m = m.sort_values(["stock_code", "type", "date"])
    m["prior_same_stock_type"] = m.groupby(["stock_code", "type"]).cumcount()
    cols = ["rcept_no", "stock_code", "stock_name", "market", "sector", "sector_name", "size", "type", "date", "timed",
            "n_reports", "ar1", "car2", "ratio1", "ratio2", "isolated1", "isolated2", "beta", "n_est",
            "prior_same_stock_type", "typical_relative", "typical_ci_low", "typical_ci_high", "typical_basis"]
    out = m[cols].rename(columns={"date": "effective_date"})
    out["rule_version"] = RULE_VERSION
    out.to_parquet(Path(a.out) / "precedents.parquet", index=False)
    # 적용 범위: 공시가 나왔을 때 같은 종목·같은 유형의 과거 사례가 몇 건 있었나
    cov = out.groupby("type").prior_same_stock_type.agg(
        events="size", any_prior=lambda s: round(float((s >= 1).mean()), 3),
        two_plus=lambda s: round(float((s >= 2).mean()), 3), three_plus=lambda s: round(float((s >= 3).mean()), 3))
    cov.loc["전체"] = [len(out), round(float((out.prior_same_stock_type >= 1).mean()), 3),
                     round(float((out.prior_same_stock_type >= 2).mean()), 3), round(float((out.prior_same_stock_type >= 3).mean()), 3)]
    cov.to_csv(Path(a.out) / "precedent_coverage.csv", encoding="utf-8-sig")
    print(cov.to_string()); print("missing typical", int(out.typical_relative.isna().sum()), "rows", len(out))


if __name__ == "__main__":
    main()

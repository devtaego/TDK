"""load_disclosure_reaction: 앱용 최소 표 만들기, 로컬 md5 규칙이 Postgres 출력과 같은지."""
import math

import pandas as pd

import load_disclosure_reaction as L


def test_row_text_matches_postgres_output():
    cols = ["stock_code", "ar1", "overlapped", "n_total", "sector"]
    r = {"stock_code": "000660", "ar1": 0.0, "overlapped": True, "n_total": 3, "sector": None}
    assert L.row_text(cols, r) == "000660|0|t|3|"            # Postgres: 0.0 → '0', NULL → ''
    r.update(ar1=3.2e-05)
    assert L.row_text(cols, r) == "000660|3.2e-05|t|3|"      # float8 출력과 같은 가장 짧은 표기


def test_lit_escapes_and_nulls():
    assert L.lit("sector", "O'Neil") == "'O''Neil'"
    assert L.lit("sector", math.nan) == "null"
    assert L.lit("overlapped", False) == "false"
    assert L.lit("n_total", 3.0) == "3"


def _shrunk(tmp_path):
    base = dict(size="전체", horizon=1, n_sector=40, n_group=100, raw_relative=1.0, shrink_weight=0.5, ci_low=1.1,
                ci_high=1.8, group_relative=1.64, basis="x", sector_name="x")
    pd.DataFrame([
        {**base, "type": "잠정실적", "sector": "009", "relative": 1.46},
        {**base, "type": "잠정실적", "sector": "013", "relative": 1.80},
        {**base, "type": "잠정실적", "sector": "", "relative": 1.64, "ci_low": 1.3, "ci_high": 2.1, "n_sector": 0},
        {**base, "type": "배당", "sector": "009", "relative": 1.16, "n_group": 80},
        {**base, "type": "배당", "sector": "013", "relative": 1.16, "n_group": 80},
        {**base, "type": "배당", "sector": "", "relative": 1.16, "n_group": 80, "n_sector": 0},
        {**base, "type": "배당", "sector": "013", "relative": 1.10, "horizon": 2},
    ]).to_csv(tmp_path / "sector_shrunk.csv", index=False)


def test_cells_keep_sectors_only_for_earnings_and_carry_no_stars(tmp_path):
    _shrunk(tmp_path)
    c = L.build_cells(tmp_path)
    assert "stars" not in c.columns and {"ci_low", "ci_high", "n"} <= set(c.columns)
    c = c.set_index(["type", "sector"])
    assert len(c) == 4                                         # 잠정실적 2 + 섹터 모름 1, 배당 1 (2일은 뺀다)
    u = c.loc[("잠정실적", "")]
    assert (u.relative, u.ci_low, u.ci_high, u.n) == (1.64, 1.3, 2.1, 100)   # 예측 구간, 유형 전체 표본
    assert c.loc[("잠정실적", "013"), "n"] == 40 and c.loc[("배당", ""), "n"] == 80


def test_recent_keeps_last_three_and_total(tmp_path):
    d = pd.to_datetime(["2025-01-02", "2025-04-02", "2025-07-02", "2025-10-02"])
    pd.DataFrame({"rcept_no": list("abcd"), "stock_code": "000660", "sector": "013", "size": ["중형"] * 3 + ["대형"],
                  "type": "잠정실적", "effective_date": d, "ar1": [0.01, 0.02, -0.01, 0.03],
                  "isolated1": [True, True, False, True], "n_reports": [1, 2, 1, 1],
                  "rule_version": L.EVENTS_VERSION}).to_parquet(tmp_path / "precedents.parquet")
    stocks, recent = L.build_from_events(tmp_path)
    assert stocks.to_dict("records") == [{"stock_code": "000660", "sector": "013", "size": "대형", "as_of": "2025-10-02"}]
    assert list(recent.effective_date) == ["2025-04-02", "2025-07-02", "2025-10-02"]
    assert set(recent.n_total) == {4} and list(recent.overlapped) == [True, True, False]

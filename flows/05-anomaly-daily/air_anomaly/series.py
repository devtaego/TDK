"""분석용 시계열 구성 (분석용_데이터_규칙 기준).

- 수익률은 달력 전체(종목 행 전체)에서 먼저 계산한다. 행을 지우지 않는다.
- 규칙 1: 거래량 vol_min주 이하인 날은 판정과 기준선 모두에서 제외(NaN).
- 규칙 2: 점프일(|일간수익률| > jump)과 그 후 win거래일은 기준선에서만 제외.
  판정에는 남긴다. 점프 전 이력은 기준선에 그대로 쓴다.
- 초과수익률 ε = r_종목 − β·r_지수 (시장모형). beta가 None이면 β=1 (시장조정 모형).
  β는 날짜별 값(그날 이전 데이터로 추정, shared/market-data/beta.py). β가 없는 날은 ε NaN → 판정 보류.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def build_series(stock_close: pd.Series, stock_volume: pd.Series, index_close: pd.Series,
                 vol_min: float = 10, jump: float = 0.305, win: int = 5,
                 beta: pd.Series | None = None) -> pd.DataFrame:
    s, i = stock_close.align(index_close, join="inner")
    v = stock_volume.reindex(s.index).to_numpy(dtype=float)
    b = np.ones(len(s)) if beta is None else beta.reindex(s.index).to_numpy(dtype=float)
    eps = ((np.log(s) - np.log(s).shift(1)).to_numpy(dtype=float)
           - b * (np.log(i) - np.log(i).shift(1)).to_numpy(dtype=float))
    simple = s.pct_change(fill_method=None).to_numpy(dtype=float)  # 결측(정규장 종가 없음)을 앞 값으로 채우지 않는다
    vol_ok = v > vol_min
    jump_days = np.abs(simple) > jump  # NaN은 False
    n = len(eps)
    jump_win = np.zeros(n, dtype=bool)
    for j in np.flatnonzero(jump_days):
        jump_win[j: min(n, j + win + 1)] = True
    eps_j = np.where(vol_ok, eps, np.nan)
    eps_b = np.where(jump_win, np.nan, eps_j)
    stock_ret = (np.log(s) - np.log(s).shift(1)).to_numpy(dtype=float)
    index_ret = (np.log(i) - np.log(i).shift(1)).to_numpy(dtype=float)
    return pd.DataFrame({
        "eps_j": eps_j,
        "eps_b": eps_b,
        "raw_simple": np.where(vol_ok, simple, np.nan),
        "stock_ret": np.where(vol_ok, stock_ret, np.nan),
        "index_ret": index_ret,
        "beta": b,
        "jump": jump_days,
        "vol_ok": vol_ok,
    }, index=s.index)

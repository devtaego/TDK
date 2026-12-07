# -*- coding: utf-8 -*-
"""종목 β 추정 (시장모형). 흐름 5·6의 초과수익률 ε = r_종목 − β·r_지수 에 쓴다.

왜 필요한가: β=1 (시장조정 모형)을 가정하면 지수만 움직인 날 대부분 종목이 크게 어긋난 것으로 보인다.
2025-09~2026-09 코스피 보통주 β 중앙값 0.30 (대형 0.59, 중형 0.39, 소형 0.25). β=1 기준 |ε|은
지수 급변일(상위 5%)에 평소의 2.2배였다.

추정 방법 (날짜 t의 β는 t 이전 데이터만 쓴다)
1. Dimson(1979): r_i,s = a + b0·r_m,s + b1·r_m,s−1 + e,  β̂ = b0 + b1
   거래가 드문 종목은 지수 움직임이 하루 늦게 반영되어 b0만 보면 β가 낮게 잡힌다
2. 창: t 이전 window(250)거래일. 판정 대상 제외일(거래량 미달, 점프일과 그 후 5일)은 빼고 추정
   유효 관측이 min_obs(120)보다 적으면 β̂ 없음
3. Vasicek(1973) 축소: 같은 날 같은 군(시장×규모)의 β̂ 분포를 사전분포로 본다
   β = w·β̂ + (1−w)·사전중앙값,  w = σ_p² / (σ_p² + se²)
   σ_p² = max((1.4826·MAD(β̂))² − 중앙값(se²), floor²)
   β̂가 없으면 β = 사전중앙값
"""
from __future__ import annotations

import numpy as np
import pandas as pd

WINDOW, MIN_OBS, PRIOR_FLOOR = 250, 120, 0.05


def rolling_dimson(R: pd.DataFrame, m: pd.Series, window: int = WINDOW, min_obs: int = MIN_OBS) -> dict:
    """R: 날짜×종목 수익률 (추정에서 뺄 날은 NaN), m: 날짜별 지수 수익률.

    반환 dict 값은 모두 R과 같은 모양. t 행은 t−1까지의 창으로 추정한 값 (한 행 밀어 둠).
    키: b0, b1, beta (=b0+b1), se (β의 표준오차), n (유효 관측 수), beta_ols (b0만 쓰는 단순 회귀)
    """
    m = m.reindex(R.index).astype(float)
    m1 = m.shift(1)
    valid = R.notna() & m.notna().to_numpy()[:, None] & m1.notna().to_numpy()[:, None]
    v = valid.astype(float)
    y = R.where(valid, 0.0).astype(float)
    x0 = v.mul(m.fillna(0.0), axis=0)
    x1 = v.mul(m1.fillna(0.0), axis=0)

    def S(a):
        return a.rolling(window, min_periods=1).sum()

    n = S(v)
    sy, s0, s1 = S(y), S(x0), S(x1)
    syy, s00, s11, s01 = S(y * y), S(x0 * x0), S(x1 * x1), S(x0 * x1)
    s0y, s1y = S(x0 * y), S(x1 * y)
    nn = n.where(n > 0)
    A = s00 - s0 * s0 / nn
    C = s11 - s1 * s1 / nn
    B = s01 - s0 * s1 / nn
    Y0 = s0y - s0 * sy / nn
    Y1 = s1y - s1 * sy / nn
    Yy = syy - sy * sy / nn
    det = A * C - B * B
    ok = (n >= min_obs) & (det > 0) & (A > 0)
    b0 = ((C * Y0 - B * Y1) / det).where(ok)
    b1 = ((A * Y1 - B * Y0) / det).where(ok)
    rss = (Yy - b0 * Y0 - b1 * Y1).clip(lower=0)
    s2 = rss / (n - 3)
    se = np.sqrt(s2 * (A + C - 2 * B) / det).where(ok)
    beta_ols = (Y0 / A).where(ok)
    out = {"b0": b0, "b1": b1, "beta": b0 + b1, "se": se, "n": n, "beta_ols": beta_ols}
    return {k: v_.shift(1) for k, v_ in out.items()}   # t의 값 = t−1까지 데이터


def vasicek(beta_hat: pd.DataFrame, se: pd.DataFrame, groups: pd.Series, floor: float = PRIOR_FLOOR):
    """날짜별·군별 사전분포로 β̂를 축소한다. groups: 종목코드 → 군 이름.

    반환: (beta, prior, weight) — 모두 beta_hat과 같은 모양. β̂가 없으면 beta = prior, weight = 0.
    """
    beta = pd.DataFrame(np.nan, index=beta_hat.index, columns=beta_hat.columns)
    prior = beta.copy()
    weight = beta.copy()
    for g, cols in groups.reindex(beta_hat.columns).groupby(groups.reindex(beta_hat.columns)).groups.items():
        cols = list(cols)
        b, s = beta_hat[cols], se[cols]
        med = b.median(axis=1)
        mad = b.sub(med, axis=0).abs().median(axis=1)
        var_p = ((1.4826 * mad) ** 2 - (s ** 2).median(axis=1)).clip(lower=floor ** 2)
        w = (1.0 / (1.0 + (s ** 2).div(var_p, axis=0))).where(b.notna(), 0.0)
        pr = pd.DataFrame(np.repeat(med.to_numpy()[:, None], len(cols), axis=1), index=b.index, columns=cols)
        beta[cols] = (w * b.fillna(0.0) + (1 - w) * pr).where(pr.notna())
        prior[cols] = pr
        weight[cols] = w.where(pr.notna())
    return beta, prior, weight

"""Efron local fdr: 경험적 귀무(가운데 맞춤) + Lindsey 포아송 스플라인 밀도."""
import sys, numpy as np, pandas as pd, statsmodels.api as sm
from patsy import dmatrix
import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from load import *
W = 0.1
def lfdr_curve(v):
    v = v[np.isfinite(v)]
    lo, hi = np.quantile(v, [1e-5, 1-1e-5]); lo, hi = np.floor(lo/W)*W, np.ceil(hi/W)*W
    edges = np.arange(lo, hi + W/2, W); x = (edges[:-1] + edges[1:]) / 2
    y, _ = np.histogram(v, edges)
    X = np.asarray(dmatrix("cr(x, df=12)", {"x": x}))
    f = sm.GLM(y, X, family=sm.families.Poisson()).fit().fittedvalues
    m = np.median(v); s = 1.4826 * np.median(np.abs(v - m))
    c = np.abs(x - m) <= 1.0 * s                                   # 가운데 (약 68%) 로 귀무 적합
    q = np.polyfit(x[c], np.log(f[c]), 2)
    f0 = np.exp(np.polyval(q, x))
    sig0 = np.sqrt(-1 / (2 * q[0])); mu0 = q[1] * sig0**2
    pi0 = min(1.0, f0.sum() / f.sum())
    return x, y, f, np.minimum(f0 / f, 1), mu0, sig0, pi0
def cut(x, l, side, thr=0.2):
    """그 지점부터 바깥이 모두 lfdr ≤ thr 인 가장 안쪽 z (side +1 위, −1 아래)."""
    idx = np.where(x > 0)[0] if side > 0 else np.where(x < 0)[0][::-1]
    ok = l[idx] <= thr
    tail = np.flip(np.cumprod(np.flip(ok)))  # 끝에서부터 계속 True 인 구간
    j = np.argmax(tail) if tail.any() else None
    return float(abs(x[idx][j])) if j is not None and tail[j] else np.nan
if __name__ == '__main__':
    D = load(); sel, ev = D[D.day < SPLIT], D[D.day >= SPLIT]
    rows = []
    for g in GROUPS:
        for n, sl in BK.items():
            for per, df in (('선택', sel), ('평가', ev)):
                d = df[df.grp == g]; v = d[sl].to_numpy().ravel()
                x, y, f, l, mu0, sig0, pi0 = lfdr_curve(v)
                rows.append(dict(규모=g, 구간=n, 기간=per, 표본=len(v), mu0=round(mu0,3), sig0=round(sig0,3), pi0=round(pi0,4),
                                 상_k20=cut(x,l,1,.2), 하_k20=cut(x,l,-1,.2), 상_k10=cut(x,l,1,.1), 하_k10=cut(x,l,-1,.1),
                                 현재k=TH['k_by_size_group'][g][n]))
    R_ = pd.DataFrame(rows); pd.set_option('display.width', 250); print(R_.to_string(index=False))
    R_.to_csv(__file__.replace('lfdr.py', 'lfdr_result.csv'), index=False, encoding='utf-8-sig')

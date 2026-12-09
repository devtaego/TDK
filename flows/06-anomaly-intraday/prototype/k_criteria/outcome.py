"""결과 곡선: 구간 안 최대 s·z 띠별로 종가 유지·유지 비율·다음날 |z| 배율."""
import os, sys, numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from load import *
BANDS = np.arange(1.0, 12.01, 0.5)
D = load(); sel = D[D.day < SPLIT]; ev = D[D.day >= SPLIT]
base_next = {p: d.z_next.abs().mean() for p, d in (('선택', sel), ('평가', ev))}
rows = []
for per, df in (('선택', sel), ('평가', ev)):
    for g in GROUPS:
        d = df[df.grp == g]
        for n, sl in BK.items():
            for s in (1, -1):
                M = (s * d[sl]).max(axis=1).to_numpy(); C = s * d['15:30'].to_numpy(); Nx = d.z_next.abs().to_numpy()
                for t in BANDS:
                    m = (M >= t) & (M < t + 0.5)
                    if m.sum() == 0: continue
                    rows.append(dict(기간=per, 규모=g, 구간=n, 방향=s, 띠=t, n=int(m.sum()),
                                     종가유지=float((C[m] >= 1.5).mean()), 유지비율=float(np.median(C[m] / M[m])),
                                     다음날=float(np.nanmean(Nx[m]) / base_next[per])))
O = pd.DataFrame(rows); O.to_csv(os.path.join(os.path.dirname(__file__), 'outcome_bands.csv'), index=False, encoding='utf-8-sig')
# 방향 합쳐서 (가중) 보기
A = O.assign(w=O.n).groupby(['기간','규모','구간','띠']).apply(lambda x: pd.Series(dict(
    n=x.n.sum(), 종가유지=np.average(x.종가유지, weights=x.w), 유지비율=np.average(x.유지비율, weights=x.w), 다음날=np.average(x.다음날, weights=x.w)))).reset_index()
A.to_csv(os.path.join(os.path.dirname(__file__), 'outcome_bands_both.csv'), index=False, encoding='utf-8-sig')
pd.set_option('display.width', 250); pd.set_option('display.max_rows', 500)
for g in GROUPS:
    for n in ['09:00-09:15', '10:35-11:20', '13:15-15:30']:
        x = A[(A.기간=='선택') & (A.규모==g) & (A.구간==n) & (A.n >= 30)]
        print(f'== {g} {n}'); print(x[['띠','n','종가유지','유지비율','다음날']].round(3).to_string(index=False))

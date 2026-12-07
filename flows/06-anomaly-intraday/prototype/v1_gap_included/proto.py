"""장중 이상치 프로토타입: 일봉 종가 기준선(σ_daily, 60일 MAD) × 시간대별 누적 분산 비율 f(τ)."""
import pandas as pd, numpy as np, sys, warnings
warnings.simplefilter("ignore")
ROOT = sys.argv[1]; OUT = sys.argv[2]
KOSPI = ['005930','005380','055550','033780','012450','139480']
KOSDAQ = ['247540','196170','028300','263750']
PROXY = {**{c:'069500' for c in KOSPI}, **{c:'229200' for c in KOSDAQ}}
N_DAILY, MINV, W_PROF = 60, 48, 120
K_ON, K_OFF = 3.0, 1.5

def grid(code):
    m = pd.read_parquet(f'{ROOT}/hist_min5/NONE/{code}.parquet', columns=['ts','close'])
    m['day'] = m.ts.dt.normalize(); m['hm'] = m.ts.dt.strftime('%H:%M')
    m = m[(m.hm >= '09:00') & (m.hm <= '15:30')]
    g = m.pivot_table(index='day', columns='hm', values='close', aggfunc='last')
    return g

# 정규 슬롯: 09:00..15:15 연속 + 15:30 마감동시호가
SLOTS = [f'{h:02d}:{mi:02d}' for h in range(9,16) for mi in range(0,60,5) if f'{h:02d}:{mi:02d}' <= '15:15'] + ['15:30']
T = len(SLOTS)

proxies = {p: grid(p) for p in set(PROXY.values())}
ref = proxies['069500']
late_open = ref.index[ref['09:00'].isna()]   # 지연 개장일 (수능 등)
print('지연 개장/비정상일:', [d.strftime('%Y-%m-%d') for d in late_open])

def cum_excess(code):
    s = grid(code).reindex(columns=SLOTS); p = proxies[PROXY[code]].reindex(columns=SLOTS)
    days = s.index.intersection(p.index)
    s, p = s.loc[days], p.loc[days]
    out = {}
    for nm, g in (('s', s), ('p', p)):
        prev_close = g['15:30'].shift(1)            # 전일 15:30 종가 (KRX 정규장 종가)
        g = g.ffill(axis=1)                          # 체결 없는 봉은 직전 가격 유지
        out[nm] = np.log(g).sub(np.log(prev_close), axis=0)
    eps = out['s'] - out['p']                        # 누적 초과수익률 ε_t(τ)
    eps = eps[~eps.index.isin(late_open)].dropna(how='all')
    return eps

rows, prof_rows, zrows = [], [], []
for code in KOSPI + KOSDAQ:
    eps = cum_excess(code)
    inc = eps.diff(axis=1); inc[SLOTS[0]] = eps[SLOTS[0]]    # 봉별 증분. 09:00 봉 = 갭 + 첫 5분
    eclose = eps['15:30']
    days = eps.index
    for i in range(len(days)):
        if i < max(W_PROF, N_DAILY): continue
        # 일봉 기준선: t 이전 60일 종가 초과수익률의 중앙값·MAD (흐름 5와 같은 식)
        base = eclose.iloc[i-N_DAILY:i].dropna()
        if len(base) < MINV: continue
        med = base.median(); sig = 1.4826 * (base - med).abs().median()
        if not sig > 0: continue
        # 시간대 프로파일: t 이전 120일 봉 증분의 슬롯별 분산 (98분위 윈저화)
        h = inc.iloc[i-W_PROF:i]
        h = h.clip(lower=h.quantile(0.01), upper=h.quantile(0.99), axis=1)
        v = (h**2).mean()
        f_stock = (v.cumsum() / v.sum()).values
        f_lin = np.arange(1, T+1) / T
        e = eps.iloc[i].values
        for nm, f in (('stock', f_stock), ('linear', f_lin)):
            z = (e - f*med) / (sig*np.sqrt(f))
            zrows.append(pd.DataFrame({'code':code,'day':days[i],'method':nm,'slot':SLOTS,'f':f,'z':z}))
        if i == len(days)-1:
            prof_rows.append(pd.DataFrame({'code':code,'slot':SLOTS,'var_share':(v/v.sum()).values,'f':f_stock}))

Z = pd.concat(zrows, ignore_index=True)
P = pd.concat(prof_rows, ignore_index=True)
Z.to_parquet(f'{OUT}/z.parquet'); P.to_csv(f'{OUT}/profile_latest.csv', index=False)
print('평가 종목-일:', Z[Z.method=='stock'].groupby(['code','day']).ngroups, Z.day.min().date(), '~', Z.day.max().date())

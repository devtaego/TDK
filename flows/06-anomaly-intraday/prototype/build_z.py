"""시가 갭 제외 장중 z 생성.
ε_t(τ) = [log P_t(τ) − log 시가_t] − [지수 대용 동일]           (시가 = 09:00 봉 시가, 갭 제외)
g_t(τ) = Σ_{s≤τ} v_s / (v_gap + Σ_all v_s)                      (t 이전 120일, 슬롯별 분산)
σ_t    = 1.4826 × MAD(t 이전 60일 15:30 종가 기준 초과수익률)     (흐름 5 종가 기준선)
z_t(τ) = ε_t(τ) / (σ_t √g_t(τ))
"""
import pandas as pd, numpy as np, sys, os, warnings
warnings.simplefilter("ignore")
ROOT, OUTDIR, LIST = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(OUTDIR, exist_ok=True)
KOSDAQ = {'247540','196170','028300','263750'}
N_DAILY, MINV, W_PROF, JUMP = 60, 48, 120, np.log(1.305)
SLOTS = [f'{h:02d}:{m:02d}' for h in range(9,16) for m in range(0,60,5) if f'{h:02d}:{m:02d}' <= '15:15'] + ['15:30']

def load(code):
    m = pd.read_parquet(f'{ROOT}/hist_min5/NONE/{code}.parquet', columns=['ts','open','close','volume'])
    m['day'] = m.ts.dt.normalize(); m['hm'] = m.ts.dt.strftime('%H:%M')
    m = m[m.hm.isin(SLOTS)]
    c = m.pivot_table(index='day', columns='hm', values='close', aggfunc='last').reindex(columns=SLOTS)
    o = m[m.hm=='09:00'].set_index('day').open
    v = m.groupby('day').volume.sum()
    return c, o, v

PX = {p: load(p) for p in ('069500','229200')}
late = PX['069500'][0].index[PX['069500'][0]['09:00'].isna()]

def legs(c, o):
    pc = c['15:30'].shift(1)
    cf = c.ffill(axis=1)
    lo = np.log(cf).sub(np.log(o), axis=0)         # 시가 대비 누적
    gap = np.log(o) - np.log(pc)                   # 시가 갭 (분모용으로만)
    cc = np.log(c['15:30']) - np.log(pc)           # 종가 대비 종가
    return lo, gap, cc

def run(code):
    c, o, v = load(code); pc_, po_, _ = PX['229200' if code in KOSDAQ else '069500']
    days = c.index.intersection(pc_.index).difference(late)
    c, o, v = c.loc[days], o.reindex(days), v.reindex(days)
    lo_s, gap_s, cc_s = legs(c, o); lo_p, gap_p, cc_p = legs(pc_.loc[days], po_.reindex(days))
    eps = (lo_s - lo_p).values                     # days × 77
    gap = (gap_s - gap_p).values; ecc = (cc_s - cc_p).values
    raw = cc_s.values
    inc = np.diff(eps, axis=1, prepend=0.0)        # 09:00 봉 증분 = 시가→09:00 봉 종가
    # 기준선 제외: 점프일 + 이후 5일, 거래량 10주 이하
    jump = np.abs(raw) > JUMP
    excl = jump.copy()
    for k in range(1,6): excl[k:] |= jump[:-k]
    lowv = (v.values <= 10)
    base = np.where(excl | lowv, np.nan, ecc)
    rows = []
    for i in range(max(W_PROF, N_DAILY), len(days)):
        if lowv[i] or np.isnan(eps[i, -1]) or np.isnan(o.iloc[i]): continue
        b = base[i-N_DAILY:i]; b = b[~np.isnan(b)]
        if len(b) < MINV: continue
        med = np.median(b); sig = 1.4826*np.median(np.abs(b-med))
        if not sig > 0: continue
        h = inc[i-W_PROF:i]; g0 = gap[i-W_PROF:i]
        lo_q, hi_q = np.nanpercentile(h, 1, axis=0), np.nanpercentile(h, 99, axis=0)
        vs = np.nanmean(np.clip(h, lo_q, hi_q)**2, axis=0)
        g0 = g0[~np.isnan(g0)]; g0 = np.clip(g0, *np.percentile(g0,[1,99])); vg = np.mean(g0**2)
        tot = vg + vs.sum()
        if not tot > 0: continue
        g = np.cumsum(vs)/tot
        z = eps[i] / (sig*np.sqrt(g))
        zcc = (ecc[i]-med)/sig if not np.isnan(ecc[i]) else np.nan
        rows.append((days[i], z.astype('float32'), np.float32(zcc), np.float32(vg/tot), np.float32(sig), np.float32(gap[i]/sig)))
    if not rows: return 0
    d = pd.DataFrame({'day':[r[0] for r in rows], 'z_close_cc':[r[2] for r in rows], 'gap_share':[r[3] for r in rows],
                      'sigma':[r[4] for r in rows], 'z_gap':[r[5] for r in rows]})
    Zm = pd.DataFrame(np.vstack([r[1] for r in rows]), columns=SLOTS)
    d = pd.concat([d, Zm], axis=1); d.insert(0, 'code', code)
    d.to_parquet(f'{OUTDIR}/{code}.parquet'); return len(d)

codes = [l.strip() for l in open(LIST) if l.strip()]
for i, cd in enumerate(codes):
    if os.path.exists(f'{OUTDIR}/{cd}.parquet'): continue
    try: n = run(cd)
    except Exception as e: n = f'ERR {e}'
    if i % 50 == 0: print(i, cd, n, flush=True)
print('DONE', flush=True)

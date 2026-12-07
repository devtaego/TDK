import pandas as pd, numpy as np, glob, sys, json
Z = pd.concat([pd.read_parquet(f) for f in glob.glob('z2/*.parquet')], ignore_index=True)
SLOTS = [c for c in Z.columns if c[:2].isdigit()]
BUCKETS = [('09:00-09:25','09:00','09:25'),('09:30-09:55','09:30','09:55'),('10:00-11:25','10:00','11:25'),
           ('11:30-13:25','11:30','13:25'),('13:30-14:55','13:30','14:55'),('15:00-15:30','15:00','15:30')]
bslots = {b:[s for s in SLOTS if lo<=s<=hi] for b,lo,hi in BUCKETS}
Z = Z.sort_values(['code','day']).reset_index(drop=True)
Z['z_cc_next'] = Z.groupby('code').z_close_cc.shift(-1)
SPLIT = pd.Timestamp('2026-09-14')
sel, ev = Z[Z.day < SPLIT], Z[Z.day >= SPLIT]
K_CLOSE, K_OFF = 3.0, 1.5
print(f'종목 {Z.code.nunique()}, 선택 {sel.day.min().date()}~{sel.day.max().date()} {len(sel)} 종목·일, 평가 {ev.day.min().date()}~{ev.day.max().date()} {len(ev)} 종목·일')

def bucket_max(df, sgn):
    return {b: (sgn*df[ss]).max(axis=1).values for b, ss in bslots.items()}

def calibrate(df, budget):
    """순차 보정: 앞 시간대에서 이미 알림이 난 (종목·일·방향)은 제외하고, 각 시간대 신규 알림률 = budget × 봉수/77."""
    ks = {}
    for b in bslots:
        pool = []
        for sgn in (1, -1):
            bm = bucket_max(df, sgn)
            fired = np.zeros(len(df), bool)
            for bb in bslots:
                if bb == b: break
                fired |= bm[bb] >= ks[bb]
            x = bm[b].copy(); x[fired] = -np.inf; pool.append(x)
        pool = np.concatenate(pool)
        target = budget * len(bslots[b]) / len(SLOTS)        # 방향별 종목·일당
        ks[b] = float(np.quantile(pool[np.isfinite(pool) | True], 1 - target))
    return ks

def simulate(df, ks):
    rec = []
    for sgn in (1, -1):
        bm = bucket_max(df, sgn); fired = np.zeros(len(df), bool)
        for b in bslots:
            new = (bm[b] >= ks[b]) & ~fired
            for i in np.where(new)[0]:
                rec.append((b, sgn, sgn*df['15:30'].iloc[i], df.z_cc_next.iloc[i], df.z_close_cc.iloc[i]*sgn))
            fired |= new
    return pd.DataFrame(rec, columns=['bucket','dir','z_intraday_close','z_cc_next','z_cc_same_dir'])

# 종가 규칙의 알림률 = 예산 (방향별)
budget = float(((sel.z_close_cc >= K_CLOSE).mean() + (sel.z_close_cc <= -K_CLOSE).mean()) / 2)
print(f'종가 규칙 |z|>=3 알림률 (방향별, 종목·일당): {budget*100:.2f}%  → 장중 예산 동일')
ks = calibrate(sel, budget)
flat = {b: K_CLOSE for b in bslots}
base_lift = ev.z_cc_next.abs().mean()
months_ev = len(ev) / Z[Z.day>=SPLIT].code.nunique() / (ev.day.nunique()/20.5)   # 종목당 평가 일수 → 월
out = []
for name, kk, df in [('시간대별 k (선택구간)', ks, sel), ('시간대별 k (평가구간)', ks, ev), ('k=3 일괄 (평가구간)', flat, ev)]:
    A = simulate(df, kk); n_sd = len(df)
    for b in bslots:
        a = A[A.bucket == b]
        out.append(dict(설정=name, 시간대=b, 봉수=len(bslots[b]), k=round(kk[b],2), 알림=len(a),
                        알림률_방향별pct=round(len(a)/n_sd/2*100,3),
                        종가까지_k_off유지=round((a.z_intraday_close>=K_OFF).mean(),2) if len(a) else np.nan,
                        다음날_상승비=round(a.z_cc_next.abs().mean()/df.z_cc_next.abs().mean(),2) if len(a) else np.nan))
    tot = len(A)
    out.append(dict(설정=name, 시간대='합계', 봉수=77, k=np.nan, 알림=tot, 알림률_방향별pct=round(tot/n_sd/2*100,3),
                    종가까지_k_off유지=round((A.z_intraday_close>=K_OFF).mean(),2),
                    다음날_상승비=round(A.z_cc_next.abs().mean()/df.z_cc_next.abs().mean(),2),
                    종목월_알림=round(tot/(n_sd/ (df.day.nunique()/ (df.day.nunique()/20.5)) )/ (df.day.nunique()/20.5) * df.day.nunique()/20.5 ,3)))
R = pd.DataFrame(out); pd.set_option('display.width', 250)
print(R.drop(columns=['종목월_알림']).to_string(index=False))
# 종목·월 알림
for name, kk, df in [('시간대별 k 평가', ks, ev), ('k=3 일괄 평가', flat, ev)]:
    A = simulate(df, kk); per_stock_days = df.groupby('code').size()
    rate = A.shape[0] / per_stock_days.sum() * 20.5
    print(f'{name}: 종목·월 평균 {rate:.2f}건')
cl = ev[(ev.z_close_cc.abs()>=K_CLOSE)]
print(f'종가 규칙 평가 알림 {len(cl)}건, 종목·월 {len(cl)/len(ev)*20.5:.2f}건, 다음날 상승비 {cl.z_cc_next.abs().mean()/ev.z_cc_next.abs().mean():.2f}')
gaponly = (cl.z_close_cc*np.sign(cl.z_close_cc) >= 3) & ((cl['15:30']*np.sign(cl.z_close_cc)) < K_OFF)
print(f'  그중 장중 움직임(시가→종가)이 k_off 미만 = 갭이 만든 종가 알림: {gaponly.mean():.0%}')
# 무작위 대조: 평가 구간 무작위 종목·일 500회, 알림 수만큼 → 다음날 상승비
A = simulate(ev, ks); rng = np.random.default_rng(0); n = len(A)
rl = [ev.z_cc_next.iloc[rng.choice(len(ev), n, replace=False)].abs().mean()/ev.z_cc_next.abs().mean() for _ in range(500)]
print(f'무작위 대조 상승비 p5 {np.nanpercentile(rl,5):.2f} p50 {np.nanpercentile(rl,50):.2f} p95 {np.nanpercentile(rl,95):.2f}; 관측 {A.z_cc_next.abs().mean()/ev.z_cc_next.abs().mean():.2f}')
json.dump({'budget_per_direction': budget, 'k_by_bucket': ks, 'buckets': {b:[s[0],s[-1]] for b,s in bslots.items()}}, open('thresholds.json','w'), ensure_ascii=False, indent=1)
R.to_csv('thresholds_eval.csv', index=False, encoding='utf-8-sig')

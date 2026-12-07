import pandas as pd, numpy as np, glob, json
Z = pd.concat([pd.read_parquet(f) for f in glob.glob('z2/*.parquet')], ignore_index=True)
SLOTS = [c for c in Z.columns if c[:2].isdigit()]
import os
L = pd.read_csv(os.path.join(os.environ['AIR_DATA_ROOT'], 'stock_list_full_kiwoom.csv'), dtype=str, encoding='utf-8-sig')[['code','upSizeName']]
Z = Z.merge(L, on='code', how='left').sort_values(['code','day']).reset_index(drop=True)
Z['z_cc_next'] = Z.groupby('code').z_close_cc.shift(-1)
SPLIT = pd.Timestamp('2026-09-14'); sel, ev = Z[Z.day<SPLIT], Z[Z.day>=SPLIT]
BUDGET = float(((sel.z_close_cc>=3).mean()+(sel.z_close_cc<=-3).mean())/2)

def calibrate(df, buckets):
    ks = {}; M = {sgn: {b: (sgn*df[ss]).max(axis=1).values for b,ss in buckets.items()} for sgn in (1,-1)}
    fired = {1: np.zeros(len(df),bool), -1: np.zeros(len(df),bool)}
    for b, ss in buckets.items():
        pool = np.concatenate([np.where(fired[s], -np.inf, M[s][b]) for s in (1,-1)])
        ks[b] = float(np.quantile(pool, 1 - BUDGET*len(ss)/len(SLOTS)))
        for s in (1,-1): fired[s] |= M[s][b] >= ks[b]
    return ks

def simulate(df, buckets, ks):
    rec=[]
    for sgn in (1,-1):
        fired=np.zeros(len(df),bool)
        for b,ss in buckets.items():
            new=((sgn*df[ss]).max(axis=1).values>=ks[b])&~fired
            idx=np.where(new)[0]
            rec.append(pd.DataFrame({'bucket':b,'keep':sgn*df['15:30'].values[idx],'nxt':df.z_cc_next.values[idx],'code':df.code.values[idx]}))
            fired|=new
    return pd.concat(rec)

if __name__=='__main__':
    # (1) 봉별 기준값 곡선: 봉 하나하나를 구간으로 보고 순차 보정 (선택 구간, 전체)
    per = calibrate(sel, {s:[s] for s in SLOTS})
    # (2) 이웃 봉 z 상관 (z가 얼마나 빨리 새로워지는가)
    ac = {SLOTS[i]: sel[SLOTS[i]].corr(sel[SLOTS[i+1]]) for i in range(len(SLOTS)-1)}
    pd.DataFrame({'slot':SLOTS,'k_per_bar':[per[s] for s in SLOTS],'corr_next':[ac.get(s,np.nan) for s in SLOTS]}).to_csv('per_bar.csv',index=False)
    print('봉별 k:', ' '.join(f'{s}:{per[s]:.1f}' for s in SLOTS))
    print('이웃봉 상관:', ' '.join(f'{s}:{ac[s]:.2f}' for s in SLOTS[:12]), '...', ' '.join(f'{s}:{ac[s]:.3f}' for s in SLOTS[-6:-1]))
    # (3) 봉별 k의 log를 연속 구간으로 최적 분할
    y=np.log(np.array([per[s] for s in SLOTS])); n=len(y)
    C=np.array([[((y[i:j]-y[i:j].mean())**2).sum() if j>i else 0 for j in range(n+1)] for i in range(n+1)])
    res={}
    for K in range(3,9):
        D=np.full((K+1,n+1),np.inf);B=np.zeros((K+1,n+1),int);D[0,0]=0
        for k in range(1,K+1):
            for j in range(1,n+1):
                for i in range(k-1,j):
                    v=D[k-1,i]+C[i,j]
                    if v<D[k,j]:D[k,j]=v;B[k,j]=i
        cuts=[];j=n
        for k in range(K,0,-1):i=B[k,j];cuts.append((i,j));j=i
        res[K]=cuts[::-1]
        print(K,f'SSE={D[K,n]:.3f}',[(SLOTS[i],SLOTS[j-1],round(float(np.exp(y[i:j].mean())),2)) for i,j in res[K]])
    man=[('09:00','09:25'),('09:30','09:55'),('10:00','11:25'),('11:30','13:25'),('13:30','14:55'),('15:00','15:30')]
    print('수동 6구간 SSE', round(sum(C[[k for k,s in enumerate(SLOTS) if s==lo][0],[k for k,s in enumerate(SLOTS) if s==hi][0]+1] for lo,hi in man),3))
    json.dump({K:[[SLOTS[i],SLOTS[j-1]] for i,j in v] for K,v in res.items()}, open('segments.json','w'))

from v3 import *
seg = json.load(open('segments.json'))['6']
DATA = {f'{lo}-{hi}': [s for s in SLOTS if lo<=s<=hi] for lo,hi in seg}
MAN = {f'{lo}-{hi}': [s for s in SLOTS if lo<=s<=hi] for lo,hi in [('09:00','09:25'),('09:30','09:55'),('10:00','11:25'),('11:30','13:25'),('13:30','14:55'),('15:00','15:30')]}
GROUPS = ['대형주','중형주','소형주']
Z['grp'] = Z.upSizeName.where(Z.upSizeName.isin(GROUPS), '미분류')
sel, ev = Z[Z.day<SPLIT], Z[Z.day>=SPLIT]
print('종목 수:', Z.groupby('grp').code.nunique().to_dict())
k_all = calibrate(sel, DATA)
k_grp = {g: calibrate(sel[sel.grp==g], DATA) for g in GROUPS}
k_grp['미분류'] = k_all
K = pd.DataFrame(k_grp).T[list(DATA)]; K.loc['전체'] = pd.Series(k_all)
print('\n## 규모군별 k_b (선택 구간)'); print(K.round(2).to_string())
def run(name, buckets, kmap):
    A = pd.concat([simulate(ev[ev.grp==g], buckets, kmap(g)).assign(grp=g) for g in ev.grp.unique()])
    base = ev.z_cc_next.abs().mean()
    r = dict(설정=name, 알림=len(A), 종목월=round(len(A)/len(ev)*20.5,2), 종가유지=round((A.keep>=1.5).mean(),2), 상승비=round(A.nxt.abs().mean()/base,2))
    for g in GROUPS:
        a=A[A.grp==g]; r[f'{g}_종목월']=round(len(a)/(ev.grp==g).sum()*20.5,2)
    return r, A
rows=[]; 
for name,b,km in [('수동 6구간·전체 k',MAN,lambda g: calibrate(sel,MAN)),('데이터 6구간·전체 k',DATA,lambda g:k_all),('데이터 6구간·규모군별 k',DATA,lambda g:k_grp[g])]:
    r,A=run(name,b,km); rows.append(r)
    if '규모군별' in name: AG=A
print('\n## 평가 구간 (2026-09-14~12-04)'); print(pd.DataFrame(rows).to_string(index=False))
print('\n## 규모군별 k_b 적용 시 시간대별')
print(AG.groupby('bucket').agg(알림=('keep','size'),종가유지=('keep',lambda x:(x>=1.5).mean()),상승비=('nxt',lambda x:x.abs().mean()/ev.z_cc_next.abs().mean())).reindex(list(DATA)).round(2).to_string())
json.dump({'close_basis':'KRX 정규장 15:30 종가','budget_per_direction':BUDGET,'buckets':{b:[s[0],s[-1]] for b,s in DATA.items()},
           'k_by_size_group':{g:{b:round(v,3) for b,v in k_grp[g].items()} for g in GROUPS},'k_all':{b:round(v,3) for b,v in k_all.items()},
           'fallback':'미분류 종목은 k_all'}, open('thresholds_v3.json','w'), ensure_ascii=False, indent=1)

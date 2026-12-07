import pandas as pd, numpy as np
Z = pd.read_parquet('z.parquet'); P = pd.read_csv('profile_latest.csv', dtype={'code':str})
K_ON, K_OFF = 3.0, 1.5
# 1) 프로파일 모양 (최신 120일, 종목 평균)
grp = lambda s: ('09:00 (갭+첫봉)' if s=='09:00' else '09:05-09:55' if s<'10:00' else '10:00-11:55' if s<'12:00' else '12:00-13:55' if s<'14:00' else '14:00-15:15' if s<'15:30' else '15:30 (마감동시호가)')
P['grp'] = P.slot.map(grp)
nb = P[P.code=='005930'].groupby('grp').size()
sh = P.groupby(['grp','code']).var_share.sum().unstack()
print('## 시간대별 분산 비중 (최근 120일, %)'); print((sh*100).round(1).assign(봉수=nb).to_string())
print('\n## 09:00 봉 분산 비중 = 갭 포함:', (P[P.slot=='09:00'].set_index('code').var_share*100).round(1).to_dict())
f_mid = P[P.slot.isin(['10:00','12:00','14:00'])].pivot(index='code', columns='slot', values='f').round(2)
print('\n## 누적 분산 비율 f(τ) vs 선형 시간 (10:00=13/77=0.17, 12:00=0.43, 14:00=0.69)'); print(f_mid.to_string())
# 2) 보정 진단: 슬롯 그룹별 robust std(z)와 |z|>=3 비율. 올바르면 그룹 간 평평해야 함
Z['grp'] = Z.slot.map(grp)
def rstd(x): x=x.dropna(); return 1.4826*np.median(np.abs(x-np.median(x)))
cal = Z.groupby(['method','grp']).z.agg(robust_std=rstd, p_abs_ge3=lambda x:(x.abs()>=3).mean()*100).round(2)
print('\n## 보정 진단 (평평할수록 좋음)'); print(cal.unstack(0).to_string())
# 3) 알림 시뮬레이션 (하루 방향별 최초 도달 1회)
res=[]
for m, g in Z.groupby('method'):
    for (c,d), x in g.groupby(['code','day']):
        x = x.reset_index(drop=True); zc = x.z.iloc[-1]
        for sgn in (1,-1):
            hit = x.index[(sgn*x.z) >= K_ON]
            if len(hit)==0: continue
            j = hit[0]
            res.append(dict(method=m, code=c, day=d, dir=sgn, slot=x.slot[j], z_close=sgn*zc,
                            close_alert=sgn*zc>=K_ON, close_keep=sgn*zc>=K_OFF))
R = pd.DataFrame(res); R['grp']=R.slot.map(grp)
months = Z.day.dt.to_period('M').nunique()
close_alerts = Z[(Z.method=='stock')&(Z.slot=='15:30')&(Z.z.abs()>=K_ON)]
print(f'\n## 알림 수 (10종목, {months}개월 근사, 하루 방향별 1회)')
print('종가만 판정:', len(close_alerts), '건 / 종목·월', round(len(close_alerts)/10/6,2))
for m,g in R.groupby('method'): print(f'장중({m}):', len(g), '건 / 종목·월', round(len(g)/10/6,2))
S = R[R.method=='stock']
print('\n## 장중 알림 첫 도달 시각과 종가까지 유지율 (stock 프로파일)')
print(S.groupby('grp').agg(n=('slot','size'), 종가에도_k_on이상=('close_alert','mean'), 종가에_k_off이상유지=('close_keep','mean'), z_close중앙=('z_close','median')).round(2).to_string())
print('\n## 종가 알림 중 장중에 먼저 잡힌 비율:', round(len(S[S.close_alert])/max(1,len(close_alerts)),2))
lead = S[S.close_alert].slot.map(lambda s: (pd.Timestamp('2000-01-01 15:30')-pd.Timestamp('2000-01-01 '+s)).seconds/60)
print('   종가 알림을 장중에 앞서 잡은 시간(분) 중앙값:', lead.median(), ' 분포:', lead.describe().round(0).to_dict())

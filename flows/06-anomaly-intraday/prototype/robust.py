import pandas as pd, numpy as np
exec(open('thresholds.py').read().split("# 종가 규칙의 알림률")[0])
u = pd.read_csv('kospi_min5_universe.csv', dtype=str)[['code','upSizeName']]
Z2 = Z.merge(u, on='code', how='left'); Z2['upSizeName'] = Z2.upSizeName.fillna('코스닥4')
rows = {}
def bud(df): return float(((df.z_close_cc>=3).mean()+(df.z_close_cc<=-3).mean())/2)
rows['전체·선택'] = calibrate(sel, bud(sel))
rows['전체·평가(재추정)'] = calibrate(ev, bud(sel))
for g in ['대형주','중형주','소형주']:
    s = Z2[(Z2.upSizeName==g)&(Z2.day<SPLIT)]; rows[f'{g}·선택 (n={s.code.nunique()})'] = calibrate(s, bud(sel))
print(pd.DataFrame(rows).round(2).T.to_string())

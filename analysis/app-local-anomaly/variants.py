import os, numpy as np, pandas as pd
p = pd.read_parquet(os.path.expanduser("~/bt/scored.parquet"))
full = pd.read_parquet(os.path.expanduser("~/bt/panel.parquet"))  # 창 계산은 2022 이전도 써야 해서 rule.py 결과 대신 다시 계산
# β=1 시장 조정 (앱이 지금 가진 정보만으로 가능: 종목 시장 지수 등락률)
p["e1"] = p.r - p.m
g = p.sort_values(["code", "date"]).groupby("code", sort=False)
p = p.sort_values(["code", "date"])
p["e1vol"] = g.e1.transform(lambda s: s.shift(1).rolling(19, min_periods=5).std(ddof=0))
p["b1_hit"] = (p.r.abs() >= 3) & (p.e1.abs() / p.e1vol >= 2.5)
# 데이터팀 흐름 5 와 비슷한 참고 규칙: β 조정, 60일 MAD 척도, k 3.5 (히스테리시스 없이 근사)
def mad(s):
    return s.shift(1).rolling(60, min_periods=40).apply(lambda x: 1.4826 * np.median(np.abs(x - np.median(x))), raw=True)
p["emad"] = g.e.transform(mad)
p["emed"] = g.e.transform(lambda s: s.shift(1).rolling(60, min_periods=40).median())
p["team_like"] = ((p.e - p.emed).abs() / p.emad >= 3.5)
tot = len(p)
for col, name in (("close_hit", "앱 종가 (지금)"), ("b1_hit", "앱 종가 + 지수 조정(β=1)"), ("adj_hit", "앱 종가 + 데이터팀 β 조정"), ("team_like", "참고: 데이터팀식 (β·MAD60·k3.5)")):
    h = p[col].fillna(False).astype(bool)
    per = h.groupby(p.code).sum() / (p.groupby("code").size() / 245)
    d = h.groupby(p.date).mean(); n = h.groupby(p.date).sum()
    print(f"{name:28s} 종목당 월 {per.median()/12:.2f}회(중앙) · 연 {per.mean():.1f}회 · 10%↑ 동시 발생일 {int((d>=0.1).sum())}일, 그날 비중 {n[d>=0.1].sum()/h.sum()*100:.0f}%")

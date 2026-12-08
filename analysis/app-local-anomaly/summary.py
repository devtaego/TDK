import os, pandas as pd, numpy as np
p = pd.read_parquet(os.path.expanduser("~/bt/scored.parquet"))
days = p.date.nunique(); years = days / 245
print(f"기간 {p.date.min().date()} ~ {p.date.max().date()} · 거래일 {days} (약 {years:.1f}년) · 종목 {p.code.nunique()}")
for col, name in (("close_hit", "종가 판정"), ("intra_hit", "장중 판정"), ("adj_hit", "시장 조정 종가")):
    per = p.groupby("code")[col].sum() / (p.groupby("code").size() / 245)
    tot = p[col].sum()
    print(f"\n[{name}] 전체 {tot:,}건 · 종목당 연 {per.mean():.1f}회 (중앙 {per.median():.1f}, 상위10% {per.quantile(.9):.1f})"
          f" · 종목-일 비율 {p[col].astype(bool).mean()*100:.2f}%")
    for mk, lab in (("001", "코스피"), ("101", "코스닥")):
        q = p[p.market == mk]; pr = q.groupby("code")[col].sum() / (q.groupby("code").size() / 245)
        print(f"   {lab}: 종목당 연 {pr.mean():.1f}회 (중앙 {pr.median():.1f})")
    d = p.groupby("date").agg(share=(col, lambda s: s.astype(bool).mean()), m=("m", "median"), n=(col, "sum"))
    big = d[d.share >= 0.10]
    print(f"   종목 10% 이상이 함께 울린 날 {len(big)}일 · 그날 알림이 전체의 {big.n.sum()/tot*100:.0f}%")
    for thr in (2.0,):
        dm = p.assign(mm=p.m.abs()).groupby("date").agg(share=(col, lambda s: s.astype(bool).mean()), mm=("mm", "median"))
        print(f"   시장 |등락| ≥ {thr}% 인 날({(dm.mm>=thr).sum()}일) 평균 {dm[dm.mm>=thr].share.mean()*100:.1f}% 종목이 울림 · 그 밖의 날 {dm[dm.mm<thr].share.mean()*100:.1f}%")
    top = d.sort_values("share", ascending=False).head(5)
    print("   가장 많이 울린 날:", "; ".join(f"{i.date()} {r.share*100:.0f}% (시장 {r.m:+.1f}%)" for i, r in top.iterrows()))
# 보유 10종목 사용자 기준
for col, name in (("close_hit", "종가"), ("intra_hit", "장중"), ("adj_hit", "시장 조정 종가")):
    rate = p[col].sum() / len(p)  # 종목-일당 알림 수
    print(f"보유 10종목이면 {name} 알림 하루 평균 {rate*10:.2f}건, 한 주 {rate*10*5:.1f}건")
# 최근 1년
q = p[p.date >= p.date.max() - pd.Timedelta(days=365)]
print("\n최근 1년:", {c: round(q.groupby('code')[c].sum().mean(), 1) for c in ("close_hit", "intra_hit", "adj_hit")}, "(종목당 연 횟수)")
# 3% 최소 조건이 막는 비율, z 만으로는?
z_only = ((p.r.abs() / p.vol) >= 2.5).mean() * 100
print(f"z ≥ 2.5 만 보면 종목-일 {z_only:.2f}% · 3% 조건까지 {p.close_hit.mean()*100:.2f}%  (정규분포면 1.24%)")

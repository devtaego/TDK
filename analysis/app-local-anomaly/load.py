# 일봉(고가·저가 포함)을 한 파일로 모은다. 결과: ~/bt/panel.parquet
import glob, os, pandas as pd, pyarrow.parquet as pq
root = os.path.expanduser("~/mnt/analysis-data/parquet/prices")
flags = pd.read_parquet(f"{root}/daily_clean.parquet", columns=["code", "etf_etn", "spac", "fund"])
bad = set(flags.groupby("code")[["etf_etn", "spac", "fund"]].any().any(axis=1).loc[lambda s: s].index)
sl = pd.read_csv(f"{root}/stock_list_full_kiwoom.csv", dtype=str, encoding="utf-8-sig")
mk = dict(zip(sl.code, sl.marketName))
out = []
for f in glob.glob(f"{root}/hist_daily/*.parquet"):
    c = os.path.basename(f)[:6]
    if c in bad or mk.get(c) not in ("거래소", "코스닥"):
        continue
    d = pq.read_table(f, columns=["date", "high", "low", "close", "volume"]).to_pandas()
    d = d[d.date >= "2021-06-01"].drop_duplicates("date").sort_values("date")
    d["code"] = c
    d["market"] = "001" if mk[c] == "거래소" else "101"
    out.append(d)
p = pd.concat(out, ignore_index=True)
p.to_parquet(os.path.expanduser("~/bt/panel.parquet"), index=False)
print(len(p), p.code.nunique(), p.date.min(), p.date.max(), "excluded", len(bad))

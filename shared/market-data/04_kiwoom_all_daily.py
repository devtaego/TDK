# -*- coding: utf-8 -*-
"""
키움 REST API로 코스피+코스닥 전 종목 일봉 수집 (ka10099 종목리스트 -> ka10081 일봉)
- 종목별 CSV: data\\raw\\daily\\<코드>.csv  (이미 있으면 건너뜀 -> 중단 후 재실행 가능)
- 실패 목록: data\\raw\\daily_failed.csv
- 합본: data\\raw\\all_daily_kiwoom.parquet (끝나면 생성)
실행 전: pip install requests pandas pyarrow
키: 환경변수 KIWOOM_APPKEY / KIWOOM_SECRETKEY, 없으면 실행 중 입력창
기간: KIWOOM_START(기본 20240101), KIWOOM_END(기본 오늘), KIWOOM_MARKETS(기본 0,10)
"""
import os, time, getpass
from pathlib import Path
import requests
import pandas as pd

BASE = os.environ.get("KIWOOM_BASE", "https://api.kiwoom.com")
START = os.environ.get("KIWOOM_START", "20240101")
END = os.environ.get("KIWOOM_END", pd.Timestamp.today().strftime("%Y%m%d"))
MARKETS = os.environ.get("KIWOOM_MARKETS", "0,10").split(",")  # 0=코스피, 10=코스닥
ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
DAILY = RAW / "daily"
DAILY.mkdir(parents=True, exist_ok=True)
DELAY = float(os.environ.get("KIWOOM_DELAY", "0.35"))  # 요청 간격(초), 제한에 걸리면 늘리기


def to_num(x):
    if x is None or str(x).strip() == "":
        return None
    return abs(float(str(x).replace(",", "").replace("+", "").replace("-", "")))


def post(tok, api_id, path, body, cont=None, nxt=None, retries=4):
    h = {"Content-Type": "application/json;charset=UTF-8",
         "authorization": f"Bearer {tok}", "api-id": api_id}
    if cont == "Y":
        h["cont-yn"], h["next-key"] = "Y", nxt
    for i in range(retries):
        r = requests.post(f"{BASE}{path}", json=body, headers=h, timeout=30)
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2 ** i)
            continue
        r.raise_for_status()
        j = r.json()
        if str(j.get("return_code", "0")) not in ("0", "None"):
            # 요청 제한 메시지면 잠깐 쉬고 재시도
            if "제한" in str(j.get("return_msg", "")) and i < retries - 1:
                time.sleep(2 ** i)
                continue
            raise RuntimeError(j)
        return j, r.headers.get("cont-yn"), r.headers.get("next-key")
    raise RuntimeError("재시도 초과")


def get_token(appkey, secret):
    r = requests.post(f"{BASE}/oauth2/token",
                      json={"grant_type": "client_credentials", "appkey": appkey, "secretkey": secret},
                      headers={"Content-Type": "application/json;charset=UTF-8"}, timeout=30)
    r.raise_for_status()
    j = r.json()
    if "token" not in j:
        raise RuntimeError(f"토큰 발급 실패: {j}")
    return j["token"]


def list_stocks(tok):
    """ka10099: 시장별 종목 목록. 응답 리스트 안의 code 필드를 사용."""
    out = []
    for m in MARKETS:
        j, _, _ = post(tok, "ka10099", "/api/dostk/stkinfo", {"mrkt_tp": m})
        lst = next((v for v in j.values() if isinstance(v, list)), [])
        for row in lst:
            code = str(row.get("code", "")).strip()
            if code:
                out.append({"code": code, "name": row.get("name", ""), "market_code": m})
        print(f"시장 {m}: {len(lst)}종목")
        time.sleep(DELAY)
    df = pd.DataFrame(out).drop_duplicates("code")
    df.to_csv(RAW / "stock_list_kiwoom.csv", index=False, encoding="utf-8-sig")
    return df


def daily_one(tok, code):
    """ka10081: 기준일부터 과거로 연속조회, START보다 과거가 나오면 멈춤."""
    rows, cont, nxt = [], None, None
    while True:
        j, cont, nxt = post(tok, "ka10081", "/api/dostk/chart",
                            {"stk_cd": code, "base_dt": END, "upd_stkpc_tp": "1"}, cont, nxt)
        lst = next((v for v in j.values() if isinstance(v, list)), [])
        rows.extend(lst)
        if cont != "Y" or not lst:
            break
        if min(r["dt"] for r in lst) <= START:
            break
        time.sleep(DELAY)
    if not rows:
        return None
    df = pd.DataFrame(rows)
    out = pd.DataFrame({
        "code": code,
        "date": pd.to_datetime(df["dt"], format="%Y%m%d"),
        "open": df["open_pric"].map(to_num),
        "high": df["high_pric"].map(to_num),
        "low": df["low_pric"].map(to_num),
        "close": df["cur_prc"].map(to_num),
        "volume": df["trde_qty"].map(to_num),
        "amount_mil": df["trde_prica"].map(to_num) if "trde_prica" in df else None,  # 백만원 단위
    })
    out = out[(out["date"] >= pd.to_datetime(START)) & (out["date"] <= pd.to_datetime(END))]
    return out.sort_values("date").reset_index(drop=True)


def main():
    appkey = os.environ.get("KIWOOM_APPKEY") or getpass.getpass("KIWOOM_APPKEY 입력: ")
    secret = os.environ.get("KIWOOM_SECRETKEY") or getpass.getpass("KIWOOM_SECRETKEY 입력: ")
    tok = get_token(appkey, secret)
    print("토큰 발급 OK")

    stocks = list_stocks(tok)
    print(f"전체 대상: {len(stocks)}종목 (기간 {START}~{END})")

    failed = []
    for i, row in enumerate(stocks.itertuples(index=False), 1):
        f = DAILY / f"{row.code}.csv"
        if f.exists():
            continue  # 이미 받은 종목은 건너뜀 (재실행 시 이어받기)
        try:
            df = daily_one(tok, row.code)
            if df is None or df.empty:
                failed.append((row.code, row.name, "빈 응답"))
            else:
                df.to_csv(f, index=False, encoding="utf-8-sig")
        except Exception as e:
            failed.append((row.code, row.name, str(e)[:200]))
        if i % 100 == 0:
            print(f"진행 {i}/{len(stocks)}, 실패 {len(failed)}")
        time.sleep(DELAY)

    if failed:
        pd.DataFrame(failed, columns=["code", "name", "error"]).to_csv(
            RAW / "daily_failed.csv", index=False, encoding="utf-8-sig")
        print(f"실패 {len(failed)}건 -> daily_failed.csv (재실행하면 실패분만 다시 시도)")

    files = list(DAILY.glob("*.csv"))
    if files:
        all_df = pd.concat((pd.read_csv(p, parse_dates=["date"]) for p in files), ignore_index=True)
        all_df.to_parquet(RAW / "all_daily_kiwoom.parquet", index=False)
        print(f"합본 {len(all_df):,}행, {all_df['code'].nunique()}종목 -> all_daily_kiwoom.parquet")


if __name__ == "__main__":
    main()

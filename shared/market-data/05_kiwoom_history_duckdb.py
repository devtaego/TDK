# -*- coding: utf-8 -*-
"""
키움 REST API로 과거 일봉·5분봉을 받아 DuckDB에 적재한다.
- 일봉: ka10081 (수정주가) -> AIR_DATA_ROOT/hist_daily/<코드>.parquet
- 5분봉: ka10080 (tic_scope=5, 수정주가) -> AIR_DATA_ROOT/hist_min5/<venue>/<코드>.parquet
  AIR_DATA_ROOT 는 받은 analysis-data/parquet/prices 다. 11(증분 갱신)·10(클린)·흐름 5·6 이 같은 폴더를 읽는다.
  AIR_DATA_ROOT 가 없으면 옛 배치(shared/data/raw)를 쓴다 (09·10·11 과 같은 규칙).
- **원천은 parquet 이다** (2026-12-07 결정). DuckDB 적재는 선택이다:
  KIWOOM_STAGE=load 이거나 KIWOOM_DUCKDB=1 일 때만 AIR_DUCKDB_ROOT/market.duckdb 의 daily_prices (INSERT OR REPLACE),
  min5_bars (**종목 단위 교체**: 폴더에 파일이 있는 (종목, venue) 의 봉만 지우고 다시 넣는다) 에 넣는다.
  운영 경로(11·10·흐름 5·6)와 점검(06)은 DuckDB 를 읽지 않는다.
- 이미 받은 종목 파일은 건너뜀 (중단 후 재실행하면 이어받기)
- 실패 목록: AIR_DATA_ROOT/hist_failed.csv (단계별로 갱신)

실행 전: pip install requests pandas pyarrow duckdb
키: 프로젝트 루트의 .env 파일 또는 환경변수 KIWOOM_APPKEY / KIWOOM_SECRETKEY (둘 다 없으면 입력창, 값은 출력하지 않음)
  ※ 키움 REST는 아이디/비밀번호가 아니라 앱키/시크릿키로 토큰을 받는다.

환경변수
- KIWOOM_STAGE   : all(기본) / daily / min5 / load (load = parquet → DuckDB 적재만)
- KIWOOM_DUCKDB  : 1 이면 all 단계 끝에 DuckDB 에도 적재 (기본 0 = 적재 안 함)
- KIWOOM_YEARS   : 과거 기간(년), 기본 5
- KIWOOM_START   : 시작일 YYYYMMDD 직접 지정 (지정하면 KIWOOM_YEARS 무시; 수정주가 점검용으로 2018-04-01 등)
- KIWOOM_END     : 기준일 YYYYMMDD. 기본은 16시 이전이면 전일, 이후면 오늘
- KIWOOM_CODES   : 테스트용 종목코드 쉼표 구분 (예: 005930). 지정하면 종목목록 조회를 건너뜀
- KIWOOM_MARKETS : 0=코스피, 10=코스닥 (기본 0,10). 일봉 대상
- KIWOOM_MIN5_MARKETS : 5분봉 대상 시장 (기본 0=코스피만)
- KIWOOM_MIN5_VENUES : 5분봉 거래소 구분 (기본 NONE = 접두어 없이 요청). KRX: 접두어는 시각 없는 행만 와서 사용 불가.
  session_code는 KRX 시간표로 시각 도출 (continuous, opening_auction, closing_auction, after_market 등, 2026-09-14 전후 구분)
- KIWOOM_DELAY   : 요청 간격(초), 기본 0.35
- KIWOOM_LIMIT   : 앞쪽 N종목만 (0이면 전부)

동작 메모
- 09:00 이전 실행이면 09:00:05까지 기다린 뒤 시작한다.
- 삼성전자(005930) 일봉에 대해 2018-05-04 액면분할 전후 종가 비를 점검해 수정주가 여부를 출력한다.
  (비 약 1 = 수정 연속, 약 50 = 미수정 가능성)
- 종목별 요청 수·소요 시간·페이지당 행 수를 출력하고, 마지막에 요약한다.
- 분봉 거래대금 필드가 없으면 close*volume/1e6(백만원)으로 추정하고 amount_is_estimated=True.
"""
import os
import time
import getpass
import datetime as dt
from pathlib import Path

import requests
import numpy as np
import pandas as pd
from air_paths import duckdb_path


def load_env_file():
    """프로젝트 루트의 .env(KEY=VALUE)를 읽어 환경변수에 넣는다. 이미 설정된 환경변수는 덮어쓰지 않는다."""
    # shared/.env 또는 이 폴더(shared/market-data/.env). 키움 키는 지금 이 폴더에 있다 (2026-12-09)
    here = Path(__file__).resolve().parent
    p = next((q for q in (here.parent / ".env", here / ".env") if q.exists()), here.parent / ".env")
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env_file()

KST = dt.timezone(dt.timedelta(hours=9))
BASE = os.environ.get("KIWOOM_BASE", "https://api.kiwoom.com")
STAGE = os.environ.get("KIWOOM_STAGE", "all")
YEARS = int(os.environ.get("KIWOOM_YEARS", "5"))
MARKETS = os.environ.get("KIWOOM_MARKETS", "0,10").split(",")
MIN5_MARKETS = os.environ.get("KIWOOM_MIN5_MARKETS", "0").split(",")  # 5분봉은 기본 코스피만
MIN5_VENUES = [v.strip() for v in os.environ.get("KIWOOM_MIN5_VENUES", "NONE").split(",") if v.strip()]  # KRX/NXT/SOR
DELAY = float(os.environ.get("KIWOOM_DELAY", "0.35"))
LIMIT = int(os.environ.get("KIWOOM_LIMIT", "0"))
CODES = [c.strip() for c in os.environ.get("KIWOOM_CODES", "").split(",") if c.strip()]

ROOT = Path(__file__).resolve().parent.parent


def data_root(default_subpath="data/raw"):
    """시세 데이터 폴더. AIR_DATA_ROOT 가 있으면 그것을 쓰고, 없으면 옛 배치를 쓴다 (09·10·11 과 같다)."""
    root = os.environ.get("AIR_DATA_ROOT")
    if root:
        return Path(os.path.expanduser(root)).resolve()
    return (Path(__file__).resolve().parent.parent / default_subpath).resolve()


RAW = data_root()
DAILY_DIR = RAW / "hist_daily"
MIN5_DIR = RAW / "hist_min5"
for d in (DAILY_DIR, MIN5_DIR):
    d.mkdir(parents=True, exist_ok=True)

REQ = {"n": 0, "sec": 0.0}          # 실제 HTTP 요청 수와 요청 대기 시간
PAGE_ROWS = {"daily": [], "min5": []}  # 페이지당 행 수
STATS = []                           # 종목별 요청 수·시간
_printed = set()


def now_kst():
    return dt.datetime.now(KST)


def default_end():
    n = now_kst()
    d = n.date() if n.hour >= 16 else n.date() - dt.timedelta(days=1)
    return d.strftime("%Y%m%d")


def wait_for_open():
    n = now_kst()
    open_t = n.replace(hour=9, minute=0, second=5, microsecond=0)
    if n < open_t:
        secs = (open_t - n).total_seconds()
        print(f"09:00 이전입니다. {secs / 60:.1f}분 기다린 뒤 시작합니다.")
        time.sleep(secs)


def to_num(x):
    if x is None or str(x).strip() == "":
        return None
    return abs(float(str(x).replace(",", "").replace("+", "").replace("-", "")))


def _rows(j):
    return next((v for v in j.values() if isinstance(v, list)), [])


def _print_keys_once(tag, lst):
    if lst and tag not in _printed:
        _printed.add(tag)
        print(f"[{tag}] 응답 필드: {list(lst[0].keys())}")
        if lst and not isinstance(lst[0], dict):
            raise RuntimeError(f"[{tag}] 행이 객체가 아니라 리스트로 옵니다. 필드 순서 매핑이 필요합니다.")


def post(tok, api_id, path, body, cont=None, nxt=None, retries=4):
    h = {"Content-Type": "application/json;charset=UTF-8",
         "authorization": f"Bearer {tok}", "api-id": api_id}
    if cont == "Y":
        h["cont-yn"], h["next-key"] = "Y", nxt
    for i in range(retries):
        t0 = time.time()
        REQ["n"] += 1
        r = requests.post(f"{BASE}{path}", json=body, headers=h, timeout=30)
        REQ["sec"] += time.time() - t0
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2 ** i)
            continue
        r.raise_for_status()
        j = r.json()
        if str(j.get("return_code", "0")) not in ("0", "None"):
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
        raise RuntimeError("토큰 발급 실패 (응답 내용은 보안상 출력하지 않음)")
    return j["token"]


def list_stocks(tok):
    out = []
    for m in MARKETS:
        j, _, _ = post(tok, "ka10099", "/api/dostk/stkinfo", {"mrkt_tp": m})
        lst = _rows(j)
        for row in lst:
            code = str(row.get("code", "")).strip()
            if code:
                out.append({"code": code, "name": row.get("name", ""), "market_code": m})
        print(f"시장 {m}: {len(lst)}종목")
        time.sleep(DELAY)
    df = pd.DataFrame(out).drop_duplicates("code").reset_index(drop=True)
    df.to_csv(RAW / "stock_list_hist.csv", index=False, encoding="utf-8-sig")
    return df


def daily_hist(tok, code, start, end):
    rows, cont, nxt = [], None, None
    while True:
        j, cont, nxt = post(tok, "ka10081", "/api/dostk/chart",
                            {"stk_cd": code, "base_dt": end, "upd_stkpc_tp": "1"}, cont, nxt)
        lst = _rows(j)
        _print_keys_once("daily", lst)
        PAGE_ROWS["daily"].append(len(lst))
        rows.extend(lst)
        if cont != "Y" or not lst:
            break
        if min(str(r["dt"]) for r in lst) <= start:
            break
        time.sleep(DELAY)
    if not rows:
        return None
    df = pd.DataFrame(rows)
    close = df["cur_prc"].map(to_num)
    volume = df["trde_qty"].map(to_num)
    if "trde_prica" in df.columns:
        amount, est = df["trde_prica"].map(to_num), False
    else:
        amount, est = close * volume / 1e6, True
    out = pd.DataFrame({
        "code": code,
        "date": pd.to_datetime(df["dt"].astype(str), format="%Y%m%d"),
        "open": df["open_pric"].map(to_num),
        "high": df["high_pric"].map(to_num),
        "low": df["low_pric"].map(to_num),
        "close": close,
        "volume": volume,
        "amount_mil": amount,
        "amount_is_estimated": est,
    })
    out = out[(out["date"] >= pd.to_datetime(start)) & (out["date"] <= pd.to_datetime(end))]
    return out.drop_duplicates("date").sort_values("date").reset_index(drop=True)


# KRX 세션 시간표 (거래소 공식 페이지 + 2차 자료로 교차 확인 후 반영)
#  - 공식: 장전 시간외 종가 08:30~08:40, 정규장 거래 09:00~15:30, 장후 시간외 종가 15:40~16:00, 애프터마켓 16:00~20:00
#  - 2차: 개장 동시호가 08:30~09:00, 마감 동시호가 15:20~15:30
#  - 2026-09-14 애프터마켓 시행 전에는 16:00~18:00이 시간외단일가였음
# 봉 라벨(ts)은 봉 시작 시각으로 해석: 체결이 정각 이후에 일어나므로 09:00·15:30 라벨 봉에 동시호가 체결이 몰림.
AFTER_MARKET_START = pd.Timestamp("2026-09-14")


def session_codes(ts, venue):
    """ts = 봉 시작 시각(키움 라벨). KRX 시간표 기준, 2026-09-14 애프터마켓 전후 구분."""
    if venue not in ("KRX", "NONE"):
        return pd.Series("unmapped", index=ts.index)  # NXT 등은 시간표 미확정
    hm = ts.dt.hour * 100 + ts.dt.minute
    after = ts >= AFTER_MARKET_START
    conds = [
        (hm >= 800) & (hm < 830),
        (hm >= 830) & (hm < 840),
        (hm >= 840) & (hm < 905),      # 09:00 봉에 개장 동시호가 체결
        (hm >= 905) & (hm < 1520),
        (hm >= 1520) & (hm < 1535),    # 15:30 봉에 마감 동시호가 체결
        (hm >= 1535) & (hm < 1540),
        (hm >= 1540) & (hm < 1600),
        (hm >= 1600) & (hm < 2000) & after,
        (hm >= 1600) & (hm < 1800) & ~after,
        (hm >= 1800) & (hm < 2000) & ~after,
    ]
    names = ["pre_block", "pre_close_auction", "opening_auction", "continuous", "closing_auction",
             "post_close_gap", "post_close", "after_market", "post_single_price", "other"]
    return pd.Series(np.select(conds, names, default="other"), index=ts.index)


def label_check(df):
    """봉 라벨 방향 확인: 하루 거래량 최대 봉이 마감 동시호가(15:20 시작)에 있으면 시작 시각 라벨."""
    d = df.copy()
    d["d"] = d["ts"].dt.date
    top = d.loc[d.groupby("d")["volume"].idxmax()].tail(3)
    print("라벨 점검 (거래량 최대 봉, 최근 3거래일):")
    for _, r in top.iterrows():
        print(f"  {r['d']} {r['ts']:%H:%M} 봉, 거래량 {r['volume']:,.0f}, 세션 {r['session_code']}")


def min5_hist(tok, code, start, end, venue="KRX"):
    rows, cont, nxt = [], None, None
    while True:
        j, cont, nxt = post(tok, "ka10080", "/api/dostk/chart",
                            {"stk_cd": code if venue == "NONE" else f"{venue}:{code}", "tic_scope": "5", "upd_stkpc_tp": "1", "base_dt": end},
                            cont, nxt)
        lst = _rows(j)
        _print_keys_once("min5", lst)
        PAGE_ROWS["min5"].append(len(lst))
        rows.extend(lst)
        if cont != "Y" or not lst:
            break
        if min(str(r["cntr_tm"])[:8] for r in lst) <= start:
            break
        time.sleep(DELAY)
    if not rows:
        return None
    df = pd.DataFrame(rows)
    print(f"[min5 {venue} {code}] 응답 행 {len(rows)}, 최신 {rows[0].get('cntr_tm')}, 최초 {rows[-1].get('cntr_tm')}")
    ts = pd.to_datetime(df["cntr_tm"].astype(str).str[:14], format="%Y%m%d%H%M%S")
    close = df["cur_prc"].map(to_num)
    volume = df["trde_qty"].map(to_num)
    if "trde_prica" in df.columns:
        amount, est = df["trde_prica"].map(to_num), False
    else:
        amount, est = close * volume / 1e6, True
    out = pd.DataFrame({
        "code": code, "ts": ts,
        "open": df["open_pric"].map(to_num),
        "high": df["high_pric"].map(to_num),
        "low": df["low_pric"].map(to_num),
        "close": close, "volume": volume,
        "amount_mil": amount, "amount_is_estimated": est,
    })
    out["venue_code"] = "KRX" if venue == "NONE" else venue  # 접두어 없는 응답 = KRX (2026-12-04 거래량 일치)
    out["bar_end"] = (ts + pd.Timedelta(minutes=5)).values
    out["turnover_method"] = "estimated" if est else "reported"
    out["price_basis"] = "adjusted"  # upd_stkpc_tp=1
    out["session_code"] = session_codes(ts, venue).values
    s = pd.to_datetime(start)
    e = pd.to_datetime(end) + pd.Timedelta(days=1)
    out = out[(out["ts"] >= s) & (out["ts"] < e)]
    return out.drop_duplicates("ts").sort_values("ts").reset_index(drop=True)


def check_split(df):
    """삼성전자 2018-05-04 액면분할 전후 종가 비로 수정주가 여부를 본다."""
    s = df.set_index("date")["close"]
    pre = s[s.index < "2018-05-04"]
    post = s[s.index >= "2018-05-04"]
    if pre.empty or post.empty:
        print("분할 점검: 2018년 전후 데이터가 없습니다. KIWOOM_START=20180401로 다시 받으세요.")
        return
    ratio = pre.iloc[-1] / post.iloc[0]
    if 0.8 < ratio < 1.25:
        verdict = "수정주가로 보임 (연속)"
    elif 30 < ratio < 70:
        verdict = "미수정으로 보임 (약 50배 차이)"
    else:
        verdict = "판정 보류 (직접 확인 필요)"
    print(f"분할 점검 005930: 분할 직전 종가 {pre.iloc[-1]:,.0f} / 직후 종가 {post.iloc[0]:,.0f} "
          f"= {ratio:.2f} -> {verdict}")


def save_failures(kind, new_rows):
    path = RAW / "hist_failed.csv"
    cols = ["kind", "code", "name", "error"]
    old = pd.read_csv(path, dtype=str) if path.exists() else pd.DataFrame(columns=cols)
    old = old[old["kind"] != kind]
    new = pd.DataFrame(new_rows, columns=["code", "name", "error"])
    new.insert(0, "kind", kind)
    pd.concat([old, new], ignore_index=True).to_csv(path, index=False, encoding="utf-8-sig")
    print(f"[{kind}] 실패 {len(new_rows)}건 -> hist_failed.csv")


def load_duckdb():
    """선택 단계: parquet → market.duckdb. 원천은 parquet 이고 운영 경로는 DuckDB 를 읽지 않는다."""
    import duckdb
    DB_PATH = duckdb_path("market.duckdb")
    con = duckdb.connect(str(DB_PATH))
    con.execute("""
        CREATE TABLE IF NOT EXISTS daily_prices (
            code VARCHAR, date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE,
            volume DOUBLE, amount_mil DOUBLE, amount_is_estimated BOOLEAN,
            PRIMARY KEY (code, date))""")
    cols = [r[0] for r in con.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'min5_bars'").fetchall()]
    if cols and ("bar_end" not in cols or "turnover_method" not in cols):
        n_old = con.execute("SELECT count(*) FROM min5_bars").fetchone()[0]
        if n_old:
            con.close()
            raise SystemExit(f"min5_bars 가 이전 스키마인데 {n_old:,}행이 있습니다. 지우지 않고 멈춥니다.\n"
                             f"필요하면 {DB_PATH} 를 백업한 뒤 직접 정리하세요.")
        print("min5_bars: 이전 스키마(빈 테이블) -> 새 스키마로 재생성")
        con.execute("DROP TABLE min5_bars")
    con.execute("""
        CREATE TABLE IF NOT EXISTS min5_bars (
            code VARCHAR, venue_code VARCHAR, session_code VARCHAR, ts TIMESTAMP, bar_end TIMESTAMP,
            open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE,
            volume DOUBLE, amount_mil DOUBLE, amount_is_estimated BOOLEAN,
            turnover_method VARCHAR, price_basis VARCHAR,
            PRIMARY KEY (code, venue_code, ts))""")
    if any(DAILY_DIR.glob("*.parquet")):
        g = (DAILY_DIR / "*.parquet").as_posix()
        con.execute(f"""
            INSERT OR REPLACE INTO daily_prices
            SELECT code, CAST(date AS DATE), open, high, low, close, volume, amount_mil, amount_is_estimated
            FROM read_parquet('{g}')""")
    if any(MIN5_DIR.glob("*/*.parquet")):
        g = (MIN5_DIR / "*" / "*.parquet").as_posix()
        # 종목 단위 교체: 파일이 있는 (종목, venue) 의 봉만 지우고 다시 넣는다.
        # 테이블 전체를 비우지 않는다 — 일부 종목만 받은 상태에서 적재해도 나머지 종목의 봉은 남는다.
        con.execute("BEGIN TRANSACTION")
        con.execute(f"""
            CREATE TEMP TABLE new_min5 AS
            SELECT code, CASE WHEN venue_code = 'NONE' THEN 'KRX' ELSE venue_code END AS venue_code,
                   session_code, CAST(ts AS TIMESTAMP) AS ts, CAST(bar_end AS TIMESTAMP) AS bar_end, open, high, low, close,
                   volume, amount_mil, amount_is_estimated, turnover_method, price_basis
            FROM read_parquet('{g}', union_by_name=true)""")
        replaced = con.execute("""
            DELETE FROM min5_bars m USING (SELECT DISTINCT code, venue_code FROM new_min5) k
            WHERE m.code = k.code AND m.venue_code = k.venue_code""").fetchone()[0]
        con.execute("INSERT INTO min5_bars SELECT * FROM new_min5")
        n_codes = con.execute("SELECT count(DISTINCT code) FROM new_min5").fetchone()[0]
        con.execute("DROP TABLE new_min5")
        con.execute("COMMIT")
        print(f"min5_bars: {n_codes}종목 교체 (기존 봉 {replaced:,}행 삭제 후 파일 내용으로 다시 넣음)")
    print("daily_prices:", con.execute(
        "SELECT count(DISTINCT code), count(*), min(date), max(date) FROM daily_prices").fetchone())
    print("min5_bars:", con.execute(
        "SELECT count(DISTINCT code), count(*), min(ts), max(ts) FROM min5_bars").fetchone())
    con.close()
    print(f"DB 적재 완료 -> {DB_PATH}")


def print_summary():
    if not STATS:
        return
    total_req = sum(s["req"] for s in STATS)
    total_sec = sum(s["sec"] for s in STATS)
    print("\n=== 요약 ===")
    print(f"종목 {len(STATS)}개, HTTP 요청 {total_req}회, 소요 {total_sec:.0f}초 "
          f"(요청당 평균 {total_sec / max(total_req, 1):.2f}초)")
    per = total_req / len(STATS)
    print(f"종목당 평균 요청 {per:.1f}회, 종목당 평균 {total_sec / len(STATS):.1f}초")
    for k in ("daily", "min5"):
        v = PAGE_ROWS[k]
        if v:
            print(f"[{k}] 페이지 {len(v)}회, 페이지당 평균 {sum(v) / len(v):.0f}행, 최대 {max(v)}행")


def main():
    end = os.environ.get("KIWOOM_END") or default_end()
    start = os.environ.get("KIWOOM_START") or (
        dt.datetime.strptime(end, "%Y%m%d").date()
        - dt.timedelta(days=round(365.25 * YEARS))).strftime("%Y%m%d")
    print(f"단계={STAGE}, 기간 {start}~{end}, 종목 지정={CODES or '전체'}, 제한={LIMIT or '없음'}")

    if STAGE == "load":
        load_duckdb()
        return

    appkey = os.environ.get("KIWOOM_APPKEY") or getpass.getpass("KIWOOM_APPKEY 입력: ")
    secret = os.environ.get("KIWOOM_SECRETKEY") or getpass.getpass("KIWOOM_SECRETKEY 입력: ")
    tok = get_token(appkey, secret)
    print("토큰 발급 OK")

    if CODES:
        stocks = pd.DataFrame({"code": CODES, "name": [""] * len(CODES)})
    else:
        stocks = list_stocks(tok)
    if LIMIT:
        stocks = stocks.head(LIMIT)
    print(f"대상: {len(stocks)}종목")

    fail_daily, fail_min5 = [], []
    t_all = time.time()
    for i, row in enumerate(stocks.itertuples(index=False), 1):
        code, name = row.code, row.name
        t0, n0 = time.time(), REQ["n"]
        info = {"code": code}
        if STAGE in ("all", "daily"):
            f = DAILY_DIR / f"{code}.parquet"
            if not f.exists():
                try:
                    df = daily_hist(tok, code, start, end)
                    if df is None or df.empty:
                        fail_daily.append((code, name, "빈 응답"))
                    else:
                        df.to_parquet(f, index=False)
                        info["daily_rows"] = len(df)
                        if code == "005930":
                            check_split(df)
                except Exception as e:
                    fail_daily.append((code, name, str(e)[:200]))
                time.sleep(DELAY)
        mkt = str(getattr(row, "market_code", "") or "")
        in_min5 = (not mkt) or (mkt in MIN5_MARKETS)
        if STAGE in ("all", "min5") and in_min5:
            for venue in MIN5_VENUES:
                vdir = MIN5_DIR / venue
                vdir.mkdir(parents=True, exist_ok=True)
                f = vdir / f"{code}.parquet"
                if f.exists():
                    continue
                try:
                    df = min5_hist(tok, code, start, end, venue)
                    if df is None or df.empty:
                        fail_min5.append((code, name, f"{venue} 빈 응답"))
                    else:
                        df.to_parquet(f, index=False)
                        info["min5_rows"] = info.get("min5_rows", 0) + len(df)
                        if code == "005930" and venue in ("KRX", "NONE"):
                            label_check(df)
                except Exception as e:
                    fail_min5.append((code, name, f"{venue} {str(e)[:180]}"))
                time.sleep(DELAY)
        info["req"] = REQ["n"] - n0
        info["sec"] = round(time.time() - t0, 1)
        STATS.append(info)
        print(f"[{i}/{len(stocks)}] {code} {name} | 일봉 {info.get('daily_rows', '-')}행 "
              f"| 5분봉 {info.get('min5_rows', '-')}행 | 요청 {info['req']}회 | {info['sec']}s")
        if i % 100 == 0:
            print(f"진행 {i}/{len(stocks)}, 경과 {(time.time() - t_all) / 60:.1f}분")

    if STAGE in ("all", "daily"):
        save_failures("daily", fail_daily)
    if STAGE in ("all", "min5"):
        save_failures("min5", fail_min5)
    print_summary()
    if STAGE == "all":
        if os.environ.get("KIWOOM_DUCKDB") == "1":
            load_duckdb()
        else:
            print("DuckDB 적재 생략 (원천은 parquet. 필요하면 KIWOOM_DUCKDB=1 또는 KIWOOM_STAGE=load)")


if __name__ == "__main__":
    main()

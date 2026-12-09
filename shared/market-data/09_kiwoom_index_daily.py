# -*- coding: utf-8 -*-
"""
키움 ka20006(업종일봉조회)으로 지수 일봉을 받아 AIR_DATA_ROOT/index_daily/<코드>.parquet 에 저장한다.

- 대상: 코스피 종합 001, 코스닥 종합 101 (KIWOOM_INDEX_CODES로 변경 가능, 섹터 업종코드도 가능)
- 저장: AIR_DATA_ROOT/index_daily/<코드>.parquet (**원천**. 흐름 5·반응 분석이 읽는다)
- DuckDB 적재는 선택: KIWOOM_DUCKDB=1 일 때만 AIR_DUCKDB_ROOT/market.duckdb 의 index_daily (INSERT OR REPLACE, 원본 값 그대로)
- 가격 스케일: ka20006 가격은 100배 정수로 보인다. 원본 값을 그대로 저장하고 price_scale=100 컬럼에 기록한다.
  수익률 계산은 비율로 하므로 스케일이 상쇄된다.
- 검증: 2026-12-04 코스피 종가가 524155(=5,241.55×100)인지 출력한다. 코스닥 101은 앱 대조를 별도로 해야 한다.

기간
- KIWOOM_START: 기본 20180401 (종목 일봉 DB의 워밍업 구간과 맞춤)
- KIWOOM_END  : 기본은 16시 이전이면 전일, 이후면 오늘

실행 전: pip install requests pandas pyarrow duckdb
키: 프로젝트 루트의 .env 또는 환경변수 KIWOOM_APPKEY / KIWOOM_SECRETKEY
  (둘 다 없으면 입력창, 값은 출력하지 않음)
"""
import os
import time
import getpass
import datetime as dt
from pathlib import Path

import requests
import pandas as pd
from air_paths import duckdb_path


def load_env_file():
    """프로젝트 루트의 .env(KEY=VALUE)를 읽어 환경변수에 넣는다. 이미 설정된 값은 덮어쓰지 않는다."""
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
CODES = [c.strip() for c in os.environ.get("KIWOOM_INDEX_CODES", "001,101").split(",") if c.strip()]
PRICE_SCALE = 100

ROOT = Path(__file__).resolve().parent.parent
def data_root(default_subpath="data/raw"):
    """시세 데이터 폴더. AIR_DATA_ROOT 가 있으면 그것을 쓰고, 없으면 옛 배치를 쓴다.

    저장소에는 절대경로를 두지 않는다. 드라이브에서 받은
    analysis-data/parquet/prices 를 AIR_DATA_ROOT 로 지정하면
    hist_daily/, index_daily/, hist_min5/, daily_clean.parquet,
    그리고 참조 CSV 가 모두 그 아래에 있다.
    """
    import os
    root = os.environ.get("AIR_DATA_ROOT")
    if root:
        return Path(os.path.expanduser(root)).resolve()
    return (Path(__file__).resolve().parent.parent / default_subpath).resolve()


RAW_DIR = data_root() / "index_daily"
for d in (RAW_DIR,):
    d.mkdir(parents=True, exist_ok=True)


def now_kst():
    return dt.datetime.now(KST)


def default_end():
    n = now_kst()
    d = n.date() if n.hour >= 16 else n.date() - dt.timedelta(days=1)
    return d.strftime("%Y%m%d")


def to_num(x):
    """'+524155', '-524155', '524,155' 같은 값을 숫자로. 부호는 버린다 (지수 가격은 음수가 없음)."""
    if x is None or str(x).strip() == "":
        return None
    return abs(float(str(x).replace(",", "").replace("+", "").replace("-", "")))


def _rows(j):
    return next((v for v in j.values() if isinstance(v, list)), [])


def post(tok, api_id, path, body, cont=None, nxt=None, retries=6):
    h = {"Content-Type": "application/json;charset=UTF-8",
         "authorization": f"Bearer {tok}", "api-id": api_id}
    if cont == "Y":
        h["cont-yn"], h["next-key"] = "Y", nxt
    for i in range(retries):
        try:
            r = requests.post(f"{BASE}{path}", json=body, headers=h, timeout=60)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            # 응답 지연·연결 끊김은 재시도한다 (이전에는 여기서 바로 종료됐음)
            if i == retries - 1:
                raise
            wait = 2 ** i
            print(f"    네트워크 지연/끊김, {wait}초 후 재시도 ({i + 1}/{retries}): {type(e).__name__}")
            time.sleep(wait)
            continue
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


def fetch_index(tok, code, start, end, delay=0.35):
    """ka20006 업종일봉을 페이지 따라 끝까지 받는다. start보다 과거 행이 나오면 멈춘다."""
    rows, cont, nxt, printed = [], None, None, False
    while True:
        j, cont, nxt = post(tok, "ka20006", "/api/dostk/chart",
                            {"inds_cd": code, "base_dt": end}, cont, nxt)
        lst = _rows(j)
        if lst and not printed:
            print(f"  [{code}] 응답 필드: {list(lst[0].keys())}")
            printed = True
        rows.extend(lst)
        if cont != "Y" or not lst:
            break
        dates = [str(r.get("dt", "")) for r in lst if r.get("dt")]
        if dates and min(dates) <= start:
            break
        time.sleep(delay)
    return rows


def to_frame(code, rows, start, end, source_ts):
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    out = pd.DataFrame({
        "index_code": code,
        "date": pd.to_datetime(df["dt"].astype(str), format="%Y%m%d"),
        "open": df["open_pric"].map(to_num),
        "high": df["high_pric"].map(to_num),
        "low": df["low_pric"].map(to_num),
        "close": df["cur_prc"].map(to_num),
        "volume": df["trde_qty"].map(to_num),       # 단위 미확인 (천 주 추정)
        "amount": df["trde_prica"].map(to_num),     # 단위 미확인 (백만원 추정)
        "price_scale": PRICE_SCALE,
        "source": "kiwoom_ka20006",
        "observed_at": pd.Timestamp(source_ts),
    })
    out = out[(out["date"] >= pd.to_datetime(start)) & (out["date"] <= pd.to_datetime(end))]
    return out.drop_duplicates("date").sort_values("date").reset_index(drop=True)


def save_duckdb(df):
    """선택 단계 (KIWOOM_DUCKDB=1). 원천은 parquet 이다."""
    import duckdb
    DB_PATH = duckdb_path("market.duckdb")
    con = duckdb.connect(str(DB_PATH))
    con.execute("""
        CREATE TABLE IF NOT EXISTS index_daily (
            index_code VARCHAR, date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE,
            volume DOUBLE, amount DOUBLE, price_scale INTEGER, source VARCHAR, observed_at TIMESTAMP,
            PRIMARY KEY (index_code, date))""")
    con.register("tmp_index", df)
    con.execute("INSERT OR REPLACE INTO index_daily SELECT * FROM tmp_index")
    n = con.execute("SELECT count(*) FROM index_daily").fetchone()[0]
    con.close()
    print(f"index_daily 적재 완료: 전체 {n}행 -> {DB_PATH}")


def check_values(df):
    """2026-12-04 코스피 종가 점검 (앱 화면 5,241.55)."""
    sel = df[(df["index_code"] == "001") & (df["date"] == pd.Timestamp("2026-12-04"))]
    if sel.empty:
        print("점검: 001의 2026-12-04 행이 없습니다. KIWOOM_END를 확인하세요.")
        return
    close = sel["close"].iloc[0]
    if close == 524155:
        print(f"스케일 점검 OK: 001 2026-12-04 저장값 {close:.0f} = 5,241.55 (×100)")
    else:
        print(f"스케일 점검 불일치: 저장값 {close:.0f} (앱 표시 5,241.55 기대)")
    if "101" in df["index_code"].values:
        print("주의: 101(코스닥)은 앱 대조를 아직 하지 않았습니다. 같은 방식으로 확인하세요.")


def main():
    end = os.environ.get("KIWOOM_END") or default_end()
    start = os.environ.get("KIWOOM_START") or "20180401"
    print(f"지수 {CODES}, 기간 {start}~{end}")

    appkey = os.environ.get("KIWOOM_APPKEY") or getpass.getpass("KIWOOM_APPKEY 입력: ")
    secret = os.environ.get("KIWOOM_SECRETKEY") or getpass.getpass("KIWOOM_SECRETKEY 입력: ")
    tok = get_token(appkey, secret)
    print("토큰 발급 OK")

    observed = now_kst().replace(tzinfo=None)
    resume = os.environ.get("KIWOOM_RESUME") == "1"   # 1이면 이미 받은 종목은 건너뜀
    failed = []
    for code in CODES:
        raw_path = RAW_DIR / f"{code}.parquet"
        if resume and raw_path.exists():
            print(f"[{code}] 기존 parquet 사용 (KIWOOM_RESUME=1)")
            continue
        try:
            rows = fetch_index(tok, code, start, end)
        except Exception as e:
            # 한 종목 실패가 전체를 멈추지 않게 한다. 나머지 종목은 계속 받는다.
            print(f"[{code}] 실패, 건너뜀: {type(e).__name__}: {e}")
            failed.append(code)
            continue
        df = to_frame(code, rows, start, end, observed)
        if df.empty:
            print(f"[{code}] 데이터 없음")
            continue
        df.to_parquet(raw_path, index=False)
        print(f"[{code}] {len(df)}거래일, {df['date'].min().date()} ~ {df['date'].max().date()}")

    # 점검·(선택) DB 적재: 이번 실행뿐 아니라 이전 실행에서 저장된 parquet까지 모두 합친다
    frames = []
    for code in CODES:
        p = RAW_DIR / f"{code}.parquet"
        if p.exists():
            frames.append(pd.read_parquet(p))
        else:
            print(f"[{code}] parquet 없음, 적재 제외")

    if failed:
        print(f"실패 종목: {','.join(failed)}  -> KIWOOM_INDEX_CODES={','.join(failed)} 로 다시 실행하세요.")
    if not frames:
        print("적재할 데이터가 없습니다.")
        return
    all_df = pd.concat(frames, ignore_index=True)
    if os.environ.get("KIWOOM_DUCKDB") == "1":
        save_duckdb(all_df)
    else:
        print(f"DuckDB 적재 생략 (원천은 {RAW_DIR} 의 parquet. 필요하면 KIWOOM_DUCKDB=1)")
    check_values(all_df)


if __name__ == "__main__":
    main()

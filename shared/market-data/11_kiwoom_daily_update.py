# -*- coding: utf-8 -*-
"""
일봉 증분 갱신: 이미 받은 종목·지수 parquet에 새 거래일만 이어 붙인다.

- 종목: ka10081 (05의 daily_hist 재사용). 기존 parquet 마지막 날짜 이전 10일부터 받아 겹침을 확인한다.
- 지수: ka20006 (09의 fetch_index, to_frame 재사용). 001(코스피), 101(코스닥).
- 5분봉: ka10080 (05의 min5_hist 재사용). hist_min5/NONE/<코드>.parquet 이 있는 종목만 이어 붙인다.
  흐름 5의 정규장 종가(15:30)는 2026-09-14 이후 이 5분봉에서 나온다 (regular_close.py).
  5분봉 파일이 없는 종목은 그날 정규장 종가가 NaN → 판정 보류.
- 실행 시각: **애프터마켓 종료(20:00) 이후.** 기본 기준일은 20:10 이후면 오늘, 그 전이면 전일.
  애프터마켓 중에 오늘 일봉을 받으면 미확정 종가가 저장되고, 다음 실행의 겹침 비교에서
  수정주가 변경으로 잘못 걸린다.
- 겹치는 날짜의 종가가 기존 값과 다르면 수정주가가 바뀐 것(권리락, 액면분할 등)으로 보고
  덮어쓰지 않는다. 대신 data\\raw\\daily_update_restated.csv에 넣고, 해당 종목은 전체 재수집이 필요하다.
- 실패와 결과는 data\\raw\\daily_update_log.csv에 누적 기록한다.
- DuckDB(market.duckdb)는 갱신하지 않는다. 시세의 원천은 parquet 하나다 (2026-12-07 결정).
  (05·09 는 KIWOOM_DUCKDB=1 일 때만 DuckDB 에 적재한다. 읽는 코드는 없다)

사용 (프로젝트 루트의 .env에 키가 있어야 함, 값은 출력하지 않음):
  python scripts\\10_kiwoom_daily_update.py                       # 종목 전체 + 지수
  set KIWOOM_CODES=005930,005380 && python scripts\\10_...         # 종목 일부
  set KIWOOM_SKIP_INDEX=1 && python scripts\\10_...               # 종목만
  set KIWOOM_SKIP_MIN5=1 && python scripts\\10_...                # 5분봉 갱신 생략
  set KIWOOM_END=20261204 && python scripts\\10_...               # 기준일 지정 (기본: 20:10 이전이면 전일)
"""
import importlib
import os
import sys
import datetime as dt
import time
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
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


RAW = data_root()
sys.path.insert(0, str(HERE))
c05 = importlib.import_module("05_kiwoom_history_duckdb")  # load_env_file이 .env를 읽는다
c09 = importlib.import_module("09_kiwoom_index_daily")

OVERLAP_DAYS = 10          # 겹침 확인을 위해 기존 마지막 날짜 앞쪽부터 받는 기간 (달력일)
MIN5_OVERLAP_DAYS = 3      # 5분봉은 하루 약 126봉이라 짧게 겹친다
MIN5_DIR = RAW / "hist_min5" / "NONE"
FINAL_AFTER = dt.time(20, 10)   # 애프터마켓(16:00~20:00) 종료 후 일봉·5분봉이 확정된다
REL_TOL = 1e-6             # 겹치는 종가 비교 허용 오차
LOG = RAW / "daily_update_log.csv"
RESTATED = RAW / "daily_update_restated.csv"
INDEX_CODES = ("001", "101")


def _append_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    df = pd.DataFrame(rows)
    write_header = not path.exists()
    df.to_csv(path, mode="a", header=write_header, index=False, encoding="utf-8-sig")


def merge_write(old: pd.DataFrame, new: pd.DataFrame, path: Path):
    """겹치는 날짜가 같으면 새 거래일만 붙여서 원자적으로 저장한다.

    반환: (상태, 추가 행 수, 새 마지막 날짜, 메모)
    """
    last = old["date"].max()
    ov = old[["date", "close"]].merge(new[["date", "close"]], on="date", suffixes=("_o", "_n"))
    if len(ov):
        rel = (ov["close_o"] - ov["close_n"]).abs() / ov["close_o"].abs()
        bad = int((rel > REL_TOL).sum())
        if bad:
            return "restated", 0, last, f"겹침 {len(ov)}일 중 {bad}일 종가 불일치"
    add = new[new["date"] > last]
    if add.empty:
        return "no_new", 0, last, ""
    if add["close"].isna().any() or (add["close"] <= 0).any():
        return "bad_values", 0, last, "추가 행에 결측 또는 0 이하 종가"
    merged = pd.concat([old, add], ignore_index=True)
    merged = merged.drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)
    tmp = path.with_name(path.name + ".tmp")
    merged.to_parquet(tmp, index=False)
    os.replace(tmp, path)
    return "updated", len(add), merged["date"].max(), ""


def update_stock(tok, code: str, end: str):
    path = RAW / "hist_daily" / f"{code}.parquet"
    old = pd.read_parquet(path)
    old["date"] = pd.to_datetime(old["date"])
    start = (old["date"].max() - pd.Timedelta(days=OVERLAP_DAYS)).strftime("%Y%m%d")
    new = c05.daily_hist(tok, code, start, end)
    if new is None or new.empty:
        return "no_response", 0, old["date"].max(), "응답 없음"
    new["date"] = pd.to_datetime(new["date"])
    return merge_write(old, new, path)


def update_end() -> str:
    """기본 기준일. 20:10 이후면 오늘, 아니면 전일 (애프터마켓 미확정 값을 받지 않는다)."""
    n = c05.now_kst()
    d = n.date() if n.time() >= FINAL_AFTER else n.date() - dt.timedelta(days=1)
    return d.strftime("%Y%m%d")


def merge_min5(old: pd.DataFrame, new: pd.DataFrame, path: Path):
    """5분봉 이어 붙이기. 마지막 날 이전 겹침 봉의 종가가 다르면 수정주가 변경으로 보고 쓰지 않는다.

    마지막 날은 수집 시점에 미완성일 수 있으므로 새 값으로 바꾼다.
    """
    last = old["ts"].max()
    last_day = last.normalize()
    ov = old[["ts", "close"]].merge(new[["ts", "close"]], on="ts", suffixes=("_o", "_n"))
    ov = ov[ov["ts"] < last_day]
    if len(ov):
        rel = (ov["close_o"] - ov["close_n"]).abs() / ov["close_o"].abs()
        bad = int((rel > REL_TOL).sum())
        if bad:
            return "restated", 0, last, f"5분봉 겹침 {len(ov)}봉 중 {bad}봉 종가 불일치"
    add = new[new["ts"] >= last_day]
    if not (add["ts"] > last).any():
        return "no_new", 0, last, ""
    keep = old[old["ts"] < last_day]
    merged = pd.concat([keep, add], ignore_index=True)
    merged = merged.drop_duplicates("ts", keep="last").sort_values("ts").reset_index(drop=True)
    tmp = path.with_name(path.name + ".tmp")
    merged.to_parquet(tmp, index=False)
    os.replace(tmp, path)
    return "updated", int((add["ts"] > last).sum()), merged["ts"].max(), ""


def update_min5(tok, code: str, end: str):
    path = MIN5_DIR / f"{code}.parquet"
    if not path.exists():
        return "no_min5_file", 0, None, "5분봉 파일 없음 → 정규장 종가 NaN, 판정 보류"
    old = pd.read_parquet(path)
    old["ts"] = pd.to_datetime(old["ts"])
    start = (old["ts"].max().normalize() - pd.Timedelta(days=MIN5_OVERLAP_DAYS)).strftime("%Y%m%d")
    new = c05.min5_hist(tok, code, start, end, venue="NONE")
    if new is None or new.empty:
        return "no_response", 0, old["ts"].max(), "응답 없음"
    return merge_min5(old, new, path)


def update_index(tok, code: str, end: str):
    path = RAW / "index_daily" / f"{code}.parquet"
    old = pd.read_parquet(path)
    old["date"] = pd.to_datetime(old["date"])
    start = (old["date"].max() - pd.Timedelta(days=OVERLAP_DAYS)).strftime("%Y%m%d")
    rows = c09.fetch_index(tok, code, start, end)
    new = c09.to_frame(code, rows, start, end, pd.Timestamp.now())
    if new.empty:
        return "no_response", 0, old["date"].max(), "응답 없음"
    new["date"] = pd.to_datetime(new["date"])
    return merge_write(old, new, path)


def main():
    appkey = os.environ.get("KIWOOM_APPKEY")
    secret = os.environ.get("KIWOOM_SECRETKEY")
    if not appkey or not secret:
        sys.exit("KIWOOM_APPKEY / KIWOOM_SECRETKEY가 없습니다 (.env 또는 환경변수). 값은 출력하지 않습니다.")
    end = os.environ.get("KIWOOM_END") or update_end()
    tok = c05.get_token(appkey, secret)
    print("토큰 발급 OK, 기준일", end)

    run_at = pd.Timestamp.now().isoformat(timespec="seconds")
    codes = [c.strip() for c in os.environ.get("KIWOOM_CODES", "").split(",") if c.strip()]
    if not codes:
        codes = sorted(p.stem for p in (RAW / "hist_daily").glob("*.parquet"))

    jobs = [("stock", c) for c in codes]
    if os.environ.get("KIWOOM_SKIP_MIN5") != "1":
        jobs += [("min5", c) for c in codes]
    if os.environ.get("KIWOOM_SKIP_INDEX") != "1":
        jobs += [("index", c) for c in INDEX_CODES]

    summary: dict[str, int] = {}
    log_rows, restated_rows, fail_msgs = [], [], []
    for kind, code in jobs:
        try:
            if kind == "stock":
                status, added, last, note = update_stock(tok, code, end)
            elif kind == "min5":
                status, added, last, note = update_min5(tok, code, end)
            else:
                status, added, last, note = update_index(tok, code, end)
        except Exception as e:  # 한 종목 실패가 전체를 멈추지 않게 한다
            status, added, last, note = "error", 0, None, str(e)[:200]
            fail_msgs.append(f"{kind}:{code}")
        summary[status] = summary.get(status, 0) + 1
        log_rows.append({"run_at": run_at, "end": end, "kind": kind, "code": code, "status": status,
                         "added": added, "last_date": str(last)[:10] if last is not None else "", "note": note})
        if status == "restated":
            restated_rows.append({"run_at": run_at, "kind": kind, "code": code, "note": note})
        time.sleep(c05.DELAY)

    _append_csv(LOG, log_rows)
    _append_csv(RESTATED, restated_rows)
    print("요약:", summary)
    if restated_rows:
        codes_r = [r["code"] for r in restated_rows]
        print("전체 재수집 필요(수정주가 변경):", codes_r)
        print("  -> 해당 종목은 05에서 KIWOOM_START=20180401 과 KIWOOM_CODES로 parquet을 옮긴 뒤 다시 받으세요.")
    if fail_msgs:
        print("오류:", fail_msgs[:20])
    print("기록:", LOG)


if __name__ == "__main__":
    main()

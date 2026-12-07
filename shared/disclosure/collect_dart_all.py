"""OpenDART 공시 목록 전체 수집 (최근 5년, 월 단위, 재개 가능).

PC에서 실행. 결과는 로컬 DuckDB(AIR_DUCKDB_ROOT/dart_all.duckdb)에 저장하며 Supabase에는 쓰지 않는다.
키 값은 출력하거나 저장하지 않는다. 월 단위 완료 표시가 있으면 그 달은 건너뛴다.
사용: python collect_dart_all.py --start 2021-12-05 --end 2026-12-05
"""
from __future__ import annotations
import argparse, datetime as dt, json, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from itertools import chain
from pathlib import Path
import duckdb
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
from opendart_config import load_opendart_key  # noqa: E402
from air_paths import duckdb_path

LIST_URL = "https://opendart.fss.or.kr/api/list.json"
DB = duckdb_path("dart_all.duckdb")
SLEEP = 0.3

def month_ranges(start: dt.date, end: dt.date):
    cur = start.replace(day=1)
    while cur <= end:
        nxt = (cur.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        s = max(cur, start); e = min(nxt - dt.timedelta(days=1), end)
        yield cur.strftime("%Y-%m"), s, e
        cur = nxt

def fetch(key, s, e, page):
    q = urllib.parse.urlencode({"crtfc_key": key, "bgn_de": s.strftime("%Y%m%d"), "end_de": e.strftime("%Y%m%d"),
                                "page_no": page, "page_count": 100})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(LIST_URL + "?" + q, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            # Never expose a request URL containing the authentication key.
            if attempt == 2:
                raise RuntimeError(f"OpenDART request failed: {s}..{e}, page {page}") from None
            time.sleep(attempt + 1)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True); ap.add_argument("--end", required=True)
    ap.add_argument("--key-file", type=Path, help="Existing local .env; never copied or logged")
    ap.add_argument("--workers", type=int, default=1, choices=range(1,9), help="Concurrent read requests, at most 8")
    ap.add_argument("--schema-evidence",type=Path,help="Only inspect source response field names; do not open/write DB")
    a = ap.parse_args()
    key = load_opendart_key(a.key_file) if a.key_file else load_opendart_key()
    if a.schema_evidence:
        first=fetch(key,dt.date.fromisoformat(a.start),dt.date.fromisoformat(a.end),1)
        if first.get('status')!='000':raise ValueError('Source schema inspection requires a successful nonempty page')
        evidence=dict(endpoint=LIST_URL,period=[a.start,a.end],response_keys=sorted(first),
            row_keys=sorted({k for item in first['list'] for k in item}),sample_rows=len(first['list']),
            inspected_at=dt.datetime.now(dt.timezone.utc).isoformat())
        a.schema_evidence.parent.mkdir(parents=True,exist_ok=True)
        a.schema_evidence.write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(evidence,ensure_ascii=False));return 0
    con = duckdb.connect(str(DB))
    con.execute("""create table if not exists dart_list(rcept_no varchar primary key, corp_code varchar, corp_name varchar,
        stock_code varchar, corp_cls varchar, report_nm varchar, rcept_dt varchar, flr_nm varchar, rm varchar, month varchar)""")
    con.execute("""create table if not exists dart_month(month varchar primary key, total_count int, total_page int,
        rows_saved int, status varchar, finished_at timestamp)""")
    start = dt.date.fromisoformat(a.start); end = dt.date.fromisoformat(a.end)
    for month, s, e in month_ranges(start, end):
        done = con.execute("select status from dart_month where month=?", [month]).fetchone()
        if done and done[0] == "done":
            print(month, "skip (done)", flush=True); continue
        first = fetch(key, s, e, 1)
        total_page = int(first.get('total_page', 1)); saved = 0; total_count = int(first.get('total_count',0))
        def remaining_page(page):
            time.sleep(SLEEP)
            return fetch(key,s,e,page)
        with ThreadPoolExecutor(max_workers=a.workers) as pool:
          responses = chain([first],pool.map(remaining_page,range(2,total_page+1)))
          for page, d in enumerate(responses,1):
            st = d.get("status")
            if st == "013":  # 조회된 데이터 없음
                total_page = 0; break
            if st != "000":
                con.execute("insert or replace into dart_month values (?,?,?,?,?,now())", [month, total_count, total_page, saved, f"error:{st}"])
                print(month, "stopped, status", st, d.get("message"), flush=True); con.close(); return 1
            if int(d.get('total_count',0)) != total_count or int(d.get('total_page',1)) != total_page:
                raise ValueError(f'OpenDART pagination changed during collection: {month}')
            values = [[it.get("rcept_no"), it.get("corp_code"), it.get("corp_name"), it.get("stock_code") or None,
                       it.get("corp_cls"), it.get("report_nm"), it.get("rcept_dt"), it.get("flr_nm"), it.get("rm"), month]
                      for it in d.get("list", [])]
            con.execute('begin transaction')
            try:
                if values:
                    incoming = pd.DataFrame(values,columns=['rcept_no','corp_code','corp_name','stock_code','corp_cls','report_nm','rcept_dt','flr_nm','rm','month'])
                    con.register('incoming_dart_page',incoming)
                    con.execute('insert or ignore into dart_list select * from incoming_dart_page')
                    con.unregister('incoming_dart_page')
                con.execute('commit')
            except Exception:
                con.execute('rollback')
                raise
            saved += len(values)
            if page % 50 == 0: print(month, 'page',page,'/',total_page,flush=True)
        actual = con.execute('select count(*) from dart_list where month=?', [month]).fetchone()[0]
        if saved != total_count or actual != total_count:
            raise ValueError(f"Incomplete DART month {month}: expected {total_count}, fetched {saved}, stored {actual}")
        con.execute("insert or replace into dart_month values (?,?,?,?,?,now())", [month, total_count, total_page, saved, "done"])
        print(month, "total", total_count, "saved", saved, flush=True)
    print("ALL DONE", con.execute("select count(*) from dart_list").fetchone()[0], flush=True)
    con.close(); return 0

if __name__ == "__main__":
    raise SystemExit(main())

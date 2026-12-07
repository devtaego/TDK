"""KIND 공시 목록 수집 (분 단위 시각 포함).
수집 유형: 공급계약, 유상증자·감자, 실적, 배당, 자기주식, 주주총회관련, 정정공시 요구, 기업설명회(IR), 결산실적공시 예고.
목록의 제목 앞에 붙는 [정정] 표시는 title 속성에는 없고 링크 글자에만 있으므로, 링크 글자에서 따로 뽑아 is_correction에 넣는다.
월 단위·페이지 단위로 받고, 결과는 로컬 DuckDB(AIR_DUCKDB_ROOT/kind_timed_v2.duckdb)에 저장한다. Supabase에는 쓰지 않는다.
사용: python collect_kind_timed.py --start 2023-12-06 --end 2026-12-06
"""
from __future__ import annotations
import argparse, datetime as dt, re, sys, time, urllib.parse, urllib.request, html as H
from pathlib import Path
import duckdb
from air_paths import duckdb_path

URL = "https://kind.krx.co.kr/disclosure/details.do"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
DB = duckdb_path("kind_timed_v2.duckdb")
# 유형 코드가 속한 폼 파라미터는 KIND 검색 페이지의 checkbox name="disclosureTypeArrNN"으로 정해진다.
# 01=수시공시, 03=공정공시, 04=신고사항. 코드를 다른 파라미터에 넣으면 조용히 0건이 돌아온다.
TYPE01 = "0110|0113|0145|0134|0143|0177"  # 공급계약, 배당, 증자/감자, 자기주식, 주주총회관련, 정정공시 요구
TYPE03 = "0204|0205"                      # 매출액·영업손익 등 영업실적, 결산실적공시예고
TYPE04 = "0423"                           # 기업설명회(IR) 개최
CORRECTION_RE = re.compile(r"^\s*\[정정\]")
SLEEP = 0.5

def month_ranges(start, end):
    cur = start.replace(day=1)
    while cur <= end:
        nxt = (cur.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        yield cur.strftime("%Y-%m"), max(cur, start), min(nxt - dt.timedelta(days=1), end)
        cur = nxt

def post(form):
    req = urllib.request.Request(URL, data=urllib.parse.urlencode(form).encode(), method="POST", headers={
        "User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Referer": "https://kind.krx.co.kr/disclosure/details.do?method=searchDetailsMain", "X-Requested-With": "XMLHttpRequest"})
    return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")

def parse_rows(h):
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", h, re.S):
        ac = re.search(r"openDisclsViewer\('(\d{14})'", tr)
        if not ac: continue
        tm = re.search(r'<td class="txc">(\d{4}-\d{2}-\d{2} \d{2}:\d{2})</td>', tr)
        cc = re.search(r"companysummary_open\('(\w+)'\)", tr)
        ti = re.search(r"openDisclsViewer\('\d{14}',''\)\" title='([^']*)'", tr)
        nm = re.search(r"companysummary_open\('\w+'\)[^>]*title='([^']*)'", tr)
        fl = re.findall(r"<td>([^<]*)</td>", tr)
        an = re.search(r"openDisclsViewer\('\d{14}',''\)\"[^>]*>(.*?)</a>", tr, re.S)
        link = H.unescape(re.sub(r"<[^>]+>", "", an.group(1))).strip() if an else ""
        out.append(dict(acptno=ac.group(1), time=tm.group(1) if tm else None, kind_code=cc.group(1) if cc else None,
                        name=H.unescape(nm.group(1)).strip() if nm else None,
                        title=H.unescape(ti.group(1)).strip() if ti else None,
                        filer=(fl[-1].strip() if fl else None),
                        is_correction=bool(CORRECTION_RE.match(link))))
    return out

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--start", required=True); ap.add_argument("--end", required=True)
    ap.add_argument("--max-seconds", type=int, default=150)
    ap.add_argument("--refresh", action="store_true", help="done으로 표시된 월도 다시 받는다(유형을 늘렸을 때)")
    a = ap.parse_args()
    t0 = time.time()
    con = duckdb.connect(str(DB))
    con.execute("""create table if not exists kind_timed(acptno varchar primary key, time varchar, kind_code varchar,
        name varchar, title varchar, filer varchar, month varchar, is_correction boolean)""")
    cols = {r[1] for r in con.execute("pragma table_info('kind_timed')").fetchall()}
    if "is_correction" not in cols:  # 유형 확장 이전에 만든 DB
        con.execute("alter table kind_timed add column is_correction boolean")
    con.execute("create table if not exists kind_month(month varchar primary key, rows_saved int, status varchar, finished_at timestamp)")
    for month, s, e in month_ranges(dt.date.fromisoformat(a.start), dt.date.fromisoformat(a.end)):
        if not a.refresh and con.execute("select status from kind_month where month=?", [month]).fetchone() == ("done",):
            print(month, "skip", flush=True); continue
        if time.time() - t0 > a.max_seconds:
            print("PAUSED before", month, flush=True); con.close(); return 0
        saved = 0; seen = set()
        for p in range(1, 200):
            form = {"method": "searchDetailsSub", "forward": "details_sub", "pageIndex": str(p), "currentPageSize": "100",
                    "orderMode": "", "orderStat": "", "disclosureType01": TYPE01, "disclosureType03": TYPE03,
                    "disclosureType04": TYPE04,
                    "searchCodeType": "", "repIsuSrtCd": "", "allRepIsuSrtCd": "", "searchCorpName": "",
                    "fromDate": s.isoformat(), "toDate": e.isoformat(), "reportNm": "", "reportCd": ""}
            rows = parse_rows(post(form))
            new = [r for r in rows if r["acptno"] not in seen]
            if not new: break  # 페이지 끝을 넘으면 같은 행이 반복되므로 새 접수번호가 없으면 멈춘다
            for r in new:
                seen.add(r["acptno"])
                con.execute("insert or replace into kind_timed values (?,?,?,?,?,?,?,?)",
                            [r["acptno"], r["time"], r["kind_code"], r["name"], r["title"], r["filer"], month,
                             r["is_correction"]])
                saved += 1
            time.sleep(SLEEP)
            if len(rows) < 100: break
        con.execute("insert or replace into kind_month values (?,?,?,now())", [month, saved, "done"])
        print(month, "saved", saved, flush=True)
    print("ALL DONE", con.execute("select count(*) from kind_timed").fetchone()[0], flush=True)
    con.close()

if __name__ == "__main__":
    raise SystemExit(main())

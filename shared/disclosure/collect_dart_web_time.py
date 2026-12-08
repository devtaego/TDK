"""DART 웹 '최근공시' 목록에서 공시별 시장 공개 시각(분 단위)을 받아 DuckDB에 쌓는다.

OpenDART API(list.json)에는 날짜만 있다. 웹 목록(dsac001)에는 HH:MM 시각과 접수번호가
같은 줄에 있어서, 접수번호(rcept_no)로 dart_all.dart_list에 바로 붙는다.

시각의 의미
    목록 '시간' 열은 접수 시각이 아니라 **목록에 게시된 시각**이다. 전날 저녁 접수분이
    다음 날 07:30에 올라온다. 그래서 접수번호 앞 8자리 ≠ 목록 날짜인 행이 있다.
    market_disclosed_at = 목록 날짜 + 시간 (KST, 타임존 없는 TIMESTAMP).

테이블
    dart_web_list  (rcept_no, list_date) 기본키. source = dart_web | kind.
                   dart_web: 웹 목록 원본. **이미 있는 접수번호는 건너뛴다** (출처·날짜 무관, 기존 값 유지).
                             새 접수번호만 넣는다. --overwrite 를 주면 예전처럼 그 날짜를 지우고 새로 넣는다.
                   kind:     KIND 분 단위 시각 시드 (--seed-kind). 웹에 이미 있는 접수번호는 넣지 않는다.
                             다시 넣으면 kind 행만 갈아끼운다. 웹 시각을 먼저 쓰려면 수집이 끝난 뒤에 넣는다
                             (먼저 넣으면 그 접수번호는 웹 수집이 건너뛰어 kind 시각이 남는다).
    dart_web_day   날짜별 진행 상황 (웹 수집만). status = done | mismatch | failed.
                   이어받기는 done이 아닌 날짜만 받는다 (done 인 날짜는 다시 요청하지 않는다).
    dart_web_time  (뷰) 접수번호당 한 행. dart_web 출처를 먼저, 그 안에서 가장 이른 시각.

속도 제한
    쉬지 않고 보내면 DART가 '302 Found'(본문 약 140바이트)를 돌려준다. 오류가 아니라
    빈 응답이라 그대로 두면 0행이 조용히 저장된다. '전체 N 건' 표시가 없는 응답은
    막힌 것으로 보고 기다렸다 다시 보낸다. 끝내 안 풀리면 그 날짜를 failed로 남기고
    실행을 멈춘다 (계속 두드리지 않는다).

검증
    날짜마다 받은 접수번호 수(중복 제거) == 화면의 '전체 N 건'이어야 done이다.
    다르면 mismatch로 남기고 다음 실행에서 다시 받는다.

사용
    python collect_dart_web_time.py --db dart_web_time.duckdb --start 2026-12-01 --end 2026-12-04
    python collect_dart_web_time.py --db dart_web_time.duckdb --start 2023-12-06 --end 2026-12-04 --max-seconds 3000
    python collect_dart_web_time.py --db dart_web_time.duckdb --dates 2024-01-02 2025-06-02
    python collect_dart_web_time.py --db dart_web_time.duckdb --status
    python collect_dart_web_time.py --db dart_web_time.duckdb --seed-kind kind_time_seed.parquet   # KIND 시드 (수집 끝난 뒤)

정본은 dev-handoff/shared/disclosure/collect_dart_web_time.py 다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import math
import re
import sys
import time
import urllib.parse
import urllib.request

import duckdb

URL = "https://dart.fss.or.kr/dsac001/search.ax"
REFERER = "https://dart.fss.or.kr/dsac001/mainAll.do"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
PAGE_SIZE = 100

TOTAL_RE = re.compile(r'id="txtCB">\s*([\d,]+)\s*<')
SHOWN_DAY_RE = re.compile(r"\((\d{4})년\s*(\d{2})월\s*(\d{2})일\)")
TR_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
TD_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
TIME_RE = re.compile(r"^\s*(\d{2}):(\d{2})\s*$")
RCP_RE = re.compile(r'id="r_(\d{14})"')
CORP_RE = re.compile(r"openCorpInfoNew\('(\d{8})'")
MARKET_RE = re.compile(r'class="tagCom_[a-z_]+"\s+title="([^"]+)"')
TAG_RE = re.compile(r"<[^>]+>")


class Throttled(Exception):
    pass


SCHEMA = """
create table if not exists dart_web_list (
    rcept_no            varchar not null,   -- 접수번호 (= dart_list.rcept_no)
    list_date           date    not null,   -- 웹 목록에 실린 날짜
    market_disclosed_at timestamp not null, -- 시장 공개 시각 (KST) = list_date + disclosed_hm
    disclosed_hm        varchar not null,   -- 목록 '시간' 열 HH:MM
    corp_code           varchar,
    corp_name           varchar,
    market              varchar,            -- 유가증권시장 / 코스닥시장 / 코넥스시장 / 기타법인
    report_nm           varchar,
    flr_nm              varchar,
    shown_rcept_dt      date,               -- 목록 '접수일자' 열
    rm                  varchar,            -- 비고 열 태그 (title을 | 로 이음)
    collected_at        timestamp not null,
    source              varchar not null default 'dart_web',  -- dart_web | kind
    kind_acptno         varchar,            -- source=kind 일 때 KIND 접수번호
    primary key (rcept_no, list_date)
);
create table if not exists dart_web_day (
    list_date      date primary key,
    status         varchar not null,  -- done | mismatch | failed
    expected_count integer,           -- 화면의 '전체 N 건'
    rows_saved     integer,           -- 저장한 접수번호 수 (중복 제거)
    pages          integer,
    throttled      integer,           -- 302로 막혀 다시 보낸 횟수
    note           varchar,
    finished_at    timestamp
);
"""
VIEW = """
create or replace view dart_web_time as
select * exclude (rn) from (
    select *, row_number() over (partition by rcept_no
                                 order by (source <> 'dart_web'), market_disclosed_at, list_date) as rn
    from dart_web_list
) where rn = 1;
"""
WEB_COLS = ("rcept_no, list_date, market_disclosed_at, disclosed_hm, corp_code, corp_name, market, "
            "report_nm, flr_nm, shown_rcept_dt, rm, collected_at")


def ensure_schema(con) -> None:
    """테이블·뷰를 만든다. source 열이 없는 예전 DB 는 열을 더한다 (기존 행은 dart_web)."""
    con.execute(SCHEMA)
    cols = {r[1] for r in con.execute("pragma table_info('dart_web_list')").fetchall()}
    if "source" not in cols:
        con.execute("alter table dart_web_list add column source varchar default 'dart_web'")
        con.execute("update dart_web_list set source = 'dart_web' where source is null")
    if "kind_acptno" not in cols:
        con.execute("alter table dart_web_list add column kind_acptno varchar")
    con.execute(VIEW)


def seed_kind(con, path: str) -> dict:
    """KIND 시각 시드를 넣는다. 웹에 이미 있는 접수번호는 건너뛴다. 기존 kind 행은 갈아끼운다."""
    now = dt.datetime.now().replace(microsecond=0)
    con.execute("begin")
    con.execute("delete from dart_web_list where source = 'kind'")
    con.execute(f"""
        insert into dart_web_list ({WEB_COLS}, source, kind_acptno)
        select s.rcept_no, s.list_date, s.market_disclosed_at, s.disclosed_hm,
               null, null, null, null, null, null, null, ?, 'kind', s.kind_acptno
        from read_parquet(?) s
        where not exists (select 1 from dart_web_list w where w.rcept_no = s.rcept_no)""", [now, path])
    con.execute("commit")
    seeded = con.execute("select count(*) from dart_web_list where source = 'kind'").fetchone()[0]
    total = con.execute("select count(*) from read_parquet(?)", [path]).fetchone()[0]
    return {"seed_rows": total, "inserted": seeded, "skipped_already_web": total - seeded}


def save_day(con, day: dt.date, rows: list[tuple], status: str, total: int, pages: int,
             throttled: int, note, now, overwrite: bool = False) -> tuple[int, int]:
    """웹에서 받은 하루치를 저장한다. 반환 (새로 넣은 수, 이미 있어 건너뛴 수).

    기본: 이미 있는 접수번호(출처·날짜 무관)는 건너뛰고 새 접수번호만 넣는다.
    overwrite=True: 그 날짜 행(출처 무관)과 같은 접수번호의 kind 행을 지우고 받은 것으로 바꾼다.
    """
    con.execute("begin")
    if overwrite:
        con.execute("delete from dart_web_list where list_date = ?", [day])
        con.execute("delete from dart_web_list where source = 'kind' and rcept_no in (select unnest(?))",
                    [[r[0] for r in rows]])
    con.execute(f"create temp table if not exists _day as select {WEB_COLS} from dart_web_list limit 0")
    con.execute("delete from _day")
    if rows:
        con.executemany(f"insert into _day ({WEB_COLS}) values (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    before = con.execute("select count(*) from dart_web_list").fetchone()[0]
    con.execute(f"""insert into dart_web_list ({WEB_COLS}, source)
                    select {WEB_COLS}, 'dart_web' from _day d
                    where not exists (select 1 from dart_web_list w where w.rcept_no = d.rcept_no)""")
    inserted = con.execute("select count(*) from dart_web_list").fetchone()[0] - before
    kept = len(rows) - inserted
    if kept:
        note = ((note + "; ") if note else "") + f"이미 있던 접수번호 {kept}건은 그대로 둠"
    con.execute("insert or replace into dart_web_day values (?,?,?,?,?,?,?,?)",
                [day, status, total, inserted, pages, throttled, note, now])
    con.execute("commit")
    return inserted, kept


def text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(TAG_RE.sub(" ", s))).strip()


def fetch_page(day: dt.date, page: int, timeout: float = 30) -> str:
    data = urllib.parse.urlencode({
        "currentPage": page, "maxResults": PAGE_SIZE, "maxLinks": 10, "sort": "", "series": "",
        "pageGrouping": "A", "mdayCnt": 0, "selectDate": day.strftime("%Y.%m.%d"), "textCrpCik": "",
    }).encode()
    req = urllib.request.Request(URL, data=data, headers={
        "Referer": REFERER, "User-Agent": UA,
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    })

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        if e.code in (302, 403, 429, 503):
            raise Throttled(f"HTTP {e.code}")
        raise
    if not TOTAL_RE.search(body):
        raise Throttled(f"no total marker ({len(body)} bytes)")
    return body


def parse_page(body: str, day: dt.date, now: dt.datetime) -> tuple[int, list[tuple]]:
    total = int(TOTAL_RE.search(body).group(1).replace(",", ""))
    sd = SHOWN_DAY_RE.search(body)
    if sd and dt.date(*map(int, sd.groups())) != day:
        # 서버가 selectDate를 무시하고 다른 날짜(보통 오늘)를 돌려준 경우. 저장하면 날짜가 섞인다.
        raise ValueError(f"요청 {day} / 응답 {sd.group(0)} — 날짜가 다르다")
    rows = []
    for tr in TR_RE.findall(body):
        m = RCP_RE.search(tr)
        if not m:
            continue
        tds = TD_RE.findall(tr)
        if len(tds) < 6:
            raise ValueError(f"{day} {m.group(1)}: td {len(tds)}개 (6개 기대)")
        tm = TIME_RE.match(text(tds[0]))
        if not tm:
            raise ValueError(f"{day} {m.group(1)}: 시간 열을 읽지 못함 {text(tds[0])!r}")
        hh, mi = int(tm.group(1)), int(tm.group(2))
        corp = CORP_RE.search(tds[1])
        mk = MARKET_RE.search(tds[1])
        shown = text(tds[4])
        try:
            shown_d = dt.datetime.strptime(shown, "%Y.%m.%d").date()
        except ValueError:
            shown_d = None
        rm = "|".join(re.findall(r'title="([^"]+)"', tds[5])) or None
        rows.append((
            m.group(1), day, dt.datetime.combine(day, dt.time(hh, mi)), f"{hh:02d}:{mi:02d}",
            corp.group(1) if corp else None, text(tds[1]) or None, mk.group(1) if mk else None,
            text(tds[2]) or None, text(tds[3]) or None, shown_d, rm, now,
        ))
    return total, rows


def get_with_retry(day, page, sleep, backoff, counter) -> str:
    for wait in [0] + backoff:
        if wait:
            counter[0] += 1
            print(f"    막힘 → {wait}s 대기 후 재시도 ({day} p{page})", flush=True)
            time.sleep(wait)
        try:
            body = fetch_page(day, page)
            time.sleep(sleep)
            return body
        except Throttled as e:
            last = e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
    raise Throttled(f"{day} p{page}: 재시도 {len(backoff)}회 후에도 실패 ({last})")


def collect_day(con, day: dt.date, sleep: float, backoff: list[int], overwrite: bool = False) -> str:
    now = dt.datetime.now().replace(microsecond=0)
    counter = [0]
    body = get_with_retry(day, 1, sleep, backoff, counter)
    total, rows = parse_page(body, day, now)
    pages = max(1, math.ceil(total / PAGE_SIZE))
    for p in range(2, pages + 1):
        _, more = parse_page(get_with_retry(day, p, sleep, backoff, counter), day, now)
        rows += more
    uniq = {r[0]: r for r in rows}
    status = "done" if len(uniq) == total else "mismatch"
    note = None if status == "done" else f"받은 {len(uniq)} / 화면 {total} (중복 {len(rows) - len(uniq)})"
    ins, kept = save_day(con, day, list(uniq.values()), status, total, pages, counter[0], note, now, overwrite)
    return f"{day} {status:8s} 화면 {total:5d} 저장 {ins:5d} 기존 {kept:5d} 쪽 {pages:3d} 막힘 {counter[0]}"


def daterange(a: dt.date, b: dt.date):
    while a <= b:
        yield a
        a += dt.timedelta(days=1)


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows 콘솔·파일 리다이렉트에서 인코딩 오류로 죽지 않게
        try:
            stream.reconfigure(errors="replace")
        except AttributeError:
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", required=True)
    ap.add_argument("--start", type=dt.date.fromisoformat)
    ap.add_argument("--end", type=dt.date.fromisoformat)
    ap.add_argument("--dates", nargs="*", type=dt.date.fromisoformat, default=[])
    ap.add_argument("--newest-first", action="store_true", help="최근 날짜부터 받는다")
    ap.add_argument("--redo", action="store_true", help="done인 날짜도 다시 받는다 (이미 있는 접수번호는 그래도 건너뜀)")
    ap.add_argument("--overwrite", action="store_true", help="받은 날짜의 기존 행을 지우고 새로 넣는다 (기본은 건너뜀)")
    ap.add_argument("--allow-today", action="store_true", help="오늘 날짜 허용 (목록이 계속 늘어 검증이 흔들린다)")
    ap.add_argument("--sleep", type=float, default=3.0, help="요청 간격(초)")
    ap.add_argument("--backoff", default="10,20,40,80,160", help="막혔을 때 대기(초) 목록")
    ap.add_argument("--max-seconds", type=float, default=0, help="이 시간이 지나면 다음 날짜를 시작하지 않고 멈춘다")
    ap.add_argument("--status", action="store_true", help="진행 상황만 보여준다")
    ap.add_argument("--seed-kind", help="KIND 시각 시드 parquet 을 넣는다 (웹에 있는 접수번호는 건너뜀)")
    a = ap.parse_args(argv)

    con = duckdb.connect(a.db)
    ensure_schema(con)

    if a.seed_kind:
        print("KIND 시드:", seed_kind(con, a.seed_kind), flush=True)
        if not (a.start or a.dates or a.status):
            con.close()
            return 0

    if a.status:
        for r in con.execute("select status, count(*), sum(rows_saved), min(list_date), max(list_date) "
                             "from dart_web_day group by 1 order by 1").fetchall():
            print(r)
        for r in con.execute("select source, count(*), min(list_date), max(list_date) from dart_web_time "
                             "group by 1 order by 1").fetchall():
            print("시각 출처", r)
        print("접수번호:", con.execute("select count(*) from dart_web_time").fetchone()[0])
        return 0

    days = list(a.dates)
    if a.start and a.end:
        days += list(daterange(a.start, a.end))
    if not days:
        ap.error("--start/--end 또는 --dates가 필요하다")
    today = dt.date.today()
    if not a.allow_today and any(d >= today for d in days):
        print(f"오늘({today}) 이후 날짜는 뺀다. 필요하면 --allow-today", flush=True)
        days = [d for d in days if d < today]
    days = sorted(set(days), reverse=a.newest_first)
    if not a.redo:
        done = {r[0] for r in con.execute("select list_date from dart_web_day where status = 'done'").fetchall()}
        days = [d for d in days if d not in done]
    print(f"받을 날짜 {len(days)}개", flush=True)

    backoff = [int(x) for x in a.backoff.split(",") if x]
    t0 = time.time()
    for i, d in enumerate(days, 1):
        if a.max_seconds and time.time() - t0 > a.max_seconds:
            print(f"--max-seconds 도달. {len(days) - i + 1}개 남김. 같은 명령으로 이어받는다.", flush=True)
            con.close()
            return 2
        try:
            print(f"[{i}/{len(days)}] " + collect_day(con, d, a.sleep, backoff, a.overwrite), flush=True)
        except Throttled as e:
            con.execute("insert or replace into dart_web_day values (?,?,?,?,?,?,?,?)",
                        [d, "failed", None, None, None, None, str(e), dt.datetime.now().replace(microsecond=0)])
            print(f"멈춤: {e}\n같은 명령으로 이어받는다.", flush=True)
            con.close()
            return 3
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

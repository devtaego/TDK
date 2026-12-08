"""공시 본문 속 예정일 수집 (KIND) — 유상증자 · 기업설명회(IR) · 주주총회소집결의.

무엇을 하나
    회사가 공시 본문에 **적어 둔** 날짜만 그대로 옮긴다. 날짜를 계산하거나 추측하지 않는다.
    라벨을 못 찾으면 그 공시는 `unresolved` 로 검토 큐에 남긴다.

    유상증자결정        납입일 · 신주권교부예정일 · 신주의 상장 예정일
    기업설명회(IR) 개최  1. 일시 → 행사일(시작·종료, 시각) · 게재일시
    주주총회소집결의    일시 → 날짜(시각) · 구분(정기/임시)

본문을 받는 3단계 (data_analysis shared/disclosure/collect_disclosure_schedule.py 와 같은 길, 2026-12-08 실측)
    1) 뷰어  /common/disclsviewer.do?method=search&acptno=<접수번호>
       `#mainDoc` 에 그 공시의 **정정 사슬 전체**가 option 으로 나온다 (원공시 → 정정1 → 정정2 …).
       **이 접수번호의 문서는 `selected` 가 붙은 option 이다. 첫 option 은 원공시다.**
       (첫 option 을 쓰면 정정 공시도 원공시 본문을 받는다. data_analysis 수집기는 첫 option 을 쓴다.)
       value 끝의 `|Y` 는 사슬의 최신 버전이다.
    2) 문서 경로  /common/disclsviewer.do?method=searchContents&docNo=<docNo>   (acptNo 를 같이 보내면 껍데기가 온다)
    3) 본문  setPath('', '<절대 URL>') 의 htm. 문자셋은 meta 를 따른다 (2026 본문은 UTF-8, 옛 본문은 euc-kr).

정정 공시 본문
    맨 앞에 '정정사항' 표(정정항목 · 정정전 · 정정후)가 있고 그 뒤에 고친 본문 전체가 온다.
    같은 라벨(예: '9. 납입일', '1. 일시')이 두 번 나오므로 **'정정전'/'정정후' 머리칸이 있는 표는 통째로 뺀다.**
    본문 표에서 라벨을 못 찾았을 때만 정정사항 표의 '정정후' 값을 쓰고 `from_correction_table` 로 표시한다.

버전 묶기
    뷰어의 정정 사슬 첫 docNo(`chain_first_doc_no`)가 같은 공시들이 한 건의 버전들이다.
    내보낼 때 사슬마다 가장 새 버전만 `is_current = true` 다. 사슬의 최신 버전을 아직 못 받았으면
    (목록 밖에서 정정됐으면) 그 사슬에는 current 가 없고 보고서의 `newer_version_missing` 에 센다.

대상 목록 (둘 중 하나 또는 둘 다)
    --seed-duckdb   analysis-data/duckdb/kind_timed_v2.duckdb 의 kind_timed (2023-12-01 ~ 2026-12-07, 되받기용)
    --list-start/--list-end   KIND 상세검색 (method=searchDetailsSub). 유형 코드는 실측으로 확인했다:
                    주주총회관련 0143 · 증자/감자 0145 → disclosureType01, 기업설명회(IR) 0423 → disclosureType04.
                    다른 파라미터에 넣으면 조용히 0건이 온다.

상태 (DuckDB `fetches.status`)
    no_date     첫째 필드 라벨은 있는데 회사가 날짜를 적지 않았다 ('-', '미정'). 검토 목록에 같이 나간다
    ok          필수 라벨을 다 찾았다 (값이 '-' 여도 라벨이 있으면 찾은 것이다. 예: 신주권교부예정일 '-' = 전자등록)
    partial     첫째 필드는 찾았고 나머지 일부를 못 찾았다
    unresolved  첫째 필드(납입일 / 행사일 / 주총 날짜)를 못 찾았다 → 검토 큐
    error       네트워크·구조 실패 → 다음 실행에서 다시 받는다 (--max-attempts 까지)

이어받기
    공시 한 건마다 바로 저장한다. 중간에 끊어도 다시 실행하면 남은 것만 받는다 (최신 공시부터).
    본문 표 칸은 zlib 으로 압축해 같이 저장한다 → 라벨 규칙을 바꾸면 `--reextract` 로 다시 받지 않고 다시 뽑는다.
"""
from __future__ import annotations

import argparse
import calendar
import datetime as dt
import html as H
import json
import re
import sys
import time
import zlib
from html.parser import HTMLParser
from pathlib import Path

RULE_VERSION = "disclosure-dates-v1"

VIEWER = "https://kind.krx.co.kr/common/disclsviewer.do?method=search&acptno={acptno}"
CONTENTS = "https://kind.krx.co.kr/common/disclsviewer.do?method=searchContents&docNo={doc_no}"
LIST_URL = "https://kind.krx.co.kr/disclosure/details.do"
LIST_REFERER = "https://kind.krx.co.kr/disclosure/details.do?method=searchDetailsMain"
PAGE_SIZE = 100
USER_AGENT = "AIR-disclosure-dates/1.0"

DATE_RE = re.compile(r"(20\d{2})\s*[.년/-]\s*(\d{1,2})\s*[.월/-]\s*(\d{1,2})")
TIME_RE = re.compile(r"(?<!\d)([01]?\d|2[0-3])\s*:\s*([0-5]\d)(?!\d)")
KO_TIME_RE = re.compile(r"(오전|오후)?\s*(\d{1,2})\s*시(?:\s*(\d{1,2})\s*분)?")
TOP_LABEL = re.compile(r"^\d{1,2}\s*\.\s*\S")          # '9. 납입일', '1. 일시' 처럼 번호가 붙은 칸
CORRECTION_HEAD = re.compile(r"^정\s*정\s*[전후]$")
EMPTY_VALUE = re.compile(r"^[-–—\s]*$|^해당\s*(사항)?\s*없음$|^미\s*정$")

# ---------- 공시 유형 ----------
#: 제목 판정. 위에서부터 먼저 맞는 것을 쓴다. exclude 에 걸리면 대상이 아니다.
DOC_TYPES = {
    "RIGHTS_ISSUE": {
        "include": ("유상증자결정",),
        # 철회: 일정이 없어진다. 자회사의 주요경영사항: 자회사 주식이라 이 종목 신주가 아니다.
        "exclude": ("철회", "자회사"),
        "kind_list": ("disclosureType01", "0145"),
    },
    "IR": {
        "include": ("기업설명회",),
        "exclude": ("결과",),                        # 개최 결과는 지난 일이다
        "kind_list": ("disclosureType04", "0423"),
    },
    "SHAREHOLDER_MEETING": {
        "include": ("주주총회소집",),                  # '주주총회소집결의', '주주총회소집 결의'
        "exclude": ("결과", "철회"),
        "kind_list": ("disclosureType01", "0143"),
    },
}


def doc_type_of(title: str | None) -> str | None:
    t = re.sub(r"\s+", "", title or "")
    for code, rule in DOC_TYPES.items():
        if any(k.replace(" ", "") in t for k in rule["include"]):
            if any(x in t for x in rule["exclude"]):
                return None
            return code
    return None


# ---------- 필드 규칙 ----------
#: (필드, 라벨 정규식, 방식). 라벨은 칸 전체와 맞춘다 (fullmatch). 첫째 필드가 그 유형의 필수 필드다.
#: 방식  date  = 라벨 다음 칸들(다음 번호 라벨 전까지, 최대 4칸)에서 첫 날짜
#:       event = 라벨 구역(다음 번호 라벨 전까지)의 날짜를 차례로 시작·종료로, 시각을 차례로 시작·종료로
#:       text  = 라벨 다음 칸 글자
FIELDS = {
    "RIGHTS_ISSUE": [
        ("payment_date", re.compile(r"\d{1,2}\s*\.\s*납\s*입\s*일"), "date"),
        ("share_delivery_date", re.compile(r"\d{1,2}\s*\.\s*신주권\s*교부\s*예정일"), "date"),
        ("listing_date", re.compile(r"\d{1,2}\s*\.\s*신주의\s*상장\s*예정일"), "date"),
    ],
    "IR": [
        ("event_date", re.compile(r"\d{1,2}\s*\.\s*일\s*시(\s*및\s*장\s*소)?"), "event"),
        ("posted_date", re.compile(r"게재\s*일시"), "date"),
    ],
    "SHAREHOLDER_MEETING": [
        ("meeting_date", re.compile(r"\d{1,2}\s*\.\s*일\s*시"), "event"),
        ("meeting_kind", re.compile(r"\d{1,2}\s*\.\s*구\s*분"), "text"),
    ],
}
#: 이 필드는 못 찾아도 partial 로 치지 않는다 (서식마다 있기도 없기도 하다).
OPTIONAL_FIELDS = {"posted_date", "meeting_kind", "share_delivery_date"}


class FetchError(Exception):
    """본문을 받지 못했다 (다음 실행에서 다시 시도)."""


# ---------- HTML ----------
def decode(raw: bytes) -> str:
    """meta charset 을 먼저 따르고, 없으면 UTF-8 → cp949 순으로 엄격하게 시도한다."""
    m = re.search(rb"charset\s*=\s*[\"']?([\w-]+)", raw[:4000], re.I)
    tried = []
    if m:
        tried.append(m.group(1).decode("ascii", "ignore").lower())
    for enc in tried + ["utf-8", "cp949"]:
        try:
            return raw.decode("cp949" if enc in ("euc-kr", "ks_c_5601-1987") else enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("cp949", "replace")


class _Cells(HTMLParser):
    """표 칸 글자를 (가장 안쪽 표 번호, 글자) 로 모은다."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[int] = []
        self.count = 0
        self.cells: list[tuple[int, str]] = []
        self._buf: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.count += 1
            self.stack.append(self.count)
        elif tag in ("td", "th"):
            self._buf = []
        elif tag in ("br", "p", "div") and self._buf is not None:
            self._buf.append(" ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._buf is not None:
            text = re.sub(r"\s+", " ", "".join(self._buf).replace("\xa0", " ")).strip()
            if text:
                self.cells.append((self.stack[-1] if self.stack else 0, text))
            self._buf = None
        elif tag == "table" and self.stack:
            self.stack.pop()

    def handle_data(self, data):
        if self._buf is not None:
            self._buf.append(data)


def table_cells(body_html: str) -> list[tuple[int, str]]:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", body_html, flags=re.S | re.I)
    p = _Cells()
    p.feed(text)
    p.close()
    return p.cells


def split_correction(cells: list[tuple[int, str]]) -> tuple[list[str], list[str]]:
    """(본문 칸, 정정사항 표 칸). '정정전'/'정정후' 머리칸이 있는 표가 정정사항 표다."""
    corr_tables = {t for t, c in cells if CORRECTION_HEAD.match(c)}
    body = [c for t, c in cells if t not in corr_tables]
    corr = [c for t, c in cells if t in corr_tables]
    return body, corr


# ---------- 뷰어 ----------
def parse_viewer(viewer_html: str) -> dict:
    """뷰어 페이지의 #mainDoc → 이 접수번호의 docNo 와 정정 사슬."""
    sel = re.search(r"<select[^>]*id=[\"']mainDoc[\"'].*?</select>", viewer_html, re.S | re.I)
    if not sel:
        raise FetchError("뷰어 페이지에 #mainDoc 이 없다")
    opts = re.findall(r"<option\s+value=['\"](\d{14})\|([YN])['\"]\s*(selected)?", sel.group(0), re.I)
    if not opts:
        raise FetchError("#mainDoc 에 문서 option 이 없다")
    chosen = [d for d, _, s in opts if s]
    if not chosen:
        if len(opts) != 1:
            raise FetchError(f"selected option 이 없고 문서가 {len(opts)}개다")
        chosen = [opts[0][0]]
    latest = [d for d, y, _ in opts if y.upper() == "Y"]
    return {"doc_no": chosen[0], "chain_first_doc_no": opts[0][0],
            "chain_latest_doc_no": latest[-1] if latest else opts[-1][0], "chain_len": len(opts)}


def resolve_body_url(contents_html: str) -> str:
    m = re.search(r"setPath\('[^']*','(https://[^']+)'", contents_html)
    if not m:
        raise FetchError("setPath 를 찾지 못했다 (searchContents 에 acptNo 를 같이 보내지 않았는지 확인)")
    return m.group(1)


# ---------- 값 뽑기 ----------
def to_date(text: str) -> str | None:
    m = DATE_RE.search(text or "")
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= mo <= 12 and 1 <= d <= calendar.monthrange(y, mo)[1]):
        return None
    return "%04d-%02d-%02d" % (y, mo, d)


def to_times(text: str) -> list[str]:
    """'14:00', '14 : 00', '오전 10시', '오후 2시 30분' → 'HH:MM'. 없으면 빈 목록."""
    text = text or ""
    out = ["%02d:%s" % (int(h), m) for h, m in TIME_RE.findall(text)]
    if out:
        return out
    for ampm, h, m in KO_TIME_RE.findall(text):
        h = int(h)
        if ampm == "오후" and h < 12:
            h += 12
        if h <= 23:
            out.append("%02d:%02d" % (h, int(m or 0)))
    return out


def _section(cells: list[str], i: int, limit: int) -> list[str]:
    out = []
    for c in cells[i + 1:i + 1 + limit]:
        if TOP_LABEL.match(c):
            break
        out.append(c)
    return out


def _find(cells: list[str], label: re.Pattern) -> list[int]:
    return [i for i, c in enumerate(cells) if label.fullmatch(c.rstrip(" :："))]


def _value(cells: list[str], i: int, mode: str) -> dict | None:
    if mode == "text":
        sec = _section(cells, i, 1)
        return {"value_text": sec[0]} if sec else None
    if mode == "date":
        sec = _section(cells, i, 4)
        for c in sec:
            d = to_date(c)
            if d:
                return {"date": d, "value_text": c}
        if sec and EMPTY_VALUE.match(sec[0]):
            return {"date": None, "value_text": sec[0]}          # 라벨은 있고 값이 '-'
        return None
    # event: 날짜는 시작·종료, 시각은 시작·종료
    sec = _section(cells, i, 12)
    dates = [d for d in (to_date(c) for c in sec) if d]
    times = [t for c in sec for t in to_times(c)]
    if not dates:
        if any(EMPTY_VALUE.match(c) for c in sec):          # '날짜 - / 시간 미정': 라벨은 있고 날짜를 안 적었다
            return {"date": None, "end_date": None, "time": None, "end_time": None,
                    "value_text": " | ".join(sec)[:300]}
        return None
    return {"date": dates[0], "end_date": dates[1] if len(dates) > 1 else None,
            "time": times[0] if times else None, "end_time": times[1] if len(times) > 1 else None,
            "value_text": " | ".join(sec)[:300]}


def _from_correction(corr: list[str], label: re.Pattern, mode: str) -> dict | None:
    """정정사항 표의 행: 항목 · (사유) · 정정전 · 정정후. 정정후 = 그 행의 마지막 날짜."""
    for i in _find(corr, label):
        row = []
        for c in corr[i + 1:i + 5]:
            if TOP_LABEL.match(c) or label.fullmatch(c):
                break
            row.append(c)
        dates = [d for d in (to_date(c) for c in row) if d]
        if mode in ("date", "event") and len(dates) >= 2:
            last = [c for c in row if to_date(c)][-1]
            got = {"date": dates[-1], "value_text": last}
            if mode == "event":
                t = to_times(last)
                got.update(end_date=None, time=t[0] if t else None, end_time=None)
            return got
    return None


def extract_dates(body_html: str, doc_type: str) -> dict:
    """본문 → {필드: 값}. 값이 없으면 그 필드는 빠진다."""
    cells = table_cells(body_html)
    return extract_from_cells(cells, doc_type)


def extract_from_cells(cells: list[tuple[int, str]], doc_type: str) -> dict:
    body, corr = split_correction(cells)
    out = {}
    for field, label, mode in FIELDS[doc_type]:
        got = None
        for i in _find(body, label):
            got = _value(body, i, mode)
            if got:
                break
        if got is None and corr:
            got = _from_correction(corr, label, mode)
            if got:
                got["from_correction_table"] = True
        if got is not None:
            out[field] = got
    return out


def status_of(doc_type: str, found: dict) -> tuple[str, str | None]:
    fields = [f for f, _, _ in FIELDS[doc_type]]
    if fields[0] not in found:
        return "unresolved", f"'{fields[0]}' 라벨 또는 날짜가 없다"
    if found[fields[0]].get("date") is None:
        return "no_date", f"'{fields[0]}' 라벨은 있고 날짜를 적지 않았다: {found[fields[0]].get('value_text')}"[:300]
    missing = [f for f in fields[1:] if f not in found and f not in OPTIONAL_FIELDS]
    if missing:
        return "partial", "없는 필드: " + ", ".join(missing)
    return "ok", None


# ---------- 목록 ----------
def parse_list_rows(list_html: str) -> list[dict]:
    """KIND 상세검색 목록 HTML → 행. 정정 공시는 제목 앞 '[정정]' 표시로 안다."""
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", list_html, re.S):
        ac = re.search(r"openDisclsViewer\('(\d{14})'", tr)
        if not ac:
            continue
        tm = re.search(r'<td class="txc">(\d{4}-\d{2}-\d{2} \d{2}:\d{2})</td>', tr)
        cc = re.search(r"companysummary_open\('(\w+)'\)", tr)
        nm = re.search(r"companysummary_open\('\w+'\)[^>]*title='([^']*)'", tr)
        ti = re.search(r"openDisclsViewer\('\d{14}',''\)\" title='([^']*)'", tr)
        mk = re.search(r"class='vmiddle legend' alt='(유가증권|코스닥|코넥스)'", tr)
        out.append({"acptno": ac.group(1), "filed_at": tm.group(1) if tm else None,
                    "kind_code": cc.group(1) if cc else None,
                    "name": H.unescape(nm.group(1)).strip() if nm else None,
                    "title": H.unescape(ti.group(1)).strip() if ti else None,
                    "is_correction": "[정정]" in tr,
                    "market": mk.group(1) if mk else None})
    return out


def list_kind(session, doc_type: str, start: dt.date, end: dt.date, sleep: float) -> list[dict]:
    param, code = DOC_TYPES[doc_type]["kind_list"]
    rows, seen = [], set()
    for page in range(1, 500):
        form = {"method": "searchDetailsSub", "forward": "details_sub", "pageIndex": str(page),
                "currentPageSize": str(PAGE_SIZE), "orderMode": "", "orderStat": "",
                "disclosureType01": "", "disclosureType03": "", "disclosureType04": "",
                "searchCodeType": "", "repIsuSrtCd": "", "allRepIsuSrtCd": "", "searchCorpName": "",
                "fromDate": start.isoformat(), "toDate": end.isoformat(), "reportNm": "", "reportCd": ""}
        form[param] = code
        resp = session.post(LIST_URL, data=form, timeout=60, headers={
            "Referer": LIST_REFERER, "X-Requested-With": "XMLHttpRequest",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"})
        resp.raise_for_status()
        got = parse_list_rows(resp.content.decode("utf-8", "replace"))
        new = [r for r in got if r["acptno"] not in seen]
        if not new:
            break
        seen.update(r["acptno"] for r in new)
        rows.extend(r for r in new if doc_type_of(r["title"]) == doc_type)
        if len(got) < PAGE_SIZE:
            break
        time.sleep(sleep)
    return rows


# ---------- 저장소 ----------
SCHEMA = """
create table if not exists targets (
  acptno varchar primary key, filed_at varchar, kind_code varchar, name varchar, title varchar,
  doc_type varchar, is_correction boolean, market varchar, source varchar, added_at timestamp);
create table if not exists fetches (
  acptno varchar primary key, status varchar, attempts integer, reason varchar,
  doc_no varchar, chain_first_doc_no varchar, chain_latest_doc_no varchar, chain_len integer,
  body_url varchar, cells_z blob, rule_version varchar, fetched_at timestamp);
create table if not exists dates (
  acptno varchar, field varchar, date date, end_date date, time varchar, end_time varchar,
  value_text varchar, from_correction_table boolean, rule_version varchar,
  primary key (acptno, field));
"""


def connect(db_path: Path):
    import duckdb
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    con.execute(SCHEMA)
    return con


def add_targets(con, rows: list[dict], source: str) -> int:
    now = dt.datetime.now()
    have = {a for (a,) in con.execute("select acptno from targets").fetchall()}
    new = {}
    for r in rows:
        t = doc_type_of(r.get("title"))
        if t and r["acptno"] not in have:
            new[r["acptno"]] = [r["acptno"], r.get("filed_at"), r.get("kind_code"), r.get("name"), r.get("title"), t,
                                bool(r.get("is_correction")), r.get("market"), source, now]
    if new:
        con.executemany("insert into targets values (?,?,?,?,?,?,?,?,?,?)", list(new.values()))
    return len(new)


def seed_rows(seed_db: Path) -> list[dict]:
    import duckdb
    src = duckdb.connect(str(seed_db), read_only=True)
    try:
        q = ("select acptno, time, kind_code, name, title, is_correction from kind_timed "
             "where title like '%유상증자결정%' or title like '%기업설명회%' or title like '%주주총회소집%'")
        return [{"acptno": a, "filed_at": t, "kind_code": k, "name": n, "title": ti, "is_correction": c}
                for a, t, k, n, ti, c in src.execute(q).fetchall()]
    finally:
        src.close()


def pending(con, types, since, until, max_attempts, limit):
    q = ("select t.acptno, t.doc_type from targets t left join fetches f using (acptno) "
         "where (f.acptno is null or (f.status = 'error' and f.attempts < ?))")
    args: list = [max_attempts]
    if types:
        q += " and t.doc_type in (" + ",".join("?" * len(types)) + ")"
        args += list(types)
    if since:
        q += " and t.filed_at >= ?"
        args.append(since.isoformat())
    if until:
        q += " and t.filed_at < ?"
        args.append((until + dt.timedelta(days=1)).isoformat())
    q += " order by t.filed_at desc, t.acptno desc"
    if limit:
        q += f" limit {int(limit)}"
    return con.execute(q, args).fetchall()


def pack_cells(cells: list[tuple[int, str]]) -> bytes:
    return zlib.compress(json.dumps(cells, ensure_ascii=False).encode("utf-8"), 9)


def unpack_cells(blob: bytes) -> list[tuple[int, str]]:
    return [tuple(x) for x in json.loads(zlib.decompress(blob).decode("utf-8"))]


def save_result(con, acptno: str, doc_type: str, meta: dict, cells, found: dict | None, err: str | None):
    prev = con.execute("select attempts from fetches where acptno = ?", [acptno]).fetchone()
    attempts = (prev[0] if prev else 0) + 1
    if err is not None:
        status, reason = "error", err
    else:
        status, reason = status_of(doc_type, found)
    con.execute("begin")
    con.execute("delete from fetches where acptno = ?", [acptno])
    con.execute("insert into fetches values (?,?,?,?,?,?,?,?,?,?,?,?)",
                [acptno, status, attempts, reason, meta.get("doc_no"), meta.get("chain_first_doc_no"),
                 meta.get("chain_latest_doc_no"), meta.get("chain_len"), meta.get("body_url"),
                 pack_cells(cells) if cells else None, RULE_VERSION, dt.datetime.now()])
    write_dates(con, acptno, found or {})
    con.execute("commit")
    return status


def write_dates(con, acptno: str, found: dict):
    con.execute("delete from dates where acptno = ?", [acptno])
    for field, v in found.items():
        con.execute("insert into dates values (?,?,?,?,?,?,?,?,?)",
                    [acptno, field, v.get("date"), v.get("end_date"), v.get("time"), v.get("end_time"),
                     v.get("value_text"), bool(v.get("from_correction_table")), RULE_VERSION])


def fetch_one(session, acptno: str, doc_type: str, sleep: float) -> tuple[dict, list, dict]:
    viewer = session.get(VIEWER.format(acptno=acptno), timeout=20)
    viewer.raise_for_status()
    meta = parse_viewer(decode(viewer.content))
    time.sleep(sleep)
    contents = session.get(CONTENTS.format(doc_no=meta["doc_no"]), timeout=20)
    contents.raise_for_status()
    meta["body_url"] = resolve_body_url(decode(contents.content))
    time.sleep(sleep)
    body = session.get(meta["body_url"], timeout=30)
    body.raise_for_status()
    cells = table_cells(decode(body.content))
    if not cells:
        raise FetchError("본문에 표 칸이 없다")
    return meta, cells, extract_from_cells(cells, doc_type)


def reextract(con) -> int:
    rows = con.execute("select f.acptno, t.doc_type, f.cells_z, f.attempts from fetches f join targets t using (acptno) "
                       "where f.cells_z is not null").fetchall()
    for acptno, doc_type, blob, _ in rows:
        found = extract_from_cells(unpack_cells(blob), doc_type)
        status, reason = status_of(doc_type, found)
        con.execute("begin")
        con.execute("update fetches set status = ?, reason = ?, rule_version = ? where acptno = ?",
                    [status, reason, RULE_VERSION, acptno])
        write_dates(con, acptno, found)
        con.execute("commit")
    return len(rows)


# ---------- 내보내기 ----------
EXPORT_SQL = """
with f as (
  select f.*, t.filed_at, t.kind_code, t.name, t.title, t.doc_type, t.is_correction, t.market
  from fetches f join targets t using (acptno) where f.status in ('ok', 'partial')),
chain as (
  select chain_first_doc_no, max(chain_latest_doc_no) as latest_known, max(doc_no) as newest_fetched
  from f group by 1)
select f.acptno, f.filed_at, f.kind_code, f.name, f.title, f.doc_type, f.is_correction, f.market,
       f.doc_no, f.chain_first_doc_no, f.chain_len,
       (f.doc_no = c.latest_known) as is_current,
       d.field, d.date, d.end_date, d.time, d.end_time, d.value_text, d.from_correction_table,
       f.status, d.rule_version
from f join chain c using (chain_first_doc_no)
join dates d using (acptno)
order by f.filed_at desc, f.acptno, d.field
"""


def export(con, out_root: Path, seed_parquet: Path | None) -> dict:
    import pandas as pd

    df = con.execute(EXPORT_SQL).df()
    df["stock_code"] = None
    kind_map = out_root / "evidence" / "disclosure" / "kind_full_map.json"
    if kind_map.exists():
        m = {r["kind_code"]: r["stock_code"] for r in json.loads(kind_map.read_text(encoding="utf-8"))
             if r.get("kind_code") and r.get("stock_code")}
        df["stock_code"] = df["kind_code"].map(m)
    df["rcept_no"] = None
    if seed_parquet and seed_parquet.exists():
        seed = pd.read_parquet(seed_parquet, columns=["rcept_no", "kind_acptno"]).dropna()
        df["rcept_no"] = df["acptno"].map(dict(zip(seed["kind_acptno"], seed["rcept_no"])))

    pq = out_root / "parquet" / "disclosure" / "disclosure_dates.parquet"
    pq.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(pq, index=False)

    ev = out_root / "evidence" / "disclosure"
    ev.mkdir(parents=True, exist_ok=True)
    review = con.execute(
        "select t.acptno, t.filed_at, t.name, t.title, t.doc_type, f.status, f.attempts, f.reason, f.doc_no "
        "from fetches f join targets t using (acptno) where f.status in ('unresolved', 'partial', 'error', 'no_date') "
        "order by t.filed_at desc").df()
    review.to_csv(ev / "disclosure_dates_review.csv", index=False, encoding="utf-8-sig")

    by_type = con.execute(
        "select t.doc_type, count(*) as targets, count(f.acptno) as fetched, "
        "count(*) filter (where f.status = 'ok') as ok, count(*) filter (where f.status = 'partial') as partial, "
        "count(*) filter (where f.status = 'unresolved') as unresolved, "
        "count(*) filter (where f.status = 'no_date') as no_date, "
        "count(*) filter (where f.status = 'error') as error, min(t.filed_at) as first_filed, "
        "max(t.filed_at) as last_filed from targets t left join fetches f using (acptno) group by 1 order by 1"
    ).df().to_dict("records")
    fields = con.execute(
        "select t.doc_type, d.field, count(*) as rows, count(d.date) as with_date, "
        "count(*) filter (where d.from_correction_table) as from_correction_table "
        "from dates d join targets t using (acptno) group by 1, 2 order by 1, 2").df().to_dict("records")
    cur = df.drop_duplicates("acptno")
    chains = cur.groupby("chain_first_doc_no")["is_current"].any()
    report = {
        "rule_version": RULE_VERSION,
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "by_type": by_type,
        "fields": fields,
        "exported_rows": int(len(df)),
        "exported_disclosures": int(cur["acptno"].nunique()),
        "chains": int(len(chains)),
        "newer_version_missing": int((~chains).sum()),
        "stock_code_mapped": int(cur["stock_code"].notna().sum()),
        "rcept_no_mapped": int(cur["rcept_no"].notna().sum()),
        "files": {"parquet": "parquet/disclosure/disclosure_dates.parquet",
                  "review": "evidence/disclosure/disclosure_dates_review.csv"},
    }
    (ev / "disclosure_dates_check.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    return report


# ---------- 실행 ----------
def main(argv=None) -> int:
    import requests

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out-root", type=Path, required=True, help="analysis-data 폴더")
    ap.add_argument("--db", type=Path, default=None, help="진행 DB (기본: <out-root>/duckdb/disclosure_dates.duckdb)")
    ap.add_argument("--seed-duckdb", type=Path, default=None, help="kind_timed_v2.duckdb 에서 대상 추가")
    ap.add_argument("--list-start", type=dt.date.fromisoformat, default=None, help="KIND 목록에서 대상 추가 (시작일)")
    ap.add_argument("--list-end", type=dt.date.fromisoformat, default=None, help="KIND 목록 끝일 (기본: 오늘)")
    ap.add_argument("--types", nargs="*", choices=list(DOC_TYPES), default=None, help="받을 유형 (기본: 셋 다)")
    ap.add_argument("--since", type=dt.date.fromisoformat, default=None, help="이 날 이후 공시만 받는다")
    ap.add_argument("--until", type=dt.date.fromisoformat, default=None, help="이 날까지 공시만 받는다")
    ap.add_argument("--limit", type=int, default=None, help="이번 실행에서 받을 공시 수 상한")
    ap.add_argument("--sleep", type=float, default=0.3, help="요청 사이 간격(초). 공시 1건 = 요청 3번")
    ap.add_argument("--max-attempts", type=int, default=3)
    ap.add_argument("--no-fetch", action="store_true", help="대상만 추가하고 받지 않는다")
    ap.add_argument("--reextract", action="store_true", help="저장된 표 칸으로 다시 뽑기만 한다 (네트워크 없음)")
    args = ap.parse_args(argv)

    db = args.db or args.out_root / "duckdb" / "disclosure_dates.duckdb"
    con = connect(db)
    seed_parquet = args.out_root / "parquet" / "disclosure" / "kind_time_seed.parquet"

    if args.reextract:
        n = reextract(con)
        print(f"다시 뽑음: {n}건 ({RULE_VERSION})")
    else:
        with requests.Session() as s:
            s.headers["User-Agent"] = USER_AGENT
            if args.seed_duckdb:
                n = add_targets(con, seed_rows(args.seed_duckdb), "kind_timed_v2")
                print(f"대상 추가 (kind_timed_v2): {n}건")
            if args.list_start:
                end = args.list_end or dt.date.today()
                for t in args.types or DOC_TYPES:
                    rows = list_kind(s, t, args.list_start, end, args.sleep)
                    n = add_targets(con, rows, "kind_list")
                    print(f"대상 추가 (KIND 목록 {t} {args.list_start}~{end}): 목록 {len(rows)}건, 새 대상 {n}건")
            if not args.no_fetch:
                todo = pending(con, args.types, args.since, args.until, args.max_attempts, args.limit)
                print(f"받을 공시 {len(todo)}건 (최신부터, 1건 = 요청 3번, 간격 {args.sleep}초)")
                counts: dict[str, int] = {}
                t0 = time.time()
                try:
                    for i, (acptno, doc_type) in enumerate(todo, 1):
                        meta, cells, found, err = {}, None, None, None
                        try:
                            meta, cells, found = fetch_one(s, acptno, doc_type, args.sleep)
                        except Exception as e:  # noqa: BLE001 — 한 건 실패로 전체를 멈추지 않는다
                            err = f"{type(e).__name__}: {e}"[:300]
                        st = save_result(con, acptno, doc_type, meta, cells, found, err)
                        counts[st] = counts.get(st, 0) + 1
                        if i % 50 == 0 or i == len(todo):
                            rate = (time.time() - t0) / i
                            left = (len(todo) - i) * rate / 60
                            print(f"  {i}/{len(todo)} {counts}  남은 시간 약 {left:.0f}분", flush=True)
                        time.sleep(args.sleep)
                except KeyboardInterrupt:
                    print("중단: 여기까지 저장했다. 다시 실행하면 이어서 받는다.")
    report = export(con, args.out_root, seed_parquet)
    con.close()
    for r in report["by_type"]:
        print(f"  {r['doc_type']}: 대상 {r['targets']} · 받음 {r['fetched']} · ok {r['ok']} · partial {r['partial']} "
              f"· no_date {r['no_date']} · unresolved {r['unresolved']} · error {r['error']}")
    print(f"  내보냄 {report['exported_disclosures']}건 → {report['files']['parquet']} "
          f"(사슬 {report['chains']}, 최신 버전 못 받은 사슬 {report['newer_version_missing']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""KIND 결산실적공시 예고 → 공시 예정일 수집.

무엇을 하나
    회사가 **공표한** 결산실적 공시예정일을 그대로 받아 온다.
    **날짜를 계산하거나 예측하지 않는다.** 법정기한 역산과 과거 패턴 추정은 이 프로젝트
    범위가 아니다 (docs/01-architecture.md).

KIND 본문을 받는 3단계 (2026-12-06 실측 확인)
    1) 뷰어 페이지          /common/disclsviewer.do?method=search&acptno=<acptno>
       → `#mainDoc` 의 option value 가 "<docNo>|Y" 다. '|' 로 끊어 docNo 를 얻는다.
    2) 문서 경로 조회        /common/disclsviewer.do?method=searchContents&docNo=<docNo>
       → 응답 JS 안에 parent.setPath('','<본문 절대 URL>', ...) 가 있다.
       **acptNo 를 함께 보내면 껍데기가 온다. docNo 만 보낸다.**
    3) 본문                  위에서 얻은 /external/<연>/<월>/<일>/<접수 6자리>/<docNo>/<파일>.htm
       → euc-kr 로 인코딩된 표. 라벨이 붙어 있다.

본문 표 구조
    1. 회사명 / 2. 결산대상기간(시작일·종료일) / **3. 결산실적 공시예정일** / 4. 기타

예정일을 못 찾으면
    추측하지 않는다. `unresolved` 로 분류해 검토 큐로 보낸다.
"""
import argparse
import csv
import json
import re
import time
from pathlib import Path

TITLE_PATTERNS = ("결산실적공시 예고",)          # 실측: 이 두 제목뿐이다
SCHEDULE_LABEL = "공시예정일"
PERIOD_LABEL = "결산대상기간"
COMPANY_LABEL = "회사명"
DATE_RE = re.compile(r"(20\d{2})\s*[.년/-]\s*(\d{1,2})\s*[.월/-]\s*(\d{1,2})")

VIEWER = "https://kind.krx.co.kr/common/disclsviewer.do?method=search&acptno={acptno}"
CONTENTS = "https://kind.krx.co.kr/common/disclsviewer.do?method=searchContents&docNo={doc_no}"


class ExtractionFailed(Exception):
    """본문에서 예정일을 찾지 못했다. 추측하지 않는다."""


def decode(raw: bytes) -> str:
    for enc in ("euc-kr", "cp949", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def resolve_doc_no(viewer_html: str) -> str:
    """뷰어 페이지에서 docNo 를 뽑는다. acptno 와 다른 번호다."""
    m = re.search(r"<option[^>]*value=['\"](\d{14})\|", viewer_html)
    if not m:
        raise ExtractionFailed("뷰어 페이지에 docNo(#mainDoc option)가 없다")
    return m.group(1)


def resolve_body_url(contents_html: str) -> str:
    """searchContents 응답의 setPath 에서 본문 절대 URL 을 뽑는다."""
    m = re.search(r"setPath\('[^']*','(https://[^']+)'", contents_html)
    if not m:
        raise ExtractionFailed(
            "setPath 를 찾지 못했다. searchContents 에 acptNo 를 함께 보내지 않았는지 확인한다")
    return m.group(1)


def table_cells(body_html: str) -> list[str]:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", body_html, flags=re.S | re.I)
    cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", c)).strip()
             for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", text, flags=re.S | re.I)]
    return [c for c in cells if c]


def _date_after(cells: list[str], index: int) -> str | None:
    for c in cells[index + 1:index + 4]:
        m = DATE_RE.search(c)
        if m:
            return "%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


def extract_schedule(body_html: str) -> dict:
    """라벨을 보고 뽑는다. 위치에 기대지 않는다."""
    cells = table_cells(body_html)
    out = {"company": None, "period_start": None, "period_end": None, "scheduled_date": None}

    for i, c in enumerate(cells):
        if COMPANY_LABEL in c and out["company"] is None and i + 1 < len(cells):
            out["company"] = cells[i + 1]
        if PERIOD_LABEL in c:
            for j, label in ((i, "시작일"), (i, "종료일")):
                for k in range(j, min(j + 6, len(cells))):
                    if cells[k] == label:
                        key = "period_start" if label == "시작일" else "period_end"
                        out[key] = _date_after(cells, k)
                        break
        if SCHEDULE_LABEL in c and out["scheduled_date"] is None:
            out["scheduled_date"] = _date_after(cells, i)

    if not out["scheduled_date"]:
        raise ExtractionFailed(f"'{SCHEDULE_LABEL}' 라벨 뒤에 날짜가 없다")
    return out


def select_preannouncements(con, limit: int | None = None) -> list[dict]:
    """로컬 KIND DuckDB 에서 예고 공시를 고른다."""
    like = " or ".join(f"title like '%{p}%'" for p in TITLE_PATTERNS)
    sql = f"select acptno, time, name, title from kind_timed where {like} order by time desc"
    if limit:
        sql += f" limit {int(limit)}"
    cols = ("acptno", "time", "name", "title")
    return [dict(zip(cols, r)) for r in con.execute(sql).fetchall()]


def fetch_one(session, acptno: str) -> dict:
    viewer = session.get(VIEWER.format(acptno=acptno), timeout=20)
    doc_no = resolve_doc_no(decode(viewer.content))
    contents = session.get(CONTENTS.format(doc_no=doc_no), timeout=20)
    body_url = resolve_body_url(decode(contents.content))
    body = session.get(body_url, timeout=25)
    got = extract_schedule(decode(body.content))
    got.update(acptno=acptno, doc_no=doc_no, body_url=body_url)
    return got


def main() -> int:
    import duckdb
    import requests
    from air_paths import duckdb_path

    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=30, help="처리할 공시 수")
    ap.add_argument("--out", type=Path, default=Path("./out"))
    ap.add_argument("--sleep", type=float, default=0.7, help="요청 간격(초)")
    args = ap.parse_args()

    with duckdb.connect(str(duckdb_path("kind_timed_v2.duckdb", must_exist=True)),
                        read_only=True) as con:
        rows = select_preannouncements(con, args.limit)
    print(f"예고 공시 {len(rows)}건 처리")

    ok, unresolved = [], []
    with requests.Session() as session:
        session.headers["User-Agent"] = "AIR-disclosure-schedule/1.0"
        for i, r in enumerate(rows, 1):
            try:
                got = fetch_one(session, r["acptno"])
                got.update(filer_name=r["name"], filed_at=r["time"], title=r["title"])
                ok.append(got)
            except Exception as e:                      # noqa: BLE001
                unresolved.append({**r, "reason": f"{type(e).__name__}: {e}"})
            if i % 10 == 0:
                print(f"  {i}/{len(rows)} (성공 {len(ok)}, 미해결 {len(unresolved)})")
            time.sleep(args.sleep)

    args.out.mkdir(parents=True, exist_ok=True)
    if ok:
        with (args.out / "disclosure_schedule.csv").open("w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=list(ok[0]))
            w.writeheader(); w.writerows(ok)
    if unresolved:
        with (args.out / "disclosure_schedule_unresolved.csv").open("w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=list(unresolved[0]))
            w.writeheader(); w.writerows(unresolved)
    report = {"처리": len(rows), "성공": len(ok), "미해결": len(unresolved),
              "커버리지": round(100 * len(ok) / len(rows), 1) if rows else None}
    (args.out / "disclosure_schedule_manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for k, v in report.items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

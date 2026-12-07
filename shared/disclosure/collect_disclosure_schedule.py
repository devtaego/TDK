"""KIND 결산실적공시 예고 → 공시 예정일 수집.

무엇을 하나
    회사가 **공표한** 결산실적 공시예정일을 그대로 받아 온다.
    **날짜를 계산하거나 예측하지 않는다.** 법정기한 역산과 과거 패턴 추정은 이 프로젝트
    범위가 아니다 (docs/01-architecture.md).

예고 공시 목록 (2026-12-07부터 이 파일이 직접 받는다)
    KIND 상세검색 /disclosure/details.do (method=searchDetailsSub) 에 공정공시 유형 0205
    (결산실적공시예고)만 넣어 기간별로 받는다. 예전에는 KIND 시각 수집기(collect_kind_timed.py)가
    만든 DuckDB 에서 골랐는데, 그 수집기는 삭제했다 (공시 시각은 DART 웹 목록으로 옮김).
    유형 코드는 반드시 disclosureType03 에 넣는다. 다른 파라미터에 넣으면 조용히 0건이 온다.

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
import datetime as dt
import html as H
import json
import re
import time
from pathlib import Path

TITLE_PATTERNS = ("결산실적공시 예고",)          # 실측: 이 두 제목뿐이다
SCHEDULE_LABEL = "공시예정일"
PERIOD_LABEL = "결산대상기간"
COMPANY_LABEL = "회사명"
DATE_RE = re.compile(r"(20\d{2})\s*[.년/-]\s*(\d{1,2})\s*[.월/-]\s*(\d{1,2})")

LIST_URL = "https://kind.krx.co.kr/disclosure/details.do"
LIST_REFERER = "https://kind.krx.co.kr/disclosure/details.do?method=searchDetailsMain"
PREANNOUNCE_TYPE = "0205"                    # 공정공시(disclosureType03) 결산실적공시예고
PAGE_SIZE = 100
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


def parse_list_rows(list_html: str) -> list[dict]:
    """KIND 상세검색 목록 HTML → 행 (접수번호, 공시 시각, KIND 회사코드, 회사명, 제목)."""
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", list_html, re.S):
        ac = re.search(r"openDisclsViewer\('(\d{14})'", tr)
        if not ac:
            continue
        tm = re.search(r'<td class="txc">(\d{4}-\d{2}-\d{2} \d{2}:\d{2})</td>', tr)
        cc = re.search(r"companysummary_open\('(\w+)'\)", tr)
        nm = re.search(r"companysummary_open\('\w+'\)[^>]*title='([^']*)'", tr)
        ti = re.search(r"openDisclsViewer\('\d{14}',''\)\" title='([^']*)'", tr)
        out.append({"acptno": ac.group(1), "time": tm.group(1) if tm else None,
                    "kind_code": cc.group(1) if cc else None,
                    "name": H.unescape(nm.group(1)).strip() if nm else None,
                    "title": H.unescape(ti.group(1)).strip() if ti else None})
    return out


def list_preannouncements(session, start: dt.date, end: dt.date, sleep: float = 0.7) -> list[dict]:
    """기간 안의 결산실적공시 예고 목록을 KIND 에서 받는다. 최신 순."""
    rows, seen = [], set()
    for page in range(1, 200):
        form = {"method": "searchDetailsSub", "forward": "details_sub", "pageIndex": str(page),
                "currentPageSize": str(PAGE_SIZE), "orderMode": "", "orderStat": "",
                "disclosureType01": "", "disclosureType03": PREANNOUNCE_TYPE, "disclosureType04": "",
                "searchCodeType": "", "repIsuSrtCd": "", "allRepIsuSrtCd": "", "searchCorpName": "",
                "fromDate": start.isoformat(), "toDate": end.isoformat(), "reportNm": "", "reportCd": ""}
        resp = session.post(LIST_URL, data=form, timeout=60, headers={
            "Referer": LIST_REFERER, "X-Requested-With": "XMLHttpRequest",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"})
        got = parse_list_rows(resp.content.decode("utf-8", "replace"))
        new = [r for r in got if r["acptno"] not in seen]
        if not new:            # 마지막 쪽을 넘으면 같은 행이 반복된다
            break
        seen.update(r["acptno"] for r in new)
        rows.extend(r for r in new if any(p in (r["title"] or "") for p in TITLE_PATTERNS))
        if len(got) < PAGE_SIZE:
            break
        time.sleep(sleep)
    return sorted(rows, key=lambda r: r["time"] or "", reverse=True)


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
    import requests

    today = dt.date.today()
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=dt.date.fromisoformat, default=today - dt.timedelta(days=30),
                    help="예고 공시 검색 시작일 YYYY-MM-DD (기본: 30일 전)")
    ap.add_argument("--end", type=dt.date.fromisoformat, default=today, help="검색 끝일 (기본: 오늘)")
    ap.add_argument("--limit", type=int, default=None, help="처리할 공시 수 상한 (기본: 전부)")
    ap.add_argument("--out", type=Path, default=Path("./out"))
    ap.add_argument("--sleep", type=float, default=0.7, help="요청 간격(초)")
    args = ap.parse_args()

    ok, unresolved = [], []
    with requests.Session() as session:
        session.headers["User-Agent"] = "AIR-disclosure-schedule/1.0"
        rows = list_preannouncements(session, args.start, args.end, args.sleep)
        if args.limit:
            rows = rows[:args.limit]
        print(f"예고 공시 {len(rows)}건 처리 ({args.start} ~ {args.end})")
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
    report = {"기간": f"{args.start} ~ {args.end}", "처리": len(rows), "성공": len(ok), "미해결": len(unresolved),
              "커버리지": round(100 * len(ok) / len(rows), 1) if rows else None}
    (args.out / "disclosure_schedule_manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for k, v in report.items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""정정 공시를 원공시에 잇는다.

원칙 (docs/04-event-model.md)
    - 정정은 **과거 값을 지우지 않는다.** 원공시는 그대로 두고 새 버전을 쌓는다.
    - 정정 공시를 원공시와 합치거나 목록에서 빼지 않는다.
    - 애매하면 자동으로 잇지 않고 검토 큐로 보낸다.

왜 자동 매칭이 필요한가
    DART 공시 목록(`list.json`)에는 "이 정정이 어느 공시를 고친 것인가"를 가리키는
    필드가 없다. 접수번호도 KIND와 DART가 서로 다르게 찍힌다. 그래서
    **종목코드 + 공시유형 + 시간 순서**로 후보를 좁힌다.

매칭 규칙
    1. 제목이 정정 표시(`[기재정정]` 등)로 시작하거나 '정정'을 포함하면 정정 공시다.
    2. 같은 종목코드, 같은 공시유형, 정정일보다 **앞선** 공시만 후보가 된다.
    3. 창(기본 180일) 안에서 가장 가까운 것부터 본다.
    4. **원공시가 창 안에 정확히 1건일 때만** `unique` 다. 2건 이상이면 `ambiguous`, 없으면 `missing`.
    5. 원공시가 하나로 정해지고 그 뒤에 정정이 더 있었으면 **직전 정정**에 잇는다 (버전 사슬).
       원공시가 여러 건이면 사슬을 잇지 않는다. 한 회사가 같은 유형의 다른 건(공급계약 여러 건 등)을
       갖고 있을 때 가장 최근 정정에 붙이면 **다른 건의 정정을 뒤섞기** 때문이다.
    6. `unique` 만 자동으로 잇는다. 나머지는 전부 검토 큐다.

사용:
    python link_corrections.py --filings filings.csv --out ./out
    (filings.csv: rcept_no, corp_code 또는 stock_code, report_nm, rcept_dt)
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path

RULE_VERSION = "corrections-v1"

#: 제목 앞에 붙는 정정 표시. DART 는 대괄호 머리말을 쓴다.
CORRECTION_PREFIX = re.compile(r"\[(기재정정|첨부정정|첨부추가|정정|변경|기재변경)\]")

#: 공시유형. 엄격 규칙 (docs/04-event-model.md 의 KIND↔DART 연결 규칙과 같은 기준).
#: 순서가 중요하다. 먼저 맞는 것을 쓴다.
TYPE_RULES = [
    ("SUPPLY_CONTRACT", ("공급계약",)),
    ("CAPITAL_CHANGE", ("증자결정", "감자결정")),
    ("DIVIDEND", ("배당결정",)),
    ("TREASURY_STOCK", ("자기주식취득", "자기주식처분", "자기주식신탁")),
    ("EARNINGS_FORECAST", ("결산실적공시예고",)),
    ("EARNINGS", ("영업(잠정)실적", "영업실적")),
]
#: 실적 전망은 실적이 아니다. 유형 판정에서 제외한다.
EARNINGS_EXCLUDE = ("전망",)


def strip_prefix(report_nm: str) -> str:
    """제목에서 정정 머리말을 떼어낸다. 유형 판정은 떼어낸 제목으로 한다."""
    return CORRECTION_PREFIX.sub("", report_nm or "").strip()


def is_correction(report_nm: str) -> bool:
    name = report_nm or ""
    return bool(CORRECTION_PREFIX.search(name)) or "정정" in name


def filing_type(report_nm: str) -> str | None:
    """공시유형 코드. 규칙에 걸리지 않으면 None (매칭 대상이 아니다)."""
    name = strip_prefix(report_nm)
    for code, keywords in TYPE_RULES:
        if any(k in name for k in keywords):
            if code == "EARNINGS" and any(x in name for x in EARNINGS_EXCLUDE):
                return None
            return code
    return None


def link_corrections(filings, window_days: int = 180) -> list[dict]:
    """정정 공시마다 원공시 후보를 찾는다.

    filings: dict 목록. 필요한 키는 rcept_no, stock_code, report_nm, rcept_dt(YYYYMMDD).
    반환: 정정 1건당 1행. confidence 는 unique / ambiguous / missing.
    """
    rows = []
    for f in filings:
        f["_type"] = filing_type(f.get("report_nm", ""))
        f["_corr"] = is_correction(f.get("report_nm", ""))
        f["_date"] = str(f.get("rcept_dt", ""))

    by_key: dict[tuple, list[dict]] = {}
    for f in filings:
        if f["_type"]:
            by_key.setdefault((f.get("stock_code"), f["_type"]), []).append(f)
    for group in by_key.values():
        group.sort(key=lambda x: (x["_date"], str(x.get("rcept_no"))))

    for f in filings:
        if not (f["_corr"] and f["_type"]):
            continue
        group = by_key[(f.get("stock_code"), f["_type"])]
        earlier = [g for g in group
                   if g["_date"] < f["_date"] and _within(g["_date"], f["_date"], window_days)]
        originals = [g for g in earlier if not g["_corr"]]
        prior_corrections = [g for g in earlier if g["_corr"]]

        # 사슬은 **원공시가 하나로 정해질 때만** 잇는다.
        # 한 회사가 같은 유형의 서로 다른 건(예: 공급계약 여러 건)을 갖고 있으면
        # 가장 최근 정정에 붙이는 것이 다른 건의 정정을 뒤섞는다. 그래서 보류한다.
        if len(originals) == 1:
            target = prior_corrections[-1] if prior_corrections else originals[0]
            conf, reason = "unique", ""
        elif not originals:
            conf, target, reason = "missing", None, "창 안에 같은 유형의 원공시가 없음"
        else:
            conf, target, reason = "ambiguous", None, f"원공시 후보 {len(originals)}건"

        rows.append({
            "correction_rcept_no": f.get("rcept_no"),
            "stock_code": f.get("stock_code"),
            "filing_type": f["_type"],
            "correction_date": f["_date"],
            "correction_title": f.get("report_nm"),
            "target_rcept_no": target.get("rcept_no") if target else "",
            "target_date": target["_date"] if target else "",
            "target_is_correction": bool(target and target["_corr"]),
            "confidence": conf,
            "reason": reason,
            "rule_version": RULE_VERSION,
        })
    return rows


def _within(earlier: str, later: str, days: int) -> bool:
    from datetime import date
    def d(s):
        return date(int(s[0:4]), int(s[4:6]), int(s[6:8]))
    try:
        return 0 <= (d(later) - d(earlier)).days <= days
    except (ValueError, IndexError):
        return False


def q(v) -> str:
    if v is None or v == "":
        return "null"
    return "'" + str(v).replace("'", "''") + "'"


def build_sql(links: list[dict]) -> str:
    """`unique` 만 자동으로 잇는다. 원공시가 정확히 한 사건 버전에 붙어 있을 때만 넣는다.

    둘 이상의 사건에 붙어 있으면 어디에 이어야 할지 알 수 없으므로 아무것도 넣지 않는다.
    그런 건은 검토 큐로 간다.
    """
    out = ["-- 정정 공시 연결", f"-- 규칙: {RULE_VERSION}",
           "-- unique 만 자동 연결한다. ambiguous / missing 은 검토 큐로 간다.",
           "begin;"]
    for r in [x for x in links if x["confidence"] == "unique"]:
        out.append(f"""-- {r['stock_code']} {r['filing_type']} {r['correction_date']}
insert into air.event_evidence
  (evidence_id, event_version_id, document_id, evidence_key, novelty,
   baseline_event_version_id, linked_at, match_confidence, review_status, rule_version)
select gen_random_uuid(), oe.event_version_id, d.document_id,
       'correction:' || {q(r['correction_rcept_no'])}, 'correction',
       oe.event_version_id, now(), 0.9, 'pending', {q(RULE_VERSION)}
  from air.source_documents d
  join air.source_documents orig on orig.external_id = {q(r['target_rcept_no'])}
  join air.event_evidence oe on oe.document_id = orig.document_id
 where d.external_id = {q(r['correction_rcept_no'])}
   and (select count(distinct event_version_id) from air.event_evidence
         where document_id = orig.document_id) = 1
on conflict do nothing;""")
    for r in [x for x in links if x["confidence"] != "unique"]:
        out.append(f"""insert into air.event_review_queue
  (review_id, document_id, candidate_key, reason_code, status, review_note, created_at)
select gen_random_uuid(), d.document_id,
       {q(r['stock_code'] + ':' + r['filing_type'] + ':' + r['correction_date'])},
       {q('correction_' + r['confidence'])}, 'pending', {q(r['reason'])}, now()
  from air.source_documents d
 where d.external_id = {q(r['correction_rcept_no'])}
on conflict do nothing;""")
    out.append("commit;")
    return "\n\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--filings", required=True, help="공시 목록 CSV (rcept_no, stock_code, report_nm, rcept_dt)")
    ap.add_argument("--out", default="./out")
    ap.add_argument("--window-days", type=int, default=180)
    args = ap.parse_args()

    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    with open(args.filings, newline="", encoding="utf-8-sig") as fh:
        filings = list(csv.DictReader(fh))
    links = link_corrections(filings, args.window_days)

    fields = list(links[0].keys()) if links else ["correction_rcept_no"]
    with (out / "correction_links.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=fields); w.writeheader(); w.writerows(links)
    (out / "correction_service.sql").write_text(build_sql(links), encoding="utf-8")

    counts: dict[str, int] = {}
    for r in links:
        counts[r["confidence"]] = counts.get(r["confidence"], 0) + 1
    (out / "correction_manifest.json").write_text(
        json.dumps({"rule_version": RULE_VERSION, "window_days": args.window_days,
                    "filings": len(filings), "corrections": len(links), "confidence": counts},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"공시 {len(filings)}건 중 정정 {len(links)}건")
    print("연결:", counts or "없음")
    print("결과:", out / "correction_links.csv")


if __name__ == "__main__":
    main()

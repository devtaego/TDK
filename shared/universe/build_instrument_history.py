"""종목 마스터 갱신 이력.

키움 `ka10099` 목록은 **현재 상장 종목만** 준다. 그대로 덮어쓰면
"2024년 3월에 이 종목이 상장돼 있었나", "이 종목이 그때 어느 업종이었나"에 답할 수 없다.

이 스크립트는 오늘 스냅샷을 어제 스냅샷과 비교해 **바뀐 것만** 이력으로 쌓는다.
스냅샷 원본도 날짜별로 보관하므로 나중에 어느 시점이든 재구성할 수 있다.

감지하는 변화
    listed          새 코드가 나타났다 (신규 상장, 또는 수집 범위 확대)
    delisted        있던 코드가 사라졌다 (상장 폐지, 또는 수집 누락 — 아래 주의)
    renamed         종목명이 바뀌었다
    market_changed  시장이 바뀌었다 (코스닥 -> 코스피 이전상장 등)
    sector_changed  업종(upName) 또는 규모(upSizeName)가 바뀌었다
    state_changed   상태가 바뀌었다 (거래정지, 관리종목 등)

주의: 수집이 실패해 목록이 짧게 온 날을 그대로 비교하면 멀쩡한 종목이 무더기로
`delisted` 로 찍힌다. 그래서 종목 수가 직전 스냅샷보다 `--max-shrink` 비율 넘게
줄면 기본적으로 멈춘다. 실제 대량 폐지라면 `--force` 로 넘긴다.

사용:
    python build_instrument_history.py \
        --snapshot .../stock_list_full_kiwoom.csv --asof 2026-12-06 --store ./store
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import pandas as pd

#: 변화를 추적할 필드. 여기 없는 필드가 바뀌어도 이력으로 남기지 않는다.
TRACKED = ["name", "marketName", "marketCode", "upName", "upSizeName",
           "companyClassName", "kind", "state"]

#: 어떤 필드가 바뀌면 어떤 변화로 부를지
FIELD_KIND = {
    "name": "renamed",
    "marketName": "market_changed",
    "marketCode": "market_changed",
    "upName": "sector_changed",
    "upSizeName": "sector_changed",
    "companyClassName": "classification_changed",
    "kind": "classification_changed",
    "state": "state_changed",
}


def read_snapshot(path) -> pd.DataFrame:
    """ka10099 CSV를 종목코드 기준으로 읽는다. 추적 대상 필드만 남긴다."""
    df = pd.read_csv(path, dtype=str, encoding="utf-8-sig").fillna("")
    if "code" not in df.columns:
        raise SystemExit(f"'code' 컬럼이 없습니다: {path}")
    cols = ["code"] + [c for c in TRACKED if c in df.columns]
    df = df[cols].drop_duplicates("code", keep="last").set_index("code").sort_index()
    for missing in [c for c in TRACKED if c not in df.columns]:
        df[missing] = ""
    return df[TRACKED]


def diff_snapshots(prev: pd.DataFrame | None, curr: pd.DataFrame, asof: str) -> list[dict]:
    """두 스냅샷의 차이를 변화 목록으로 만든다. prev가 없으면 전부 listed로 본다."""
    rows: list[dict] = []
    if prev is None:
        for code, r in curr.iterrows():
            rows.append({"asof": asof, "code": code, "change": "listed",
                         "field": "", "before": "", "after": r["name"]})
        return rows

    for code in curr.index.difference(prev.index):
        rows.append({"asof": asof, "code": code, "change": "listed",
                     "field": "", "before": "", "after": curr.at[code, "name"]})
    for code in prev.index.difference(curr.index):
        rows.append({"asof": asof, "code": code, "change": "delisted",
                     "field": "", "before": prev.at[code, "name"], "after": ""})
    for code in curr.index.intersection(prev.index):
        for field in TRACKED:
            before, after = prev.at[code, field], curr.at[code, field]
            if before != after:
                rows.append({"asof": asof, "code": code, "change": FIELD_KIND[field],
                             "field": field, "before": before, "after": after})
    return rows


def latest_snapshot(store: Path, before: str):
    """store/snapshots 에서 asof 직전 스냅샷을 찾는다. 없으면 (None, None)."""
    snap_dir = store / "snapshots"
    if not snap_dir.exists():
        return None, None
    earlier = sorted(p for p in snap_dir.glob("*.csv") if p.stem < before)
    if not earlier:
        return None, None
    return read_snapshot(earlier[-1]), earlier[-1].stem


def q(v) -> str:
    """SQL 문자열 리터럴. 빈 값은 NULL."""
    if v is None or v == "":
        return "null"
    return "'" + str(v).replace("'", "''") + "'"


def build_sql(changes: list[dict], curr: pd.DataFrame, asof: str) -> str:
    """instruments / instrument_classifications 반영 SQL.

    - 신규 상장: instruments 에 active_from = asof 로 추가
    - 폐지: active_to = asof 로 닫는다 (행을 지우지 않는다)
    - 업종 변경: 이전 분류의 valid_to 를 닫고 새 분류를 valid_from = asof 로 연다

    섹터를 가리키는 entity_id 는 이 스크립트가 만들지 않는다. 업종명으로 찾고,
    없으면 그 줄은 건너뛰고 리포트에 남긴다 (섹터 마스터는 별도 작업).
    """
    out = ["-- 종목 마스터 갱신: " + asof,
           "-- 생성: shared/universe/build_instrument_history.py",
           "-- 적용 전에 reports/<asof>-changes.csv 로 변화 내용을 확인한다.",
           "begin;"]
    listed = [c for c in changes if c["change"] == "listed"]
    delisted = [c for c in changes if c["change"] == "delisted"]
    sector = [c for c in changes if c["change"] == "sector_changed" and c["field"] == "upName"]

    for c in listed:
        code = c["code"]
        row = curr.loc[code]
        out.append(
            "insert into air.instruments (instrument_id, symbol, listing_venue, currency, "
            "asset_type, active_from)\n"
            f"values (gen_random_uuid(), {q(code)}, {q(row['marketName'])}, 'KRW', "
            f"{q(row['kind'] or 'equity')}, {q(asof)}::date)\n"
            "on conflict do nothing;")
    for c in delisted:
        out.append(
            f"update air.instruments set active_to = {q(asof)}::date\n"
            f" where symbol = {q(c['code'])} and active_to is null;")
    for c in sector:
        code = c["code"]
        out.append(
            "update air.instrument_classifications set valid_to = "
            f"{q(asof)}::date, known_to = now()\n"
            " where instrument_id = (select instrument_id from air.instruments\n"
            f"                        where symbol = {q(code)} and active_to is null)\n"
            "   and scheme = 'kiwoom_upname' and valid_to is null;")
        out.append(
            "insert into air.instrument_classifications (classification_id, instrument_id, "
            "entity_id, entity_kind, scheme, valid_from, known_from)\n"
            "select gen_random_uuid(), i.instrument_id, e.entity_id, 'sector', "
            f"'kiwoom_upname', {q(asof)}::date, now()\n"
            "  from air.instruments i\n"
            f"  join air.entities e on e.entity_kind = 'sector' and e.name = {q(c['after'])}\n"
            f" where i.symbol = {q(code)} and i.active_to is null;")
    out.append("commit;")
    return "\n\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", required=True, help="ka10099 목록 CSV")
    ap.add_argument("--asof", required=True, help="스냅샷 기준일 YYYY-MM-DD")
    ap.add_argument("--store", default="./store", help="스냅샷과 이력을 쌓을 폴더")
    ap.add_argument("--max-shrink", type=float, default=0.05,
                    help="직전 대비 종목 수가 이 비율 넘게 줄면 멈춘다 (기본 5%%)")
    ap.add_argument("--force", action="store_true", help="축소 검사를 건너뛴다")
    args = ap.parse_args()

    store = Path(args.store)
    (store / "snapshots").mkdir(parents=True, exist_ok=True)
    (store / "reports").mkdir(parents=True, exist_ok=True)

    curr = read_snapshot(args.snapshot)
    prev, prev_asof = latest_snapshot(store, args.asof)

    if prev is not None and not args.force:
        shrink = 1 - len(curr) / len(prev)
        if shrink > args.max_shrink:
            raise SystemExit(
                f"종목 수가 {len(prev)} -> {len(curr)} 로 {shrink:.1%} 줄었습니다 "
                f"({prev_asof} 대비). 수집 실패일 수 있어 멈춥니다. "
                f"실제 변화라면 --force 를 붙이세요.")

    changes = diff_snapshots(prev, curr, args.asof)

    curr.to_csv(store / "snapshots" / f"{args.asof}.csv", encoding="utf-8-sig")
    history = store / "instrument_history.csv"
    fields = ["asof", "code", "change", "field", "before", "after"]
    write_header = not history.exists()
    with history.open("a", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        if write_header:
            w.writeheader()
        w.writerows(changes)

    report = store / "reports" / f"{args.asof}-changes.csv"
    pd.DataFrame(changes, columns=fields).to_csv(report, index=False, encoding="utf-8-sig")
    (store / "reports" / f"{args.asof}-service.sql").write_text(
        build_sql(changes, curr, args.asof), encoding="utf-8")

    counts: dict[str, int] = {}
    for c in changes:
        counts[c["change"]] = counts.get(c["change"], 0) + 1
    (store / "reports" / f"{args.asof}-manifest.json").write_text(
        json.dumps({"asof": args.asof, "compared_to": prev_asof,
                    "instruments": len(curr), "changes": counts},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"기준일 {args.asof}: 종목 {len(curr)}개, 직전 {prev_asof or '없음'}")
    print("변화:", counts or "없음")
    print("결과:", report)


if __name__ == "__main__":
    main()

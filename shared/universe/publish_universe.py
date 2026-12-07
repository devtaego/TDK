"""종목 마스터·업종 엔티티·섹터 분류를 Supabase 에 올릴 SQL 을 만든다.

왜 SQL 파일로 내는가
    이 환경에서는 DB 로 직접 송신이 막혀 있다. 그래서 적재문을 파일로 내고,
    연결이 되는 쪽에서 실행한다. 모든 문장이 **멱등**이다 (`on conflict do nothing`).

무엇을 넣는가
    1. 업종 엔티티   air.entities (entity_kind='sector', namespace='KRX_SECTOR_INDEX')
    2. 종목 마스터   air.instruments (listing_venue='KRX', active_from='1900-01-01')
    3. 섹터 분류     air.instrument_classifications (scheme='KRX_SECTOR_INDEX')

왜 active_from 이 1900-01-01 인가
    기존 83건이 그 값으로 들어가 있고, 자연키가 (listing_venue, symbol, active_from) 다.
    상장일(regDay)을 쓰면 **같은 종목이 두 행으로 갈라진다.** 기존 관례를 따른다.
    상장일은 스냅샷 CSV 에 있으니, 나중에 실제 값으로 옮기려면 따로 마이그레이션한다.

왜 과거 분류를 소급하지 않는가
    지금 가진 것은 현재 업종명뿐이다. 과거로 소급하면 그 시점에 다른 업종이었던 종목이
    조용히 왜곡된다. valid_from 을 스냅샷 날짜로 두고 그 이전은 모른다고 남긴다.
"""
import argparse
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAP_PATH = HERE / "sector_index_map.json"

ASSET_EQUITY, ASSET_ETF, ASSET_OTHER = "equity", "etf", "other"
VENUE = "KRX"
CURRENCY = "KRW"
ACTIVE_FROM = "1900-01-01"


class UnknownSector(Exception):
    """매핑에 없는 (시장, 업종명). 추측하지 않고 멈춘다."""


def load_map(path: Path | None = None) -> dict:
    return json.loads((path or MAP_PATH).read_text(encoding="utf-8"))


def read_csv(path: Path) -> list[dict]:
    return list(csv.DictReader(path.read_text(encoding="utf-8-sig").splitlines()))


def asset_type_for(row: dict, flags: dict) -> str:
    """키움 종목 구분 -> air.instruments.asset_type ('equity'|'etf'|'other')."""
    market = (row.get("marketName") or "").strip()
    if row.get("kind") == "Q" or market.startswith("ETF") or market.startswith("ETN"):
        return ASSET_ETF
    if market not in ("거래소", "코스닥"):
        return ASSET_OTHER          # 리츠·인프라투자금융·뮤추얼펀드
    f = flags.get(row.get("code"), {})
    if (f.get("etf_etn") or "").strip().lower() in ("true", "1", "y"):
        return ASSET_ETF
    if (f.get("fund_other") or "").strip().lower() in ("true", "1", "y"):
        return ASSET_OTHER
    return ASSET_EQUITY


def sector_for(mapping: dict, row: dict) -> str | None:
    """종목 -> 업종지수 코드. 매핑에 없는 업종명이면 None (분류를 만들지 않는다).

    빈 업종명은 None 이다. **0 이나 임의 값으로 채우지 않는다.**
    """
    market = (row.get("_mrkt_tp") or "").strip()
    table = mapping["by_market"].get(market)
    if table is None:
        return None                 # 거래소·코스닥이 아닌 시장
    up = (row.get("upName") or "").strip()
    if not up:
        return None
    return table.get(up)


def build(rows: list[dict], flags_rows: list[dict], mapping: dict, valid_from: str) -> dict:
    flags = {r["code"]: r for r in flags_rows}
    instruments: dict[str, list[str]] = {ASSET_EQUITY: [], ASSET_ETF: [], ASSET_OTHER: []}
    classifications: dict[str, list[str]] = {}
    unmapped: list[str] = []

    for r in rows:
        code = (r.get("code") or "").strip()
        if not code:
            continue
        instruments[asset_type_for(r, flags)].append(code)
        index_code = sector_for(mapping, r)
        if index_code:
            classifications.setdefault(index_code, []).append(code)
        elif (r.get("marketName") or "") in ("거래소", "코스닥") and r.get("kind") == "A":
            unmapped.append(code)

    return {
        "sectors": mapping["sectors"],
        "instruments": {k: sorted(v) for k, v in instruments.items() if v},
        "classifications": {k: sorted(v) for k, v in sorted(classifications.items())},
        "unmapped_equities": sorted(unmapped),
        "valid_from": valid_from,
    }


def q(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


#: 업종 이름은 시장 간에 겹친다 ('금융' = 거래소 021 과 코스닥 111). 표시용으로 시장을 붙인다.
#: 조인 키는 언제나 canonical_code 이므로 이름을 바꿔도 연결은 깨지지 않는다.
MARKET_LABEL = {"0": "거래소", "1": "코스닥"}


def display_name(index_code: str, name: str) -> str:
    label = MARKET_LABEL.get(str(index_code)[:1])
    return f"{name} ({label})" if label else name


def sql_sectors(payload: dict) -> str:
    values = ",\n  ".join(
        f"({q(code)}, {q(display_name(code, name))})"
        for code, name in sorted(payload["sectors"].items()))
    return f"""-- 1. 업종 엔티티 {len(payload['sectors'])}개
insert into air.entities (entity_kind, namespace, canonical_code, name)
select 'sector', 'KRX_SECTOR_INDEX', v.code, v.name
  from (values
  {values}
) as v(code, name)
on conflict (entity_kind, namespace, canonical_code) do nothing;
"""


def sql_instruments(payload: dict, asset_type: str) -> str:
    codes = payload["instruments"].get(asset_type, [])
    if not codes:
        return ""
    arr = ",".join(q(c) for c in codes)
    return f"""-- 2. 종목 마스터 ({asset_type}) {len(codes)}건
insert into air.instruments (listing_venue, symbol, asset_type, currency, active_from)
select {q(VENUE)}, s, {q(asset_type)}, {q(CURRENCY)}, DATE {q(ACTIVE_FROM)}
  from unnest(array[{arr}]) as s
on conflict (listing_venue, symbol, active_from) do nothing;
"""


def sql_classifications(payload: dict, codes: list[str]) -> str:
    parts = []
    total = 0
    for index_code in codes:
        symbols = payload["classifications"][index_code]
        total += len(symbols)
        arr = ",".join(q(s) for s in symbols)
        parts.append(f"""insert into air.instrument_classifications
    (instrument_id, entity_id, entity_kind, scheme, valid_from, known_from)
select i.instrument_id, e.entity_id, 'sector', 'KRX_SECTOR_INDEX',
       DATE {q(payload['valid_from'])}, now()
  from unnest(array[{arr}]) as s
  join air.instruments i
    on i.listing_venue = {q(VENUE)} and i.symbol = s and i.active_from = DATE {q(ACTIVE_FROM)}
  join air.entities e
    on e.entity_kind = 'sector' and e.namespace = 'KRX_SECTOR_INDEX'
   and e.canonical_code = {q(index_code)}
on conflict (instrument_id, entity_id, scheme, valid_from, known_from) do nothing;""")
    return f"-- 3. 섹터 분류 {total}건 (지수 {len(codes)}개)\n" + "\n\n".join(parts) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", type=Path, required=True, help="stock_list_full_kiwoom.csv")
    ap.add_argument("--flags", type=Path, required=True, help="stock_universe_flags.csv")
    ap.add_argument("--valid-from", required=True, help="스냅샷 날짜 (YYYY-MM-DD)")
    ap.add_argument("--out", type=Path, default=Path("./out/sql"))
    ap.add_argument("--chunk", type=int, default=12, help="분류 SQL 한 파일에 담을 지수 수")
    args = ap.parse_args()

    payload = build(read_csv(args.snapshot), read_csv(args.flags),
                    load_map(), args.valid_from)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "01_sectors.sql").write_text(sql_sectors(payload), encoding="utf-8")
    for i, asset_type in enumerate((ASSET_EQUITY, ASSET_ETF, ASSET_OTHER), start=2):
        text = sql_instruments(payload, asset_type)
        if text:
            (args.out / f"0{i}_instruments_{asset_type}.sql").write_text(text, encoding="utf-8")
    keys = list(payload["classifications"])
    for n, start in enumerate(range(0, len(keys), args.chunk), start=1):
        (args.out / f"05_classifications_{n}.sql").write_text(
            sql_classifications(payload, keys[start:start + args.chunk]), encoding="utf-8")

    report = {
        "업종 엔티티": len(payload["sectors"]),
        "종목": {k: len(v) for k, v in payload["instruments"].items()},
        "분류": sum(len(v) for v in payload["classifications"].values()),
        "분류 못한 보통주": len(payload["unmapped_equities"]),
        "valid_from": payload["valid_from"],
    }
    (args.out / "manifest.json").write_text(
        json.dumps({**report, "unmapped_equities": payload["unmapped_equities"]},
                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for k, v in report.items():
        print(f"  {k}: {v}")
    print("  SQL:", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

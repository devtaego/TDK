"""Build explicit series definitions from captured official item metadata."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def build():
    definitions = []

    def add(metric, table, cycle, items, family, adjustment="not_applicable", basis="not_applicable", comparison="level"):
        rows = json.loads((HERE / "data/catalog" / f"items-{table}.json").read_text(encoding="utf-8"))["rows"]
        selected = []
        for index, code in enumerate(items, 1):
            matches = [r for r in rows if r["GRP_CODE"] == f"Group{index}" and r["ITEM_CODE"] == code and r["CYCLE"] == cycle]
            if len(matches) != 1:
                raise ValueError(f"Metadata selection is ambiguous: {metric}, dimension {index}")
            selected.append(matches[0])
        groups = {int(r["GRP_CODE"].replace("Group", "")) for r in rows if r["CYCLE"] == cycle}
        if groups != set(range(1, len(items) + 1)):
            raise ValueError(f"Unspecified dimension: {metric}")
        units = {r["UNIT_NAME"] for r in selected if r["UNIT_NAME"]}
        if len(units) != 1:
            raise ValueError(f"Ambiguous unit: {metric}")
        source = ("KR:BOK" if table.startswith(("2", "3", "4", "7")) else
                  "KR:REB" if family == "HOUSING" else "KR:CUSTOMS" if table == "901Y118" else "KR:MODS")
        definitions.append({
            "series_id": metric, "metric_code": metric, "table_code": table, "cycle": cycle,
            "items": items, "item_names": [r["ITEM_NAME"].strip() for r in selected],
            "table_name": selected[0]["STAT_NAME"], "unit": units.pop(),
            "type_code": "MONETARY_POLICY.RATE_DECISION" if family == "RATE" else f"MACRO_RELEASE.{family}",
            "release_type_code": "MACRO_RELEASE.BALANCE_OF_PAYMENTS" if metric == "KR_CURRENT_ACCOUNT" else None,
            "origin_institution": source, "provider": "KR:BOK:ECOS",
            "seasonal_adjustment": adjustment, "price_basis": basis, "comparison": comparison,
            "release_stage": "latest_snapshot", "publication_time": None,
            "missing_policy": "trailing_null_unreleased" if metric.startswith("KR_GNI_") else "strict",
            "official_release_source": {"KR:BOK": "https://www.bok.or.kr/", "KR:MODS": "https://www.mods.go.kr/", "KR:REB": "https://www.reb.or.kr/", "KR:CUSTOMS": "https://www.customs.go.kr/"}[source],
        })

    add("BOK_BASE_RATE", "722Y001", "D", ["0101000"], "RATE")
    add("KR_CPI_INDEX", "901Y009", "M", ["0"], "INFLATION", "NSA", "index")
    add("KR_PPI_INDEX", "404Y014", "M", ["*AA"], "INFLATION", "NSA", "index")
    for code, name in [("I61BA", "EMPLOYED"), ("I61BB", "UNEMPLOYED"), ("I61BC", "UNEMPLOYMENT_RATE"), ("I61E", "EMPLOYMENT_RATE"), ("I61D", "PARTICIPATION_RATE")]:
        for item, adj in [("I28A", "NSA"), ("I28B", "SA")]:
            add(f"KR_{name}_{adj}", "901Y027", "M", [code, item], "LABOR", adj)
    for table, adj, basis in [("200Y104", "SA", "real"), ("200Y106", "NSA", "real"), ("200Y105", "NSA", "nominal")]:
        for code, name in [("1400", "GDP"), ("1800", "GNI")]:
            if table == "200Y105" and name == "GNI":
                continue
            add(f"KR_{name}_{basis.upper()}_{adj}", table, "Q", [code], "GROWTH", adj, basis)
    for code, name, adj, comparison in [("10111", "GDP_QOQ", "SA", "qoq"), ("10211", "GDP_YOY", "NSA", "yoy"), ("20112", "GNI_QOQ", "SA", "qoq"), ("20122", "GNI_YOY", "NSA", "yoy")]:
        add(f"KR_{name}", "200Y102", "Q", [code], "GROWTH", adj, "real", comparison)
    add("KR_PRIVATE_CONSUMPTION_REAL_SA", "200Y108", "Q", ["1010110"], "CONSUMPTION", "SA", "real")
    for code, adj, comparison in [("10122", "SA", "qoq"), ("10222", "NSA", "yoy")]:
        add(f"KR_PRIVATE_CONSUMPTION_{comparison.upper()}", "200Y102", "Q", [code], "CONSUMPTION", adj, "real", comparison)
    for item, adj, basis in [("T1", "NSA", "nominal"), ("T2", "NSA", "real"), ("T3", "SA", "real")]:
        add(f"KR_RETAIL_SALES_{basis.upper()}_{adj}", "901Y100", "M", ["G0", item], "CONSUMPTION", adj, basis)
    for item, adj in [("1", "NSA"), ("2", "SA")]:
        add(f"KR_ALL_INDUSTRY_PRODUCTION_{adj}", "901Y033", "M", ["A00", item], "PRODUCTION_TRADE", adj, "index")
        add(f"KR_MANUFACTURING_PRODUCTION_{adj}", "901Y032", "M", ["I11AC", item], "PRODUCTION_TRADE", adj, "index")
    for code, name in [("T002", "EXPORTS"), ("T004", "IMPORTS")]:
        add(f"KR_{name}", "901Y118", "M", [code], "PRODUCTION_TRADE", "NSA", "nominal")
    add("KR_CURRENT_ACCOUNT", "301Y013", "M", ["000000"], "PRODUCTION_TRADE", "NSA", "nominal")
    for item, name in [("00", "ALL"), ("01", "APARTMENTS")]:
        add(f"KR_HOUSE_PRICE_{name}_NATIONAL", "901Y149", "M", [item, "a0"], "HOUSING", "NSA", "index")
    for item, adj in [("5", "NSA"), ("6", "SA")]:
        add(f"KR_MANUFACTURING_INVENTORIES_{adj}", "901Y032", "M", ["I11AC", item], "INVENTORIES", adj, "index")
    registry = {"schema_version": 1, "definitions": definitions}
    (HERE / "series-registry.json").write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Verified {len(definitions)} series definitions against captured ECOS metadata.")


if __name__ == "__main__":
    build()

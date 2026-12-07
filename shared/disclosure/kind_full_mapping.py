"""상장사 전체 매핑: DART 회사목록(종목코드) ↔ KIND 회사코드.

1단계: OpenDART corpCode.xml로 전체 회사의 corp_code·회사명·종목코드(6자리)를 받아 상장사만 남긴다.
2단계: 상장사 회사명을 KIND 검색(searchcorpname.do)에 넣어 응답의 repisusrtcd(종목코드)가
       1단계 종목코드와 같은 항목의 isurcd(KIND 회사코드)를 매핑으로 저장한다.

- OpenDART 키는 air-events/.env 또는 환경변수에서 읽고 출력하지 않는다.
- 2단계는 상장사 수만큼 요청하므로 요청 간격을 두고, 체크포인트를 저장해서 중단 후 이어서 실행한다.
- 결과: data/dart_listed_companies.json, data/kind_full_map.json

사용:
  python air-events\\kind_full_mapping.py            # 1단계 + 2단계(이어하기)
  python air-events\\kind_full_mapping.py --only-dart # 1단계만
"""

from __future__ import annotations

import argparse
import io
import json
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from opendart_config import load_opendart_key
from kind_map_codes import search_name

BASE = Path(__file__).resolve().parent / "data"
DART_LIST = BASE / "dart_listed_companies.json"
KIND_MAP = BASE / "kind_full_map.json"
CHECKPOINT = BASE / "kind_full_map.checkpoint.json"
SLEEP_SEC = 0.4


def fetch_dart_listed(key: str) -> list[dict]:
    url = f"https://opendart.fss.or.kr/api/corpCode.xml?crtfc_key={key}"
    with urllib.request.urlopen(url, timeout=60) as resp:
        body = resp.read()
    if body[:2] != b"PK":  # zip이 아니면 오류 응답(XML)이다
        raise RuntimeError("OpenDART corpCode 응답이 zip이 아닙니다(키·요청 확인)")
    with zipfile.ZipFile(io.BytesIO(body)) as zf:
        xml_bytes = zf.read(zf.namelist()[0])
    root = ET.fromstring(xml_bytes)
    listed = []
    for node in root.iter("list"):
        stock = (node.findtext("stock_code") or "").strip()
        if not stock:
            continue
        listed.append({
            "corp_code": node.findtext("corp_code", "").strip(),
            "corp_name": node.findtext("corp_name", "").strip(),
            "stock_code": stock,
            "modify_date": node.findtext("modify_date", "").strip(),
        })
    return listed


def load_json(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only-dart", action="store_true")
    ap.add_argument("--retry-by-code", action="store_true", help="회사명 검색 실패 건을 종목코드로 재조회")
    args = ap.parse_args()
    BASE.mkdir(parents=True, exist_ok=True)

    listed = load_json(DART_LIST, None)
    if listed is None:
        listed = fetch_dart_listed(load_opendart_key())
        DART_LIST.write_text(json.dumps(listed, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"DART 상장사 {len(listed)}곳 (종목코드 보유)")
    if args.only_dart:
        return 0

    # 이전 실행은 종목코드 비교 오류(repisusrtcd의 'A' 접두어)로 매칭이 0건이었다.
    # 매칭 완료 건만 보존하고 나머지는 다시 조회한다.
    if args.retry_by_code:
        # 회사명 검색에서 응답이 없던 건을 종목코드(number) 검색으로 다시 조회한다.
        prev = {r["stock_code"]: r for r in load_json(KIND_MAP, [])}
        done = {k: v for k, v in prev.items() if v.get("status") == "matched"}
        todo = [c for c in listed if c["stock_code"] not in done]
        print(f"종목코드 재조회 대상 {len(todo)}곳")
        for n, company in enumerate(todo, 1):
            stock = company["stock_code"]
            try:
                items = search_name(stock, code_type="number")
            except Exception as exc:
                done[stock] = {**company, "kind_code": None, "status": "error", "detail": type(exc).__name__}
            else:
                hits = [i for i in (items or []) if str(i.get("repisusrtcd2", "")).strip() == stock]
                if len(hits) == 1 and str(hits[0].get("isurcd", "")).strip():
                    done[stock] = {**company, "kind_code": str(hits[0]["isurcd"]).strip(), "status": "matched",
                                   "via": "stock_code"}
                else:
                    done[stock] = {**company, "kind_code": None,
                                   "status": "no_result" if not items else "no_match"}
            time.sleep(SLEEP_SEC)
        result = [done[c["stock_code"]] for c in listed if c["stock_code"] in done]
        KIND_MAP.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        counts: dict[str, int] = {}
        for r in result:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        print("재조회 후 결과:", counts)
        return 0

    done: dict[str, dict] = {r["stock_code"]: r for r in load_json(CHECKPOINT, []) if r.get("status") == "matched"}
    todo = [c for c in listed if c["stock_code"] not in done]
    print(f"KIND 매핑 대상 {len(todo)}곳 (이미 완료 {len(done)}곳)")

    for n, company in enumerate(todo, 1):
        stock = company["stock_code"]
        try:
            items = search_name(company["corp_name"])
        except Exception as exc:
            done[stock] = {**company, "kind_code": None, "status": "error", "detail": type(exc).__name__}
        else:
            # repisusrtcd는 'A036720' 형식이라 6자리 종목코드는 repisusrtcd2에 있다.
            hits = [i for i in (items or []) if str(i.get("repisusrtcd2", "")).strip() == stock]
            if len(hits) == 1 and str(hits[0].get("isurcd", "")).strip():
                done[stock] = {**company, "kind_code": str(hits[0]["isurcd"]).strip(), "status": "matched"}
            elif len(hits) > 1:
                done[stock] = {**company, "kind_code": None, "status": "ambiguous"}
            elif not items:
                done[stock] = {**company, "kind_code": None, "status": "no_result"}
            else:
                done[stock] = {**company, "kind_code": None, "status": "no_match"}
        if n % 100 == 0:
            CHECKPOINT.write_text(json.dumps(list(done.values()), ensure_ascii=False), encoding="utf-8")
            print(f"  진행 {n}/{len(todo)}")
        time.sleep(SLEEP_SEC)

    result = [done[c["stock_code"]] for c in listed if c["stock_code"] in done]
    KIND_MAP.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    CHECKPOINT.write_text(json.dumps(list(done.values()), ensure_ascii=False), encoding="utf-8")
    counts: dict[str, int] = {}
    for r in result:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print("KIND 매핑 결과:", counts)
    print(f"저장: {KIND_MAP}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""KIND 회사코드(5자리) ↔ 종목코드(6자리) 매핑 (키 불필요, 읽기 전용 POST).

상세검색 화면이 회사명으로 쓰는 /common/searchcorpname.do(method=searchCorpNameJson)를 호출해
응답의 isurcd(KIND 회사코드)와 repisusrtcd(종목코드)를 가져온다.
공시 목록에 나온 회사코드와 응답 isurcd가 같은 항목만 매칭으로 인정한다(이름만 같은 다른 회사 배제).

입력: data/kind_probe/halt_search_response.html (kind_probe_halt.py 결과)
출력: data/kind_code_map.json

사용: python air-events\\kind_map_codes.py
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent / "data"
SRC = BASE / "kind_probe" / "halt_search_response.html"
OUT = BASE / "kind_code_map.json"
URL = "https://kind.krx.co.kr/common/searchcorpname.do"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"


def corp_pairs(html: str) -> list[tuple[str, str]]:
    """공시 목록 행에서 (KIND 회사코드, 회사명) 쌍을 중복 없이 뽑는다."""
    pairs: list[tuple[str, str]] = []
    for code, name in re.findall(r"companysummary_open\('(\w+)'\)[^>]*>\s*([^<]+?)\s*</a>", html):
        pair = (code, name.strip())
        if pair not in pairs:
            pairs.append(pair)
    return pairs


def search_name(name: str, code_type: str = "char") -> dict:
    """회사명(char) 또는 종목코드(number)로 KIND 회사를 검색한다."""
    body = urllib.parse.urlencode({
        "method": "searchCorpNameJson",
        "searchCorpName": name,
        "searchCodeType": code_type,
    }).encode("utf-8")
    req = urllib.request.Request(URL, data=body, method="POST", headers={
        "User-Agent": UA,
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Referer": "https://kind.krx.co.kr/disclosure/details.do?method=searchDetailsMain",
        "X-Requested-With": "XMLHttpRequest",
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw) if raw.strip() else []


def main() -> int:
    html = SRC.read_text(encoding="utf-8")
    pairs = corp_pairs(html)
    print(f"대상 회사 {len(pairs)}곳")
    results = []
    for code, name in pairs:
        try:
            items = search_name(name)
        except Exception as exc:  # 네트워크 오류는 기록하고 계속
            results.append({"kind_code": code, "name": name, "status": "error", "detail": type(exc).__name__})
            continue
        if not isinstance(items, list) or not items:
            results.append({"kind_code": code, "name": name, "status": "no_result"})
        else:
            hit = [i for i in items if str(i.get("isurcd", "")) == code]
            if len(hit) == 1 and str(hit[0].get("repisusrtcd2", "")).strip():
                results.append({"kind_code": code, "name": name, "status": "matched",
                                "stock_code": str(hit[0]["repisusrtcd2"]).strip(),
                                "candidates": len(items)})
            else:
                results.append({"kind_code": code, "name": name, "status": "no_match",
                                "candidates": len(items),
                                "candidate_keys": sorted(items[0].keys()) if items else []})
        time.sleep(0.3)

    BASE.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    counts: dict[str, int] = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print("결과:", counts)
    print(f"저장: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

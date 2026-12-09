# -*- coding: utf-8 -*-
"""
키움 ka10099(종목 목록) 응답에 상태 필드가 있는지, 폐지 종목이 포함되는지 확인한다.
- 수집 스크립트와 독립 실행. 토큰 1회 + 목록 호출 2회(코스피, 코스닥) + 선택적 종목 조회.
- 출력: 응답 필드 이름, 시장별 종목 수, 상태 관련 값 분포, 지정한 종목 코드 포함 여부.
- 키는 .env 또는 환경변수에서 읽고 출력하지 않는다.

환경변수 (선택)
- KIWOOM_CHECK_CODES : 확인할 종목코드 쉼표 구분 (예: 폐지됐다고 알고 있는 코드). 목록 포함 여부를 출력.
"""
import os
import time
from pathlib import Path

import requests


def load_env_file():
    # shared/.env 또는 이 폴더(shared/market-data/.env). 키움 키는 지금 이 폴더에 있다 (2026-12-09)
    here = Path(__file__).resolve().parent
    p = next((q for q in (here.parent / ".env", here / ".env") if q.exists()), here.parent / ".env")
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env_file()

BASE = os.environ.get("KIWOOM_BASE", "https://api.kiwoom.com")
CHECK_CODES = [c.strip() for c in os.environ.get("KIWOOM_CHECK_CODES", "").split(",") if c.strip()]
FULL_ROWS = []
SAVE_PATH = Path(__file__).resolve().parent.parent / "data" / "raw" / "stock_list_full_kiwoom.csv"
STATE_HINTS = ("state", "status", "상태", "audit", "warn", "시장", "거래", "폐지", "정지")


def get_token():
    r = requests.post(f"{BASE}/oauth2/token",
                      json={"grant_type": "client_credentials",
                            "appkey": os.environ["KIWOOM_APPKEY"],
                            "secretkey": os.environ["KIWOOM_SECRETKEY"]},
                      headers={"Content-Type": "application/json;charset=UTF-8"}, timeout=30)
    r.raise_for_status()
    j = r.json()
    if "token" not in j:
        raise RuntimeError("토큰 발급 실패 (응답 내용은 출력하지 않음)")
    return j["token"]


def call(tok, api_id, path, body):
    h = {"Content-Type": "application/json;charset=UTF-8",
         "authorization": f"Bearer {tok}", "api-id": api_id}
    r = requests.post(f"{BASE}{path}", json=body, headers=h, timeout=30)
    r.raise_for_status()
    return r.json()


def rows_of(j):
    return next((v for v in j.values() if isinstance(v, list)), [])


def main():
    tok = get_token()
    print("토큰 발급 OK")
    all_rows = {}
    for m, label in (("0", "코스피"), ("10", "코스닥")):
        j = call(tok, "ka10099", "/api/dostk/stkinfo", {"mrkt_tp": m})
        lst = rows_of(j)
        all_rows[m] = lst
        for row in lst:
            row["_mrkt_tp"] = m
        FULL_ROWS.extend(lst)
        print(f"\n[{label} mrkt_tp={m}] 행 수: {len(lst)}")
        if lst:
            print("응답 필드:", list(lst[0].keys()))
        time.sleep(0.5)

    # 상태 관련 필드의 값 분포
    print("\n== 상태 관련 필드 값 분포 (상위 10개) ==")
    any_state = False
    for m, lst in all_rows.items():
        if not lst:
            continue
        for key in lst[0].keys():
            if any(h in key.lower() or h in key for h in STATE_HINTS):
                any_state = True
                vals = {}
                for row in lst:
                    v = str(row.get(key, "")).strip()
                    vals[v] = vals.get(v, 0) + 1
                top = sorted(vals.items(), key=lambda x: -x[1])[:10]
                print(f"mrkt_tp={m} {key}: {top}")
    if not any_state:
        print("상태처럼 보이는 필드가 없습니다. 목록은 상장 종목만 줄 가능성이 있습니다.")

    # 지정한 코드의 목록 포함 여부
    if CHECK_CODES:
        print("\n== 지정 코드 목록 포함 여부 ==")
        codes_in = {str(r.get("code", "")).strip() for lst in all_rows.values() for r in lst}
        for c in CHECK_CODES:
            print(f"{c}: {'목록에 있음' if c in codes_in else '목록에 없음'}")

    import csv
    if FULL_ROWS:
        keys = sorted({k for r in FULL_ROWS for k in r.keys()})
        SAVE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(SAVE_PATH, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows(FULL_ROWS)
        print(f"\n전체 필드 저장: {SAVE_PATH}")
    print("\n완료. 위 출력의 필드 목록과 지정 코드 결과를 보내 주세요.")


if __name__ == "__main__":
    main()

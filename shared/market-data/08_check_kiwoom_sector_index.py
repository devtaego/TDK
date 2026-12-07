# -*- coding: utf-8 -*-
"""
키움 ka20006(업종일봉조회요청)으로 지수 일봉을 받을 수 있는지, 5년치가 나오는지 확인한다.
- 기본 대상: 코스피 종합(001), 코스닥 종합(101). 섹터는 KIWOOM_INDEX_CODES에 업종코드를 넣는다.
- 출력: 응답 필드, 행 수, 날짜 범위, 첫·마지막 행의 원본 값.
- 주의: 공개 자료에 따르면 ka20006 가격은 소수점을 뗀 100배 정수다. 값을 지수로 쓰려면 100으로 나눈다.
  이 스크립트는 원본 값을 그대로 출력하니, 키움 앱의 지수 종가와 비교해 확인한다.
- 키는 .env 또는 환경변수에서 읽고 출력하지 않는다.

환경변수 (선택)
- KIWOOM_INDEX_CODES : 업종코드 쉼표 구분 (기본 001,101)
- KIWOOM_START       : 시작일 YYYYMMDD (기본 5년 전)
- KIWOOM_END         : 기준일 YYYYMMDD (기본 어제 또는 오늘, 16시 기준)
"""
import os
import time
import datetime as dt
from pathlib import Path

import requests


def load_env_file():
    p = Path(__file__).resolve().parent.parent / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env_file()

KST = dt.timezone(dt.timedelta(hours=9))
BASE = os.environ.get("KIWOOM_BASE", "https://api.kiwoom.com")
CODES = [c.strip() for c in os.environ.get("KIWOOM_INDEX_CODES", "001,101").split(",") if c.strip()]


def default_end():
    n = dt.datetime.now(KST)
    d = n.date() if n.hour >= 16 else n.date() - dt.timedelta(days=1)
    return d.strftime("%Y%m%d")


def default_start():
    d = dt.date.today() - dt.timedelta(days=365 * 5)
    return d.strftime("%Y%m%d")


START = os.environ.get("KIWOOM_START", default_start())
END = os.environ.get("KIWOOM_END", default_end())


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


def call(tok, api_id, path, body, cont=None, nxt=None):
    h = {"Content-Type": "application/json;charset=UTF-8",
         "authorization": f"Bearer {tok}", "api-id": api_id}
    if cont == "Y":
        h["cont-yn"], h["next-key"] = "Y", nxt
    r = requests.post(f"{BASE}{path}", json=body, headers=h, timeout=30)
    r.raise_for_status()
    return r.json(), r.headers.get("cont-yn"), r.headers.get("next-key")


def rows_of(j):
    return next((v for v in j.values() if isinstance(v, list)), [])


def fetch_index(tok, code):
    rows, cont, nxt, first = [], None, None, True
    pages = 0
    while True:
        j, cont, nxt = call(tok, "ka20006", "/api/dostk/chart",
                            {"inds_cd": code, "base_dt": END}, cont, nxt)
        pages += 1
        lst = rows_of(j)
        if first and lst:
            print(f"  응답 필드: {list(lst[0].keys())}")
            first = False
        rows.extend(lst)
        if cont != "Y" or not lst:
            break
        dates = [str(r.get("dt", "")) for r in lst if r.get("dt")]
        if dates and min(dates) <= START:
            break
        time.sleep(0.35)
    return rows, pages


def main():
    print(f"기간: {START} ~ {END}, 대상 업종코드: {CODES}")
    tok = get_token()
    print("토큰 발급 OK")
    for code in CODES:
        print(f"\n[업종 {code}]")
        try:
            rows, pages = fetch_index(tok, code)
        except Exception as e:
            print(f"  실패: {e}")
            continue
        print(f"  요청 페이지: {pages}, 행 수: {len(rows)}")
        if not rows:
            continue
        dts = sorted({str(r.get("dt", "")) for r in rows if r.get("dt")})
        if dts:
            print(f"  날짜 범위: {dts[0]} ~ {dts[-1]} (서로 다른 날짜 {len(dts)}개)")
        print(f"  첫 행(원본): {rows[0]}")
        print(f"  마지막 행(원본): {rows[-1]}")
        time.sleep(0.35)
    if os.environ.get("KIWOOM_LIST_SECTORS") == "1":
        list_sectors(tok)
    print("\n완료. 응답 필드, 행 수, 날짜 범위, 첫·마지막 행을 보내 주세요.")


def list_sectors(tok):
    """ka10101(업종코드 리스트)로 업종 코드와 이름을 출력한다. body의 mrkt_tp는 시장 구분."""
    for m, label in (("0", "코스피"), ("1", "코스닥")):
        try:
            j, _, _ = call(tok, "ka10101", "/api/dostk/stkinfo", {"mrkt_tp": m})
        except Exception as e:
            print(f"[ka10101 mrkt_tp={m}] 실패: {e}")
            continue
        lst = rows_of(j)
        print(f"\n[ka10101 {label} mrkt_tp={m}] 행 수: {len(lst)}")
        if lst:
            print(f"  응답 필드: {list(lst[0].keys())}")
            for row in lst:
                print(f"  {row}")
        time.sleep(0.35)


if __name__ == "__main__":
    main()

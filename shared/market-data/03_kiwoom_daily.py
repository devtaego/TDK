# -*- coding: utf-8 -*-
"""
키움 REST API로 일봉 수집
- 삼성전자(005930): ka10081 (주식일봉차트조회), 수정주가 사용
- 코스피 지수(001): ka20006 (업종일봉) - 경로/응답키는 실행 시 출력되니 키움 문서와 대조
실행 전: pip install requests pandas
키 입력: 환경변수 KIWOOM_APPKEY / KIWOOM_SECRETKEY 가 없으면 실행 중 입력창이 뜸 (채팅에 적지 말 것)
저장: data\\raw\\*.csv
"""
import os
import time
import getpass
from pathlib import Path

import requests
import pandas as pd

BASE = os.environ.get("KIWOOM_BASE", "https://api.kiwoom.com")  # 모의투자 호스트를 쓰려면 KIWOOM_BASE 지정
START = os.environ.get("KIWOOM_START", "20240101")
END = os.environ.get("KIWOOM_END", pd.Timestamp.today().strftime("%Y%m%d"))
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "raw"
OUT.mkdir(parents=True, exist_ok=True)


def to_num(x):
    if x is None or str(x).strip() == "":
        return None
    # 키움 가격은 부호가 붙어 올 수 있어 절댓값으로 정규화
    return abs(float(str(x).replace(",", "").replace("+", "").replace("-", "")))


def get_token(appkey, secret):
    r = requests.post(
        f"{BASE}/oauth2/token",
        json={"grant_type": "client_credentials", "appkey": appkey, "secretkey": secret},
        headers={"Content-Type": "application/json;charset=UTF-8"},
        timeout=30,
    )
    r.raise_for_status()
    j = r.json()
    if "token" not in j:
        raise RuntimeError(f"토큰 발급 실패: {j}")
    return j["token"]


def call_paged(tok, api_id, path, body):
    """연속조회(cont-yn / next-key)를 끝까지 따라가며 리스트 응답을 모은다."""
    rows, cont, nxt, printed = [], None, None, False
    while True:
        h = {
            "Content-Type": "application/json;charset=UTF-8",
            "authorization": f"Bearer {tok}",
            "api-id": api_id,
        }
        if cont == "Y":
            h["cont-yn"] = "Y"
            h["next-key"] = nxt
        r = requests.post(f"{BASE}{path}", json=body, headers=h, timeout=30)
        r.raise_for_status()
        j = r.json()
        if not printed:
            print(f"[{api_id}] 응답 최상위 키: {list(j.keys())}")
            printed = True
        if str(j.get("return_code", "0")) not in ("0", "None"):
            raise RuntimeError(f"[{api_id}] 오류: {j}")
        lst = next((v for v in j.values() if isinstance(v, list)), [])
        rows.extend(lst)
        cont, nxt = r.headers.get("cont-yn"), r.headers.get("next-key")
        if cont != "Y" or not lst:
            break
        time.sleep(0.3)  # 요청 제한 여유
    return rows


def to_frame(rows):
    df = pd.DataFrame(rows)
    out = pd.DataFrame({
        "date": pd.to_datetime(df["dt"], format="%Y%m%d"),
        "open": df["open_pric"].map(to_num),
        "high": df["high_pric"].map(to_num),
        "low": df["low_pric"].map(to_num),
        "close": df["cur_prc"].map(to_num),
        "volume": df["trde_qty"].map(to_num),
    })
    out = out[(out["date"] >= pd.to_datetime(START)) & (out["date"] <= pd.to_datetime(END))]
    return out.sort_values("date").reset_index(drop=True)


def main():
    appkey = os.environ.get("KIWOOM_APPKEY") or getpass.getpass("KIWOOM_APPKEY 입력(화면에 안 보임): ")
    secret = os.environ.get("KIWOOM_SECRETKEY") or getpass.getpass("KIWOOM_SECRETKEY 입력(화면에 안 보임): ")
    tok = get_token(appkey, secret)
    print("토큰 발급 OK")

    # 1) 삼성전자 일봉 (수정주가 upd_stkpc_tp=1)
    rows = call_paged(tok, "ka10081", "/api/dostk/chart",
                      {"stk_cd": "005930", "base_dt": END, "upd_stkpc_tp": "1"})
    df = to_frame(rows)
    f1 = OUT / "samsung_005930_daily_kiwoom.csv"
    df.to_csv(f1, index=False, encoding="utf-8-sig")
    print(f"삼성전자 {len(df)}행 -> {f1}")

    # 2) 코스피 지수 일봉 (ka20006, 업종코드 001) - 경로가 다르면 여기서 오류 메시지가 뜸
    try:
        rows = call_paged(tok, "ka20006", "/api/dostk/chart",
                          {"inds_cd": "001", "base_dt": END})
        df2 = to_frame(rows)
        # ka20006 가격은 소수점을 뗀 100배 정수로 옴 -> 100으로 나눠 지수값으로 복원
        for c in ["open", "high", "low", "close"]:
            df2[c] = df2[c] / 100
        # 거래량 단위는 천주 등으로 다를 수 있어 원자료 그대로 둠 (분석에서 쓰지 않음)
        f2 = OUT / "kospi_001_daily_kiwoom.csv"
        df2.to_csv(f2, index=False, encoding="utf-8-sig")
        print(f"코스피 {len(df2)}행 -> {f2}")
    except Exception as e:
        print("코스피 수집 실패 (ka20006 경로/필드 확인 필요):", e)


if __name__ == "__main__":
    main()

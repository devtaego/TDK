"""시장 전체·업종별 투자자 순매수 일별 (키움 ka10051 업종별투자자순매수요청), 최근 1년.

코스피(mrkt_tp=0)·코스닥(1) 각각 하루 한 번 부르면 그 시장의 업종 목록이 오고, 첫 행 '종합' 이 시장 전체다.
거래일마다 base_dt 를 넣어 1년치를 받는다 (거래일 약 245일 × 2시장 ≈ 490요청).

필드 (키움 공식 명세 kiwoom_api_spec.json 기준 정리, 실계좌 응답으로 첫 실행에서 확인한다)
  요청  mrkt_tp 0 코스피 / 1 코스닥, amt_qty_tp **0 금액** / 1 수량 (다른 투자자 TR 과 반대), base_dt YYYYMMDD,
        stex_tp 1 KRX (지수 일봉과 같은 KRX 기준)
  응답  inds_netprps[]: inds_cd(stex_tp=1 이면 '001', 3 이면 '001_AL' — 밑줄 앞을 코드로), inds_nm, cur_prc(지수 ×100), flu_rt(등락률 ×100),
        순매수 13칸(억원, 부호 포함): ind 개인 · frgnr 외국인 · orgn 기관계 · etc_corp 기타법인 · native_trmt_frgnr 내국인대우외국인 ·
        sc 증권 · insrnc 보험 · invtrt 투신 · bank 은행 · jnsinkm 종신금 · endw 기금 · natn 국가 · samo_fund 사모

검증 (어긋나면 멈추고 파일을 쓰지 않는다)
  - 거래일마다 두 시장 '종합' 행이 있다
  - **'종합' 지수(cur_prc/100)가 analysis-data 지수 일봉(001·101) 종가와 같다** — base_dt 가 실제로 그날을 가리키는지,
    ×100 스케일이 맞는지를 한 번에 확인한다 (지수 일봉이 있는 날만, 0.01 차이 허용)
  - 서로 다른 날의 응답이 통째로 같으면 base_dt 가 무시된 것 → 실패
  기록만: 개인+외국인+기관계+기타법인+내국인대우외국인 합 (0 근처여야 한다), 기관계 대 세부 합 차이

출력
  <out-root>/parquet/flows/market_investor_daily.parquet   업종 행 전부 (종합 포함), 순매수는 억원
  <out-root>/evidence/flows/market_investor_check.json     검증 결과·분포 요약
  <out-root>/evidence/flows/raw/ka10051-<시장>-<날짜>.json  원본 응답 (키·토큰 없음)

키: KIWOOM_APPKEY / KIWOOM_SECRETKEY. 기본으로 dev-handoff\\shared\\market-data\\.env 를 읽고 (data_analysis 키움 수집기 폴더),
    AIR_KIWOOM_ENV 로 바꿀 수 있다. 없으면 입력창 (값은 출력하지 않음).
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
KST = timezone(timedelta(hours=9))
BASE = os.environ.get("KIWOOM_BASE", "https://api.kiwoom.com")
DEFAULT_ENV = Path(os.environ.get("AIR_KIWOOM_ENV") or
                   Path.home() / "Documents" / "ChatGPT" / "2차 프로젝트(air)" / "dev-handoff" / "shared" / "market-data" / ".env")
MARKETS = {"0": ("KOSPI", "001"), "1": ("KOSDAQ", "101")}
NET = ["ind", "frgnr", "orgn", "etc_corp", "native_trmt_frgnr", "sc", "insrnc", "invtrt", "bank",
       "jnsinkm", "endw", "natn", "samo_fund"]
NET_KO = {"ind": "개인", "frgnr": "외국인", "orgn": "기관계", "etc_corp": "기타법인", "native_trmt_frgnr": "내국인대우외국인",
          "sc": "증권", "insrnc": "보험", "invtrt": "투신", "bank": "은행", "jnsinkm": "종신금", "endw": "기금",
          "natn": "국가", "samo_fund": "사모"}
INSTITUTION_PARTS = ["sc", "insrnc", "invtrt", "bank", "jnsinkm", "endw", "natn", "samo_fund"]


# ---------- 키움 호출 (data_analysis shared/market-data/09_kiwoom_index_daily.py 의 post·get_token 과 같은 방식) ----------
def load_env(path: Path) -> None:
    """KEY=VALUE .env 를 읽어 환경변수에 넣는다. 이미 있는 값은 덮지 않는다."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def get_token(appkey: str, secret: str) -> str:
    r = requests.post(f"{BASE}/oauth2/token",
                      json={"grant_type": "client_credentials", "appkey": appkey, "secretkey": secret},
                      headers={"Content-Type": "application/json;charset=UTF-8"}, timeout=30)
    r.raise_for_status()
    j = r.json()
    if "token" not in j:
        raise RuntimeError("토큰 발급 실패 (응답 내용은 보안상 출력하지 않음)")
    return j["token"]


def post(tok: str, api_id: str, path: str, body: dict, cont=None, nxt=None, retries: int = 6):
    h = {"Content-Type": "application/json;charset=UTF-8", "authorization": f"Bearer {tok}", "api-id": api_id}
    if cont == "Y":
        h["cont-yn"], h["next-key"] = "Y", nxt
    for i in range(retries):
        try:
            r = requests.post(f"{BASE}{path}", json=body, headers=h, timeout=60)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            if i == retries - 1:
                raise
            print(f"    네트워크 지연/끊김, {2 ** i}초 후 재시도: {type(e).__name__}")
            time.sleep(2 ** i)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2 ** i)
            continue
        r.raise_for_status()
        j = r.json()
        if str(j.get("return_code", "0")) not in ("0", "None"):
            if "제한" in str(j.get("return_msg", "")) and i < retries - 1:
                time.sleep(2 ** i)
                continue
            raise RuntimeError(f"키움 오류 return_code={j.get('return_code')} {j.get('return_msg')}")
        return j, r.headers.get("cont-yn"), r.headers.get("next-key")
    raise RuntimeError("재시도 초과")


def fetch_day(tok: str, mrkt_tp: str, day: str, delay: float) -> tuple[list[dict], list[dict]]:
    """한 시장·한 날의 업종 목록 (연속조회 끝까지). (행, 원본 응답들)"""
    rows, raws, cont, nxt = [], [], None, None
    for _ in range(20):
        j, cont, nxt = post(tok, "ka10051", "/api/dostk/sect",
                            {"mrkt_tp": mrkt_tp, "amt_qty_tp": "0", "base_dt": day, "stex_tp": "1"}, cont, nxt)
        raws.append(j)
        rows.extend(j.get("inds_netprps") or [])
        time.sleep(delay)
        if cont != "Y":
            break
    return rows, raws


# ---------- 가공 ----------
def num(v) -> float | None:
    """'+255' '-17' '1,164' '-0' → 숫자. 빈 값은 None. -0 은 0."""
    s = str(v if v is not None else "").replace(",", "").strip()
    if s in ("", "+", "-"):
        return None
    x = float(s)
    return 0.0 if x == 0 else x


def to_rows(market: str, day: date, rows: list[dict], observed: str) -> list[dict]:
    out = []
    for r in rows:
        cd = str(r.get("inds_cd", ""))
        cur, flu = num(r.get("cur_prc")), num(r.get("flu_rt"))
        rec = {"trade_date": day, "market": market, "inds_cd_raw": cd, "inds_code": cd.split("_")[0],
               "inds_nm": r.get("inds_nm"), "index_value": abs(cur) / 100 if cur is not None else None,
               "change_pct": flu / 100 if flu is not None else None, "pre_smbol": r.get("pre_smbol"),
               "trde_qty_raw": num(r.get("trde_qty"))}
        for k in NET:
            rec[f"{k}_net_eok"] = num(r.get(f"{k}_netprps"))
        rec.update(amt_unit="억원", stex_tp="1", source="kiwoom_ka10051", observed_at=observed)
        out.append(rec)
    return out


def trading_days(start: date, end: date, holidays_json: Path) -> list[date]:
    p = json.loads(holidays_json.read_text(encoding="utf-8"))
    closed = {date.fromisoformat(d) for d in p["holidays"] + p.get("provisional", [])}
    lo, hi = date.fromisoformat(p["holidays_from"]), date.fromisoformat(p.get("provisional_through") or p["covered_through"])
    if start < lo or end > hi:
        raise ValueError(f"휴장일 달력이 {start}~{end} 를 덮지 못합니다 ({lo}~{hi})")
    out, d = [], start
    while d <= end:
        if d.weekday() < 5 and d not in closed:
            out.append(d)
        d += timedelta(days=1)
    return out


def one_year_start(end: date) -> date:
    try:
        lo = end.replace(year=end.year - 1)
    except ValueError:
        lo = end.replace(year=end.year - 1, day=28)
    return lo + timedelta(days=1)


def validate(df: pd.DataFrame, days: list[date], index_closes: dict[str, dict[date, float]]) -> dict:
    """멈춰야 하는 문제는 errors, 기록만 하는 것은 나머지 키."""
    errors = []
    total = df[df["inds_code"].isin(["001", "101"])]
    have = set(zip(total["trade_date"], total["inds_code"]))
    missing = [f"{d} {c}" for d in days for c in ("001", "101") if (d, c) not in have]
    if missing:
        errors.append(f"종합 행 없음 {len(missing)}건 (예: {missing[:5]})")

    compared, mismatched = 0, []
    for r in total.itertuples():
        ref = index_closes.get(r.inds_code, {}).get(r.trade_date)
        if ref is None or r.index_value is None:
            continue
        compared += 1
        if abs(r.index_value - ref) > 0.011:
            mismatched.append(f"{r.trade_date} {r.inds_code} 키움 {r.index_value} vs 지수 일봉 {ref}")
    if compared == 0:
        errors.append("지수 일봉과 겹치는 날이 없어 base_dt·스케일을 확인하지 못했다")
    elif len(mismatched) > max(2, compared * 0.01):
        errors.append(f"지수 일봉과 다른 날 {len(mismatched)}/{compared} (예: {mismatched[:3]})")

    net_cols = [f"{k}_net_eok" for k in NET]
    sig = total.sort_values("trade_date").groupby("inds_code")[["trade_date"] + net_cols]
    repeated = []
    for code, g in sig:
        vals = g[net_cols].round(0).astype(str).agg("|".join, axis=1).tolist()
        repeated += [f"{code} {g['trade_date'].iloc[i]}" for i in range(1, len(vals)) if vals[i] == vals[i - 1]]
    if len(repeated) > 2:
        errors.append(f"전날과 순매수가 통째로 같은 날 {len(repeated)}건 — base_dt 가 무시됐을 수 있다 (예: {repeated[:3]})")

    t = total.copy()
    t["main_sum"] = t[["ind_net_eok", "frgnr_net_eok", "orgn_net_eok", "etc_corp_net_eok",
                       "native_trmt_frgnr_net_eok"]].sum(axis=1, min_count=1)
    t["orgn_minus_parts"] = t["orgn_net_eok"] - t[[f"{k}_net_eok" for k in INSTITUTION_PARTS]].sum(axis=1, min_count=1)
    report = {
        "errors": errors,
        "days": len(days), "first": str(days[0]) if days else None, "last": str(days[-1]) if days else None,
        "rows": int(len(df)), "sectors_per_market": df.groupby("market")["inds_code"].nunique().to_dict(),
        "index_check": {"compared": compared, "mismatched": len(mismatched), "examples": mismatched[:5]},
        "identity_main_sum_eok": {  # 개인+외국인+기관계+기타법인+내국인대우외국인 (0 근처여야 한다)
            m: {"max_abs": float(g["main_sum"].abs().max()), "median_abs": float(g["main_sum"].abs().median())}
            for m, g in t.groupby("market")},
        "orgn_minus_parts_eok": {
            m: {"max_abs": float(g["orgn_minus_parts"].abs().max()), "median_abs": float(g["orgn_minus_parts"].abs().median())}
            for m, g in t.groupby("market")},
    }
    # 하루 순매수 크기 분포 (억원): '오늘 외국인 순매도가 1년 중 어느 정도인가' 에 쓸 기준
    report["distribution_eok"] = {
        m: {NET_KO[k]: {q: float(g[f"{k}_net_eok"].quantile(p)) for q, p in
                        (("p05", .05), ("p25", .25), ("median", .5), ("p75", .75), ("p95", .95))}
            | {"abs_p90": float(g[f"{k}_net_eok"].abs().quantile(.9))}
            for k in ("frgnr", "orgn", "ind")}
        for m, g in t.groupby("market")}
    return report


def load_index_closes(data_root: Path | None) -> dict[str, dict[date, float]]:
    out: dict[str, dict[date, float]] = {}
    if not data_root:
        return out
    for code in ("001", "101"):
        p = data_root / "index_daily" / f"{code}.parquet"
        if p.exists():
            d = pd.read_parquet(p, columns=["date", "close", "price_scale"])
            out[code] = {ts.date(): c / s for ts, c, s in zip(pd.to_datetime(d["date"]), d["close"], d["price_scale"])}
    return out


# ---------- 실행 ----------
def main(argv=None) -> int:
    today = datetime.now(KST).date()
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--out-root", type=Path, required=True, help="analysis-data 폴더")
    p.add_argument("--data-root", type=Path, default=os.environ.get("AIR_DATA_ROOT"),
                   help="지수 일봉 대조용 analysis-data\\parquet\\prices (기본 AIR_DATA_ROOT, 없으면 out-root 아래)")
    p.add_argument("--end", type=date.fromisoformat, default=None, help="기본: 16시 전이면 어제, 뒤면 오늘")
    p.add_argument("--start", type=date.fromisoformat, default=None, help="기본: end 기준 1년")
    p.add_argument("--holidays", type=Path, default=REPO / "app" / "data" / "krx_holidays.json")
    p.add_argument("--env", type=Path, default=DEFAULT_ENV)
    p.add_argument("--delay", type=float, default=0.3, help="요청 간격(초)")
    p.add_argument("--probe", action="store_true", help="마지막 거래일 하루만 받아 필드·종합 행을 보여 주고 끝낸다")
    a = p.parse_args(argv)

    now = datetime.now(KST)
    end = a.end or (now.date() if now.hour >= 16 else now.date() - timedelta(days=1))
    start = a.start or one_year_start(end)
    days = trading_days(start, end, a.holidays)
    if a.probe:
        days = days[-1:]
    data_root = Path(a.data_root) if a.data_root else a.out_root / "parquet" / "prices"

    load_env(a.env)
    if not a.env.exists():
        print(f"키 파일 없음: {a.env} → 환경변수나 입력창으로 받는다")
    elif not (os.environ.get("KIWOOM_APPKEY") and os.environ.get("KIWOOM_SECRETKEY")):
        print(f"{a.env} 에 KIWOOM_APPKEY·KIWOOM_SECRETKEY 가 없다 (이름이 다를 수 있다) → 입력창으로 받는다")
    appkey = os.environ.get("KIWOOM_APPKEY") or getpass.getpass("KIWOOM_APPKEY 입력: ")
    secret = os.environ.get("KIWOOM_SECRETKEY") or getpass.getpass("KIWOOM_SECRETKEY 입력: ")
    tok = get_token(appkey, secret)
    print(f"토큰 발급 OK. 거래일 {len(days)}일 ({days[0]}~{days[-1]}) × 코스피·코스닥", flush=True)

    raw_dir = a.out_root / "evidence" / "flows" / "raw"
    if not a.probe:
        raw_dir.mkdir(parents=True, exist_ok=True)
    observed = now.isoformat(timespec="seconds")
    recs = []
    for i, d in enumerate(days, 1):
        for mrkt_tp, (market, _) in MARKETS.items():
            rows, raws = fetch_day(tok, mrkt_tp, d.strftime("%Y%m%d"), a.delay)
            if a.probe:
                print(f"[{market} {d}] 업종 {len(rows)}행, 응답 키: {sorted(rows[0].keys()) if rows else '없음'}")
                print("  첫 행:", json.dumps(rows[0], ensure_ascii=False) if rows else None)
            else:
                (raw_dir / f"ka10051-{market}-{d:%Y%m%d}.json").write_text(
                    json.dumps(raws, ensure_ascii=False), encoding="utf-8")
            recs += to_rows(market, d, rows, observed)
        if i % 20 == 0:
            print(f"  {i}/{len(days)}일", flush=True)
    df = pd.DataFrame(recs)
    if a.probe:
        t = df[df["inds_code"].isin(["001", "101"])]
        print(t[["trade_date", "market", "inds_cd_raw", "inds_nm", "index_value", "change_pct",
                 "ind_net_eok", "frgnr_net_eok", "orgn_net_eok"]].to_string(index=False))
        ref = load_index_closes(data_root)
        for r in t.itertuples():
            print(f"  지수 일봉 {r.inds_code} {r.trade_date}: {ref.get(r.inds_code, {}).get(r.trade_date, '없음(아직 갱신 전)')}")
        return 0

    report = validate(df, days, load_index_closes(data_root))
    report.update(generated_at=observed, request={"api": "ka10051", "amt_qty_tp": "0 (금액, 억원)", "stex_tp": "1 (KRX)"})
    ev = a.out_root / "evidence" / "flows" / "market_investor_check.json"
    ev.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("errors", "days", "rows", "index_check", "identity_main_sum_eok")},
                     ensure_ascii=False, indent=1, default=str))
    if report["errors"]:
        print(f"검증 실패 — parquet 을 쓰지 않았다. 원본 응답은 {raw_dir}, 결과는 {ev}", file=sys.stderr)
        return 1
    out = a.out_root / "parquet" / "flows" / "market_investor_daily.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out, index=False)
    print("wrote", out, len(df), "rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())

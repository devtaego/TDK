"""시세·수급 수집기 (흐름 7). 키움 REST + FRED → air.market_quotes / air.market_flows.

브리핑 슬롯 10분 전에 돌린다. 무엇을 받는지는 시각이 정한다 (`--at` 으로 바꿔 시험 가능).

| 언제 (KST)              | 국내                                         | 미국                                |
|-------------------------|----------------------------------------------|-------------------------------------|
| 국내 정규장 09:00~15:30 | 지수·종목 현재가(잠정), **시장 수급만**(잠정) | 현재가(주간거래 등, 잠정) + 직전 정규장 종가 |
| 15:30~16:00             | 지수·종목 **정규장 종가**(확정), 시장·종목 수급 | 위와 같음                           |
| 그 밖                   | 받지 않는다 (16:00 부터 애프터마켓 가격이 섞인다) | 위와 같음                       |

- 국내 종가는 15:30~16:00 사이에 받아야 한다. 16:00~20:00 애프터마켓이 생긴 뒤(2026-09-14) 키움 현재가·일봉은
  애프터마켓 가격으로 바뀐다 (`shared/market-data/regular_close.py` 설명). 그래서 아침 브리핑은 전날 15:40 에
  받아 둔 종가 행을 읽는다
- 거래량 배율(20일 평균 대비)은 **종가 행에만** 붙인다. 장중 누적 거래량을 하루 평균과 비교하면 늘 작게 나온다.
  20일 평균은 일봉(ka10081) 거래량이라 애프터마켓 거래량이 조금 섞인다
- **종목 수급(ka10059)은 장 마감 뒤에만 받는다** (2026-12-08 실측). 장중 값은 개인이 0 으로 비어 있고, 나머지도 마감 값과 크게 다르다:
  삼성전자 기관 14:01 +637억 → 16:12 −55억, 외국인 +22억 → −1,906억. 장중에는 종목 수급을 말하지 않는다.
  시장 수급(ka10051)은 장중에도 쓴다 — 코스피 외국인 14:01 −8,689억 → 16:12 −10,009억으로 이어진다
- 미국 현재가(usa20100)에는 세션 표시가 없다. 지금 시각으로 정한다: 정규장·프리마켓·애프터마켓, 그 밖(한국 낮)은
  키움 주간거래 → 'overnight'. 직전 정규장 종가는 일봉(usa06012)에서 끝난 거래일 행으로
- 미국 지수는 ETF 가격으로 대신한다 (SPY·QQQ·DIA·SOXX). 키움 REST 에 해외 지수 TR 이 없다. 달러는 UUP, 원유는 USO
- 미국채 금리는 FRED 일별 (키 없이 받는 CSV). 하루 늦게 올라온다. 값의 날짜가 as_of 에 남는다
- 지수 선물·금·미국 공시(SEC)는 받지 않는다 (쓸 만한 API 가 없다, 2026-12-08 결정)

키움 키: `shared/market-data/.env` (KIWOOM_APPKEY·KIWOOM_SECRETKEY), `AIR_KIWOOM_ENV` 로 바꿀 수 있다.
적재: `AIR_BRIEFING_DATABASE_URL`. 종목은 DB 의 보유·관심 종목 전체(사용자 모두), `--symbols` 로 덮어쓸 수 있다.

    python collect_quotes.py --symbols 005930,034020,NASDAQ:NVDA,NASDAQ:ANT --out out\\quotes   # 받기만 (CSV)
    python collect_quotes.py --publish                                                        # 받아서 적재
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import time as _time
import urllib.error
import urllib.request
from datetime import date, datetime, time, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from air_briefing import krx_calendar  # noqa: E402
from air_briefing.slots import KST, NY, kr_session_at, us_session_at  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
KIWOOM_BASE = os.environ.get("KIWOOM_BASE", "https://api.kiwoom.com")
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={ids}&cosd={start}"

KR_INDEXES = {"KOSPI": ("0", "001"), "KOSDAQ": ("1", "101")}
# 미국 지수·달러·원유 대용 ETF: 코드 → (subject_kind, 키움 거래소)
US_PROXIES = {"SPY": ("index", "NY"), "QQQ": ("index", "ND"), "DIA": ("index", "NY"), "SOXX": ("index", "ND"),
              "UUP": ("fx", "NY"), "USO": ("commodity", "NY")}
VENUE_TO_KIWOOM = {"NASDAQ": "ND", "NYSE": "NY", "AMEX": "NA"}
FRED_SERIES = {"DGS10": "UST10Y", "DGS2": "UST2Y"}

QUOTE_COLS = ["subject_kind", "subject_code", "session", "as_of", "price", "prev_close", "change_pct", "volume",
              "avg_volume_20d", "unit", "is_provisional", "source", "listing_venue"]
FLOW_COLS = ["subject_kind", "subject_code", "trade_date", "as_of", "investor", "net_value", "net_volume", "unit",
             "is_provisional", "source", "listing_venue"]


# ---------------------------------------------------------------------------
# 숫자 다루기
# ---------------------------------------------------------------------------
def num(v) -> float | None:
    """키움 숫자 문자열("+5273.91", "-180500", "") → float. 부호는 그대로 둔다."""
    if v in (None, ""):
        return None
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def price(v) -> float | None:
    """가격 칸은 전일 대비 방향을 부호로 붙여 준다 ("-49300"). 가격 자체는 절댓값."""
    x = num(v)
    return None if x is None else abs(x)


def minute(ts: datetime) -> datetime:
    return ts.replace(second=0, microsecond=0)


# ---------------------------------------------------------------------------
# 응답 → 행 (순수 함수, 테스트 대상)
# ---------------------------------------------------------------------------
def kr_mode(now: datetime) -> str | None:
    """'live' (정규장, 잠정) / 'close' (15:30~16:00, 정규장 종가 확정) / None (받지 않음)."""
    k = now.astimezone(KST)
    if kr_session_at(k) == "regular":
        return "live"
    if krx_calendar.is_trading_day(k.date()) and time(15, 30) <= k.time() < time(16, 0):
        return "close"
    return None


def kr_quote_row(kind: str, code: str, cur, prev, volume, avg20, mode: str, now: datetime, unit: str) -> dict:
    k = now.astimezone(KST)
    as_of = datetime.combine(k.date(), time(15, 30), KST) if mode == "close" else minute(k)
    p, pv = price(cur), price(prev)
    return {"subject_kind": kind, "subject_code": code, "session": "close" if mode == "close" else "regular",
            "as_of": as_of.isoformat(), "price": p, "prev_close": pv,
            "change_pct": None if not pv else round((p - pv) / pv * 100, 4),
            "volume": volume, "avg_volume_20d": avg20 if mode == "close" else None, "unit": unit,
            "is_provisional": mode != "close", "source": "kiwoom", "listing_venue": "KRX" if kind == "instrument" else None}


def kr_index_row(code: str, d: dict, mode: str, now: datetime) -> dict:
    cur = price(d.get("cur_prc"))
    chg = num(d.get("pred_pre"))
    prev = None if cur is None or chg is None else round(cur - chg, 2)
    return kr_quote_row("index", code, cur, prev, None, None, mode, now, "pt")


def avg_volume(rows: list[dict], today: str, n: int = 20) -> float | None:
    """일봉(ka10081) 최근 n 거래일 평균 거래량. 오늘 행은 뺀다."""
    vols = [num(r.get("trde_qty")) for r in rows if r.get("dt") and r["dt"] < today]
    vols = [v for v in vols if v is not None][:n]
    return round(sum(vols) / len(vols), 1) if len(vols) >= min(n, 10) else None


def kr_market_flows(d: dict, code: str, inds_cd: str, now: datetime, provisional: bool) -> list[dict]:
    """ka10051 업종별 투자자 순매수 → 시장 전체 외국인·기관·개인 (억원)."""
    row = next((r for r in d.get("inds_netprps", []) if r.get("inds_cd") in (inds_cd, inds_cd + "_AL")), None)
    if not row:
        return []
    out = []
    for investor, key in (("foreign", "frgnr_netprps"), ("institution", "orgn_netprps"), ("individual", "ind_netprps")):
        v = num(row.get(key))
        if v is None:
            continue
        out.append({"subject_kind": "market", "subject_code": code, "trade_date": now.astimezone(KST).date().isoformat(),
                    "as_of": minute(now.astimezone(KST)).isoformat(), "investor": investor, "net_value": v,
                    "net_volume": None, "unit": "KRW_100M", "is_provisional": provisional, "source": "kiwoom:ka10051",
                    "listing_venue": None})
    return out


def kr_stock_flows(d: dict, code: str, now: datetime, provisional: bool) -> list[dict]:
    """ka10059 종목별 투자자 (금액, 백만원) → 억원. **장 마감 뒤에만 부른다** (위 설명)."""
    today = now.astimezone(KST).strftime("%Y%m%d")
    row = next((r for r in d.get("stk_invsr_orgn", []) if r.get("dt") == today), None)
    if not row:
        return []
    out = []
    for investor, key in (("foreign", "frgnr_invsr"), ("institution", "orgn"), ("individual", "ind_invsr")):
        v = num(row.get(key))
        if v is None:
            continue
        out.append({"subject_kind": "instrument", "subject_code": code, "trade_date": now.astimezone(KST).date().isoformat(),
                    "as_of": minute(now.astimezone(KST)).isoformat(), "investor": investor,
                    "net_value": round(v / 100, 2), "net_volume": None, "unit": "KRW_100M",
                    "is_provisional": provisional, "source": "kiwoom:ka10059", "listing_venue": "KRX"})
    return out


US_SESSION = {"pre": "pre", "regular": "regular", "after": "after", "closed": "overnight"}


def us_live_row(kind: str, code: str, d: dict, now: datetime, venue: str | None) -> dict | None:
    """usa20100 현재가. 세션 표시가 없어서 지금 시각으로 정한다. base_close_pric = 직전 정규장 종가."""
    cur, prev = price(d.get("cur_prc")), price(d.get("base_close_pric"))
    if not cur:
        return None
    sess = US_SESSION[us_session_at(now)]
    return {"subject_kind": kind, "subject_code": code, "session": sess, "as_of": minute(now.astimezone(KST)).isoformat(),
            "price": cur, "prev_close": prev, "change_pct": num(d.get("flu_rt")), "volume": num(d.get("acc_trde_qty")),
            "avg_volume_20d": None, "unit": "USD", "is_provisional": True, "source": "kiwoom:usa20100",
            "listing_venue": venue}


def us_close_row(kind: str, code: str, d: dict, now: datetime, venue: str | None) -> dict | None:
    """usa06012 일봉에서 정규장이 끝난(뉴욕 16:00 지난) 가장 최근 거래일 행 → 'close'."""
    rows = sorted(d.get("result_list", []) or [], key=lambda r: r.get("dt", ""), reverse=True)

    def closed_at(r):
        dt = datetime.strptime(r["dt"], "%Y%m%d").date()
        return datetime.combine(dt, time(16, 0), NY)

    done = [r for r in rows if r.get("dt") and closed_at(r) <= now]
    if not done:
        return None
    last = done[0]
    cur, chg = price(last.get("cur_prc")), num(last.get("pred_pre"))
    prev = None if cur is None or chg is None else round(cur - chg, 4)
    vols = [num(r.get("acc_trde_qty")) for r in done[1:21]]
    vols = [v for v in vols if v is not None]
    return {"subject_kind": kind, "subject_code": code, "session": "close",
            "as_of": closed_at(last).astimezone(KST).isoformat(), "price": cur, "prev_close": prev,
            "change_pct": num(last.get("flu_rt")), "volume": num(last.get("acc_trde_qty")),
            "avg_volume_20d": round(sum(vols) / len(vols), 1) if len(vols) >= 10 else None, "unit": "USD",
            "is_provisional": False, "source": "kiwoom:usa06012", "listing_venue": venue}


def fred_rows(text: str) -> list[dict]:
    """FRED CSV (observation_date, DGS10, DGS2) → 계열별 최근 값과 그 전 값. 빈 칸(휴장)은 건너뛴다."""
    rd = list(csv.DictReader(io.StringIO(text)))
    out = []
    for sid, code in FRED_SERIES.items():
        vals = [(r.get("observation_date") or r.get("DATE"), num(r.get(sid))) for r in rd]
        vals = [(d, v) for d, v in vals if d and v is not None]
        if not vals:
            continue
        (d1, v1) = vals[-1]
        prev = vals[-2][1] if len(vals) > 1 else None
        as_of = datetime.combine(date.fromisoformat(d1), time(16, 0), NY).astimezone(KST)
        out.append({"subject_kind": "rate", "subject_code": code, "session": "close", "as_of": as_of.isoformat(),
                    "price": v1, "prev_close": prev, "change_pct": None, "volume": None, "avg_volume_20d": None,
                    "unit": "%", "is_provisional": False, "source": f"FRED:{sid}", "listing_venue": None})
    return out


# ---------------------------------------------------------------------------
# 호출
# ---------------------------------------------------------------------------
def load_kiwoom_keys() -> tuple[str, str]:
    path = Path(os.environ.get("AIR_KIWOOM_ENV", ROOT / "shared" / "market-data" / ".env"))
    env = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    key = os.environ.get("KIWOOM_APPKEY") or env.get("KIWOOM_APPKEY")
    secret = os.environ.get("KIWOOM_SECRETKEY") or env.get("KIWOOM_SECRETKEY")
    if not key or not secret:
        raise SystemExit(f"키움 키가 없습니다: {path} 에 KIWOOM_APPKEY·KIWOOM_SECRETKEY (값은 출력하지 않는다)")
    return key, secret


class Kiwoom:
    def __init__(self, appkey: str, secret: str, pause: float = 0.25):
        self.pause = pause
        self.token = self._post("/oauth2/token", {"grant_type": "client_credentials", "appkey": appkey,
                                                  "secretkey": secret}, None)["token"]

    def _post(self, path: str, body: dict, api_id: str | None) -> dict:
        headers = {"Content-Type": "application/json;charset=UTF-8"}
        if api_id:
            headers |= {"authorization": f"Bearer {self.token}", "api-id": api_id}
        req = urllib.request.Request(KIWOOM_BASE + path, json.dumps(body).encode(), headers)
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    data = json.loads(r.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < 3:
                    _time.sleep(1 + attempt)
                    continue
                raise
        if str(data.get("return_code", "0")) not in ("0", "None"):
            raise RuntimeError(f"{api_id} 실패: {data.get('return_msg')}")
        _time.sleep(self.pause)
        return data

    def call(self, api_id: str, path: str, body: dict) -> dict:
        return self._post(path, body, api_id)


def holdings_symbols(conn) -> list[tuple[str, str]]:
    """모든 사용자의 보유(최신 스냅샷)·관심 종목 → (상장시장, 종목코드)."""
    sql = """
    with latest as (
      select distinct on (user_id) snapshot_id from air.portfolio_snapshots order by user_id, as_of desc
    ), ids as (
      select p.instrument_id from latest join air.positions p using (snapshot_id)
       where p.instrument_id is not null and (p.quantity is null or p.quantity > 0)
      union select wi.instrument_id from air.watchlist_items wi
      union select i.instrument_id from air.user_settings us
        cross join lateral jsonb_array_elements_text(
          case when jsonb_typeof(us.data->'watchlist') = 'array' then us.data->'watchlist' else '[]'::jsonb end) s
        join air.instruments i on i.symbol = s and i.listing_venue = 'KRX' and i.active_to is null
    )
    select distinct i.listing_venue, i.symbol from ids join air.instruments i using (instrument_id)
    """
    with conn.cursor() as cur:
        cur.execute(sql)
        return [(r["listing_venue"], r["symbol"]) for r in cur.fetchall()]


def parse_symbols(text: str) -> list[tuple[str, str]]:
    out = []
    for s in filter(None, (x.strip() for x in text.split(","))):
        venue, _, sym = s.rpartition(":")
        out.append((venue or "KRX", sym))
    return out


def collect(kw: Kiwoom, symbols: list[tuple[str, str]], now: datetime, fred_text: str | None,
            log=print) -> tuple[list[dict], list[dict]]:
    quotes, flows = [], []
    k = now.astimezone(KST)
    today = k.strftime("%Y%m%d")
    mode = kr_mode(now)
    kr = [s for v, s in symbols if v == "KRX"]
    us = [(v, s) for v, s in symbols if v in VENUE_TO_KIWOOM]

    if mode:
        provisional_flows = True   # 수급 확정 시각은 실측 중 (DATA_GAPS.md). 그 전까지 장 마감 뒤에도 잠정
        for code, (mrkt, inds) in KR_INDEXES.items():
            try:
                quotes.append(kr_index_row(code, kw.call("ka20001", "/api/dostk/sect", {"mrkt_tp": mrkt, "inds_cd": inds}), mode, now))
                flows += kr_market_flows(kw.call("ka10051", "/api/dostk/sect", {"mrkt_tp": mrkt, "amt_qty_tp": "0",
                                                                               "base_dt": today, "stex_tp": "1"}),
                                         code, inds, now, provisional_flows)
            except Exception as e:  # 한 대상이 실패해도 나머지는 받는다
                log(f"  ! 지수 {code}: {e}")
        for code in kr:
            try:
                info = kw.call("ka10001", "/api/dostk/stkinfo", {"stk_cd": code})
                avg20 = avg_volume(kw.call("ka10081", "/api/dostk/chart", {"stk_cd": code, "base_dt": today,
                                                                          "upd_stkpc_tp": "1"}).get("stk_dt_pole_chart_qry", []),
                                   today) if mode == "close" else None
                quotes.append(kr_quote_row("instrument", code, info.get("cur_prc"), info.get("base_pric"),
                                           num(info.get("trde_qty")), avg20, mode, now, "KRW"))
                if mode == "close":   # 장중 종목 수급은 집계 전이라 쓰지 않는다 (2026-12-08 실측)
                    flows += kr_stock_flows(kw.call("ka10059", "/api/dostk/stkinfo", {"dt": today, "stk_cd": code,
                                                                                     "amt_qty_tp": "1", "trde_tp": "0",
                                                                                     "unit_tp": "1000"}),
                                            code, now, provisional_flows)
            except Exception as e:
                log(f"  ! 종목 {code}: {e}")
    else:
        log("  국내: 지금은 받지 않는 시각 (정규장 또는 15:30~16:00 만)")

    targets = [("instrument", s, VENUE_TO_KIWOOM[v], v) for v, s in us] + \
              [(kind, code, ex, None) for code, (kind, ex) in US_PROXIES.items()]
    for kind, code, ex, venue in targets:
        try:
            live = us_live_row(kind, code, kw.call("usa20100", "/api/us/mrkcond", {"stex_tp": ex, "stk_cd": code}), now, venue)
            close = us_close_row(kind, code, kw.call("usa06012", "/api/us/chart", {"stex_tp": ex, "stk_cd": code,
                                                                                  "base_dt": today}), now, venue)
            # 정규장이 끝나 아무 거래도 없으면 현재가 = 종가. 같은 값을 두 번 넣지 않는다
            if live and close and live["session"] != "regular" and live["price"] == close["price"] and not live["volume"]:
                live = None
            quotes += [r for r in (close, live) if r]
        except Exception as e:
            log(f"  ! 미국 {code}: {e}")

    if fred_text:
        quotes += fred_rows(fred_text)
    return quotes, flows


def fetch_fred(now: datetime) -> str | None:
    url = FRED_CSV.format(ids=",".join(FRED_SERIES), start=(now.date() - timedelta(days=14)).isoformat())
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            return r.read().decode("utf-8")
    except Exception as e:  # FRED 가 안 되면 미국채만 빠진다
        print(f"  ! FRED: {e}")
        return None


def write_csv(path: Path, rows: list[dict], cols: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({c: ("" if r.get(c) is None else r[c]) for c in cols})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="시세·수급 수집 (키움·FRED)")
    ap.add_argument("--symbols", help="쉼표로. 국내는 코드, 미국은 NASDAQ:NVDA 처럼. 없으면 DB 의 보유·관심 종목")
    ap.add_argument("--at", help="시각을 바꿔 시험 (ISO, 시간대 포함). 실제 호출 값은 지금 값이다")
    ap.add_argument("--out", help="CSV 로 남길 폴더 (publish_quotes.py 형식)")
    ap.add_argument("--publish", action="store_true", help="air.market_quotes / market_flows 에 적재")
    args = ap.parse_args(argv)

    now = datetime.fromisoformat(args.at) if args.at else datetime.now(KST)
    if now.tzinfo is None:
        ap.error("--at 에 시간대를 넣으세요 (예: 2026-12-08T12:20+09:00)")
    conn = None
    if args.publish or not args.symbols:
        from air_briefing.repository import connect
        conn = connect()
    try:
        symbols = parse_symbols(args.symbols) if args.symbols else holdings_symbols(conn)
        print(f"{now:%Y-%m-%d %H:%M %Z} · 종목 {len(symbols)}개: {', '.join(s for _, s in symbols)}")
        quotes, flows = collect(Kiwoom(*load_kiwoom_keys()), symbols, now, fetch_fred(now))
        print(f"시세 {len(quotes)}행, 수급 {len(flows)}행")
        if args.out:
            write_csv(Path(args.out) / "quotes.csv", quotes, QUOTE_COLS)
            write_csv(Path(args.out) / "flows.csv", flows, FLOW_COLS)
            print(f"CSV: {args.out}")
        if args.publish:
            import publish_quotes as pq
            q, qe = pq.parse_quotes([{k: ("" if v is None else str(v)) for k, v in r.items()} for r in quotes])
            f, fe = pq.parse_flows([{k: ("" if v is None else str(v)) for k, v in r.items()} for r in flows])
            if qe or fe:
                print("\n".join(qe + fe), file=sys.stderr)
                return 1
            with conn.transaction(), conn.cursor() as cur:
                if q:
                    cur.executemany(pq.QUOTE_UPSERT, q)
                if f:
                    cur.executemany(pq.FLOW_UPSERT, f)
            print("적재 완료")
        return 0
    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())

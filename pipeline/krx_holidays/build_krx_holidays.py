"""한국 증시 휴장일 달력 만들기: 가져오기 → 적재 → 가공.

거래소 휴장 = 평일 중 ① 관공서 공휴일(대체·임시·선거일 포함) ② 5월 1일(근로자의날·노동절)
③ 그해 마지막 평일(연말 휴장, 12/31 이 주말이면 그 전 평일).
2018-04 ~ 2026-12 지수 일봉에서 이 규칙과 실제 휴장일이 한 날도 어긋나지 않는지 검증한다.

원천 셋
  observed  — 지수 일봉(코스피 001·코스닥 101)에 행이 없는 평일. 과거의 정본이다.
  rule      — `holidays` 패키지(우주항공청 월력요항 기반 관공서 공휴일, 한국어 이름) + 위 ②③ 규칙.
              관측이 끝난 날 이후의 휴장일은 이 규칙으로 정한다.
  reference — `exchange_calendars` XKRX (설치돼 있으면). 참고로만 대조하고 결과에 쓰지 않는다.
              (2026-12-08 확인: 4.13.4 는 2026-07-17 제헌절을 모른다)

상태
  observed    관측 기간 안. 지수 일봉에 없음
  scheduled   관측 이후 ~ covered_through(올해 말). 법정 공휴일·거래소 규정으로 이미 정해진 날
  provisional covered_through 이후 ~ 다음 해 말. 거래소가 다음 해 휴장일을 공고하기 전 추정
임시공휴일은 연중에 생긴다. 생기면 `holidays` 패키지를 올리고 다시 돌린다 (또는 --extra 로 넣는다).

출력
  <out-root>/parquet/calendar/krx_holidays.parquet  — 날짜·이름·상태·근거
  <out-root>/evidence/calendar/krx_holidays_check.json — 규칙 대 관측 대조, 참조 달력 차이
  <holidays-json>                                       — data_analysis `shared/universe/holidays.json` 과 같은 형식
                                                        (holidays·covered_through). 앱은 app/data/krx_holidays.json 을 읽는다

사용 (PowerShell)
  $env:AIR_DATA_ROOT = "<analysis-data>\\parquet\\prices"
  python pipeline/krx_holidays/build_krx_holidays.py --out-root "<analysis-data>" --holidays-json app/data/krx_holidays.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

NAME_LABOR = "근로자의날"
NAME_YEAR_END = "연말 휴장"
INDEX_CODES = ("001", "101")


# ---------- 가져오기 ----------
def observed_trading_days(index_dir: Path) -> pd.DatetimeIndex:
    """지수 일봉에 행이 있는 날. 두 시장 중 하나라도 열렸으면 거래일이다 (data_analysis TradingCalendar 와 같은 정의)."""
    days: set = set()
    for code in INDEX_CODES:
        path = index_dir / f"{code}.parquet"
        if path.exists():
            days |= set(pd.to_datetime(pd.read_parquet(path, columns=["date"])["date"]).dt.normalize())
    if not days:
        raise SystemExit(f"지수 일봉을 찾지 못했습니다: {index_dir} (AIR_DATA_ROOT 아래 index_daily/001.parquet)")
    return pd.DatetimeIndex(sorted(days))


def observed_closures(trading_days: pd.DatetimeIndex) -> list[date]:
    """관측 기간 안의 휴장 평일."""
    open_days = set(trading_days)
    span = pd.bdate_range(trading_days.min(), trading_days.max())
    return [d.date() for d in span if d not in open_days]


def last_weekday_of_year(y: int) -> date:
    d = date(y, 12, 31)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def rule_closures(start: date, end: date, extra: dict[date, str] | None = None) -> dict[date, str]:
    """규칙으로 정한 휴장 평일 → 이름."""
    import holidays  # 우주항공청 월력요항 기반 관공서 공휴일

    kr = holidays.country_holidays("KR", years=range(start.year, end.year + 1), language="ko")
    out: dict[date, str] = {}
    for d in pd.bdate_range(start, end):
        d = d.date()
        names = []
        if kr.get(d):
            names.append(kr.get(d))
        if d.month == 5 and d.day == 1 and not names:
            names.append(NAME_LABOR)
        if d == last_weekday_of_year(d.year):
            names.append(NAME_YEAR_END)
        if extra and d in extra:
            names.append(extra[d])
        if names:
            out[d] = ", ".join(dict.fromkeys(names))
    return out


def reference_closures(start: date, end: date) -> dict | None:
    """exchange_calendars XKRX 휴장 평일 (참고용). 없거나 범위 밖이면 None."""
    try:
        import exchange_calendars as xc
    except ImportError:
        return None
    cal = xc.get_calendar("XKRX", start=str(start), end=str(end + timedelta(days=400)))
    last = cal.last_session.date()
    span = pd.bdate_range(start, min(end, last))
    return {"version": xc.__version__, "through": str(min(end, last)),
            "closures": [d.date() for d in span if not cal.is_session(d)]}


# ---------- 가공 ----------
def build(trading_days: pd.DatetimeIndex, covered_through: date, provisional_through: date,
          extra: dict[date, str] | None = None) -> tuple[pd.DataFrame, dict]:
    first, last_obs = trading_days.min().date(), trading_days.max().date()
    obs = observed_closures(trading_days)
    rules = rule_closures(first, provisional_through, extra)

    # 규칙 대 관측 (관측 기간 안)
    in_obs = {d for d in rules if d <= last_obs}
    missing_in_rule = sorted(set(obs) - in_obs)      # 실제로 쉬었는데 규칙이 모름
    extra_in_rule = sorted(in_obs - set(obs))        # 규칙은 휴장인데 실제로 열림

    rows = []
    for d in obs:
        rows.append((d, rules.get(d, "휴장 (사유 미확인)"), "observed", "index_daily 001·101 에 행 없음"))
    for d, name in sorted(rules.items()):
        if d <= last_obs:
            continue
        status = "scheduled" if d <= covered_through else "provisional"
        rows.append((d, name, status, "관공서 공휴일(holidays 패키지)·근로자의날·연말 휴장 규칙"))
    df = pd.DataFrame(rows, columns=["date", "name", "status", "basis"]).sort_values("date").reset_index(drop=True)
    df["date"] = pd.to_datetime(df["date"])
    df["weekday"] = df["date"].dt.dayofweek.map(dict(enumerate("월화수목금토일")))

    check = {
        "observed_from": str(first), "observed_through": str(last_obs),
        "observed_trading_days": len(trading_days), "observed_closures": len(obs),
        "rule_matches_observed": not missing_in_rule and not extra_in_rule,
        "missing_in_rule": [str(d) for d in missing_in_rule],
        "extra_in_rule": [str(d) for d in extra_in_rule],
    }
    return df, check


def holidays_payload(df: pd.DataFrame, check: dict, covered_through: date, provisional_through: date,
                     generated_at: str) -> dict:
    """data_analysis shared/universe/holidays.json 형식 (holidays·covered_through) + 앱용 키."""
    confirmed = df[df["status"] != "provisional"]
    prov = df[df["status"] == "provisional"]
    return {
        "_note": ("휴장 평일 목록. holidays 는 holidays_from ~ covered_through 사이를 빠짐없이 덮는다 "
                  "(observed_through 까지는 지수 일봉 실측, 그 뒤는 법정 공휴일·거래소 규정). "
                  "provisional 은 거래소가 다음 해 휴장일을 공고하기 전 추정이다. "
                  "임시공휴일이 지정되면 pipeline/krx_holidays/build_krx_holidays.py 를 다시 돌린다."),
        "_source": "지수 일봉(키움 ka20006) 관측 + 관공서 공휴일(holidays 패키지, 월력요항) + 근로자의날·연말 휴장 규칙",
        "generated_at": generated_at,
        "holidays_from": check["observed_from"],
        "observed_through": check["observed_through"],
        "covered_through": str(covered_through),
        "holidays": [d.strftime("%Y-%m-%d") for d in confirmed["date"]],
        "provisional_through": str(provisional_through),
        "provisional": [d.strftime("%Y-%m-%d") for d in prov["date"]],
        "names": {d.strftime("%Y-%m-%d"): n for d, n in zip(df["date"], df["name"])},
    }


# ---------- 적재 ----------
def write_outputs(df: pd.DataFrame, check: dict, payload: dict, out_root: Path | None, holidays_json: Path | None):
    written = []
    if out_root:
        pq = out_root / "parquet" / "calendar" / "krx_holidays.parquet"
        ev = out_root / "evidence" / "calendar" / "krx_holidays_check.json"
        pq.parent.mkdir(parents=True, exist_ok=True)
        ev.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(pq, index=False)
        ev.write_text(json.dumps(check, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written += [pq, ev]
    if holidays_json:
        holidays_json.parent.mkdir(parents=True, exist_ok=True)
        holidays_json.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        written.append(holidays_json)
    return written


def parse_extra(items: list[str]) -> dict[date, str]:
    """--extra 2027-03-03=임시공휴일 (패키지가 아직 모르는 임시공휴일)."""
    out = {}
    for it in items or []:
        d, _, name = it.partition("=")
        out[date.fromisoformat(d)] = name or "임시 휴장"
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--data-root", default=os.environ.get("AIR_DATA_ROOT"),
                   help="analysis-data/parquet/prices (index_daily/ 가 있는 곳). 기본 AIR_DATA_ROOT")
    p.add_argument("--out-root", type=Path, help="analysis-data 폴더. parquet·evidence 를 여기에 쓴다")
    p.add_argument("--holidays-json", type=Path, help="holidays.json 을 쓸 곳 (앱: app/data/krx_holidays.json)")
    p.add_argument("--covered-through", type=date.fromisoformat,
                   help="확정으로 볼 마지막 날. 기본: 관측 마지막 날이 속한 해의 12-31")
    p.add_argument("--provisional-years", type=int, default=1, help="그 뒤 추정으로 덮을 해 수 (기본 1)")
    p.add_argument("--extra", nargs="*", help="패키지가 아직 모르는 휴장일 YYYY-MM-DD=이름")
    p.add_argument("--allow-mismatch", action="store_true", help="규칙과 관측이 어긋나도 파일을 쓴다")
    a = p.parse_args(argv)
    if not a.data_root:
        print("AIR_DATA_ROOT(또는 --data-root)가 필요합니다: analysis-data\\parquet\\prices", file=sys.stderr)
        return 2

    days = observed_trading_days(Path(a.data_root) / "index_daily")
    covered = a.covered_through or date(days.max().year, 12, 31)
    prov_end = date(covered.year + a.provisional_years, 12, 31)
    df, check = build(days, covered, prov_end, parse_extra(a.extra))

    ref = reference_closures(days.min().date(), prov_end)
    if ref:
        mine = set(df["date"].dt.date)
        upto = date.fromisoformat(ref["through"])
        rset = set(ref["closures"])
        check["reference"] = {
            "package": f"exchange_calendars {ref['version']} XKRX", "through": ref["through"],
            "only_here": [str(d) for d in sorted(x for x in mine - rset if x <= upto)],
            "only_reference": [str(d) for d in sorted(rset - mine)],
        }
    import holidays as _h
    check["rule_package"] = f"holidays {_h.__version__}"
    check["covered_through"], check["provisional_through"] = str(covered), str(prov_end)
    check["counts"] = df["status"].value_counts().to_dict()
    generated = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    check["generated_at"] = generated

    print(json.dumps({k: v for k, v in check.items() if k != "generated_at"}, ensure_ascii=False, indent=1))
    if not check["rule_matches_observed"] and not a.allow_mismatch:
        print("규칙과 관측이 어긋납니다. 위 missing/extra 를 확인하세요 (--allow-mismatch 로 강제).", file=sys.stderr)
        return 1
    payload = holidays_payload(df, check, covered, prov_end, generated)
    for w in write_outputs(df, check, payload, a.out_root, a.holidays_json):
        print("wrote", w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

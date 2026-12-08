"""Collect Bank of Korea and Ministry of Data and Statistics schedules without browser automation.

data_analysis flows/02-calendar-sync (57ac8e5) 에서 복사해 지표를 늘렸다 (2026-12-08, TDK briefing-holiday pipeline/calendar_sync):
  - 국가데이터처 보도계획: 소비자물가동향(CPI) + **고용동향(LABOR)·산업활동동향(INDUSTRY)**
  - 한국은행 공표일정: + **연간 국민계정(NATIONAL_ACCOUNTS)** "YYYY년 국민계정(확정) 및 YYYY년 국민계정(잠정)"
  운영 적재 전에 25_schedule_labor_industry_na.sql (sync_bok_schedule 확장)을 먼저 적용해야 한다.
"""
import argparse
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys

from bs4 import BeautifulSoup
import requests
from schedule_family import family_for, validate_schedules

HERE = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9), "KST")
MONTH_URL = "https://www.bok.or.kr/portal/stats/statsPublictSchdul/listCldr.do"
MEETING_URL = "https://www.bok.or.kr/portal/singl/crncyPolicyDrcMtg/listYear.do"
MODS_URL = "https://www.mods.go.kr/newsPln.es"
MODS_ARGS = {"mid": "a10305000000"}
CPI_TITLE = re.compile(r"(20\d{2})년\s*(\d{1,2})월(?:\s*및\s*연간)?\s*소비자물가\s*동향")
#: 국가데이터처 월간 보도계획의 보도자료명 → (지표, type_code). 제목 전체가 맞을 때만 받는다 (부가 자료 제외)
MODS_RELEASES = {
    "CPI": (CPI_TITLE, "MACRO_RELEASE.INFLATION"),
    "LABOR": (re.compile(r"(20\d{2})년\s*(\d{1,2})월(?:\s*및\s*연간)?\s*고용\s*동향"), "MACRO_RELEASE.LABOR"),
    "INDUSTRY": (re.compile(r"(20\d{2})년\s*(\d{1,2})월(?:\s*및\s*연간)?\s*산업활동\s*동향"),
                 "MACRO_RELEASE.PRODUCTION_TRADE"),
}
NATIONAL_ACCOUNTS = re.compile(r"(20\d{2})년\s*국민계정\s*\((확정|잠정)\)")
MONTH_ARGS = {"menuNo": "200775"}
MEETING_ARGS = {"menuNo": "200755", "mtgSe": "A"}
MONTHLY_DATE = re.compile(r"20\d{2}-\d{2}-\d{2}")
MEETING_DATE = re.compile(r"(\d{1,2})월\s*(\d{1,2})일")
PERIOD_MONTH = re.compile(r"(20\d{2})년\s*(\d{1,2})월")
PERIOD_QUARTER = re.compile(r"(20\d{2})년\s*([1-4])\s*(?:/\s*4\s*)?분기")


@dataclass(frozen=True)
class Schedule:
    schedule_key: str
    type_code: str
    title: str
    release_date: str
    release_at: str | None
    source_url: str


def table_rows(html, header):
    soup = BeautifulSoup(html, "html.parser")
    for table in soup.find_all("table"):
        heading = " ".join(th.get_text(" ", strip=True) for th in table.find_all("th"))
        if header(heading):
            return [[cell.get_text(" ", strip=True) for cell in row.find_all("td", recursive=False)]
                    for row in table.find_all("tr")]
    raise ValueError("Expected official schedule table was not found.")


def release_fields(title):
    stage = next((value for label, value in (("속보", "advance"), ("잠정", "preliminary"), ("확정", "final"))
                  if label in title), "release")
    monthly = None
    if "생산자물가지수" in title and "수출입" not in title:
        monthly = ("PPI", "MACRO_RELEASE.INFLATION")
    elif re.match(r"20\d{2}년\s*\d{1,2}월\s*국제수지(?:\b|$)", title):
        monthly = ("BOP", "MACRO_RELEASE.BALANCE_OF_PAYMENTS")
    elif re.search(r"통화\s*(?:및|·)\s*유동성", title):
        monthly = ("M2", "MACRO_RELEASE.MONEY_SUPPLY")
    if monthly is not None:
        series, type_code = monthly
        period = PERIOD_MONTH.search(title)
        if period is None or not 1 <= int(period[2]) <= 12:
            raise ValueError(f"Missing {series} reference month in {title!r}")
        return f"{series}:{period[1]}-{int(period[2]):02d}:{stage}", type_code
    accounts = NATIONAL_ACCOUNTS.findall(title)
    if accounts:  # "2024년 국민계정(확정) 및 2025년 국민계정(잠정)" → 가장 최근 연도와 그 단계
        year, label = max(accounts)
        stage = {"확정": "final", "잠정": "preliminary"}[label]
        return f"NATIONAL_ACCOUNTS:{year}:{stage}", "MACRO_RELEASE.GROWTH"
    if "국내총생산" in title or "국민소득" in title:
        period = PERIOD_QUARTER.search(title)
        if period is None:
            return None
        series = "GNI" if "국민소득" in title else "GDP"
        return f"{series}:{period[1]}Q{period[2]}:{stage}", "MACRO_RELEASE.GROWTH"
    return None


def parse_monthly(html, source_url, month):
    result = []
    rows = table_rows(html, lambda text: ("일자" in text or "일시" in text or "공표일" in text) and
                     ("통계" in text or "자료" in text))
    for cells in rows:
        if len(cells) < 3 or not MONTHLY_DATE.fullmatch(cells[0]) or not cells[0].startswith(month):
            continue
        fields = release_fields(cells[2])
        if fields is None:
            continue
        clock = cells[1].strip()
        release_at = None
        if clock not in ("", "-", "미정"):
            hour, minute = map(int, clock.split(":"))
            release_at = datetime.combine(date.fromisoformat(cells[0]), time(hour, minute), KST).isoformat()
        key, type_code = fields
        result.append(Schedule("KR:BOK:" + key, type_code, cells[2], cells[0], release_at, source_url))
    return result


def parse_mods(html, source_url, month, indicators=tuple(MODS_RELEASES)):
    """국가데이터처 월간 보도계획 → 일정. 보도자료명이 MODS_RELEASES 의 꼴과 전부 맞는 행만."""
    soup = BeautifulSoup(html, "html.parser")
    heading = re.compile(rf"{month.year}년\s*0?{month.month}월\s*보도계획")
    if not any(heading.fullmatch(node.get_text(" ", strip=True))
               for node in soup.find_all(["h2", "h3", "h4", "h5", "strong"])):
        return []
    rows = table_rows(html, lambda text: "보도일자" in text and "보도시간" in text and "보도자료명" in text)
    result = []
    for cells in rows:
        if len(cells) < 3:
            continue
        for indicator in indicators:
            pattern, type_code = MODS_RELEASES[indicator]
            period = pattern.fullmatch(cells[2])
            if period is None:
                continue
            day = re.match(r"^(\d{1,2})\s*\.\s*(\d{1,2})\s*\.", cells[0])
            if day is None or int(day[1]) != month.month:
                raise ValueError(f"{indicator} row does not have a valid date in the requested month.")
            release_date = date(month.year, month.month, int(day[2]))
            clock = cells[1].strip()
            release_at = None
            if clock not in ("", "-", "미정"):
                hour, minute = map(int, clock.split(":"))
                release_at = datetime.combine(release_date, time(hour, minute), KST).isoformat()
            reference_month = date(int(period[1]), int(period[2]), 1).strftime("%Y-%m")
            result.append(Schedule(f"KR:MODS:{indicator}:{reference_month}:release", type_code, cells[2],
                                   release_date.isoformat(), release_at, source_url))
    return result


def parse_mods_cpi(html, source_url, month):
    """예전 이름 (CPI 만)."""
    return parse_mods(html, source_url, month, ("CPI",))


def parse_meetings(html, year):
    rows = table_rows(html, lambda text: "회의일자" in text and "결정문" in text)
    return sorted({date(year, int(match[1]), int(match[2]))
                   for cells in rows if cells and (match := MEETING_DATE.search(cells[0]))})


def meeting_schedules(year, live, published):
    reference_days = [date.fromisoformat(item) for item in published.get("dates", [])]
    annual_source = published.get("source_url")
    if len(live) == 8:
        items = [(day, meeting_url(year)) for day in live]
    elif len(reference_days) == 8:
        slots = {day.month: index for index, day in enumerate(reference_days)}
        if any(day.month not in slots for day in live) or len({day.month for day in live}) != len(live):
            raise ValueError(f"Ambiguous meeting slot in {year}; review the official calendar.")
        items = [(day, annual_source) for day in reference_days]
        for day in live:
            items[slots[day.month]] = (day, meeting_url(year))
    elif not live:
        return []
    else:
        raise ValueError(f"Incomplete meeting calendar for {year}; supply the official annual notice.")
    return [Schedule(f"KR:BOK:RATE_MEETING:{year}:{slot:02d}", "MONETARY_POLICY.RATE_DECISION",
                     f"한국은행 기준금리 결정 ({day.isoformat()})", day.isoformat(), None, url)
            for slot, (day, url) in enumerate(items, start=1)]


def meeting_url(year):
    return requests.Request("GET", MEETING_URL, params={**MEETING_ARGS, "pYear": year}).prepare().url


def fetch(session, url, params):
    response = session.get(url, params=params, timeout=(8, 30))
    response.raise_for_status()
    return response.content, response.url


def collect(as_of):
    published = json.loads((HERE / "official-meetings.json").read_text(encoding="utf-8"))
    month = as_of.replace(day=1)
    months = [month]
    for _ in range(2):
        months.append((months[-1].replace(day=28) + timedelta(days=4)).replace(day=1))
    rows = []
    with requests.Session() as session:
        for day in months:
            label = day.strftime("%Y-%m")
            html, url = fetch(session, MONTH_URL, {**MONTH_ARGS, "date": label})
            rows.extend(parse_monthly(html, url, label))
        for year in sorted({day.year for day in months}):
            html, _ = fetch(session, MEETING_URL, {**MEETING_ARGS, "pYear": year})
            rows.extend(meeting_schedules(year, parse_meetings(html, year), published.get(str(year), {})))
        for day in months:
            try:
                html, url = fetch(session, MODS_URL, {**MODS_ARGS, "oa_mm": day.strftime("%m")})
                rows.extend(parse_mods(html, url, day))
            except (requests.RequestException, ValueError) as error:
                print(f"MODS release calendar for {day:%Y-%m} unavailable ({type(error).__name__}).",
                      file=sys.stderr)
    future = {}
    for row in rows:
        if row.release_date < as_of.isoformat():
            continue
        if row.schedule_key in future and future[row.schedule_key] != row:
            raise ValueError(f"Conflicting schedule for {row.schedule_key}")
        future[row.schedule_key] = row
    if not future:
        raise ValueError("No supported upcoming BOK events found; no database changes made.")

    # 모든 일정 키가 발표 family 로 해석되는지 확인한다.
    # 새 지표를 넣고 schedule_family.py 를 안 고치면 **여기서 멈춘다.**
    # 조용히 넘어가면 그 사건의 종목 중요도를 고를 수 없다 (docs/07-open-items.md A10).
    problems = validate_schedules(future)
    if problems:
        raise ValueError(
            "발표 family 로 해석되지 않는 일정 키가 있습니다. "
            "flows/02-calendar-sync/schedule_family.py 의 INDICATOR_TO_FAMILY 를 함께 고치세요.\n  "
            + "\n  ".join(problems))

    return sorted(future.values(), key=lambda item: (item.release_date, item.schedule_key))


def database_error_message(error):
    """Interpret DB errors without exposing the URI or the raw driver message."""
    state = getattr(error, "sqlstate", None)
    detail = str(error).casefold()
    if "tenant or user not found" in detail or ("tenant/user" in detail and "not found" in detail):
        return "POOLER-PROJECT: Supabase pooler could not route to AIR. Copy the exact AIR Session pooler host."
    if state == "28P01" or "password authentication failed" in detail or "wrong password" in detail:
        return "DB-PASSWORD: Supabase rejected the AIR database password."
    if "could not translate host name" in detail or "getaddrinfo" in detail or "name or service not known" in detail:
        return "DB-DNS: Could not resolve the Session pooler hostname."
    if "ssl" in detail or "certificate" in detail or "tls" in detail:
        return "DB-TLS: The encrypted connection to the Session pooler failed."
    if any(token in detail for token in ("timeout", "timed out", "connection refused", "network is unreachable", "server closed the connection")):
        return "DB-NETWORK: Could not reach or finish connecting to the Session pooler on TCP port 5432."
    if state == "42501" or "permission denied" in detail:
        return "DB-PERMISSION: Connected, but the database role cannot publish AIR schedules."
    if state == "42883":
        return "DB-FUNCTION: Connected, but the AIR schedule function was not found."
    safe_state = state if isinstance(state, str) and re.fullmatch(r"[0-9A-Z]{5}", state) else "unknown"
    return f"DB-UNKNOWN: AIR schedule database operation failed (SQLSTATE {safe_state})."


def publish(rows):
    url = os.environ.get("AIR_SCHEDULE_DATABASE_URL", "").strip()
    if not url:
        raise ValueError("Set AIR_SCHEDULE_DATABASE_URL for database publishing.")
    try:
        import psycopg
        from psycopg.types.json import Jsonb
    except ImportError:
        raise ValueError("Install the packages in requirements.txt for database publishing.") from None
    try:
        with psycopg.connect(url, connect_timeout=10) as conn:
            result = conn.execute("select air.sync_bok_schedule(%s)", (Jsonb(rows),)).fetchone()[0]
        return result
    except psycopg.Error as error:
        raise RuntimeError(database_error_message(error)) from None


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--as-of", type=date.fromisoformat, default=datetime.now(KST).date())
    cli.add_argument("--publish", action="store_true", help="Apply schedules to AIR.")
    args = cli.parse_args()
    rows = [asdict(row) for row in collect(args.as_of)]
    print(json.dumps(publish(rows) if args.publish else rows, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (requests.RequestException, RuntimeError, ValueError) as error:
        detail = f"Official BOK schedule request failed ({type(error).__name__})." if isinstance(error, requests.RequestException) else str(error)
        print(detail, file=sys.stderr)
        raise SystemExit(1) from None

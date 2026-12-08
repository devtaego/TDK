"""사실 한 줄(display)을 만든다. LLM 은 이 문자열 안의 숫자만 쓸 수 있다.

숫자 표기를 여기서 한 번 정하면, LLM 이 반올림을 바꾸거나 단위를 빠뜨려도
검증기(verify.py)가 "사실에 없는 숫자" 로 잡는다.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from .slots import KST, SESSION_KO

INVESTOR_KO = {"foreign": "외국인", "institution": "기관", "individual": "개인"}

STAGE_KO = {
    "announced": "발표", "confirmed": "확정", "approved": "승인", "implemented": "시행",
    "proposed": "제안", "rumor": "미확인 보도", "scheduled": "예정", "withdrawn": "철회",
}

ESTIMATE_KO = {
    "ready": "측정 근거 있음",
    "research_prior": "달력 중요도만 있음",
    "low_sample": "표본 부족",
}

SUBJECT_KO = {
    "KOSPI": "코스피", "KOSDAQ": "코스닥", "SPX": "S&P500", "NDX": "나스닥100", "DJI": "다우",
    "SOX": "필라델피아 반도체", "ES": "S&P500 선물", "NQ": "나스닥100 선물", "KOSPI200F": "코스피200 선물",
    "USDKRW": "원·달러 환율", "DXY": "달러인덱스", "UST10Y": "미국채 10년", "UST2Y": "미국채 2년",
    "KTB3Y": "국고채 3년", "KTB10Y": "국고채 10년", "WTI": "WTI 유가", "GOLD": "금",
    # 미국 지수·달러·원유는 ETF 가격으로 대신한다 (2026-12-08). 이름에 ETF 임을 드러낸다
    "SPY": "S&P500 ETF(SPY)", "QQQ": "나스닥100 ETF(QQQ)", "DIA": "다우 ETF(DIA)", "SOXX": "반도체 ETF(SOXX)",
    "UUP": "달러 ETF(UUP)", "USO": "원유 ETF(USO)",
}


def num(x) -> float | None:
    if x is None:
        return None
    if isinstance(x, Decimal):
        return float(x)
    return float(x)


def kst_stamp(ts: datetime | None) -> str:
    if ts is None:
        return "시각 미상"
    return ts.astimezone(KST).strftime("%m/%d %H:%M")


def fmt_price(price: float, unit: str) -> str:
    if unit == "KRW":
        return f"{price:,.0f}원"
    if unit == "USD":
        return f"{price:,.2f}달러"
    if unit == "%":
        return f"{price:.2f}%"
    if unit == "pt":
        return f"{price:,.2f}"
    return f"{price:,.2f} {unit}"


def quote_display(row: dict, name: str) -> str:
    price = num(row["price"])
    unit = row["unit"]
    if row["subject_kind"] == "fx":   # 환율은 소수 둘째 자리까지
        shown = f"{price:,.2f}원" if unit == "KRW" else fmt_price(price, unit)
    else:
        shown = fmt_price(price, unit)
    parts = [f"{name} {shown}"]
    change = num(row.get("change_pct"))
    prev = num(row.get("prev_close"))
    if unit == "%" and prev is not None:
        # 금리는 % 등락률이 아니라 bp 변화로 쓴다
        parts.append(f"(전일 대비 {round((price - prev) * 100):+d}bp)")
    elif change is not None:
        parts.append(f"({change:+.2f}%)")
    vol, avg = num(row.get("volume")), num(row.get("avg_volume_20d"))
    if vol is not None and avg:
        parts.append(f"거래량 20일 평균의 {vol / avg:.1f}배")
    session = SESSION_KO.get(row["session"], row["session"])
    tag = " 잠정" if row["is_provisional"] else ""
    if row.get("source") == "ECOS":   # 일별 값: 시각이 아니라 날짜. 비교 대상 날짜도 붙인다
        prev_d = row.get("prev_date")
        base = f" (비교 {prev_d:%m/%d})" if isinstance(prev_d, date) else ""
        parts.append(f"· {row['as_of'].astimezone(KST):%m/%d} 종가{base} · 출처 한국은행 ECOS")
        return " ".join(parts).replace("(전일 대비", "(전 거래일 대비")
    if row["session"] == "close":   # 종가는 시각 대신 그 시장의 날짜 (미국 12/07 종가 = 한국 12/08 06:00)
        from .slots import NY
        us = unit == "USD" or str(row.get("source") or "").startswith("FRED")
        tz, where = (NY, "뉴욕 ") if us else (KST, "")
        parts.append(f"· {where}{row['as_of'].astimezone(tz):%m/%d} 종가")
        return " ".join(parts)
    parts.append(f"· {session}{tag} · {kst_stamp(row['as_of'])} 기준")
    return " ".join(parts)


def flow_display(row: dict, name: str) -> str:
    investor = INVESTOR_KO.get(row["investor"], row["investor"])
    value, unit = num(row.get("net_value")), row["unit"]
    if value is not None and unit == "KRW_100M":
        amount = f"{value:+,.0f}억원"
    elif value is not None:
        amount = f"{value:+,.0f} {unit}"
    else:
        amount = f"{num(row.get('net_volume')):+,.0f}주"
    tag = " 잠정" if row["is_provisional"] else ""
    return f"{name} {investor} 순매수 {amount} · {kst_stamp(row['as_of'])} 기준{tag}"


def _fact_value(f: dict) -> str | None:
    if f.get("number") is not None:
        n = num(f["number"])
        text = f"{n:,.0f}" if abs(n) >= 1000 else f"{n:,.4g}"
        return f"{text}{f.get('unit') or ''}"
    return f.get("text")


def event_display(row: dict, max_facts: int) -> str:
    stage = STAGE_KO.get(row["stage"], row["stage"])
    when = (row["available_at"].astimezone(KST).strftime("%m/%d") + " (시각 미상)"
            if row.get("time_precision") == "date" else kst_stamp(row["available_at"]))
    head = f"[{row['label_ko']}] {row['title']} · {stage} {when}"
    if row.get("publisher"):
        head += f" · 출처 {row['publisher']}"
    facts = []
    for f in (row.get("facts") or [])[:max_facts]:
        value = _fact_value(f)
        if value:
            label = f.get("metric") or "값"
            period = f" ({f['period']})" if f.get("period") else ""
            facts.append(f"{label}{period} {value}")
    if facts:
        head += " · " + ", ".join(facts)
    if row.get("summary"):
        head += f" · 요약: {row['summary']}"
    return head


def impact_display(link: dict) -> str | None:
    """종목 업종의 과거 반응. 별점은 쓰지 않는다 (2026-12-08, 마이그레이션 23).

    측정이 있는 업종(ready)만 배율을 말한다. 측정이 부족하면 숫자 없이 그렇다고만 한다.
    업종 프로필이 없으면(unscored) 말하지 않는다.
    """
    if link.get("impact_basis") in (None, "unscored"):
        return None
    status = link.get("estimate_status")
    if status == "ready" and link.get("relative_reaction") is not None:
        return f"업종 과거 반응 평소 대비 {num(link['relative_reaction']):.2f}배 ({ESTIMATE_KO.get(status, status)})"
    return f"업종 과거 반응 측정 부족 ({ESTIMATE_KO.get(status, status or '상태 미상')})"


def schedule_display(row: dict) -> str:
    from .schedule_importance import label
    ts = row["scheduled_at"]
    when = ts.astimezone(KST).strftime("%m/%d") + " (시각 미정)" if row.get("date_only") else kst_stamp(ts)
    text = f"{when} {row['label_ko']}: {row['title']}"
    imp = label(row.get("calendar_stars"), row.get("calendar_is_proxy"))
    return f"{text} · {imp}" if imp else text


def anomaly_display(row: dict, name: str) -> str:
    direction = "급등" if row["direction"] == "up" else "급락"
    td = row["trade_date"]
    day = td.strftime("%m/%d") if isinstance(td, date) else str(td)
    basis = "종가 기준 " if row.get("signal_scope") == "close" else ""
    parts = [f"{name} {day} {basis}이상 {direction} 판정"]
    if row.get("excess_return") is not None:
        parts.append(f"시장 대비 초과수익률 {num(row['excess_return']) * 100:+.2f}%")
    if row.get("z_score") is not None:
        parts.append(f"z {num(row['z_score']):.1f}")
    return " · ".join(parts) + " (원인은 판정에 포함되지 않음)"

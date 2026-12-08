"""데이터팀 이상치 판정(air.anomaly_signals)을 브리핑·알림 문장으로.

판정 규칙의 정본은 data_analysis 브랜치다.
  흐름 5 (signal_scope='close')    장마감 후, 정규장 종가(15:30) 기준, 시장모형 ε = r − β·r_지수,
                                   기준선 60일 중앙값·1.4826×MAD, k_on 3.5 (docs/06-anomaly-rules.md)
  흐름 6 (signal_scope='intraday') 장중 5분봉, 시가 대비 누적 ε, 시간대 6구간 × 규모군 기준값 k (v4b)
이 서버의 analysis/anomaly.py(20일 표준편차 2.5배 & 3%)는 팀 판정이 없을 때만 쓰는 대체 규칙이다.

수익률 단위: raw_return·stock_return·excess_return 은 비율(0.0607 = 6.07%). stock_return·excess_return 은 log.
원인은 판정에 들어 있지 않다 — 문장에서 원인을 말하지 않는다.
"""
from __future__ import annotations

from datetime import date, datetime, time

from .. import clock
from ..speech import move

SCOPE_KO = {"close": "장 마감 판정", "intraday": "장중 판정"}


def _josa(name: str, pair: str = "이가") -> str:
    ch = name[-1] if name else ""
    has = "가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28 != 0
    return name + (pair[0] if has else pair[1])


def pick(rows: list[dict], code: str, today: date, slot: str | None = None, intraday: bool = True) -> dict | None:
    """그 종목에 대해 지금 말할 판정 하나.
    오늘 종가 판정 > 오늘 장중 판정(가장 늦은 봉) > (아침·주말이면) 직전 거래일 종가 판정.
    intraday=False: 장중(5분봉, 흐름 6) 판정은 고르지 않는다. 브리핑이 이렇게 부른다 — 장중 판정은 브리핑에 넣지 않고
    실시간 알림으로만 보낸다 (2026-12-08 사용자 결정)."""
    mine = [r for r in rows if r.get("symbol") == code]
    today_close = [r for r in mine if r["trade_date"] == today and r["signal_scope"] == "close"]
    if today_close:
        return max(today_close, key=lambda r: abs(r.get("z_score") or 0))
    today_intra = [r for r in mine if intraday and r["trade_date"] == today and r["signal_scope"] == "intraday"]
    if today_intra:
        return max(today_intra, key=lambda r: r.get("bar_time") or "")
    if slot in ("morning", "weekend"):
        past = sorted((r for r in mine if r["signal_scope"] == "close" and r["trade_date"] < today),
                      key=lambda r: r["trade_date"], reverse=True)
        return past[0] if past else None
    return None


def score(row: dict) -> float:
    """브리핑·알림 정렬 점수. 기준값 대비 몇 배 넘었나로 본다 (k 가 시간대·규모군마다 달라 |z| 만으로는 비교가 안 된다)."""
    z, k = abs(row.get("z_score") or 0), row.get("threshold_on") or 3.5
    return 50 + min(z / k, 4) * 12.5


def pct(v: float | None) -> str:
    return "" if v is None else f"{v * 100:+.2f}%"


def display(row: dict, name: str) -> str:
    """화면 한 줄 (숫자·기준 포함)."""
    d = row["trade_date"]
    day = d.strftime("%m/%d") if isinstance(d, date) else str(d)
    if row["signal_scope"] == "intraday":
        head = f"{name} {day} {row.get('bar_time') or ''} 장중 이상 변동 · 시가 대비 {pct(row.get('stock_return'))}"
    else:
        head = f"{name} {day} 장 마감 이상 변동 · 등락 {pct(row.get('raw_return'))}"
    parts = [head, f"시장 영향(β {row['beta']:.2f})을 뺀 초과 {pct(row.get('excess_return'))}"
             if row.get("beta") is not None else f"시장 대비 초과 {pct(row.get('excess_return'))}"]
    if row.get("z_score") is not None:
        parts.append(f"z {row['z_score']:+.1f} (기준 {row.get('threshold_on') or 0:.1f})")
    return " · ".join(parts) + " · 데이터팀 판정, 원인은 판정에 포함되지 않음"


def speech(row: dict, name: str, mode: str = "normal", today: date | None = None) -> str:
    """귀로 듣는 문장. 숫자는 쉬움 모드에서 줄인다.
    today 를 주면 종가 판정이 오늘 것이 아닐 때(아침·주말) 그 거래일을 앞에 붙인다 ("어제 SK하이닉스가 …")."""
    up = (row.get("excess_return") or 0) > 0
    word = "오르고" if up else "내리고"
    if row["signal_scope"] == "intraday":
        when = f"{row['bar_time']} 기준으로 " if row.get("bar_time") else ""
        base = f"{when}{_josa(name)} 장 시작 뒤 시장 흐름보다 크게 {word} 있어요"
        rate = row.get("stock_return")
    else:
        td = row.get("trade_date")
        td = date.fromisoformat(td) if isinstance(td, str) else td
        day = clock.spoken_day(td, today) if today and isinstance(td, date) and td != today else ""
        base = f"{day + ' ' if day else ''}{_josa(name)} 시장 흐름을 빼고 봐도 평소보다 크게 {'올랐어요' if up else '내렸어요'}"
        rate = row.get("raw_return")
    if mode == "easy" or rate is None:
        return base + "."
    out = f"{base}. 하루 등락은 {move(rate * 100)}" if row["signal_scope"] == "close" \
        else f"{base}. 시가보다 {move(rate * 100)}"
    if mode == "investor" and row.get("z_score") is not None:
        out += f", 평소 대비 {abs(row['z_score']):.1f} 표준편차"
    return out + "."


def kr_session_open(now: datetime) -> bool:
    return now.weekday() < 5 and time(9, 0) <= now.time() < time(15, 30)

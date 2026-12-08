"""투자자별 매매(수급) 한 줄 설명. 키움 ka10059 일자별 순매수 금액(백만원)을 쓴다.

사실만 말한다: 누가 얼마나 사고팔았는지, 며칠 연속인지. 앞으로 오를지 내릴지는 말하지 않는다.

금액을 말할 기준은 종목 크기에 맞춘다 (2026-12-08 사용자 결정): 순매수·순매도가 그 종목 하루 평균 거래대금
(최근 60거래일, 키움 ka10081)의 3% 이상일 때만 말한다. 예전 고정 1억 원 기준은 삼성전자에는 너무 작고
작은 종목에는 너무 컸다. 3% 는 예전 1억 원이 하루 거래대금 약 33억 원 종목에 맞던 비율이다 (제품 규칙).
거래대금을 모르면 예전 1억 원 기준으로 대신한다. 연속 일수(3거래일 이상)는 금액과 상관없이 말한다.
"""
from ..speech import krw_approx

WHO = (("frgn", "외국인"), ("orgn", "기관"))
SHARE_OF_VALUE = 0.03  # 하루 평균 거래대금 대비
FALLBACK_WON = 100_000_000  # 거래대금을 모를 때


def threshold(avg_value_won: float | None) -> float:
    return avg_value_won * SHARE_OF_VALUE if avg_value_won and avg_value_won > 0 else FALLBACK_WON


def streak(rows: list[dict], key: str) -> int:
    """최신일부터 같은 방향(순매수/순매도)이 며칠 이어졌는지. 부호 포함 (+3 = 3일 연속 순매수)."""
    n, sign = 0, 0
    for r in rows:
        v = r.get(key, 0)
        s = (v > 0) - (v < 0)
        if s == 0 or (sign and s != sign):
            break
        sign, n = s, n + 1
    return n * sign


def flow_speech(rows: list[dict], intraday: bool = True, avg_value_won: float | None = None) -> str:
    """예) '오늘 지금까지 외국인은 약 120억 원 순매수, 기관은 약 40억 원 순매도예요. 외국인은 3거래일 연속 순매수예요.'"""
    if not rows:
        return ""
    today = rows[0]
    parts = []
    cut = threshold(avg_value_won)
    for key, name in WHO:
        v = today.get(key, 0) * 1_000_000  # 백만원 → 원
        if abs(v) >= cut:  # 종목 하루 거래대금의 3% 미만은 생략
            parts.append(f"{name}은 {krw_approx(v)} {'순매수' if v > 0 else '순매도'}")
    out = ""
    if parts:
        out = ("오늘 지금까지 " if intraday else "") + ", ".join(parts) + "예요."
    longest = max(((streak(rows, k), n) for k, n in WHO), key=lambda x: abs(x[0]))
    if abs(longest[0]) >= 3:
        out += f" {longest[1]}은 {abs(longest[0])}거래일 연속 {'순매수' if longest[0] > 0 else '순매도'}예요."
    return out.strip()

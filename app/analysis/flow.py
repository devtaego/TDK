"""투자자별 매매(수급) 한 줄 설명. 키움 ka10059 일자별 순매수 금액(백만원)을 쓴다.

사실만 말한다: 누가 얼마나 사고팔았는지, 며칠 연속인지. 앞으로 오를지 내릴지는 말하지 않는다.
"""
from ..speech import krw_approx

WHO = (("frgn", "외국인"), ("orgn", "기관"))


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


def flow_speech(rows: list[dict], intraday: bool = True, easy: bool = False) -> str:
    """예) '오늘 지금까지 외국인은 약 120억 원 순매수, 기관은 약 40억 원 순매도예요. 외국인은 3거래일 연속 순매수예요.'"""
    if not rows:
        return ""
    today = rows[0]
    parts = []
    for key, name in WHO:
        v = today.get(key, 0) * 1_000_000  # 백만원 → 원
        if abs(v) >= 100_000_000:  # 1억 원 미만은 의미가 작아 생략
            parts.append(f"{name}은 {krw_approx(v)} {'순매수' if v > 0 else '순매도'}")
    longest = max(((streak(rows, k), n) for k, n in WHO), key=lambda x: abs(x[0]))
    if easy:  # 쉽게: '순매수·순매도' 대신 풀어서 말함
        ez = []
        for key, name in WHO:
            v = today.get(key, 0) * 1_000_000
            if abs(v) >= 100_000_000:
                ez.append(f"{name}은 {krw_approx(v)}어치 더 {'샀' if v > 0 else '팔았'}")
        out = (("오늘 지금까지 " if intraday else "") + "고, ".join(ez) + "어요.") if ez else ""
        if abs(longest[0]) >= 3:
            out += f" {longest[1]}은 {abs(longest[0])}일째 계속 더 많이 {'사고' if longest[0] > 0 else '팔고'} 있어요."
        return out.strip()
    out = ""
    if parts:
        out = ("오늘 지금까지 " if intraday else "") + ", ".join(parts) + "예요."
    if abs(longest[0]) >= 3:
        out += f" {longest[1]}은 {abs(longest[0])}거래일 연속 {'순매수' if longest[0] > 0 else '순매도'}예요."
    return out.strip()

"""TTS가 자연스럽게 읽도록 숫자·등락을 한국어 말투로 바꾼다.

예) 71300 -> '7만 1천300 원', +6.8 -> '6.8% 올랐어요'
'+6.8%'를 그대로 넘기면 '플러스 육 점 팔 퍼센트'처럼 어색하게 읽히는 문제를 줄인다.
"""


def _group(n: int) -> str:
    th, rest = divmod(n, 1000)
    if th and rest:
        return f"{th}천{rest}"
    if th:
        return f"{th}천"
    return str(rest)


def price_text(price: float, currency: str = "KRW") -> str:
    """주가 읽기. 미국 종목은 달러로 읽는다 (예: 410.08 -> '410.08달러')."""
    if currency == "USD":
        return f"{price:,.2f}달러"
    return krw(price)


def krw(amount: float) -> str:
    """정확한 금액(주가 등). 212000 -> '21만 2천 원'"""
    n = int(round(abs(amount)))
    eok, r = divmod(n, 100_000_000)
    man, won = divmod(r, 10_000)
    parts = []
    if eok:
        parts.append(f"{eok}억")
    if man:
        parts.append(f"{_group(man)}만")
    if won:
        parts.append(_group(won))
    return (" ".join(parts) if parts else "0") + " 원"


def krw_approx(amount: float) -> str:
    """대략적인 금액(평가손익 등). 1234567 -> '약 123만 원'"""
    n = abs(amount)
    if n >= 100_000_000:
        v = round(n / 100_000_000, 1)
        return f"약 {v:g}억 원"
    if n >= 10_000:
        return f"약 {round(n / 10_000):,}만 원"
    return f"{int(round(n)):,}원"


def pct(rate: float) -> str:
    return f"{abs(rate):.1f}%"


def rate_pct(rate: float) -> str:
    return f"{rate:g}%"  # 기준금리처럼 소수 둘째 자리가 있는 값 (3.25 → "3.25%")


def move(rate: float, polite: bool = True) -> str:
    """등락률을 서술어로. 6.8 -> '6.8% 올랐어요'"""
    if abs(rate) < 0.05:
        return "보합이에요" if polite else "보합"
    verb = ("올랐어요" if rate > 0 else "내렸어요") if polite else ("상승" if rate > 0 else "하락")
    return f"{pct(rate)} {verb}"


def gain(amount: float) -> str:
    """손익 금액을 서술어로."""
    if abs(amount) < 1:
        return "변동이 거의 없어요"
    return f"{krw_approx(amount)} {'늘었어요' if amount > 0 else '줄었어요'}"

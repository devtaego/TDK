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
    if n >= 10_000_000_000:  # 100억 이상은 소수점 없이: 1776.6억 → '약 1,777억 원'
        return f"약 {round(n / 100_000_000):,}억 원"
    if n >= 100_000_000:
        v = round(n / 100_000_000, 1)
        return f"약 {v:g}억 원"
    if n >= 10_000:
        return f"약 {round(n / 10_000):,}만 원"
    return f"{int(round(n)):,}원"


def pct(rate: float) -> str:
    return f"{abs(rate):.1f}%"


def move(rate: float, polite: bool = True) -> str:
    """등락률을 서술어로. 6.8 -> '6.8% 올랐어요'"""
    if abs(rate) < 0.05:
        return "보합이에요" if polite else "보합"
    verb = ("올랐어요" if rate > 0 else "떨어졌어요") if polite else ("상승" if rate > 0 else "하락")
    return f"{pct(rate)} {verb}"


def rate_level(v: float) -> str:
    """금리 수준 읽기. 2.905 -> '2.91%' (등락률 pct 와 달리 소수 둘째 자리까지)"""
    return f"{v:.2f}".rstrip("0").rstrip(".") + "%"


def market_rates_speech(rows: list[dict], mode: str = "normal") -> str:
    """원·달러 환율·국고채 문장. rows: [{label, value, unit}] (market.market_rates).
    '원·달러 환율 1,432.5원, 국고채 3년 2.91%' 처럼 이름과 값만. 쉬움 모드는 환율만 짧게."""
    if mode == "easy":
        fx = next((r for r in rows if r["unit"] == "KRW"), None)
        return f"1달러는 {fx['value']:,.0f}원 정도예요." if fx else ""
    parts = [f"{r['label']} {r['value']:,.1f}원" if r["unit"] == "KRW" else f"{r['label']} {rate_level(r['value'])}" for r in rows]
    return ", ".join(parts) + "." if parts else ""


def gain(amount: float) -> str:
    """손익 금액을 서술어로."""
    if abs(amount) < 1:
        return "변동이 거의 없어요"
    return f"{krw_approx(amount)} {'늘었어요' if amount > 0 else '줄었어요'}"


def headline(title: str) -> str:
    """뉴스·공시 제목을 귀로 듣기 좋게 다듬는다. 말줄임표·가운뎃점·따옴표·대괄호 머리말을 정리하고, 잘린 꼬리는 버린다.

    예) "[단독] D램값 급등의 부메랑…스마트폰·PC 수요 위축" -> "D램값 급등의 부메랑, 스마트폰, PC 수요 위축"
    """
    import re
    t = re.sub(r"[\ufeff\u200b-\u200d\u2060]", "", title or "").strip()  # BOM·폭 없는 문자
    t = re.sub(r"^\s*(\[[^\]]{1,12}\]|【[^】]{1,12}】|<[^>]{1,12}>)\s*", "", t)  # [단독] [속보] 같은 머리말
    t = re.sub(r"[\u2460-\u2473\u24b6-\u24e9\u2776-\u277f]", "", t)  # ①②③ 같은 연재 번호
    t = re.sub(r"\s*[\u22ef\u2026\u2025]+\s*", ", ", t)  # ⋯ … ‥ → 쉼표
    t = re.sub(r"\s*[\u2022\u25cf\u25aa]\s*", ", ", t)  # • ● ▪ → 쉼표
    t = t.replace("↓", " 하락").replace("↑", " 상승").replace("▼", " 하락").replace("▲", " 상승")
    t = re.sub(r"\s*(…|\.{2,}|·{2,})\s*$", "", t)  # 잘린 끝의 말줄임표
    t = re.sub(r"[,·]\s*$", "", t)
    t = re.sub(r"\s*(…|\.{2,})\s*", ", ", t)
    # 숫자·숫자는 '와/과'로: '12·16GB' → '12와 16GB' (쉼표로 바꾸면 '12, 16'이 헷갈림)
    t = re.sub(r"(\d)\s*[·ㆍ]\s*(\d)", lambda m: m.group(1) + ("와 " if m.group(1) in "2459" else "과 ") + m.group(2), t)
    t = re.sub(r"\s*[·ㆍ]\s*", ", ", t)
    t = re.sub(r"[\"'“”‘’「」『』]", "", t)
    t = re.sub(r"\s*[\[\]()<>【】]\s*", " ", t)
    t = re.sub(r"\s{2,}", " ", t)
    # '수출, , , 9억불' 같은 빈 쉼표 (숫자 사이 쉼표 '16만3,500원'은 그대로)
    t = re.sub(r"(\s*,\s*)+", lambda m: m.group(0) if m.group(0) == "," and 0 < m.start() and m.end() < len(t)
               and t[m.start() - 1].isdigit() and t[m.end()].isdigit() else ", ", t)
    return t.strip(" ,")


def signed_krw(amount: float) -> str:
    """부호를 귀로 구분되게. -2740000 -> '마이너스 약 274만 원'"""
    if abs(amount) < 1:
        return "0원"
    return ("플러스 " if amount > 0 else "마이너스 ") + krw_approx(amount)


# 말투: 설명 방식이 '쉽게'면 "올랐어요·떨어졌어요", 그 외(보통·투자자)는 "상승했어요·하락했어요" (사용자 선택)
_TONE = [("올랐어요", "상승했어요"), ("떨어졌어요", "하락했어요"), ("내렸어요", "하락했어요"),
         ("올랐고", "상승했고"), ("떨어졌고", "하락했고"), ("내렸고", "하락했고"),
         ("올랐습니다", "상승했습니다"), ("떨어졌습니다", "하락했습니다"), ("내렸습니다", "하락했습니다"),
         ("올랐는데", "상승했는데"), ("떨어졌는데", "하락했는데"), ("올랐지만", "상승했지만"), ("떨어졌지만", "하락했지만"),
         ("% 올라 ", "% 상승해 "), ("% 떨어져 ", "% 하락해 "), ("% 내려 ", "% 하락해 ")]


def tone(text: str, mode: str) -> str:
    if mode == "easy" or not text:
        return text
    for a, b in _TONE:
        text = text.replace(a, b)
    return text

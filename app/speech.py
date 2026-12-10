"""TTS가 자연스럽게 읽도록 숫자·등락을 한국어 말투로 바꾼다.

예) 71300 -> '7만 1천300 원', +6.8 -> '6.8% 올랐어요'
'+6.8%'를 그대로 넘기면 '플러스 육 점 팔 퍼센트'처럼 어색하게 읽히는 문제를 줄인다.
"""
import re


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


def krw_round(amount: float) -> str:
    """말로 읽을 단가(평균 단가 등): 우수리를 떼고 '약'. 1320996 → '약 132만 원', 212400 → '약 21만 2천 원', 7350 → '7,350원'.
    딱 떨어지면 '약' 없이. 화면 숫자는 따로 정확히 보여 줌."""
    n = int(round(abs(amount)))
    if n >= 1_000_000:
        r = round(n / 10_000) * 10_000
    elif n >= 10_000:
        r = round(n / 1_000) * 1_000
    else:
        return f"{n:,}원"
    return krw(r) if r == n else "약 " + krw(r)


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


# ---- 소리로 읽을 문장의 숫자를 한글 읽기로 (12/10) ----
# ElevenLabs는 '133주'·'132만 996원'처럼 숫자가 섞인 한국어를 어떻게 읽을지 그때그때 추측해서
# 같은 숫자도 영어식·한 자리씩·다른 읽기로 흔들렸음. 보내기 직전에 한자어 수사로 바꿔 늘 같게 읽힌다. 화면 글자는 그대로 숫자.
_D = "영일이삼사오육칠팔구"
_NATIVE_AFTER = re.compile(r"\s?(시(?!장|세|가|간외|총|점|작)|시간|개|명|살|번|가지|달|마리|잔|곳|군데)")
_MONTH = {6: "유", 10: "시"}


def _four(n: int) -> str:
    out = ""
    for v, u in ((1000, "천"), (100, "백"), (10, "십")):
        d, n = divmod(n, v)
        if d:
            out += ("" if d == 1 else _D[d]) + u
    return out + (_D[n] if n else "")


_N1 = ["", "한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉"]
_N10 = ["", "열", "스물", "서른", "마흔", "쉰", "예순", "일흔", "여든", "아흔"]


def ko_native(n: int) -> str:
    """1~99 고유어 (뒤에 단위가 오는 꼴): 3 → '세', 20 → '스무', 18 → '열여덟'."""
    t, o = divmod(n, 10)
    if t == 2 and o == 0:
        return "스무"
    return _N10[t] + _N1[o]


def ko_int(n: int) -> str:
    """정수를 한자어 수사로: 1320996 → '백삼십이만 구백구십육'."""
    if n == 0:
        return "영"
    parts = []
    for v, u in ((10**12, "조"), (10**8, "억"), (10**4, "만"), (1, "")):
        g, n = divmod(n, v)
        if g:
            parts.append(("" if g == 1 and u == "만" else _four(g)) + u)
    return " ".join(parts)


def _ko_num(m: "re.Match[str]") -> str:
    s, text, end = m.group(0), m.string, m.end()
    raw = s.replace(",", "")
    after = text[end:end + 4]
    # 주식 '주'는 스무 주까지 우리말(열 주, 세 주), 그 위는 한자어(백삼십삼 주): 증권사 상담 말투 (12/10 사용자)
    if raw.isdigit() and 0 < int(raw) <= 20 and re.match(r"\s?주(?!식|문|주|년|요|의|간)", after):
        return ko_native(int(raw))
    if _NATIVE_AFTER.match(after) and raw.isdigit() and 0 < int(raw) < 100:  # 고유어로 읽는 말: 세 시, 다섯 개, 두 명, 세 번째
        return ko_native(int(raw))
    if "." in raw:
        a, b = raw.split(".", 1)
        return ko_int(int(a)) + " 점 " + "".join(_D[int(c)] for c in b)
    if len(raw) > 1 and raw.startswith("0") or len(raw) > 15:  # 종목 코드 등: 한 자리씩
        return "".join("공" if c == "0" else _D[int(c)] for c in raw)
    n = int(raw)
    if after.startswith("월") and n in _MONTH:
        return _MONTH[n]
    if n == 1 and after[:1] in ("천", "백", "십", "만") and text[m.start() - 1:m.start()] not in ("천", "백", "십"):  # 1천 → 천, 1만 → 만 (8천1만은 팔천일만)
        return ""
    return ko_int(n)


def _spaced(f):
    """바꾼 숫자 뒤에 단위 글자가 바로 오면 한 칸 띄움 (백삼십삼 주, 세 개). 만·억·조·천·백·십·점·월·일은 붙여 둠."""
    def g(m: "re.Match[str]") -> str:
        out = f(m)
        nxt = m.string[m.end():m.end() + 1]
        if out and re.match(r"[가-힣]", nxt) and nxt not in "만억조천백십점월일" and out != m.group(0):
            return out + " "
        return out
    return g


def _clock(m: "re.Match[str]") -> str:
    h, mi = int(m.group(1)), int(m.group(2))
    ampm = "오전" if h < 12 else "오후"
    h12 = h if h <= 12 else h - 12
    say = f"{ampm} {ko_native(h12) if h12 else '열두'} 시"
    return say + (f" {ko_int(mi)} 분" if mi else "")


def ko_read(text: str) -> str:
    """TTS로 보낼 문장의 아라비아 숫자를 한글 읽기로. 18:19 → '오후 여섯 시 십구 분', 5.1% → '오 점 일 퍼센트'."""
    text = re.sub(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)", _clock, text)
    text = re.sub(r"%p", "퍼센트포인트", text)
    text = re.sub(r"(?<=\d)\s?%", "퍼센트", text)
    return re.sub(r"(?<![\d:.,])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\d:])", _spaced(_ko_num), text)

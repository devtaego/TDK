"""소리 내어 읽을 말투를 모아둔 곳: 숫자·등락 표현, 조사, 브리핑과 대화의 항목별 문장.

예) 71300 -> '7만 1천300 원', +6.8 -> '6.8% 올랐어요'
'+6.8%'를 그대로 넘기면 '플러스 육 점 팔 퍼센트'처럼 어색하게 읽히는 문제를 줄인다.
"""
import re
from datetime import date

from .analysis.anomaly import Anomaly
from .schemas import IndexQuote, Mode, ScheduleEvent


_public: set[str] = set()  # shortcut: 서버를 켠 동안 쌓인다(하루 수십 문장), 오래 켜 둘 때는 개수 제한으로 upgrade


# 외부 음성 서비스로 보내도 되는 문장으로 표시
def public(sentence: str) -> str:
    """고객 정보 없이 만든 문장에만 쓴다. 실서버에서는 표시하지 않은 문장을 모두 서버 안에서만 읽는다."""
    _public.add(sentence)
    return sentence


# 공개로 표시한 문장과 글자까지 똑같은지 확인
def is_public(sentence: str) -> bool:
    return sentence in _public


# 날짜를 '12월 10일' 형태로
def spoken_date(d: date) -> str:
    return f"{d.month}월 {d.day}일"


# 숫자를 천 단위로 끊음
def _group(n: int) -> str:
    th, rest = divmod(n, 1000)
    if th and rest:
        return f"{th}천{rest}"
    if th:
        return f"{th}천"
    return str(rest)


# 주가를 원화 또는 달러 문장으로
def price_text(price: float, currency: str = "KRW") -> str:
    """주가 읽기. 미국 종목은 달러로 읽는다 (예: 410.08 -> '410.08달러')."""
    if currency == "USD":
        return f"{price:,.2f}달러"
    return krw(price)


# 금액을 '21만 2천 원' 형태로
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


# 큰 금액을 '약 N억' 형태로
def krw_approx(amount: float) -> str:
    """대략적인 금액(평가손익 등). 1234567 -> '약 123만 원'"""
    n = abs(amount)
    if n >= 1_000_000_000_000:
        return f"약 {round(n / 1_000_000_000_000, 1):g}조 원"
    if n >= 100_000_000:
        v = round(n / 100_000_000, 1)
        return f"약 {v:g}억 원"
    if n >= 10_000:
        return f"약 {round(n / 10_000):,}만 원"
    return f"{int(round(n)):,}원"


# 퍼센트 문장
def pct(rate: float) -> str:
    return f"{abs(rate):.1f}%"


# 금리 문장 (예: 3.25%)
def rate_pct(rate: float) -> str:
    return f"{rate:g}%"  # 기준금리처럼 소수 둘째 자리가 있는 값 (3.25 → "3.25%")


# 등락을 '올랐어요/내렸어요' 문장으로
def move(rate: float, polite: bool = True) -> str:
    """등락률을 서술어로. 6.8 -> '6.8% 올랐어요'"""
    if abs(rate) < 0.05:
        return "보합이에요" if polite else "보합"
    verb = ("올랐어요" if rate > 0 else "내렸어요") if polite else ("상승" if rate > 0 else "하락")
    return f"{pct(rate)} {verb}"


# 손익 금액을 문장으로
def gain(amount: float) -> str:
    """손익 금액을 서술어로."""
    if abs(amount) < 1:
        return "변동이 거의 없어요"
    return f"{krw_approx(amount)} {'늘었어요' if amount > 0 else '줄었어요'}"


# ---------- 조사와 문장 다듬기 ----------
# 단어 마지막 글자에 받침이 있는지 확인
def _final(word: str) -> int:
    """마지막 글자 받침 번호 (0이면 받침 없음). 한글이 아니면 0."""
    last = word[-1] if word else ""
    return (ord(last) - 0xAC00) % 28 if "가" <= last <= "힣" else 0


# 받침 여부에 따라 조사(이/가 등)를 고름
def josa(word: str, pair: str = "이가") -> str:
    """받침에 따라 이/가, 은/는 선택."""
    return word + (pair[0] if _final(word) else pair[1])


# 받침 여부에 따라 '으로/로'를 고름
def josa_ro(word: str) -> str:
    """로/으로 (받침 없음·ㄹ받침 → 로)."""
    f = _final(word)
    return word + ("으로" if f and f != 8 else "로")


# 문장 끝에 마침표가 없으면 붙임
def end_sentence(s: str) -> str:
    s = s.strip()
    return s if s.endswith((".", "?", "!")) else s + "."


# 공시 제목에서 읽기 어색한 기호 정리
def clean_title(t: str) -> str:
    return re.sub(r"[ㆍ()\[\]\s]+", " ", t).strip()


def disclosure_title(title: str) -> str:
    """공시 제목을 귀로 읽게: 'ㆍ'·괄호를 띄어쓰기로. '기업설명회(IR)개최(안내공시)' → '기업설명회 IR 개최 안내공시'"""
    import re
    return re.sub(r"\s+", " ", re.sub(r"[ㆍ()\[\]]", " ", title or "")).strip()


def headline(title: str) -> str:
    """뉴스·공시 제목을 귀로 듣기 좋게 다듬는다. 말줄임표·가운뎃점·따옴표·대괄호 머리말을 정리하고, 잘린 꼬리는 버린다.

    예) "[단독] D램값 급등의 부메랑…스마트폰·PC 수요 위축" -> "D램값 급등의 부메랑, 스마트폰, PC 수요 위축"
    """
    import re
    t = re.sub(r"[\ufeff\u200b-\u200d\u2060]", "", title or "").strip()  # BOM·폭 없는 문자
    t = re.sub(r"^\s*(\[[^\]]{1,12}\]|【[^】]{1,12}】|<[^>]{1,12}>)\s*", "", t)  # [단독] [속보] 같은 머리말
    t = re.sub(r"\s*(…|\.{2,}|·{2,})\s*$", "", t)  # 잘린 끝의 말줄임표
    t = re.sub(r"[,·]\s*$", "", t)
    t = re.sub(r"\s*(…|\.{2,})\s*", ", ", t)
    # 숫자·숫자는 '와/과'로: '12·16GB' → '12와 16GB' (쉼표로 바꾸면 '12, 16'이 헷갈림)
    t = re.sub(r"(\d)\s*[·ㆍ]\s*(\d)", lambda m: m.group(1) + ("와 " if m.group(1) in "2459" else "과 ") + m.group(2), t)
    t = re.sub(r"\s*[·ㆍ]\s*", ", ", t)
    t = re.sub(r"[\"'“”‘’「」『』]", "", t)
    t = re.sub(r"\s*[\[\]()<>【】]\s*", " ", t)
    t = re.sub(r"\s{2,}", " ", t)
    t = re.sub(r"(\s*,\s*)+", ", ", t)  # '수출, , , 9억불' 같은 빈 쉼표
    return t.strip(" ,")


# 등락률 앞에 '플러스/마이너스'를 붙여 문자열로
def _signed(rate: float) -> str:
    return ("플러스 " if rate > 0 else "마이너스 " if rate < 0 else "") + pct(rate)


def _signed_krw(amount: float) -> str:
    """손익 기여는 손실이면 '마이너스' 를 붙인다 (krw_approx 는 크기만 읽는다)."""
    return ("마이너스 " if amount < 0 else "") + krw_approx(amount)


# 쉬움 모드에서 공시 제목 뒤에 붙일 풀이
EASY_EXPLAIN = {
    "공급계약": "큰 판매 계약을 맺었다는 뜻이에요.",
    "타법인주식": "다른 회사의 지분을 사기로 했다는 뜻이에요.",
    "유상증자": "새 주식을 발행해 돈을 모은다는 뜻이에요. 기존 주주의 지분 비율이 줄 수 있어요.",
    "무상증자": "주주에게 주식을 공짜로 더 나눠준다는 뜻이에요.",
    "자기주식취득": "회사가 자기 주식을 사들인다는 뜻이에요.",
    "잠정실적": "아직 확정 전인 실적을 먼저 알렸다는 뜻이에요.",
    "배당": "주주에게 이익을 나눠준다는 뜻이에요.",
    "기업설명회": "회사가 투자자에게 사업 내용을 설명하는 자리를 연다는 뜻이에요.",
}


# '오늘' 은 말하지 않던 문장은 그대로 두고, 다른 거래일이면 앞에 붙인다
def _on(day: str, text: str) -> str:
    return text if day == "오늘" else f"{day} {text}"


# ---------- 항목별 문장 (설명 방식: 쉬움 / 일반 / 투자자) ----------
def summary_speech(mode: Mode, total: float, day_delta: float, profit_rate: float, slot: str, day: str | None = None) -> str:
    """day: 등락이 가리키는 거래일 말 (clock.move_word: '오늘' / '어제' / '지난 금요일').
    비우면 예전처럼 슬롯으로 정한다 (아침 '어제'). 월요일 아침엔 '지난 금요일', 휴장일 다음 날도 맞게 읽는다."""
    day = day or ("어제" if slot == "morning" else "오늘")
    when = "지금" if day == "오늘" else f"{day} 마감 기준"
    if mode == "easy":
        pr = f"산 가격보다 {pct(profit_rate)} {'올라 있어요' if profit_rate >= 0 else '내려 있어요'}"
        return f"{when} 보유하신 주식은 모두 {krw_approx(total)}이에요. {day} 하루 {gain(day_delta)}. 전체로 보면 {pr}."
    if mode == "investor":
        return (f"총 평가 {krw_approx(total)}, {'당일' if day == '오늘' else '전 거래일'} "
                f"{'수익' if day_delta >= 0 else '손실'} {krw_approx(day_delta)}, 누적 수익률 {_signed(profit_rate)}.")
    rate = pct(profit_rate) if profit_rate >= 0 else f"마이너스 {pct(profit_rate)}"
    return f"{when} 총 평가금액은 {krw_approx(total)}이고, {day} {gain(day_delta)}. 전체 수익률은 {rate}예요."


# 보유 종목 하나의 영향 문장
def impact_speech(mode: Mode, name: str, rate: float, delta: float, weight: float, day: str = "오늘") -> str:
    w = round(weight * 100)
    if mode == "easy":
        return f"{josa(name)} {_on(day, move(rate))}. 이 종목 때문에 자산이 {gain(delta)}."
    if mode == "investor":
        return f"{_on(day, name)} {_signed(rate)}, 비중 {w}%, 손익 기여 {_signed_krw(delta)}."
    return f"{josa(name)} {_on(day, move(rate))}. 비중이 {w}%라 자산이 {gain(delta)}."


# 이상 변동 알림 문장
def anomaly_speech(mode: Mode, name: str, rate: float, a: Anomaly, delta: float, repeated: bool,
                   day: str = "오늘") -> str:
    """키바 자체 판정 문장. '자체 판정' 이라는 말은 음성에 넣지 않는다 (화면 제목에만)."""
    pre = "앞서 알려드린 대로 " if repeated else ""
    if a.adjusted:  # 시장 지수 등락을 뺀 판정
        if mode == "easy":
            return (f"{pre}{josa(name)} {day} 시장 전체 흐름을 빼고 봐도 평소보다 훨씬 크게 움직였어요. {move(rate)}. "
                    f"자산은 {gain(delta)}.")
        if mode == "investor":
            return (f"{pre}{_on(day, name)} 이상 변동, {_signed(rate)}, 지수 대비 초과 {_signed(a.excess)}, "
                    f"40일 초과 변동성 대비 {abs(a.z):.1f}배, 손익 기여 {_signed_krw(delta)}.")
        return (f"{pre}{josa(name)} {_on(day, move(rate))}. 시장 움직임을 빼고 봐도 평소 하루 변동폭의 약 "
                f"{abs(a.z):.1f}배로 크게 움직였어요. 자산은 {gain(delta)}.")
    if mode == "easy":
        return (f"{pre}{josa(name)} {day} 평소보다 훨씬 크게 움직였어요. {move(rate)}. "
                f"보통 하루에 {a.daily_vol:.1f}% 정도 움직이는 종목이에요. 자산은 {gain(delta)}.")
    if mode == "investor":
        return f"{pre}{_on(day, name)} 이상 변동, {_signed(rate)}, 40일 변동성 대비 {abs(a.z):.1f}배, 손익 기여 {_signed_krw(delta)}."
    return f"{pre}{josa(name)} {_on(day, move(rate))}. 평소 하루 변동폭의 약 {abs(a.z):.1f}배로 크게 움직였어요. 자산은 {gain(delta)}."


# 거시 지표(금리, 실업률, 성장률) 문장
def _period(label: str, d) -> str:
    """지표 기준 시점: 성장률은 'N분기', 월 지표는 'N월', 기준금리는 생략 (briefing 판)."""
    if not d or label == "기준금리":
        return ""
    return f"{(d.month - 1) // 3 + 1}분기 " if label == "경제성장률" else f"{d.month}월 "


def macro_speech(rows: list[tuple]) -> str:
    """rows: (이름, 값) 또는 (이름, 값, 기준 시점)."""
    return public("최근 한국 주요 지표예요. " + ", ".join(
        f"{_period(r[0], r[2] if len(r) > 2 else None)}{r[0]} {rate_pct(r[1])}" for r in rows) + ".")


# 환율·국고채 문장
def market_rates_speech(rates: list[tuple[str, float, str]]) -> str:
    """[("원·달러 환율", 1432.5, "KRW"), ("국고채 3년", 2.91, "%")] → '원·달러 환율 1,432.5원, 국고채 3년 2.91%'"""
    return ", ".join(f"{label} {v:,.1f}원" if unit == "KRW" else f"{label} {rate_pct(v)}" for label, v, unit in rates)


# 공시 알림 문장
def disclosure_speech(mode: Mode, name: str, title: str) -> str:
    t = clean_title(title)
    if mode == "easy":
        extra = next((v for k, v in EASY_EXPLAIN.items() if k in title.replace(" ", "")), "")
        return f"{name}에서 공시가 나왔어요. {t}. {extra}".strip()
    if mode == "investor":
        return f"{name} 공시, {t}."
    return f"{name} 공시가 나왔어요. {t}입니다."


# 뉴스 알림 문장
def news_speech(mode: Mode, name: str, title: str) -> str:
    return end_sentence(f"{name} 소식이에요. {title}" if mode != "investor" else f"{name} 뉴스, {title}")


# 경제 일정 문장
def schedule_speech(ev: ScheduleEvent) -> str:
    when = ev.date if ev.date in ("오늘", "내일", "모레") else f"{ev.date}에"  # '모레에' 대신 '모레'
    text = f"{when} {ev.title} 일정이 있어요."
    return text if ev.codes else public(text)  # 내 종목의 공시 일정은 보유 종목이 드러나 서버 안에서만 읽는다


# 코스피·코스닥 문장
def domestic_speech(indices: list[IndexQuote]) -> str:
    return public("전 거래일과 비교해 " + " ".join(f"{josa(i.name, '은는')} {i.value:,.2f}, {move(i.change_rate)}." for i in indices))


# 미국 증시 요약 문장
def overseas_speech(mode: Mode, indices: list[IndexQuote]) -> str:
    """지수마다 종가 날짜가 다를 수 있어서 같은 날짜끼리 묶고, 최근 날짜부터 기준일을 붙여 읽는다."""
    days = sorted({i.as_of for i in indices}, reverse=True)
    parts = [f"{spoken_date(date.fromisoformat(d))} 마감 기준 "
             + ", ".join(f"{i.name} {move(i.change_rate, polite=False)}" for i in indices if i.as_of == d)
             for d in days]
    tone = ""
    if mode == "easy" and len(days) == 1:  # 날짜가 섞이면 '대체로 올랐다'고 묶어 말할 수 없다
        ups = sum(1 for i in indices if i.change_rate > 0)
        tone = "대체로 올랐어요. " if ups > len(indices) / 2 else "대체로 내렸어요. " if ups < len(indices) / 2 else "혼조세예요. "
    return public(f"미국 증시는 {tone}" + ", ".join(parts) + "을 기록했어요.")

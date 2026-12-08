"""다가오는 경제 일정이 내 종목에 주는 영향을 음성 문장으로.

근거는 팀 반응 분석(analysis/event-reaction)이 발행한 업종 프로필이다.
- reaction: 그 발표 다음 거래일, 업종이 시장 대비 평소보다 몇 배 움직였나 (1d, 다른 발표와 겹치지 않은 날만)
- stars: 결합 별점 1~3 (2.5 같은 중간값 있음). 보류는 None
- status: ready 만 숫자를 말한다. research_prior·low_sample 은 표본이 부족하다고 말한다

과거 기록일 뿐 이번 발표의 방향이나 크기를 예측하지 않는다 (투자 추천·예측 금지 규칙).
"""
from __future__ import annotations

from datetime import date

MIN_SAMPLES = 10
PAST_NOTE = "지난 기록이라 이번에도 그렇다는 뜻은 아니에요."


def spoken_date(d: date, today: date | None = None) -> str:
    today = today or date.today()
    n = (d - today).days
    if n == 0:
        return "오늘"
    if n == 1:
        return "내일"
    if n == 2:
        return "모레"
    return f"{d.month}월 {d.day}일"


def _sector(s: str) -> str:
    return s.replace("/", "·").replace(" ", "")


def _times(x: float) -> str:
    return f"{x:.1f}배"


def pick(ev: dict, codes: list[str] | None = None) -> dict | None:
    """그 일정에서 말할 종목 영향 하나: 근거가 충분한 것 중 별점, 반응 배율이 큰 것."""
    imps = [i for i in ev.get("impacts", []) if not codes or i["code"] in codes]
    ready = [i for i in imps if i["status"] == "ready" and i["samples"] >= MIN_SAMPLES and i["reaction"] is not None]
    if not ready:
        return None
    return max(ready, key=lambda i: (i["stars"] or 0, i["reaction"]))


def reaction_phrase(imp: dict, mode: str, who: str = "") -> str:
    r = imp["reaction"]
    sec = (_sector(imp["sector"]) or "같은") + " 업종"
    if who and mode != "investor":
        sec = f"{who}{'이' if _has_batchim(who) else '가'} 속한 {sec}"
    if mode == "investor":
        star = f", 별 {imp['stars']:g}개" if imp.get("stars") else ""
        return f"{who + ': ' if who else ''}과거 이 발표 다음 날 {sec} 반응은 평소의 {_times(r)}, 표본 {imp['samples']}회{star}."
    if r >= 1.5:
        feel = "평소보다 확실히 크게 움직였어요" if mode == "easy" else f"평소보다 {_times(r)} 크게 움직였어요"
    elif r >= 1.15:
        feel = "평소보다 조금 더 크게 움직였어요" if mode == "easy" else f"평소보다 {_times(r)} 움직였어요"
    else:
        feel = "평소와 비슷하게 움직였어요"
    return f"과거 이 발표 다음 날, {sec}은 {feel}. {imp['samples']}번의 기록이에요."


def event_speech(ev: dict, names: dict[str, str], mode: str = "normal", today: date | None = None,
                 codes: list[str] | None = None, note: bool = True) -> str:
    """'12월 31일에 소비자물가 발표가 있어요. 하이닉스·삼성전자가 속한 전기전자 업종은 ...'"""
    t = ev["title"]
    when = spoken_date(ev["date"], today)
    when += "" if when in ("오늘", "내일", "모레") else "에"
    head = f"{when} {t}{'이' if _has_batchim(t) else '가'} 있어요."
    imp = pick(ev, codes)
    if not imp:
        have = [i for i in ev.get("impacts", []) if not codes or i["code"] in codes]
        if have and mode != "easy":
            return head + " 내 종목 업종에 대한 과거 반응 기록은 아직 부족해요."
        return head
    same = [names.get(i["code"], i["code"]) for i in ev["impacts"]
            if i["sector"] == imp["sector"] and (not codes or i["code"] in codes)]
    who = "·".join(dict.fromkeys(same))
    body = reaction_phrase(imp, mode, who)
    out = f"{head} {body}"
    if note and imp["reaction"] >= 1.15 and mode != "investor":
        out += " " + PAST_NOTE
    return out


def _has_batchim(word: str) -> bool:
    ch = word[-1]
    if "가" <= ch <= "힣":
        return (ord(ch) - 0xAC00) % 28 != 0
    return ch.isdigit() and ch in "013678"


def base_rate_speech(b: dict, mode: str = "normal") -> str:
    rate = f"{b['rate']:g}%"
    if mode == "easy":  # 쉽게: 일상적인 말로 (예측 아님, 뜻만)
        msg = f"나라에서 정하는 기본 이자, 기준금리는 지금 {rate}예요."
        if b.get("before") is not None and b.get("since"):
            msg += f" 지난번보다 조금 {'올렸어요' if b['rate'] > b['before'] else '내렸어요'}."
        return msg + " 은행 이자도 보통 이걸 따라 움직여요."
    msg = f"한국은행 기준금리는 지금 연 {rate}예요."
    if b.get("before") is not None and b.get("since"):
        d = b["since"]
        diff = b["rate"] - b["before"]
        verb = "올린" if diff > 0 else "내린"
        if mode == "investor":  # 자세히: 짧게 숫자 위주
            return f"기준금리 연 {rate}, {d.month}월 {d.day}일 {round(abs(diff) * 100)}bp {'인상' if diff > 0 else '인하'}, 직전 {b['before']:g}%."
        msg += f" {d.month}월 {d.day}일에 {b['before']:g}%에서 {abs(diff):g}%포인트 {verb} 거예요."
    return msg

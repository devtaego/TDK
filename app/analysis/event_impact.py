"""다가오는 경제 일정이 내 종목에 주는 영향을 음성 문장으로 (briefing 브랜치에서 가져옴, 2026-12-09).

근거는 팀 반응 분석(data_analysis analysis/event-reaction, publish_sector_impact.py)이 발행한 업종 프로필이다.
- reaction: 그 발표 다음 거래일, 업종이 시장 대비 평소보다 몇 배 움직였나 (1d).
  2026-12-07 재분석부터 '거시 발표 겹침 + 구성 종목 공시 겹침(노출도 20% 이상)' 이 모두 없는 날만 쓴다
- 일정의 중요도는 달력 중요도(calendar_stars, family 단위 1~3)다. 반응 배율과 섞지 않는다
- status: ready(실증 근거 있음) / research_prior(달력 사전값만, 측정 기록 없음) / low_sample(점수 없음)

고르는 규칙은 data_analysis docs/05-alerting.md "정렬 — 확정(2026-12-06)" 을 그대로 따른다.
  1) ready 만 숫자를 말하고, 그 안에서 reaction(배율) 내림차순
  2) research_prior 는 ready 가 하나도 없을 때만, 숫자 없이 "측정 기록이 부족하다" 고만
  3) low_sample 은 말하지 않는다
배율 표현의 경계는 실증 별점 임계값(publish_importance.py: ★★ 1.2, ★★★ 1.5)과 같다.
★★★ 은 신뢰구간 하단 > 1 도 요구하는데 업종 프로필에는 구간이 없어서, "확실히" 라는 말은 쓰지 않는다.

과거 기록일 뿐 이번 발표의 방향이나 크기를 예측하지 않는다 (투자 추천·예측 금지 규칙).
"""
from __future__ import annotations

from datetime import date

MIN_SAMPLES = 10  # publish_importance.MIN_EVENTS
TWO_STAR_MULTIPLE = 1.2  # publish_importance.TWO_STAR_MULTIPLE
THREE_STAR_MULTIPLE = 1.5  # publish_importance.THREE_STAR_MULTIPLE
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


def ranked(ev: dict, codes: list[str] | None = None) -> list[dict]:
    """말할 수 있는 종목 영향을 정렬 규칙 순으로: ready(배율 내림차순) → research_prior. low_sample 은 뺀다."""
    imps = [i for i in ev.get("impacts", []) if not codes or i["code"] in codes]
    ready = [i for i in imps if i["status"] == "ready" and i["samples"] >= MIN_SAMPLES and i["reaction"] is not None]
    prior = [i for i in imps if i["status"] == "research_prior"]
    return sorted(ready, key=lambda i: i["reaction"], reverse=True) + prior


def pick(ev: dict, codes: list[str] | None = None) -> dict | None:
    """그 일정에서 숫자로 말할 종목 영향 하나 (ready 중 배율이 가장 큰 것). 없으면 None."""
    r = ranked(ev, codes)
    return r[0] if r and r[0]["status"] == "ready" else None


def reaction_phrase(imp: dict, mode: str, who: str = "") -> str:
    r = imp["reaction"]
    sec = (_sector(imp["sector"]) or "같은") + " 업종"
    if who and mode != "investor":
        sec = f"{who}{'이' if _has_batchim(who) else '가'} 속한 {sec}"
    if mode == "investor":
        return f"{who + ': ' if who else ''}과거 이 발표 다음 날 {sec} 반응은 평소의 {_times(r)}, 표본 {imp['samples']}회."
    if r >= THREE_STAR_MULTIPLE:
        feel = "평소보다 크게 움직였어요" if mode == "easy" else f"평소보다 {_times(r)} 크게 움직였어요"
    elif r >= TWO_STAR_MULTIPLE:
        feel = "평소보다 조금 더 움직였어요" if mode == "easy" else f"평소보다 {_times(r)} 움직였어요"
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
        if ranked(ev, codes) and mode != "easy":  # research_prior 만 있음: 달력상 중요 발표지만 측정 기록이 없다
            return head + " 내 종목 업종에 대한 과거 반응 측정 기록은 아직 부족해요."
        return head
    same = [names.get(i["code"], i["code"]) for i in ev["impacts"]
            if i["sector"] == imp["sector"] and (not codes or i["code"] in codes)]
    who = "·".join(dict.fromkeys(same))
    body = reaction_phrase(imp, mode, who)
    out = f"{head} {body}"
    if note and imp["reaction"] >= TWO_STAR_MULTIPLE and mode != "investor":
        out += " " + PAST_NOTE
    return out


def reaction_text(impacts: list[dict], names: dict[str, str], mode: str = "normal") -> str:
    """backend 일정 문장(speech.schedule_speech) 뒤에 붙일 업종 반응 문장. 말할 것이 없으면 빈 값.
    보유 종목 이름이 들어가므로 공개 문장(speech.public)이 아니다."""
    ev = {"impacts": impacts}
    imp = pick(ev)
    if not imp:
        return "내 종목 업종에 대한 과거 반응 측정 기록은 아직 부족해요." if ranked(ev) and mode != "easy" else ""
    who = "·".join(dict.fromkeys(names.get(i["code"], i["code"]) for i in impacts if i["sector"] == imp["sector"]))
    out = reaction_phrase(imp, mode, who)
    if imp["reaction"] >= TWO_STAR_MULTIPLE and mode != "investor":
        out += " " + PAST_NOTE
    return out


def _has_batchim(word: str) -> bool:
    ch = word[-1]
    if "가" <= ch <= "힣":
        return (ord(ch) - 0xAC00) % 28 != 0
    return ch.isdigit() and ch in "013678"


def base_rate_speech(b: dict, mode: str = "normal") -> str:
    rate = f"{b['rate']:g}%"
    msg = f"한국은행 기준금리는 지금 연 {rate}예요."
    if b.get("before") is not None and b.get("since"):
        d = b["since"]
        diff = b["rate"] - b["before"]
        verb = "올린" if diff > 0 else "내린"
        msg += f" {d.month}월 {d.day}일에 {b['before']:g}%에서 {abs(diff):g}%포인트 {verb} 거예요."
    return msg

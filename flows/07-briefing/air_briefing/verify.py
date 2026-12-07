"""LLM 출력 검증. 통과 못 하면 한 번 다시 쓰게 하고, 그래도 안 되면 템플릿(render.fallback_output)으로 보낸다.

검사 항목 (errors 는 발송을 막고, warnings 는 기록만 한다)
  E1  JSON 모양이 맞지 않다
  E2  cite 한 id 가 facts 에 없다
  E3  fact·interpretation 문장에 cite 가 없다
  E4  문장 속 숫자가 cite 한 사실의 display 에 없다          ← 지어낸 숫자
  E5  원인을 말하는데 event·doc·anomaly 근거가 없다           ← 추정한 원인
  E6  매수·매도를 권한다
  E7  note 문장에 숫자가 있다
  W1  holdings 에 빠진 종목이 있다 (렌더러가 note 로 채운다)
  W2  해석 문장이 한도를 넘는다
  W3  문장이 너무 길다
"""
from __future__ import annotations

import re

from .formatting import kst_stamp

NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
CAUSAL_RE = re.compile(r"(때문|덕분|여파|영향으로|영향을 받|로 인해|으로 인해|에 따라|탓|이유는|원인은|계기로)")
NOT_CONFIRMED_RE = re.compile(r"(확인되지 않|확인 안 됨|확인된 원인이 없|원인 미상)")
ADVICE_RE = re.compile(
    r"(매수하세요|매도하세요|사세요|파세요|사라|팔아라|매수 추천|매도 추천|매수를 권|매도를 권|"
    r"비중을? ?(늘리|줄이|확대하|축소하)(세요|라|십시오)|지금이 기회|반드시 (오|내)(릅|를))")
EVIDENCE_KINDS = {"event", "doc", "anomaly"}
MAX_LINE = 120


def _norm(token: str) -> str:
    t = token.replace(",", "")
    whole, _, frac = t.partition(".")
    frac = frac.rstrip("0")
    whole = whole.lstrip("0") or "0"
    return f"{whole}.{frac}" if frac else whole


def numbers_in(text: str) -> set[str]:
    return {_norm(m.group()) for m in NUMBER_RE.finditer(text or "")}


def fact_text(f: dict) -> str:
    """사실에서 숫자를 옮겨 쓸 수 있는 모든 글: display + 종목별 중요도 + 근거 발췌."""
    parts = [f.get("display") or "", f.get("excerpt") or ""]
    parts += [(link or {}).get("impact") or "" for link in (f.get("links") or {}).values()]
    return " ".join(parts)


def _lines(output: dict):
    for i, ln in enumerate(output.get("market") or []):
        yield f"market[{i}]", ln
    for h in output.get("holdings") or []:
        for i, ln in enumerate(h.get("lines") or []):
            yield f"holdings[{h.get('symbol')}][{i}]", ln
    for i, ln in enumerate(output.get("watch") or []):
        yield f"watch[{i}]", ln


def verify_output(output: dict, ctx: dict) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    facts = ctx["facts"]
    # 종목코드(005930)와 브리핑 기준시각은 어느 문장에 써도 된다
    always = set().union(*(numbers_in(h["symbol"]) for h in ctx["holdings"])) if ctx["holdings"] else set()
    always |= numbers_in(kst_stamp(ctx["briefing"]["cutoff_at"]))

    if not isinstance(output, dict) or not isinstance(output.get("headline"), str):
        return {"ok": False, "errors": ["E1 JSON 모양이 맞지 않다 (headline 없음)"], "warnings": []}
    for key in ("market", "holdings", "watch"):
        if not isinstance(output.get(key, []), list):
            return {"ok": False, "errors": [f"E1 {key} 가 배열이 아니다"], "warnings": []}

    def check_line(where: str, text: str, cite: list, kind: str):
        if not isinstance(text, str) or not text.strip():
            errors.append(f"E1 {where}: text 가 비었다")
            return
        cite = cite or []
        unknown = [c for c in cite if c not in facts]
        if unknown:
            errors.append(f"E2 {where}: 없는 사실 id {unknown}")
        known = [facts[c] for c in cite if c in facts]
        nums = numbers_in(text)
        if kind == "note":
            if nums - always:
                errors.append(f"E7 {where}: note 문장에 숫자가 있다 ({sorted(nums - always)})")
            return
        if not cite:
            errors.append(f"E3 {where}: cite 가 없다 — \"{text[:40]}\"")
            return
        allowed = always.union(*(numbers_in(fact_text(f)) for f in known))
        stray = sorted(n for n in nums if n not in allowed)
        if stray:
            errors.append(f"E4 {where}: 근거에 없는 숫자 {stray} — 숫자는 cite 한 사실의 display 에서 그대로 옮긴다")
        if CAUSAL_RE.search(text) and not NOT_CONFIRMED_RE.search(text):
            if not any(f["kind"] in EVIDENCE_KINDS for f in known):
                errors.append(f"E5 {where}: 원인을 말하지만 event·doc·anomaly 근거를 cite 하지 않았다")
        if len(text) > MAX_LINE:
            warnings.append(f"W3 {where}: {len(text)}자")

    for where, ln in _lines(output):
        if not isinstance(ln, dict):
            errors.append(f"E1 {where}: 문장이 객체가 아니다")
            continue
        kind = ln.get("kind", "fact")
        if kind not in ("fact", "interpretation", "note"):
            errors.append(f"E1 {where}: kind 가 {kind}")
        check_line(where, ln.get("text"), ln.get("cite"), kind)

    check_line("headline", output["headline"], output.get("headline_cite") or [],
               "note" if not numbers_in(output["headline"]) and not output.get("headline_cite") else "fact")

    all_text = " ".join([output["headline"]] + [ln.get("text", "") for _, ln in _lines(output) if isinstance(ln, dict)])
    if ADVICE_RE.search(all_text):
        errors.append(f"E6 매매 권유 표현: \"{ADVICE_RE.search(all_text).group()}\"")

    expected = {h["symbol"] for h in ctx["holdings"]}
    got = {h.get("symbol") for h in output.get("holdings") or []}
    if expected - got:
        warnings.append(f"W1 빠진 종목 {sorted(expected - got)}")

    interp_market = sum(1 for ln in output.get("market") or [] if ln.get("kind") == "interpretation")
    if interp_market > 1:
        warnings.append(f"W2 시장 해석 {interp_market}개")
    for h in output.get("holdings") or []:
        n = sum(1 for ln in h.get("lines") or [] if ln.get("kind") == "interpretation")
        if n > 1:
            warnings.append(f"W2 {h.get('symbol')} 해석 {n}개")

    return {"ok": not errors, "errors": errors, "warnings": warnings}

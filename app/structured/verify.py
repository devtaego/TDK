"""LLM 출력 검증. 통과하지 못하면 한 번 다시 쓰게 하고, 그래도 안 되면 규칙 기반 문장으로 보낸다.

  E1  JSON 모양이 다르다
  E2  없는 사실 id 를 cite 했다
  E3  fact·interpretation 문장에 cite 가 없다
  E4  text 의 숫자가 cite 한 사실의 display 에 없다   (지어낸 숫자·바꾼 반올림)
  E4s speech 의 숫자가 cite 한 사실의 speech/display 에 없다
  E5  원인을 말하는데 공시·뉴스·사건·이상변동·근거글을 cite 하지 않았다
  E6  매수·매도 권유
  E7  note 문장에 숫자가 있다
  W1  빠진 종목 (렌더러가 채운다) / W2 해석 과다 / W3 긴 문장
"""
from __future__ import annotations

import re

NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
CAUSAL_RE = re.compile(r"(때문|덕분|여파|영향으로|영향을 받|로 인해|으로 인해|탓|이유는|원인은|계기로|힘입어|부담으로)")
NOT_CONFIRMED_RE = re.compile(r"(확인되지 않|확인된 (원인|이유|공시|뉴스)[^.]*없|원인 미상|찾지 못)")
ADVICE_RE = re.compile(
    r"(매수하세요|매도하세요|사세요|파세요|사라|팔아라|매수 추천|매도 추천|매수를 권|매도를 권|"
    r"비중을? ?(늘리|줄이|확대하|축소하)(세요|라|십시오)|지금이 기회|반드시 (오|내)(릅|를)|오를 거|내릴 거)")
EVIDENCE_KINDS = {"disclosure", "news", "event", "anomaly", "doc"}  # precedent(과거 반응)는 오늘 원인의 근거가 아니다
MAX_LINE = 140


def _norm(tok: str) -> str:
    t = tok.replace(",", "")
    whole, _, frac = t.partition(".")
    frac = frac.rstrip("0")
    whole = whole.lstrip("0") or "0"
    return f"{whole}.{frac}" if frac else whole


def numbers_in(text: str) -> set[str]:
    return {_norm(m.group()) for m in NUMBER_RE.finditer(text or "")}


def _fact_numbers(f: dict, field: str) -> set[str]:
    parts = [f.get(field) or "", f.get("display") or ""]
    parts += [(v or {}).get("impact") or "" for v in (f.get("links") or {}).values()]
    return numbers_in(" ".join(parts))


def lines_of(output: dict):
    for i, ln in enumerate(output.get("market") or []):
        yield f"market[{i}]", ln
    for h in output.get("holdings") or []:
        for i, ln in enumerate(h.get("lines") or []):
            yield f"holdings[{h.get('code')}][{i}]", ln
    for i, ln in enumerate(output.get("watch") or []):
        yield f"watch[{i}]", ln


def verify_output(output: dict, ctx: dict) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    facts = ctx["facts"]
    if not isinstance(output, dict) or not isinstance(output.get("headline"), str):
        return {"ok": False, "errors": ["E1 headline 이 없다"], "warnings": []}
    for key in ("market", "holdings", "watch"):
        if not isinstance(output.get(key, []), list):
            return {"ok": False, "errors": [f"E1 {key} 가 배열이 아니다"], "warnings": []}

    # 종목코드와 브리핑 날짜·시각은 어디에 써도 된다
    always: set[str] = set()
    for h in ctx["holdings"]:
        always |= numbers_in(h["code"])
    always |= numbers_in(ctx["briefing"]["cutoff_at"][5:16].replace("T", " "))

    def check(where: str, ln: dict):
        if not isinstance(ln, dict):
            errors.append(f"E1 {where}: 객체가 아니다")
            return
        text, speech = ln.get("text"), ln.get("speech")
        kind, cite = ln.get("kind", "fact"), ln.get("cite") or []
        if kind not in ("fact", "interpretation", "note") or not isinstance(text, str) or not text.strip() \
                or not isinstance(speech, str) or not speech.strip():
            errors.append(f"E1 {where}: text·speech·kind 형식")
            return
        unknown = [c for c in cite if c not in facts]
        if unknown:
            errors.append(f"E2 {where}: 없는 사실 id {unknown}")
        known = [facts[c] for c in cite if c in facts]
        if kind == "note":
            stray = (numbers_in(text) | numbers_in(speech)) - always
            if stray:
                errors.append(f"E7 {where}: note 에 숫자 {sorted(stray)}")
            return
        if not cite:
            errors.append(f"E3 {where}: cite 없음 — \"{text[:40]}\"")
            return
        allow_text = always.union(*(_fact_numbers(f, "display") for f in known))
        allow_speech = always.union(*(_fact_numbers(f, "speech") for f in known))
        if stray := sorted(numbers_in(text) - allow_text):
            errors.append(f"E4 {where}: 근거에 없는 숫자 {stray}")
        if stray := sorted(numbers_in(speech) - allow_speech):
            errors.append(f"E4s {where}: 음성 문장에 근거에 없는 숫자 {stray}")
        both = text + " " + speech
        if CAUSAL_RE.search(both) and not NOT_CONFIRMED_RE.search(both) \
                and not any(f["kind"] in EVIDENCE_KINDS for f in known):
            errors.append(f"E5 {where}: 원인을 말하지만 공시·뉴스·사건 근거를 cite 하지 않았다")
        if len(text) > MAX_LINE:
            warnings.append(f"W3 {where}: {len(text)}자")

    for where, ln in lines_of(output):
        check(where, ln)
    hl = {"text": output["headline"], "speech": output["headline"], "cite": output.get("headline_cite") or [],
          "kind": "fact" if output.get("headline_cite") else "note"}
    check("headline", hl)

    every = " ".join([output["headline"]] + [f"{ln.get('text', '')} {ln.get('speech', '')}"
                                             for _, ln in lines_of(output) if isinstance(ln, dict)])
    if m := ADVICE_RE.search(every):
        errors.append(f"E6 매매 권유 표현: \"{m.group()}\"")

    want = {h["code"] for h in ctx["holdings"]}
    got = {h.get("code") for h in output.get("holdings") or []}
    if want - got:
        warnings.append(f"W1 빠진 종목 {sorted(want - got)}")
    for h in output.get("holdings") or []:
        if sum(1 for ln in h.get("lines") or [] if isinstance(ln, dict) and ln.get("kind") == "interpretation") > 1:
            warnings.append(f"W2 {h.get('code')} 해석 2개 이상")
    return {"ok": not errors, "errors": errors, "warnings": warnings}

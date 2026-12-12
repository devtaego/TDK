"""숫자 검증: Claude 답에 나온 숫자가 이번 대화에서 조회한 값(도구 결과)에 있는지 확인한다.

금융 답변에서 가장 위험한 건 그럴듯하게 틀린 숫자다. 규칙 답은 숫자를 코드가 넣으니 안전하지만,
Claude 답은 모델이 숫자를 다시 쓰기 때문에 말로 나가기 전에 조회값과 맞춰 본다.

- 답의 숫자: '7만 1천300원', '약 820만 원', '1.2%', '3억', '30주', '2,650.12' 같은 표기를 값으로 읽는다.
- 근거 숫자: 도구 결과 JSON의 모든 숫자 + 그 안 문장(뉴스 제목·suggested_speech)의 숫자
  + 같은 묶음 안 두 값의 합·차·곱(평가금액 = 수량 × 현재가 같은 계산) + 사용자가 말한 숫자.
- 날짜·시각·개수(년·월·일·시·분·개·건·번·가지·곳·명)와 10 이하 맨숫자는 보지 않는다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from itertools import combinations

_UNIT = {"억": 100_000_000, "천만": 10_000_000, "백만": 1_000_000, "만": 10_000, "천": 1_000, "백": 100}
_PART = r"\d[\d,]*(?:\.\d+)?\s*(?:억|천만|백만|만|천|백)?"
_BIG = r"\d[\d,]*(?:\.\d+)?\s*(?:억|천만|백만|만|천|백)"
_NUM = re.compile(
    rf"(?P<approx>약\s*|대략\s*|거의\s*)?(?P<sign>[-+−]|마이너스\s*|플러스\s*)?(?<![A-Za-z&가-힣\d.,])(?P<body>(?:{_BIG}\s*)*{_PART})"
    r"\s*(?P<unit>%|퍼센트|원|달러|포인트|주(?![가식요])|배|년|월|일|시|분|초|개|건|번|가지|곳|명|위|bp)?"
)
_SKIP_UNITS = {"년", "월", "일", "시", "분", "초", "개", "건", "번", "가지", "곳", "명", "위"}


@dataclass
class Spoken:
    text: str
    value: float
    unit: str
    approx: bool


def _parse_body(body: str) -> float | None:
    total, section = 0.0, 0.0
    parts = re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*(억|천만|백만|만|천|백)?", body)
    if not parts:
        return None
    for num, u in parts:
        try:
            v = float(num.replace(",", ""))
        except ValueError:
            return None
        if not u:
            section += v
        elif u in ("천", "백"):
            section += v * _UNIT[u]
        else:  # 만·억·천만·백만: 그 앞 묶음까지 곱해서 큰 단위로 올림 ("7만 1천300" = 7×1만 + 1천 + 300)
            total += (section + v) * _UNIT[u]
            section = 0.0
    return total + section


def spoken_numbers(text: str) -> list[Spoken]:
    out = []
    for m in _NUM.finditer(text or ""):
        body = m.group("body").strip()
        v = _parse_body(body)
        if v is None:
            continue
        unit = m.group("unit") or ""
        if unit == "퍼센트":
            unit = "%"
        out.append(Spoken(m.group(0).strip(), v, unit, bool(m.group("approx"))))
    return out


def _walk(obj, bag: list[float], groups: list[list[float]]) -> None:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        bag.append(float(obj))
        return
    if isinstance(obj, str):
        bag.extend(s.value for s in spoken_numbers(obj))
        return
    if isinstance(obj, dict):
        local = [float(v) for v in obj.values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if len(local) >= 2:
            groups.append(local[:40])
        q = obj.get("qty") or obj.get("quantity")
        if isinstance(q, (int, float)) and not isinstance(q, bool) and q:  # 평가손익 = 수량 × (현재가 − 평균단가)
            others = [v for k, v in obj.items() if k not in ("qty", "quantity") and isinstance(v, (int, float)) and not isinstance(v, bool)]
            bag.extend(abs(q * (a - b)) for a, b in combinations(others[:20], 2))
        for v in obj.values():
            _walk(v, bag, groups)
        return
    if isinstance(obj, (list, tuple)):
        nums = [float(v) for v in obj if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if len(nums) >= 2:
            groups.append(nums[:40])
        # 목록 안 묶음들의 같은 칸 합계 (보유 종목 평가금액 합 같은 것)
        dicts = [d for d in obj if isinstance(d, dict)]
        if len(dicts) >= 2:
            keys = set.intersection(*(set(d) for d in dicts))
            for k in keys:
                vals = [d[k] for d in dicts if isinstance(d[k], (int, float)) and not isinstance(d[k], bool)]
                if len(vals) == len(dicts):
                    bag.append(float(sum(vals)))
            # 보유 전체: 산 값 합, 평가손익 합, 전체 수익률
            avg_k = next((k for k in keys if "avg" in k), None)
            if "qty" in keys and avg_k and ("value" in keys or "price" in keys):
                try:
                    cost = sum(d["qty"] * d[avg_k] for d in dicts)
                    val = sum(d["value"] if "value" in d else d["qty"] * d["price"] for d in dicts)
                    bag += [cost, abs(val - cost)] + ([abs((val / cost - 1) * 100)] if cost else [])
                    if val:  # 종목별 비중
                        bag += [100 * (d["value"] if "value" in d else d["qty"] * d["price"]) / val for d in dicts]
                except TypeError:
                    pass
        for v in obj:
            _walk(v, bag, groups)


@dataclass
class Sources:
    values: set[float] = field(default_factory=set)

    @classmethod
    def build(cls, tool_outputs: list, said: str = "") -> "Sources":
        bag: list[float] = []
        groups: list[list[float]] = []
        for o in tool_outputs:
            _walk(o, bag, groups)
        bag.extend(s.value for s in spoken_numbers(said))
        vals = set()
        for v in bag:
            vals.update({v, abs(v)})
        for g in groups:
            for a, b in combinations(g, 2):
                vals.update({abs(a + b), abs(a - b), abs(a * b)})
                if b:
                    vals.add(abs(a / b))
                    vals.add(abs((a / b - 1) * 100))
                if a:
                    vals.add(abs((b / a - 1) * 100))
        return cls(vals)

    def has(self, s: Spoken) -> bool:
        v = abs(s.value)
        if s.unit == "%" or s.unit == "bp":
            whole = not re.search(r"\d\.\d", s.text)  # '39퍼센트'처럼 정수로 반올림해 말한 값
            tol = lambda x: abs(x - v) <= (0.5 if whole else 0.051) + (0.5 if s.approx else 0)
        else:
            rel = 0.051 if s.approx else 0.002
            tol = lambda x: abs(x - v) <= max(1.0 if v >= 100 else 0.006, x * rel)
        return any(tol(x) for x in self.values)


def checkable(s: Spoken) -> bool:
    if s.unit in _SKIP_UNITS:
        return False
    if not s.unit and s.value <= 10:
        return False
    return True


def unverified(answer: str, sources: Sources) -> list[str]:
    """조회값으로 설명되지 않는 답 속 숫자 (비어 있으면 통과)."""
    return [s.text for s in spoken_numbers(answer) if checkable(s) and not sources.has(s)]


def tool_outputs_from(history: list) -> list:
    """대화 기록(Claude 메시지 형식)에서 도구 결과 JSON만 꺼낸다."""
    outs = []
    for m in history:
        if m.get("role") != "user" or not isinstance(m.get("content"), list):
            continue
        for b in m["content"]:
            if isinstance(b, dict) and b.get("type") == "tool_result":
                try:
                    outs.append(json.loads(b.get("content") or "null"))
                except (TypeError, ValueError):
                    pass
    return outs


# 운영 중 숫자 검증 결과 (서버 재시작 전까지). /health에서 본다.
STATS = {"checked": 0, "passed": 0, "fixed_on_retry": 0, "blocked": 0}

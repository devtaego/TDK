"""컨텍스트 → (LLM → 검증 → 재시도) → 출력. 실패하면 템플릿으로 내려간다.

    status
      verified  LLM 출력이 검증을 통과했다
      fallback  LLM 이 없거나 두 번 다 검증에 실패해 템플릿을 썼다
"""
from __future__ import annotations

from .prompt import build_messages, retry_message
from .render import fallback_output
from .verify import verify_output
from .llm import parse_json


def generate(ctx: dict, writer, max_attempts: int = 2) -> dict:
    attempts: list[dict] = []
    if writer is not None:
        system, user = build_messages(ctx)
        messages = [{"role": "user", "content": user}]
        for _ in range(max_attempts):
            raw = writer.write(system, messages)
            try:
                output = parse_json(raw)
                result = verify_output(output, ctx)
            except (ValueError, TypeError, KeyError) as exc:
                output, result = None, {"ok": False, "errors": [f"E1 파싱 실패: {exc}"], "warnings": []}
            attempts.append(result)
            if result["ok"]:
                return {"output": output, "verification": {"final": result, "attempts": attempts},
                        "model": writer.model, "status": "verified"}
            messages += [{"role": "assistant", "content": raw},
                         {"role": "user", "content": retry_message(result["errors"])}]

    output = fallback_output(ctx)
    result = verify_output(output, ctx)
    return {"output": output, "verification": {"final": result, "attempts": attempts},
            "model": None, "status": "fallback"}

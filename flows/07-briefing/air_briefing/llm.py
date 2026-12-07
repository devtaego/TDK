"""LLM 호출과 임베딩. 둘 다 키가 없으면 None 을 돌려주고, 파이프라인은 템플릿/3-gram 으로 내려간다.

환경변수 (값은 출력하지 않는다)
  ANTHROPIC_API_KEY    브리핑 문장 생성
  AIR_BRIEFING_MODEL   기본 claude-sonnet-5-5
  VOYAGE_API_KEY       임베딩 (없으면 벡터 검색을 건너뛰고 3-gram + 최신순으로 찾는다)
  AIR_EMBED_MODEL      기본 voyage-3.5 (1024차원. briefing_chunks.embedding 과 차원이 같아야 한다)
"""
from __future__ import annotations

import json
import os
import re

EMBED_DIM = 1024


class AnthropicWriter:
    def __init__(self, model: str | None = None, max_tokens: int = 2000):
        self.model = model or os.environ.get("AIR_BRIEFING_MODEL", "claude-sonnet-5-5")
        self.max_tokens = max_tokens
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover
            raise SystemExit("anthropic 패키지가 없습니다: pip install -r requirements.txt") from exc
        self._client = anthropic.Anthropic()

    def write(self, system: str, messages: list[dict]) -> str:
        resp = self._client.messages.create(model=self.model, max_tokens=self.max_tokens,
                                            system=system, messages=messages)
        return "".join(block.text for block in resp.content if getattr(block, "type", "") == "text")


def writer_from_env() -> AnthropicWriter | None:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    return AnthropicWriter()


def parse_json(text: str) -> dict:
    """모델 응답에서 JSON 객체 하나를 꺼낸다. 코드펜스가 붙어 와도 된다."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("응답에 JSON 객체가 없다")
    return json.loads(text[start:end + 1])


def embedder_from_env():
    """(texts, input_type) -> [[float]*1024]. input_type 은 'query' 또는 'document'."""
    key = os.environ.get("VOYAGE_API_KEY")
    if not key:
        return None
    import requests

    model = os.environ.get("AIR_EMBED_MODEL", "voyage-3.5")

    def embed(texts: list[str], input_type: str) -> list[list[float]]:
        resp = requests.post(
            "https://api.voyageai.com/v1/embeddings",
            headers={"Authorization": f"Bearer {key}"},
            json={"input": texts, "model": model, "input_type": input_type, "output_dimension": EMBED_DIM},
            timeout=30,
        )
        resp.raise_for_status()
        vectors = [d["embedding"] for d in sorted(resp.json()["data"], key=lambda d: d["index"])]
        if any(len(v) != EMBED_DIM for v in vectors):
            raise SystemExit(f"임베딩 차원이 {EMBED_DIM} 이 아니다. AIR_EMBED_MODEL 을 확인하라.")
        return vectors

    embed.model = model  # type: ignore[attr-defined]
    return embed

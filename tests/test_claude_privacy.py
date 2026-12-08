"""고객 잔고와 개인정보가 외부 AI(Claude)로 나가지 않는지 실제 요청 본문으로 확인한다."""
import ast
import asyncio
import json
from pathlib import Path

import httpx2  # anthropic SDK가 쓰는 HTTP 라이브러리
import pytest

from app import chat
from app.clients import claude
from app.config import settings
from app.schemas import ChatRequest
from app.services.market import market

from . import fixtures
from .test_chat import QUESTIONS

APP = Path(chat.__file__).parent


@pytest.fixture
def api(monkeypatch):
    """요청을 기록하고 정해진 종류를 돌려주는 가짜 Claude."""
    fixtures.install(monkeypatch)
    monkeypatch.setattr(settings, "anthropic_api_key", "fake-key")
    state = {"sent": [], "intent": "news", "status": 200}

    def handler(req):
        state["sent"].append(json.loads(req.content))
        return httpx2.Response(state["status"], json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "m", "stop_reason": "end_turn", "stop_sequence": None,
            "content": [{"type": "thinking", "thinking": "", "signature": "s"}, {"type": "text", "text": json.dumps({"intent": state["intent"]})}],
            "usage": {"input_tokens": 1, "output_tokens": 1}})

    real = claude.anthropic.AsyncAnthropic
    monkeypatch.setattr(claude.anthropic, "AsyncAnthropic", lambda **kw: real(
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)), **kw))
    return state


def ask(message, session="p"):
    return asyncio.run(chat.handle_chat(ChatRequest(message=message, session_id=session)))


def test_only_masked_sentence_is_sent(api):
    ask("내 수익률 알려줘")  # 앞선 잔고 대화가 다음 요청에 섞이면 안 된다
    r = ask("삼성전자 요즘 분위기 어때")
    assert "삼성전자 소식" in r.reply
    assert len(api["sent"]) == 1
    body = api["sent"][0]
    assert set(body) == {"model", "max_tokens", "messages", "output_config"}
    assert body["messages"] == [{"role": "user", "content": claude.PROMPT + "[종목] 요즘 분위기 어때"}]


@pytest.mark.parametrize("message", [
    "나 삼성전자 100주 있는데 요즘 분위기 어때", "삼성전자 백 주 있는 사람 분위기", "삼성전자 열 주 들고 있으면 어때",
    "내 친구가 요즘 어떻대", "저는 홍길동이에요", "홍길동인데 분위기 어때", "제 사정 좀 들어봐", "우리 집 사정이 어때",
    "010-1234-5678로 연락해", "hong@test.com 으로 보내", "비밀번호 바꾸고 싶어", "월급 들어왔나", "천만 원 있으면 어때",
    "삼성 전자 요즘 분위기 어때", "어제 샀던 거 요즘 어때",
])
def test_personal_sentences_never_leave(api, message):
    ask(message)
    assert api["sent"] == []


@pytest.mark.parametrize("message", ["월가는 어떻게 끝났대", "나스닥은 좀 어때", "제일 핫한 얘기 들려줘", "내일 뭐 챙겨봐야 해"])
def test_general_sentences_can_be_classified(message):
    assert claude.outbound_text(message, market.names()) == message


def test_ai_is_called_only_when_rules_do_not_know(api):
    for message, intent in QUESTIONS:
        api["sent"].clear()
        ask(message)
        assert len(api["sent"]) == (intent is None), message


def test_portfolio_intent_is_answered_locally(api):
    api["intent"] = "portfolio"
    assert "총 평가금액은" in ask("요즘 성적표 좀 들려줘").reply
    assert "평가금액" not in json.dumps(api["sent"], ensure_ascii=False)


@pytest.mark.parametrize("change", [{"status": 429}, {"intent": "hack"}, {"intent": "unknown"}])
def test_failure_falls_back_to_rules(api, change, caplog):
    api.update(change)
    assert "삼성전자는 지금" in ask("삼성전자 요즘 분위기 어때").reply
    assert "분위기" not in caplog.text  # 고객이 한 말을 로그에 남기지 않는다


def test_claude_is_the_only_exit_and_cannot_see_customer_data():
    tree = ast.parse((APP / "clients/claude.py").read_text(encoding="utf-8"))
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert imported == {"json", "logging", "re", "collections.abc", "anthropic"}
    hosts = ("import anthropic", "from anthropic", "api.anthropic.com", "generativelanguage", "openai")
    users = [p.name for p in APP.rglob("*.py") if any(h in p.read_text(encoding="utf-8") for h in hosts)]
    assert users == ["claude.py"]


@pytest.mark.parametrize("intent, message", [("index", "중국 증시 어때"), ("index", "니케이 올랐어?"), ("news", "축구 소식 있어?"), ("price", "비트코인 얼마야"), ("news", "비트코인 왜 떨어졌어")])
def test_unsupported_topics_are_refused_even_if_ai_is_wrong(api, intent, message):
    api["intent"] = intent
    ask("삼성전자 얼마야", "cut")
    assert ask(message, "cut").reply == chat.UNKNOWN_REPLY
    assert "삼성전자" in ask("그럼 뉴스는?", "cut").reply  # 이어 묻기는 그대로 된다

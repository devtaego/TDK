"""주문 화면 음성 조정(engine.js orderCmd): 값만 맞추고, 확인 창은 '주문해 줘'처럼 분명히 말할 때만. 확인 버튼은 사람이 누름."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[1] / "web/voice/src/engine.js"
BASE = {"side": "buy", "type": "limit", "qty": 5, "price": 185000, "hold": 1, "buyMax": 30, "tick": 100, "px": 185000}


def oc(text: str, **o) -> dict:
    js = f"const A=require({json.dumps(str(ENGINE))});console.log(JSON.stringify(A.orderCmd({json.dumps(text)},{json.dumps({**BASE, **o})})))"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node 없음")


def test_value_change_does_not_open_confirm():
    r = oc("열 주로 해줘")
    assert r["patch"] == {"qty": 10} and r["act"] is None


def test_count_words_without_ju():
    assert oc("2개 더")["patch"]["qty"] == 7
    assert oc("하나 줄여")["patch"]["qty"] == 4


def test_half_of_one_share_is_refused():
    r = oc("반만 팔아", side="sell")
    assert "qty" not in r["patch"] and "나눌 수 없어요" in r["say"]


def test_questions_answer_without_changing():
    assert "30주" in oc("몇 주까지 살 수 있어")["say"]
    assert oc("총 얼마야")["patch"] == {}


def test_explicit_order_opens_confirm_only():
    assert oc("주문해 줘")["act"] == "confirm"


def test_easy_wording():
    assert "파는 주문으로" in oc("매도로", easy=True)["say"]


def test_unknown_buy_cash_not_read_as_9999():
    r = oc("몇 주 살 수 있어", buyMax=None)
    assert "9999" not in r["say"] and "못 불러" in r["say"]
    assert oc("2개 더", buyMax=None)["patch"]["qty"] == 7


def test_easy_side_words():
    s = oc("매도로 2주", easy=True)["say"]
    assert "매도" not in s and "파는" in s

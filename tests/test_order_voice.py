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


def conv(text: str, last: str | None = None) -> dict:
    st = {"snap": "close", "mode": "normal", "slot": "work"}
    if last:
        st["last"] = {"ref": last}
    js = f"const A=require({json.dumps(str(ENGINE))});const r=A.converse({json.dumps(text)},{json.dumps(st)});console.log(JSON.stringify({{act:r.act||null,intent:r.intent}}))"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


@pytest.mark.parametrize("t", ["삼전 3주 사 줘", "하이닉스 팔아 줘", "삼성전자 매수해 줘", "삼전 주문 화면 열어줘", "하닉 10주 매도", "삼전 팔아"])
def test_order_words_open_order(t):
    assert conv(t)["act"] == "order"


@pytest.mark.parametrize("t", ["외국인 매수 어때", "삼전 외국인이 매수했어?", "하이닉스 팔아야 돼?", "삼전 매도 우위야?", "기관 순매수 많은 종목은?"])
def test_questions_do_not_open_order(t):
    assert conv(t)["act"] != "order"


def test_no_stock_uses_previous_only_when_pointed():
    assert conv("사 줘", last="삼전")["act"] != "order"
    assert conv("그거 3주 사 줘", last="삼전")["act"] == "order"


def find(text: str):
    js = f"const A=require({json.dumps(str(ENGINE))});const h=A.findStock({json.dumps(text)});console.log(JSON.stringify(h?h.s.name:null))"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


@pytest.mark.parametrize("t", ["삼성SDS 얼마야", "삼성 sds 3주 사 줘", "삼성바이오 왜 올랐어", "삼성물산 얼마", "삼성 에스디에스 얼마야"])
def test_other_samsung_companies_are_not_samsung_electronics(t):
    assert find(t) != "삼성전자"


@pytest.mark.parametrize("t", ["삼성 얼마야", "삼전 얼마야", "삼성전자 왜 떨어졌어"])
def test_samsung_electronics_still_found(t):
    assert find(t) == "삼성전자"


def test_exit_words_leave_order_screen():
    """12/9: 종료·끝·꺼·됐어·홈으로는 주문 화면을 나가고(back), 확인 창이 열려 있으면 창만 닫는다(close)."""
    for t in ("종료", "종료해", "끝", "끝내", "꺼", "키바 꺼", "됐어", "이제 됐어", "홈으로", "처음으로", "나가", "그만", "안 할래", "주문 취소"):
        assert oc(t)["act"] == "back", t
    for t in ("취소", "주문 취소", "아니", "안 해", "됐어", "그만"):
        assert oc(t, sheet="confirm")["act"] == "close", t
    assert oc("끝까지 다 사")["act"] != "back"


def test_order_cancel_never_opens_confirm():
    """'주문 취소'의 '주문'이 확인 창 열기로 걸리던 버그."""
    for t in ("주문 취소", "주문 취소해 줘", "미체결 주문 취소"):
        assert oc(t)["act"] != "confirm", t
    assert "영웅문" in oc("미체결 주문 취소")["say"]


def test_other_stock_asks_name():
    r = oc("다른 종목")
    assert r["act"] is None and "종목 이름" in r["say"] and r["patch"] == {}

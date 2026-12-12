"""주문 말 알아듣기 (12/9 22시: '사죠'·'매수 좀'·'팔아 버려' 같은 말이 시세 답으로 가던 것).
앱(engine.js converse)과 서버(app/order_intent.py)가 같은 말을 같이 판단하는지, 서버 안전망이 주문 화면 view 만 돌려주는지.
키바는 주문 화면을 열고 값을 채우는 데까지만. /v1/order 는 부르지 않는다."""
import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import chat, order_intent
from app.schemas import ChatRequest, Quote
from app.services import market as mk
from tests.fixtures import install

ENGINE = Path(__file__).resolve().parents[1] / "web/voice/src/engine.js"

BUY = ["삼성전자 세 주 사조", "삼성전자 3주 사죠", "삼성전자 사주라", "삼성전자 두 주 사 줘요", "뭐 했어? 삼성전자 3주 사줄래? 응",
       "삼성전자 매수해", "삼성전자 매수 좀", "삼성전자 매수 해 줘 부탁해", "삼성전자 구매해 줘", "삼성전자 살게", "삼성전자 사자",
       "삼성전자 한 주 사 볼까", "삼성전자 세주 사줘", "삼성전자 세 주 살래"]
SELL = ["하이닉스 정리해 줘", "SK하이닉스 정리해", "SK하이닉스 팔아", "SK하이닉스 팔아 버려", "SK하이닉스 팔자", "SK하이닉스 매도해", "SK하이닉스 전부 정리해 줘",
        "SK하이닉스 처분해", "SK하이닉스 팔게 응", "SK하이닉스 팔어", "SK하이닉스 두 주 털어 줘"]
NOT_ORDER = ["오늘 거 정리해 줘", "SK하이닉스 뉴스 정리해 줘", "삼성전자 사도 돼?", "외국인 매수 어때?", "SK하이닉스 팔아야 돼?", "삼성전자 뉴스 다 정리해 줘", "삼성전자 살까?",
             "사조산업 얼마야", "삼성전자 얼마야", "그 회사 조사해 줘", "기관 순매도 많아?"]


def test_server_rules():
    for q in BUY:
        assert order_intent.wants_order(q) and order_intent.side(q) == "buy", q
    for q in SELL:
        assert order_intent.wants_order(q, True) and order_intent.side(q, True) == "sell", q
    for q in NOT_ORDER:
        assert not order_intent.wants_order(q), q
    assert order_intent.normalize("SK하이닉스 전부 정리해 줘") == "SK하이닉스 전부 매도해"  # '전부'는 남겨 수량(전량)으로 쓴다
    # 종목 이름이 그대로 있을 때만 '정리해 줘'를 매도로 ('오늘 거 정리해 줘'는 요약 부탁일 수 있음)
    assert order_intent.wants_order("하이닉스 정리해 줘", stock=True) and order_intent.side("하이닉스 정리해 줘", True) == "sell"
    assert not order_intent.wants_order("오늘 거 정리해 줘") and not order_intent.wants_order("하이닉스 뉴스 정리해 줘", stock=True)


@pytest.mark.skipif(not shutil.which("node"), reason="node 없음")
def test_app_rules_match_server():
    js = (f"const A=require({json.dumps(str(ENGINE))});const st={{snap:'am',mode:'normal',slot:'lunch'}};"
          f"console.log(JSON.stringify({json.dumps(BUY + SELL + NOT_ORDER)}.map(q=>{{const r=A.converse(q,st);"
          "return [r.intent,r.act||null,r.side||null,(r.fill||{}).qty||0]})))")
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    got = dict(zip(BUY + SELL + NOT_ORDER, out))
    for q in BUY:
        assert got[q][1] == "order" and got[q][2] == "buy", (q, got[q])
    for q in SELL:
        assert got[q][1] == "order" and got[q][2] == "sell", (q, got[q])
    for q in NOT_ORDER:
        assert got[q][0] != "order", (q, got[q])
    assert got["삼성전자 세 주 사조"][3] == 3 and got["SK하이닉스 두 주 털어 줘"][3] == 2


def test_chat_safety_net_returns_order_screen_view_only(monkeypatch):
    """앱이 놓쳐 서버로 온 주문 말: 보유하지 않은 종목(제주항공)도 주문 화면 view 만. 주문은 넣지 않는다."""
    install(monkeypatch)
    monkeypatch.setattr(mk, "_listed", {"제주항공": "089590", "삼성에스디에스": "018260"})

    async def quote(code):
        return Quote(code=code, name={"089590": "제주항공", "018260": "삼성에스디에스"}.get(code, code), price=9000, change_rate=1.0)
    monkeypatch.setattr(mk.market, "quote", quote)
    called = []
    monkeypatch.setattr(mk.market, "kiwoom", type("K", (), {"place_order": lambda *a, **k: called.append(a)})())
    for text, code, side in (("제주항공 세 주 사죠", "089590", "buy"), ("삼성SDS 매수 좀", "018260", "buy"),
                             ("제주항공 팔아 버려", "089590", "sell"), ("제주항공 정리해 줘", "089590", "sell")):
        r = asyncio.run(chat.handle_chat(ChatRequest(user_id="ordw", message=text)))
        assert r.view and r.view["kind"] == "order" and r.view["code"] == code and r.view["side"] == side, (text, r)
        assert "주문 화면" in r.reply
    assert not called
    r = asyncio.run(chat.handle_chat(ChatRequest(user_id="ordw", message="제주항공 사도 돼?")))
    assert not (r.view and r.view.get("kind") == "order")


def test_quantity_only_order_uses_last_stock():
    """'삼성전자 얼마니?' 뒤 '두 주 구매해 줘'·'두주 구매': 바로 앞 종목으로 주문 화면 (12/10)."""
    import json
    import subprocess
    from pathlib import Path
    eng = Path(__file__).resolve().parents[1] / "web" / "voice" / "src" / "engine.js"
    js = ("const A=require(%s);const r1=A.converse('삼성전자 얼마니?',{mode:'normal'});"
          "console.log(JSON.stringify(['두 주 구매해 줘','두주 구매','열 주 매수'].map(t=>{const r=A.converse(t,{mode:'normal',last:{q:r1.q,ref:r1.ref}});return [r.act||null,r.code||null,r.fill&&r.fill.qty]})))") % json.dumps(str(eng))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == [["order", "005930", 2], ["order", "005930", 2], ["order", "005930", 10]]


def test_quantity_bare_verb_python():
    from app import order_intent as o
    assert o.wants_order("두주 구매") and o.side("세 주 매도") == "sell"
    assert not o.wants_order("사업 구매 계획")


def test_market_by_voice():
    import json
    import subprocess
    from pathlib import Path
    eng = Path(__file__).resolve().parents[1] / "web" / "voice" / "src" / "engine.js"
    js = ("const A=require(%s);console.log(JSON.stringify(['시장가로','시장가로 바꿔줘','시장가로 변경해 줘','지정가로 바꿔 줘'].map(t=>A.orderCmd(t,{side:'buy',type:'limit',qty:2,price:100000,hold:0,tick:100}).patch.type)))") % json.dumps(str(eng))
    assert json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout) == ["market", "market", "market", "limit"]


@pytest.mark.skipif(not shutil.which("node"), reason="node 없음")
def test_repeat_only_when_asked_alone():
    """'한 번 더 하면 돼. 삼전 얼마니'는 앞 답 다시 읽기가 아니라 삼성전자 시세 (12/10 FOMC 답이 다시 나옴)."""
    js = ("const A=require(%s);const st={mode:'normal',lastSay:'앞 답'};"
          "console.log(JSON.stringify(['한 번 더 하면 돼. 삼전 얼마니','삼성전자 다시 올랐어?','다시 말해 줘','한 번 더','뭐라고?','다시 한 번만 말해 줄래요'].map(t=>A.converse(t,st).intent)))") % json.dumps(str(ENGINE))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out[:2] == ["price", "price"]
    assert out[2:] == ["repeat"] * 4


def test_llm_range_percent_kept():
    from app.chat import tidy_llm
    assert "4.00~4.25%" in tidy_llm("범위는 4.00~4.25%예요.", "normal")
    assert "2.3%" in tidy_llm("2.345% 올랐어요", "normal")


@pytest.mark.skipif(not shutil.which("node"), reason="node 없음")
def test_follow_window_filter():
    """답 뒤 이어 묻기(8초)에 들어온 주변 말은 버리고, 이어 질문은 받음 (12/10)."""
    ui = ENGINE.parent / "ui.js"
    js = ("const fs=require('fs');const src=fs.readFileSync(%s,'utf8');const A=require(%s);const S={screen:'talk'};"
          "const endWords=t=>/^(그만|종료|끝)/.test(t.trim());"
          "eval(src.match(/const SHORT_OK = .*\\n/)[0].replace('const ','var ')+src.match(/const FOLLOW_WORD = .*\\n/)[0].replace('const ','var ')+src.match(/function followDrop.*\\n/)[0]);"
          "console.log(JSON.stringify(['그게 맞는 것 같아','네네','오늘 점심 뭐 먹지','그럼 삼성전자는?','두 주 사 줘','왜 올랐어?','삼전은?','그만','안녕'].map(followDrop)))") % (json.dumps(str(ui)), json.dumps(str(ENGINE)))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert all(out[:3]) and not any(out[3:])


@pytest.mark.skipif(not shutil.which("node"), reason="node 없음")
def test_tick_moves_by_voice():
    """'호가 두 개 내려 줘'·'두 칸 올려'·'2틱 내려': 가격대별 호가 단위로, '두 개'가 수량으로 잡히지 않음 (12/10)."""
    js = ("const A=require(%s);const o={side:'buy',type:'limit',qty:2,price:186500,px:186500,hold:13,tick:100};"
          "const f=(q,p)=>{const r=A.orderCmd(q,Object.assign({},o,p||{}));return [r.patch.price||null,r.patch.qty==null?null:r.patch.qty]};"
          "console.log(JSON.stringify([f('호가 두 개 내려줘'),f('두 호가 올려'),f('2틱 내려'),f('호가 세 칸 올려줘'),f('호가 올려'),f('호가 두 개 올려',{price:199900}),f('호가 두 개 내려',{price:200500})]))") % json.dumps(str(ENGINE))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == [[186300, None], [186700, None], [186300, None], [186800, None], [186600, None], [200500, None], [199900, None]]


@pytest.mark.skipif(not shutil.which("node"), reason="node 없음")
def test_mishear_tick_and_mask():
    """받아쓰기가 '두 호가 올려'를 비속어로 적어도 호가로 동작, 화면엔 가림 (12/10)."""
    ui = ENGINE.parent / "ui.js"
    js = ("const fs=require('fs');const A=require(%s);const src=fs.readFileSync(%s,'utf8');"
          "eval(src.match(/const PROF = .*\\n/)[0].replace('const','var')+src.match(/const unprof = .*\\n/)[0].replace('const','var'));"
          "const o={side:'buy',type:'limit',qty:2,price:186500,px:186500,hold:13,tick:100};"
          "console.log(JSON.stringify([A.orderCmd('두 좆까 올려 줘',o).patch.price,A.orderCmd('조까 내려',o).patch.price,unprof('좆까 올려'),unprof('시발점이에요'),unprof('1조까지')]))") % (json.dumps(str(ENGINE)), json.dumps(str(ui)))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == [186700, 186400, "○○ 올려", "시발점이에요", "1조까지"]


@pytest.mark.skipif(not shutil.which("node"), reason="node 없음")
def test_price_limits_by_voice():
    """상한가·하한가(전일 ±30%, 호가 단위 맞춤) 밖 가격은 끝에서 멈추고 안내, 0주는 막음 (12/10)."""
    js = ("const A=require(%s);const o={side:'buy',type:'limit',qty:2,price:186500,px:186500,prev:182300,hold:13,tick:100};"
          "const f=q=>{const r=A.orderCmd(q,o);return [r.patch.price||null,r.patch.qty==null?null:r.patch.qty,/상한가|하한가|1주부터|보유 수량/.test(r.say)]};"
          "console.log(JSON.stringify([f('30만 원'),f('10만 원'),f('호가 두 개 내려'),f('100주 팔아'),f('0주')]))") % json.dumps(str(ENGINE))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == [[236500, None, True], [127700, None, True], [186300, None, False], [None, 13, True], [None, None, True]]


@pytest.mark.skipif(not shutil.which("node"), reason="node 없음")
def test_named_other_stock_not_previous():
    """하이닉스 얘기 뒤 '키움증권 5주 매수해 줘'는 하이닉스 주문 화면이 아님 (12/10). '두 주 사 줘'는 앞 종목 그대로."""
    js = ("const A=require(%s);const st={mode:'normal',last:{ref:'하이닉스'}};"
          "console.log(JSON.stringify(['키움증권 5수 매수해줘','키움증권 한 주 매수해 줘','두 주 사 줘','세 주 18만 원에 사 줘','그거 한 주 사 줘'].map(q=>A.converse(q,st).code||null)))") % json.dumps(str(ENGINE))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == [None, None, "000660", "000660", "000660"]


@pytest.mark.skipif(not shutil.which("node"), reason="node 없음")
def test_cheer_line():
    """시연 한마디: '우리 몇 등 할 것 같아?' → 1등이요 (앱·서버 같게). 종목 순위 질문은 제외 (12/10)."""
    js = ("const A=require(%s);console.log(JSON.stringify(['키바야 몇등할거같아','우리 몇 등 할 것 같아?','삼성전자 시총 몇 등이야','삼성전자 몇 등 할 것 같아'].map(q=>A.converse(q,{mode:'normal'}).intent)))") % json.dumps(str(ENGINE))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out[:2] == ["cheer", "cheer"] and "cheer" not in out[2:]
    r = asyncio.run(chat.handle_chat(ChatRequest(user_id="cheer", message="우리 몇 등 할 것 같아?")))
    assert r.reply.startswith("1등이요")
    r2 = asyncio.run(chat.handle_chat(ChatRequest(user_id="cheer", message="삼성전자 몇 등 할 것 같아")))
    assert not r2.reply.startswith("1등이요")


@pytest.mark.skipif(not shutil.which("node"), reason="node 없음")
def test_big_screen_voice():
    """'큰 화면으로 해 줘·바꿔 줘'로 켜고 '작은·원래 화면으로'·'큰 화면 꺼 줘'로 끔 (12/10)."""
    ui = ENGINE.parent / "ui.js"
    js = ("const fs=require('fs');const src=fs.readFileSync(%s,'utf8');const body=src.match(/  const ct = .*\\n.*\\n  const BIG = .*\\n  const calmCmd = .*\\n/)[0];"
          "const f=new Function('text',body+'return calmCmd;');"
          "console.log(JSON.stringify(['큰화면으로 해줘','큰 화면으로 바꿔줘','작은 화면으로 해줘','원래 화면으로 바꿔줘','큰 화면 꺼 줘','삼성전자 얼마야'].map(f)))") % json.dumps(str(ui))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == [True, True, False, False, False, None]
    js2 = js.replace("['큰화면으로 해줘','큰 화면으로 바꿔줘','작은 화면으로 해줘','원래 화면으로 바꿔줘','큰 화면 꺼 줘','삼성전자 얼마야']", "['큰모드로바꿔줘','시니어 모드로 바꿔 줘','원래대로','큰모드 꺼줘','크게 올랐어?']")
    assert json.loads(subprocess.run(["node", "-e", js2], capture_output=True, text=True, check=True).stdout) == [True, True, False, False, None]


@pytest.mark.skipif(not shutil.which("node"), reason="node 없음")
def test_greet_line():
    """시연 첫 마디: '키바야, 안녕' → 김건 팀장님 인사 (앱·서버 같게). 말 전체가 인사일 때만, 대화 종료 아님 (12/10)."""
    js = ("const A=require(%s);console.log(JSON.stringify(['안녕','키바야 안녕!','안녕하세요','안녕 키바','하이닉스 얼마야','안녕 삼성전자 얼마야'].map(q=>A.converse(q,{mode:'normal'}).say.slice(0,6))))") % json.dumps(str(ENGINE))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out[:4] == ["안녕하세요,"] * 4 and "안녕하세요," not in out[4:]
    r = asyncio.run(chat.handle_chat(ChatRequest(user_id="hi", message="키바야 안녕")))
    assert r.reply.startswith("안녕하세요, 김건 팀장님") and not r.end_conversation

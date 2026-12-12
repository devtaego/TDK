from app import asr_eval, stt_pick


def test_cer():
    assert asr_eval.cer("삼성전자 얼마야", "삼성전자 얼마야?") == 0
    assert 0 < asr_eval.cer("하닉 왜 떨어졌어", "하니 왜 떨어졌어") < 0.2


def test_pick_prefers_stock(monkeypatch):
    from app.services import market as m
    from app import stt_fix
    monkeypatch.setattr(m, "_listed", {"에코프로비엠": "247540", "삼성전자": "005930"})
    stt_fix._SPAN_IDX["n"] = -1
    # 일레븐랩스가 종목을 놓치고 아이폰 후보가 잡으면 아이폰 후보
    assert stt_pick.choose("그거 왜 올랐어", ["에코프로비엠 왜 올랐어"])[1] == "apple0"
    # 일레븐랩스가 종목을 잡으면 그대로
    assert stt_pick.choose("삼성전자 얼마야", ["삼성 전자 얼마야"])[1] == "eleven"


def test_summary_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(asr_eval, "FILE", tmp_path / "a.jsonl")
    asr_eval.record({"ref": "삼성전자 얼마야", "apple": "삼성 전자 얼마야", "eleven": "삼성전자 얼마야", "final": "삼성전자 얼마야", "run": "r1"})
    s = asr_eval.summary("r1")
    assert s["eleven"]["exact_%"] == 100.0 and s["rows"] == 1


def test_lm_payload():
    from app.stt_lm import payload
    p = payload()
    ps = dict((a, b) for a, b in p["phrases"])
    assert "키바야" in ps and "삼전 얼마야" in ps and p["version"]

from app.chat import _OFF_TOPIC, _FIN_WORD


def off(t):
    return bool(_OFF_TOPIC.search(t)) and not _FIN_WORD.search(t)


def test_off_topic():
    for t in ["오늘 날씨 어때", "내일 비 와?", "점심 뭐 먹지", "노래 틀어줘", "야구 경기 결과 알려줘", "지금 몇 시야"]:
        assert off(t), t
    for t in ["날씨 관련주 어때", "삼성전자 주가 어때", "오늘 코스피 어때", "환율 얼마야", "비중 어때"]:
        assert not off(t), t

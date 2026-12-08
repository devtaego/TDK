"""아침·주말 브리핑에서 키움 등락률은 직전 거래일 것이므로 '오늘' 이라 하지 않는다."""
from datetime import date, datetime

from app import clock
from app.analysis import anomaly, team_anomaly
from app.briefing import anomaly_speech, impact_speech, summary_speech

K = clock.KST


def test_move_day_and_word():
    cases = [
        (datetime(2026, 12, 8, 8, 0, tzinfo=K), date(2026, 12, 7), "어제"),         # 화 아침 → 월
        (datetime(2026, 12, 8, 9, 30, tzinfo=K), date(2026, 12, 8), "오늘"),        # 화 장중
        (datetime(2026, 12, 8, 22, 30, tzinfo=K), date(2026, 12, 8), "오늘"),       # 화 밤
        (datetime(2026, 12, 7, 7, 30, tzinfo=K), date(2026, 12, 4), "지난 금요일"),  # 월 아침 → 금
        (datetime(2026, 12, 12, 10, 0, tzinfo=K), date(2026, 12, 11), "어제"),      # 토 → 금
        (datetime(2026, 12, 13, 10, 0, tzinfo=K), date(2026, 12, 11), "금요일"),     # 일 → 같은 주 금
    ]
    for now, d, w in cases:
        assert clock.move_day(now) == d, now
        assert clock.move_word(now) == w, now


def test_spoken_day():
    tue = date(2026, 12, 8)
    assert clock.spoken_day(date(2026, 12, 4), tue) == "지난 금요일"
    assert clock.spoken_day(date(2026, 12, 10), date(2026, 12, 12)) == "목요일"
    assert clock.spoken_day(date(2026, 11, 27), tue) == "11월 27일"


def test_briefing_sentences_name_the_trading_day():
    a = anomaly.Anomaly(3.2, 2.0, True)
    assert "지난 금요일 평소보다 훨씬 크게" in anomaly_speech("easy", "SK하이닉스", 6.8, a, 1e6, False, "지난 금요일")
    assert "오늘" not in anomaly_speech("normal", "SK하이닉스", 6.8, a, 1e6, False, "어제")
    assert "어제 6.8% 올랐어요" in anomaly_speech("normal", "SK하이닉스", 6.8, a, 1e6, False, "어제")
    assert impact_speech("normal", "삼성전자", 1.2, 1e5, 0.3, "어제").startswith("삼성전자가 어제 ")
    s = summary_speech("normal", 1e8, 1e6, 5.0, "morning", "지난 금요일")
    assert s.startswith("지난 금요일 마감 기준") and "오늘" not in s and "어제" not in s
    # morning 슬롯이라도 장이 열린 뒤(09~10시)면 오늘 장 기준이다
    assert summary_speech("normal", 1e8, 1e6, 5.0, "morning", "오늘").startswith("지금 총 평가금액")


def test_team_close_signal_from_previous_day_says_so():
    row = {"symbol": "000660", "signal_id": "s1", "trade_date": date(2026, 12, 4), "direction": "up",
           "signal_scope": "close", "bar_time": None, "z_score": 4.2, "raw_return": 0.068, "excess_return": 0.051}
    assert team_anomaly.speech(row, "SK하이닉스", "normal", date(2026, 12, 7)).startswith("지난 금요일 SK하이닉스가")
    assert team_anomaly.speech(row, "SK하이닉스", "normal", date(2026, 12, 4)).startswith("SK하이닉스가")


def test_overseas_now_only_during_us_regular_session():
    """밤 브리핑(겨울 22:30)은 미국 정규장 전이라 '지금' 이 아니다. 정규장(23:40)이면 '지금'."""
    from datetime import datetime
    from app import clock
    from app.briefing import overseas_speech
    from app.schemas import IndexQuote
    idx = [IndexQuote(name="나스닥", value=1, change_rate=-1.0, as_of="2026-12-07"),
           IndexQuote(name="S&P500", value=1, change_rate=-0.5)]
    before = overseas_speech("normal", idx, "night", datetime(2026, 12, 8, 22, 30, tzinfo=clock.KST))
    assert "지금" not in before and before.startswith("최근 마감한 미국 증시는") and "나스닥" in before
    live = overseas_speech("normal", idx, "night", datetime(2026, 12, 8, 23, 40, tzinfo=clock.KST))
    assert live.startswith("미국 증시는 지금") and "나스닥" not in live  # 지난 종가(FRED)는 '지금' 에 섞지 않는다
    assert overseas_speech("normal", idx, "morning", datetime(2026, 12, 8, 7, 30, tzinfo=clock.KST)).startswith("밤사이")


def test_premarket_drops_dow_and_dollar_etf():
    """프리마켓(겨울 22:30 KST = 08:30 ET)엔 다우·달러 ETF 시세를 말하지 않는다 (12-09 결정). 지난 종가는 그대로."""
    from datetime import datetime
    from app import clock
    from app.briefing import overseas_speech
    from app.schemas import IndexQuote
    pre = datetime(2026, 12, 8, 22, 30, tzinfo=clock.KST)
    idx = [IndexQuote(name="나스닥100", value=1, change_rate=0.3), IndexQuote(name="다우", value=1, change_rate=-0.1),
           IndexQuote(name="달러", value=1, change_rate=0.2)]
    s = overseas_speech("normal", idx, "night", pre)
    assert "나스닥100" in s and "다우" not in s and "달러" not in s
    assert overseas_speech("normal", [IndexQuote(name="다우", value=1, change_rate=-0.1)], "night", pre) == ""
    closed = [IndexQuote(name="다우", value=1, change_rate=-0.1, as_of="2026-12-07")]
    assert "다우" in overseas_speech("normal", closed, "night", pre)
    # 정규장(23:40)엔 다우도 말한다
    assert "다우" in overseas_speech("normal", idx, "night", datetime(2026, 12, 8, 23, 40, tzinfo=clock.KST))



"""briefing 브랜치에서 가져온 테스트 (2026-12-09). 아침·주말 브리핑에서 키움 등락률은 직전 거래일 것이므로 '오늘' 이라 하지 않는다."""
from datetime import date, datetime

from app import clock
from app.analysis import anomaly, team_anomaly
from app.speech import anomaly_speech, impact_speech, summary_speech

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


def test_morning_does_not_reach_back_past_move_day():
    """화요일 아침(판정 거래일 = 월요일)에 지난 금요일 종가 판정을 다시 고르지 않는다 (12-10 고침)."""
    rows = [{"symbol": "000660", "trade_date": date(2026, 12, 4), "signal_scope": "close", "z_score": 5.0}]
    assert team_anomaly.pick(rows, "000660", date(2026, 12, 7), "morning", intraday=False) is None
    assert team_anomaly.pick(rows, "000660", date(2026, 12, 4), "morning", intraday=False) == rows[0]

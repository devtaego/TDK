from app.briefing import macro_speech


def test_macro_speech_reads_each_value_with_percent():
    assert macro_speech([("기준금리", 2.5), ("실업률", 3.1)]) == "최근 한국 주요 지표예요. 기준금리 2.5%, 실업률 3.1%."

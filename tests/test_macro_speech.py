"""아침 브리핑 국내 주요 지표 문장."""
from app.briefing import macro_speech
from app.clients import air_db


def test_macro_speech():
    rows = air_db.macro_rows({
        "BOK_BASE_RATE": {"period_end": "2026-12-03", "value": "3.25"},
        "KR_UNEMPLOYMENT_RATE_SA": {"period_end": "2026-10-31", "value": "2.5"},
        "KR_GDP_YOY": {"period_end": "2026-09-30", "value": "3.4"},
    })
    assert macro_speech("normal", rows) == "국내 주요 지표예요. 기준금리는 3.25%, 10월 실업률은 2.5%, 3분기 경제성장률은 3.4%예요."

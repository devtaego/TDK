from app.services import market as m

NAMES = {"삼성에스디에스": "018260", "LG화학": "051910", "삼성전자": "005930", "삼성SDI": "006400"}


def test_acronym_matches_spoken_form_both_ways():
    assert m._find("삼성sds얼마야", NAMES) == "018260"
    assert m._find("삼성에스디에스왜올랐어", NAMES) == "018260"
    assert m._find("엘지화학얼마", NAMES) == "051910"
    assert m._find("삼성에스디아이", NAMES) == "006400"


def test_preferred_stock_guard_kept():
    assert m._find("삼성전자우", NAMES) is None

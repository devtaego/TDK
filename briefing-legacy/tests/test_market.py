from app.services.market import _find


def test_preferred_share_is_not_mapped_to_common_stock():
    names = {"삼성전자": "005930"}
    assert _find("삼성전자우얼마야", names) is None  # 우선주는 보통주로 잘못 잡지 않는다
    assert _find("삼성전자얼마야", names) == "005930"


def test_longest_name_wins():
    names = {"카카오": "035720", "카카오뱅크": "323410"}  # 별칭 '카카오'가 '카카오뱅크'를 가로채지 않는다
    assert _find("카카오뱅크주가", names) == "323410"
    assert _find("카카오주가", names) == "035720"

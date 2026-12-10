"""TTS로 보낼 숫자를 한글 읽기로 (speech.ko_read): ElevenLabs가 숫자를 그때그때 다르게 읽던 것."""
import random

import pytest

from app.speech import ko_int, ko_native, ko_read, krw


@pytest.mark.parametrize("src,want", [
    ("133주", "백삼십삼 주"),
    ("평균 132만 996 원", "평균 백삼십이만 구백구십육 원"),
    ("125만 3천 원", "백이십오만 삼천 원"),
    ("1천300 원", "천삼백 원"),
    ("1만 원", "만 원"),
    ("1억 원", "일억 원"),
    ("1,253,000원", "백이십오만 삼천 원"),
    ("마이너스 5.1퍼센트", "마이너스 오 점 일 퍼센트"),
    ("1.95퍼센트", "일 점 구오 퍼센트"),
    ("0.5퍼센트", "영 점 오 퍼센트"),
    ("12월 11일", "십이월 십일일"),
    ("6월 10월", "유월 시월"),
    ("2026년", "이천이십육 년"),
    ("3시 15분", "세 시 십오 분"),
    ("18:19 기준", "오후 여섯 시 십구 분 기준"),
    ("5개 2명 3번째 20개", "다섯 개 두 명 세 번째 스무 개"),
    ("코드 000660", "코드 공공공육육공"),
    ("코스피 4,100.5포인트", "코스피 사천백 점 오 포인트"),
    ("10억", "십억"),
    ("숫자 없음", "숫자 없음"),
    ("10주", "열 주"),
    ("3주 매수", "세 주 매수"),
    ("20주", "스무 주"),
    ("21주", "이십일 주"),
    ("5주가 체결", "다섯 주가 체결"),
    ("마이너스 5.1%예요", "마이너스 오 점 일 퍼센트예요"),
    ("1.2%p", "일 점 이 퍼센트포인트"),
    ("09:05 12:30", "오전 아홉 시 오 분 오후 열두 시 삼십 분"),
])
def test_ko_read(src, want):
    assert ko_read(src) == want


def test_ko_int_basics():
    assert [ko_int(n) for n in (0, 1, 10, 11, 100, 101, 110, 1000, 1001, 10000, 10001, 100000000)] == \
        ["영", "일", "십", "십일", "백", "백일", "백십", "천", "천일", "만", "만 일", "일억"]
    assert ko_int(1320996) == "백삼십이만 구백구십육"
    assert ko_int(123456789012) == "천이백삼십사억 오천육백칠십팔만 구천십이"
    assert [ko_native(n) for n in (1, 2, 3, 4, 10, 20, 21, 99)] == ["한", "두", "세", "네", "열", "스무", "스물한", "아흔아홉"]


def _back(s: str) -> int:
    """한자어 수사를 다시 숫자로 (시험용)."""
    D = {c: i for i, c in enumerate("영일이삼사오육칠팔구")}
    total, big, cur, digit = 0, 0, 0, 0
    for ch in s.replace(" ", ""):
        if ch in D:
            digit = D[ch]
        elif ch in "십백천":
            cur += (digit or 1) * {"십": 10, "백": 100, "천": 1000}[ch]; digit = 0
        elif ch in "만억조":
            big += (cur + digit or 1) * {"만": 10**4, "억": 10**8, "조": 10**12}[ch]; cur = digit = 0
    return total + big + cur + digit


def test_many_prices_round_trip():
    """여러 가격·수량·금액: 바꾼 글자에 숫자가 남지 않고, 다시 숫자로 되돌리면 같은 값."""
    rnd = random.Random(7)
    ns = [rnd.randint(1, 10**rnd.randint(1, 12)) for _ in range(6000)] + [1, 10, 100, 1000, 10000, 10001, 100000000, 100010000]
    for n in ns:
        assert _back(ko_int(n)) == n, n
        assert _back(ko_read(krw(n)).replace(" 원", "")) == n, krw(n)
        for t in (krw(n), f"{n}주", f"{n:,}원"):
            out = ko_read(t)
            assert not any(c.isdigit() for c in out), (t, out)


def test_krw_round_for_speech():
    from app.speech import krw_round
    assert krw_round(1320996) == "약 132만 원"
    assert krw_round(1250000) == "125만 원"
    assert krw_round(212400) == "약 21만 2천 원"
    assert krw_round(7350) == "7,350원"

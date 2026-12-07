"""음성 인식(STT) 결과 보정.

이어폰·워치로 듣고 말하는 환경이라 받아쓰기가 자주 조금씩 틀린다.
  "삼천 몇 주"   -> "삼전 몇 주"
  "하이닉쓰 왜"  -> "하이닉스 왜"
  "엔비디야"     -> "엔비디아"
종목 별칭·핵심어와 자모 단위로 비교해서 거의 같은 말만 바꾼다.
원래 뜻이 있는 말("현재가", "삼천원")은 바꾸지 않는다.
"""
import re

from .services.market import NAME_TO_CODE

_CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
_JONG = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"

# 받아쓰기가 자주 틀리는 표현 (문맥이 확실할 때만)
_PRE = [
    (re.compile(r"삼천(?=\s?(몇|은|는|이|주|얼마|왜|어때|수익|뉴스|공시))"), "삼전"),
    (re.compile(r"하이\s?닉스|하이닉수|하인닉스|하니닉스"), "하이닉스"),
    (re.compile(r"삼성\s?전자"), "삼성전자"),
    (re.compile(r"(\d|몇)\s?쭈"), r"\1주"),
    (re.compile(r"에스\s?케이"), "SK"),
    (re.compile(r"에이치\s?비\s?엠"), "HBM"),
    (re.compile(r"^(헤이|해이|에이|hey)\s?(키바|기바|kiba)[\s,.!?]*", re.I), ""),
    (re.compile(r"^(키|기|끼)\s?(바|파|빠)\s?(야|아)(?![가-힣])[\s,.!?]*"), ""),  # 호출어 "키바야"
]

KEYWORDS = ["수익률", "엔비디아", "테슬라", "코스피", "코스닥", "나스닥", "일정", "공시", "뉴스",
            "포트폴리오", "환율", "미국", "브리핑"]
_SHORT_OK = {"삼전", "하닉", "현차", "엔솔"}  # 두 글자 별칭은 줄임말만 (현대·한화 같은 일반어는 제외)
_SAFE = re.compile(r"^(현재|삼성|현대|한화|오늘|내일|어제|이번|다음|지금|얼마|몇주|그거|그건)")


def jamo(word: str) -> str:
    out = []
    for ch in word:
        c = ord(ch) - 0xAC00
        if 0 <= c <= 11171:
            out.append(_CHO[c // 588] + _JUNG[c % 588 // 28] + (_JONG[c % 28] if c % 28 else ""))
        else:
            out.append(ch)
    return "".join(out)


def _lev(a: str, b: str) -> int:
    d = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(b) + 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (a[i - 1] != b[j - 1]))
    return d[len(b)]


def _vocab() -> list[tuple[str, str]]:
    words = {k for k in NAME_TO_CODE if re.fullmatch(r"[가-힣]{3,}", k) or k in _SHORT_OK}
    words.update(KEYWORDS)
    return [(w, jamo(w)) for w in sorted(words)]


_VOCAB = _vocab()


def _fix_token(tok: str) -> str:
    if not re.search(r"[가-힣]{2,}", tok) or _SAFE.match(tok):
        return tok
    best = None  # (거리, 단어, 바꿀 앞부분 길이)
    for w, wj in _VOCAB:
        if tok.startswith(w):
            return tok
        n = len(w)
        for pl in range(max(2, n - 1), min(len(tok), n + 1) + 1):
            pre = tok[:pl]
            if not re.fullmatch(r"[가-힣]+", pre):
                continue
            d = _lev(jamo(pre), wj)
            lim = 1 if n <= 2 else 2 if n == 3 else 3
            if d <= lim and (best is None or d < best[0] or (d == best[0] and n > len(best[1]))):
                best = (d, w, pl)
    if best and not re.match(r"(원|만|억|천)", tok[best[2]:]):
        return best[1] + tok[best[2]:]
    return tok


def fix_transcript(text: str) -> str:
    """받아쓰기 문장을 보정해서 돌려준다. 바꿀 게 없으면 그대로."""
    t = text.strip()
    for pat, rep in _PRE:
        t = pat.sub(rep, t)
    return "".join(_fix_token(p) if not p.isspace() else p for p in re.split(r"(\s+)", t)).strip()

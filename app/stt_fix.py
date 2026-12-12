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
    (re.compile(r"(?<![가-힣])(삼\s사|삼사|삼\s전|삼정|삼쩐)(?=\s?(몇|은|는|이|주|얼마|왜|어때|수익|뉴스|공시|오늘|지금))"), "삼전"),  # 아이폰 받아쓰기: "삼전"→"삼 사"
    (re.compile(r"(?<![가-힣])(하\s닉|한닉|하익|하닉이|하이가|하니가|하이닉이|하닉은|하니는|하이는)(?=\s?(몇|은|는|주|얼마|왜|어때|수익|뉴스|공시|오늘|지금))"), "하닉"),  # 아이폰: "하닉 얼마야"→"하이가 얼마니"
    (re.compile(r"하이\s?닉스|하이닉수|하인닉스|하니닉스"), "하이닉스"),
    (re.compile(r"삼성\s?전자"), "삼성전자"),
    (re.compile(r"(\d|몇)\s?쭈"), r"\1주"),
    (re.compile(r"에스\s?케이"), "SK"),
    (re.compile(r"[싸사]\s?이\s?언\s?[스쓰]"), "사이언스"),
    (re.compile(r"에이치\s?비\s?엠"), "HBM"),
    (re.compile(r"^(헤이|해이|에이|hey)\s?(키바|기바|kiba)[\s,.!?]*", re.I), ""),
    (re.compile(r"^(키|기|끼)\s?(바|파|빠)\s?(야|아)(?![가-힣])[\s,.!?]*"), ""),  # 호출어 "키바야"
]

# 호출어 "키바야": 맨 앞·문장 가운데·붙여 적은 것(…올랐어요키바야 삼성전자) 모두. 여러 번 불렀으면 마지막 호출어 뒤만 질문으로 본다
_WAKE_ANY = re.compile(
    r"(?:(?<![가-힣])(?:키|기|끼|치|퀴)\s?(?:바|파|빠|봐)\s?(?:야아|야|아|여|예)(?![가-힣])"
    r"|(?:키|기|끼)(?:바|봐|빠)(?:야|여)요?"
    r"|(?<![a-z])k\s?[iy]\s?bb?a\s?(?:ya|야)(?![a-z가-힣]))",
    re.I,
)


def strip_wake(text: str) -> str:
    """질문에서 호출어를 뺀다. "키바가 뭐야"처럼 조사가 붙은 말은 그대로 둔다."""
    t = (text or "").strip()
    last = None
    for m in _WAKE_ANY.finditer(t):
        last = m
    if last is not None:
        t = t[last.end():]
    return re.sub(r"^[\s,.!?~\"'“”]+", "", t).strip()


KEYWORDS = ["수익률", "엔비디아", "테슬라", "코스피", "코스닥", "나스닥", "일정", "공시", "뉴스",
            "포트폴리오", "환율", "미국", "브리핑"]
_SHORT_OK = {"삼전", "하닉", "현차", "엔솔", "삼바", "셀트"}  # 두 글자 별칭은 줄임말만 (현대·한화 같은 일반어는 제외)
_SAFE = re.compile(r"^(현재|삼성|현대|한화|오늘|내일|어제|이번|다음|지금|얼마|몇주|그거|그건)")


# 띄어 쓴 말을 상장사 이름으로 붙여 맞출 때 건너뛸 일반 낱말, 이름 뒤에 남아도 되는 조사
_COMMON = {"제일", "가장", "어떤", "무슨", "많이", "제", "내", "좀", "더", "왜", "다", "또", "그", "이", "저", "젤", "최고", "얼마나", "어느", "뭐가", "누가"}
_TAIL_OK = re.compile(r"(?:은|는|이|가|을|를|도|만|의|에|요|야|이야|이요|주가|주식|좀)?")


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
    if best is None and len(tok) >= 3:
        best = _fix_listed(tok)
    if best and not re.match(r"(원|만|억|천)", tok[best[2]:]):
        return best[1] + tok[best[2]:]
    return tok


def _fix_listed(tok: str):
    """별칭에 없는 종목: 전체 상장 종목(+보유 종목) 중 첫 글자가 같은 이름과 자모로 비교. 일반 낱말을 잘못 바꾸지 않게 별칭보다 엄격하게."""
    idx, _ = _span_index()
    best = None
    for w, wj in idx.get(tok[0], []):
        if tok.startswith(w):
            return None
        n = len(w)
        if n < 3:
            continue
        for pl in range(max(3, n - 1), min(len(tok), n + 1) + 1):
            pre = tok[:pl]
            if not re.fullmatch(r"[가-힣]+", pre):
                continue
            d = _lev(jamo(pre), wj)
            lim = 1 if n <= 4 else 2
            if d <= lim and (best is None or d < best[0] or (d == best[0] and n > len(best[1]))):
                best = (d, w, pl)
    return best


# 띄어 적힌 종목 이름 맞추기: "한미 서연 스" → "한미사이언스".
# 별칭 + 보유 종목 + 미국 종목 + (받아 둔 경우) 상장사 목록의 네 글자 이상 이름과, 붙인 말을 자모로 비교.
# 첫 글자가 같은 이름만 비교해서 빠르고, 보유 종목·별칭을 먼저 고르며, 더 긴 이름이 이긴다 ("서연"보다 "한미사이언스")
_SPAN_IDX: dict = {"n": -1, "idx": {}, "pri": set()}


def _span_index() -> tuple[dict, set]:
    from .services import market as m
    pri = {k for k in list(NAME_TO_CODE) + list(m._held_names) + list(m.US_STOCKS) if re.fullmatch(r"[가-힣]{3,}", k)}
    listed = {k for k in (m._listed or {}) if re.fullmatch(r"[가-힣]{3,10}", k)}
    n = len(pri) * 100000 + len(listed)
    if _SPAN_IDX["n"] != n:
        idx: dict[str, list] = {}
        for w in pri | listed:
            idx.setdefault(w[0], []).append((w, jamo(w)))
        _SPAN_IDX.update(n=n, idx=idx, pri=pri)
    return _SPAN_IDX["idx"], _SPAN_IDX["pri"]


def _fix_spans(t: str) -> str:
    toks = t.split()
    if len(toks) < 2:
        return t
    idx, pri = _span_index()
    out, i = [], 0
    while i < len(toks):
        best = None  # (점수, 단어, 덮은 토큰 수, 남는 꼬리)
        for k in (4, 3, 2):
            if i + k > len(toks):
                continue
            span = toks[i:i + k]
            joined = "".join(span)
            if not re.match(r"[가-힣]{2}", joined):
                continue
            head = len("".join(span[:-1]))  # 마지막 토큰까지 들어가야 띄어 쓴 이름을 맞춘 것
            for w, wj in idx.get(joined[0], ()):
                n = len(w)
                d_head = _lev(jamo(joined[:head]), wj)  # 마지막 토큰을 붙였을 때 더 가까워져야 함 ("하이닉쓰 왜"의 '왜'는 안 붙임)
                for pl in range(max(head + 1, n - 2), min(len(joined), n + 2) + 1):
                    pre = joined[:pl]
                    if not re.fullmatch(r"[가-힣]+", pre):
                        continue
                    d = _lev(jamo(pre), wj)
                    lim = max(2, round(len(wj) * 0.3))
                    if d > lim or d >= d_head:
                        continue
                    if w not in pri and (d > 1 or (span[0] in _COMMON and d > 0) or not _TAIL_OK.fullmatch(joined[pl:])):
                        continue  # 상장사 목록에만 있는 이름은 엄격하게: '제일 나쁜'→'제일연마'처럼 일반 낱말을 바꾸지 않음
                    score = d - (0.6 if w in pri else 0) - n * 0.05
                    if best is None or score < best[0]:
                        best = (score, w, k, joined[pl:])
        if best and best[1] != toks[i]:
            out.append(best[1] + best[3])
            i += best[2]
        else:
            out.append(toks[i])
            i += 1
    return " ".join(out)


def fix_transcript(text: str) -> str:
    """받아쓰기 문장을 보정해서 돌려준다. 바꿀 게 없으면 그대로."""
    t = text.strip()
    for pat, rep in _PRE:
        t = pat.sub(rep, t)
    t = _fix_spans(t)
    return "".join(_fix_token(p) if not p.isspace() else p for p in re.split(r"(\s+)", t)).strip()

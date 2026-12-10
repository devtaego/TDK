"""규칙: 문장에 있는 낱말로 질문 종류를 고른다. 애매하면 None으로 두어 AI(clients/claude.py)가 고르게 한다."""
import re

# 문장 맨 앞의 호출어. 예전 이름 '키움 에어'는 그대로 두면 키움증권으로 알아듣는다
CALL_NAME = re.compile(r"^\s*(?:키바|kiba|키움\s*에어)(?:야|(?![가-힣a-z]))[\s,.!?~]*", re.IGNORECASE)

# 아래 규칙은 모두 띄어쓰기를 없앤 문장에서 찾는다
END = re.compile(r"그만(?!떨|내|올|오)|종료|끝내|끝낼|^(?:이제)?됐어|고마워|고맙|수고|잘자|바이바이|안녕히")  # "바이"는 "바이오", "됐어"는 "얼마 됐어"와 겹침
GREET = re.compile(r"(?:안녕(?:하세요|하십니까|하신가요|하니)?|하이|반가워요?|반갑습니다)(?:키바야?)?[.!?~,]*")  # 문장 전체가 인사일 때만
ORDER = re.compile(r"사줘|팔아(?!서)|매수해|매도해|구매해|주문|(?<![순인관])(?:매수|매도)[.!]?$")  # '외국인 순매수'는 주문이 아니다
ADVICE = re.compile(r"(?:사도|팔아도|들어가도|매수해도|매도해도)(?:돼|되|될|괜찮)|(?:사야|팔아야)(?:돼|되|하|할|겠|지)"
                    r"|살까|팔까|매수할까|매도할까|추천|전망|목표가|오를까|내릴까|떨어질까|오르겠|떨어지겠")
MINE = re.compile(r"(?:내|보유|가진|갖고있는|가지고있는)(?:종목|주식)")
MY_STOCK = re.compile(r"수익|보유|몇주|평단|벌었|벌고|손해|손실|잃었|까먹|본전|물렸|물려|갖고있|가지고있|들고있|얼마에샀")
MY_ASSET = re.compile(MY_STOCK.pattern + r"|잔고|자산|계좌|포트폴리오|내주식|내종목|내돈|내가가진|내가산|움직인|얼마됐")
NEWS_WORD = re.compile(r"뉴스|소식|이슈")
WHY = re.compile(r"왜.*(?:올랐|오르|올라|내렸|내리|내려|떨어|빠졌|빠지|급등|급락)|왜(?:이래|그래|이렇|그렇)|(?:오른|내린|떨어진|빠진|급등|급락)(?:한)?이유")
ANOMALY = re.compile(r"이상변동|이상징후|이상한?움직임|이상하게움직|평소보다.*움직")
# 현재가가 아닌 수치. 이 말이 있으면 현재가로 답하지 않는다
METRIC = re.compile(r"(?:per|pbr|eps|roe)(?![a-z])|피이알|피비알|시가총액|시총|52주|최고가|최저가|신고가|신저가|배당|거래량|거래대금"
                    r"|(?:매출|영업이익|순이익|부채).*(?:얼마|몇)")
SCHEDULE = re.compile(r"일정|발표|금통위|fomc|금리.*언제|언제.*금리|실적.*언제|언제.*실적")
KR_INDEX = re.compile(r"코스피(?!200)|코스닥(?!150)|(?:한국|국내|우리나라)(?:주식)?(?:증시|시장|지수)|^(?:오늘|지금)?증시")
INDEX = re.compile(r"나스닥|다우|s&p|(?:미국|해외|뉴욕)(?:.*(?:증시|시장|주식|지수|장)|[은는]?(?:어때|어땠|어떻게))")  # "미국 날씨 어때"는 제외
US_WORD = re.compile(r"미국|미장|뉴욕|월가|간밤|밤사이|밤새|어젯밤")  # AI가 다른 나라 증시를 index로 골라도 이 말이 없으면 답하지 않는다
MACRO = re.compile(r"금리|실업률|성장률|환율|국고채|국채")
# 가진 지표는 한국 것과 원·달러 환율뿐이다. 이 말이 있으면 지표로 답하지 않는다 (backend f6ff783)
NOT_MACRO = re.compile(r"미국(?!달러|환율)|연준|언제|종목|대출|예금|적금|엔화|엔환율|엔달러|원엔|(?<!이)유로|위안|파운드|프랑|바트|페소|루피"
                       r"|일본|중국|유럽|영국|독일|스위스|호주|캐나다|홍콩|대만|베트남|태국|필리핀|인도|싱가포르")
PRICE = re.compile(r"얼마|주가|시세|가격|현재가")
# 종목 이름 없이 앞에서 말한 종목을 이어 묻는 말. "축구 소식 있어?"처럼 다른 말로 시작하면 이어 묻는 것이 아니다
FOLLOW_UP = re.compile(r"(?:그럼|그러면|그거|그건|그|거기|근데|혹시|지금|현재|오늘|어제|최근|요즘|갑자기|새로운|새|다른|또|더|좀|관련|무슨|어떤|종목|회사|많이|은|는)*"
                       rf"(?:{NEWS_WORD.pattern}|{PRICE.pattern}|{METRIC.pattern}|공시|왜|몇|올랐|올라|오르|내렸|내려|떨어|빠졌|실적|발표|분위기|일있|어때|어떻게)")


# 띄어쓰기를 없애고 소문자로
def compact(message: str) -> str:
    return re.sub(r"\s", "", message).lower()


# 질문 종류 고르기. 위에 있는 규칙이 먼저다
def rule_intent(message: str, code: str | None) -> str | None:
    """code: 문장에서 찾은 종목 코드 (없으면 None)."""
    t = compact(message)
    has_news = NEWS_WORD.search(t)
    if ADVICE.search(t) and not has_news:
        return "advice"
    if ORDER.search(t) and not has_news and "공시" not in t:
        return "order"
    if END.search(t) and len(t) <= 15 and not code:  # "고마워 근데 네이버 얼마야"는 계속 대화
        return "end"
    if GREET.fullmatch(t):
        return "greet"
    if re.search(r"브리핑(?!시간|설정|알람)", t):
        return "briefing"
    if "공시" in t:
        return "disclosure"
    if has_news and (code or MINE.search(t)):
        return "news"
    if ANOMALY.search(t) and "왜" not in t:
        return "anomaly"
    if METRIC.search(t) and "왜" not in t:
        return "metric"
    if (MY_STOCK if code else MY_ASSET).search(t):
        return "portfolio"
    if KR_INDEX.search(t) and not code and not SCHEDULE.search(t):
        return "kr_index"
    if INDEX.search(t) and not code and not SCHEDULE.search(t):  # "다우기술 얼마야"는 종목 질문
        return "index"
    if has_news or WHY.search(t) or (code and re.search(r"왜|발표|실적", t) and not re.search(r"일정|언제", t)):
        return "news"
    if SCHEDULE.search(t):
        return "schedule"
    if MACRO.search(t) and not code and not NOT_MACRO.search(t):
        return "macro"
    if PRICE.search(t) and (code or re.match(rf"(?:그럼|지금|현재|그거|그건)*(?:{PRICE.pattern})", t)):  # "달러 얼마야"는 제외
        return "price"
    return None

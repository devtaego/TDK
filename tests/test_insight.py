"""briefing 브랜치에서 가져온 테스트 (2026-12-09). 우승작 기준 보강: '왜 움직였나' 설명과 과거 비슷한 공시 뒤 주가 반응."""
import asyncio
import os
from datetime import date, datetime

from app import briefing, clock  # noqa: E402
from app.analysis import cause, precedent  # noqa: E402
from app.schemas import IndexQuote, NewsItem  # noqa: E402
from tests.fixtures import install  # noqa: E402

from tests.fixtures import dr_table  # noqa: E402
from app.analysis import disclosure_reaction as dr, importance  # noqa: E402


def test_event_type_matches_data_team_rules():
    assert precedent.category("단일판매ㆍ공급계약체결") == "공급계약체결"
    assert precedent.category("주요사항보고서(유상증자결정)") == "유상증자"
    assert precedent.category("주요사항보고서(유무상증자결정)") is None   # 데이터팀도 뺀다
    assert precedent.category("[기재정정]주요사항보고서(유상증자결정)") is None  # 정정 제외
    assert precedent.category("연결재무제표기준영업(잠정)실적(공정공시)") == "잠정실적"
    assert precedent.category("주요사항보고서(자기주식취득신탁계약체결결정)") == "자사주신탁체결"
    assert precedent.category("기업설명회(IR)개최") is None


def test_cell_uses_sector_only_for_earnings_and_size_only_for_buybacks():
    t = dr_table()
    assert t.cell("잠정실적", "000660").relative == 1.82          # 섹터(013) 값
    c = t.cell("잠정실적", "999999")                               # 섹터 모름 → 유형 평균
    assert (c.relative, c.level, c.basis) == (1.64, "strong", "no_sector")
    assert t.cell("자사주취득", "000660").level == "none"          # 대형: 평소와 구분 안 됨 (구간 하단 0.59)
    c = t.cell("자사주취득", "999999")                             # 규모 모름 → 가장 약한 칸의 판단, 배수는 말하지 않음
    assert (c.level, c.relative, c.basis) == ("none", None, "no_size")
    assert dr.Table().cell("잠정실적", "000660") is None


def test_level_rule_sits_in_the_empty_gap():
    assert dr.level_of(1.46, 1.25) == "strong"    # 잠정실적 중 가장 약한 섹터(제약)
    assert dr.level_of(1.192, 1.07) == "weak"     # 자사주처분: 확실히 크지만 1.3배 미만
    assert dr.level_of(1.177, 1.12) == "weak"     # 공급계약
    assert dr.level_of(1.633, 0.843) == "none"    # 자사주취득 중형: 배수는 커도 구간이 1을 넘지 못함


def test_importance_follows_measured_reaction():
    t = dr_table()
    item = lambda title, code="000660": dr.enrich(NewsItem(code=code, title=title, source="disclosure"), t)  # noqa: E731
    assert importance.base_score(item("연결재무제표기준영업(잠정)실적(공정공시)")) == 0.782  # 1.82배 → 0.7+0.082
    assert importance.base_score(item("주요사항보고서(유상증자결정)")) == 0.846
    assert importance.base_score(item("단일판매ㆍ공급계약체결")) == 0.5                       # weak: 알림 기준(0.7) 아래
    assert importance.base_score(item("결산실적공시예고")) == 0.3                             # none
    assert importance.base_score(item("주요사항보고서(자기주식취득결정)", "999999")) == 0.3  # 규모 모름 → 보수적으로
    assert importance.base_score(item("최대주주변경")) == 1.0                                  # 측정 대상 아님, 회사 상태 변화
    assert importance.base_score(item("주권매매거래정지")) == 1.0
    assert importance.base_score(item("타법인주식및출자증권취득결정")) == 0.5                 # 근거 없음 → 기준 아래
    assert importance.base_score(item("[기재정정]단일판매ㆍ공급계약체결")) == 0.3
    # 측정 표를 못 읽었을 때만 키워드 표
    bare = dr.enrich(NewsItem(code="000660", title="단일판매ㆍ공급계약체결", source="disclosure"), dr.Table())
    assert bare.reaction_basis == "table_missing" and importance.base_score(bare) == 0.7


def test_precedent_speech_uses_market_adjusted_cases_and_never_predicts():
    rows = [{"effective_date": date(2026, 10, 28), "ar1": 0.031, "overlapped": False},
            {"effective_date": date(2026, 7, 24), "ar1": -0.012, "overlapped": True}]
    p = precedent.build("잠정실적", rows, 19, dr_table().cell("잠정실적", "000660"))
    s = precedent.speech(p, "normal")
    assert "19번" in s and "26년 10월 +3.1%" in s and "26년 7월 -1.2% (다른 공시와 겹침)" in s
    assert "시장 움직임을 빼고" in s and "평소보다 1.8배" in s and "참고용 과거 기록" in s
    assert "앞으로도 그렇다는 뜻은 아니에요" in precedent.speech(p, "easy")
    assert "AR" in precedent.speech(p, "investor")
    for m in ("easy", "normal", "investor"):
        assert "오를 거" not in precedent.speech(p, m) and "사세요" not in precedent.speech(p, m)
    weak = precedent.build("공급계약체결", [], 0, dr_table().cell("공급계약체결", "000660"))
    assert precedent.speech(weak).startswith("이런 공시가 나오면 보통 평소보다 조금 더 움직였지만, 차이는 크지 않았어요")
    none = precedent.build("실적예고", [], 0, dr_table().cell("실적예고", "000660"))
    assert precedent.speech(none).startswith("이런 공시는 보통 주가를 평소보다 크게 움직이지 않았어요")
    assert precedent.build("공급계약체결", [], 0, None) is None


# 2026-12-08(화) 14:00 KST 기준. 직전 거래일은 12-07(월)
TUE_2PM = datetime(2026, 12, 8, 14, 0, tzinfo=clock.KST)


def _n(title, src="news", posted=""):
    item = NewsItem(code="000660", title=title, source=src, published=posted[:8], posted_at=posted)
    return dr.enrich(item, dr_table())


def _idx(rate, name="코스피"):
    return IndexQuote(name=name, value=2500.0, change_rate=rate)


def _why(rate, z, discs, news=(), index=None, now=TUE_2PM, day=None, removed=False):
    return cause.explain(rate, z, list(discs), list(news), index, move_day=day, now=now, market_removed=removed)


EARN = "연결재무제표기준영업(잠정)실적(공정공시)"


def test_cause_priority():
    disc = _n(EARN, "disclosure", "202612081012")
    assert _why(6.0, 3.0, [disc], [_n("강세")]).kind == "disclosure"
    assert _why(6.0, 3.0, [_n("기업설명회(IR)개최", "disclosure", "202612081012")], [_n("SK하이닉스, HBM 수주", posted="202612081030")]).kind == "news"
    assert _why(2.0, 1.2, [], [], _idx(1.5)).kind == "market"
    assert _why(0.5, 0.4, [], [], _idx(-1.0)).kind == "normal"
    assert _why(5.0, 3.0, [], [], _idx(0.3)).kind == "unknown"


def test_cause_market_uses_the_stocks_own_index():
    c = _why(-3.0, 2.5, [], [], _idx(-2.1, "코스닥"))
    assert c.kind == "market" and c.text.startswith("코스닥도 -2.1% 움직여서")
    assert _why(6.0, 3.0, [], [], _idx(1.2)).kind == "unknown"    # 지수 몫이 절반 미만
    assert _why(1.5, 2.0, [], [], _idx(0.8)).kind == "unknown"    # 지수가 1% 미만이면 시장 흐름이라 부르지 않는다
    assert _why(-2.5, 2.0, [], [], _idx(1.5)).kind == "unknown"   # 반대 방향
    assert _why(2.0, 2.0, [], [], None).kind == "unknown"         # 지수를 모르면 단정하지 않는다
    assert _why(2.0, 2.0, [], [], _idx(1.5), removed=True).kind == "unknown"  # 팀 판정은 이미 시장 영향을 뺐다


def test_cause_text_is_hedged():
    c = _why(6.0, 3.0, [_n(EARN, "disclosure", "202612081012")])
    assert c.text.endswith("보여요") and c.text.startswith("오늘 오전 10시 12분 나온")


def test_weak_disclosure_is_mentioned_but_not_called_the_cause():
    contract = _n("단일판매ㆍ공급계약체결", "disclosure", "202612081012")  # weak (1.18배)
    c = _why(6.0, 3.0, [contract])
    assert c.kind == "disclosure_weak" and "보여요" not in c.text and "크게 움직이지 않아서" in c.text
    assert _why(6.0, 3.0, [contract], [_n("SK하이닉스, HBM 수주", posted="202612081030")]).kind == "news"        # 다른 근거가 있으면 그쪽
    assert _why(0.5, 0.4, [contract]).kind == "normal"                         # 평소 범위면 말하지 않는다


def test_cause_uses_only_disclosures_before_the_move():
    late = _n(EARN, "disclosure", "202612081621")  # 오늘 장 마감 뒤
    assert _why(6.0, 3.0, [late], now=datetime(2026, 12, 8, 18, 0, tzinfo=clock.KST)).kind == "unknown"
    future = _n(EARN, "disclosure", "202612081350")  # 지금(13:00)보다 뒤 — 있을 수 없지만 막는다
    assert _why(6.0, 3.0, [future], now=datetime(2026, 12, 8, 13, 0, tzinfo=clock.KST)).kind == "unknown"
    old = _n(EARN, "disclosure", "202612071420")  # 어제 장중 — 어제 움직임에 이미 반영
    assert _why(6.0, 3.0, [old]).kind == "unknown"


def test_cause_after_close_disclosure_explains_next_day():
    prev = _n(EARN, "disclosure", "202612071821")  # 어제 장 마감 뒤
    c = _why(6.0, 3.0, [prev])
    assert c.kind == "disclosure" and c.text.startswith("어제 장 마감 뒤(18시 21분) 나온")


def test_cause_morning_talks_about_previous_session():
    # 09:00 전에는 키움 등락률이 직전 거래일(12-07) 것이다. 오늘 07:30 공시는 그 움직임의 원인이 아니다
    early = datetime(2026, 12, 8, 8, 0, tzinfo=clock.KST)
    today_am = _n(EARN, "disclosure", "202612080730")
    assert _why(6.0, 3.0, [today_am], now=early).kind == "unknown"
    fri_eve = _n(EARN, "disclosure", "202612041900")  # 금요일 장 마감 뒤 → 월요일 움직임
    c = _why(6.0, 3.0, [fri_eve], now=early)
    assert c.kind == "disclosure" and c.text.startswith("지난 금요일 장 마감 뒤(19시) 나온")


def test_cause_without_posted_time_is_not_causal():
    untimed = _n(EARN, "disclosure")
    untimed = untimed.model_copy(update={"published": "20261208"})
    c = _why(6.0, 3.0, [untimed])
    assert c.kind == "disclosure_untimed" and "보여요" not in c.text and "알 수 없어요" in c.text


def _news(title, posted):
    return _n(title, posted=posted)


def test_related_news_only_from_the_move_window():
    old = _news("SK하이닉스, HBM 공급 계약 체결", "202612031000")      # 지난주 기사
    untimed = _n("SK하이닉스, HBM 공급 계약 체결")                     # 시각 모름
    assert _why(6.0, 3.0, [], [old, untimed]).kind == "unknown"
    prev_eve = _news("SK하이닉스, HBM 공급 계약 체결", "202612071900")  # 어제 장 마감 뒤
    c = _why(6.0, 3.0, [], [prev_eve])
    assert c.kind == "news" and c.text.startswith("관련해서 어제 장 마감 뒤(19시)에 SK하이닉스, HBM 공급 계약 체결")
    assert "보여요" not in c.text and c.text.endswith("이런 보도가 있었어요")
    # 아침(장 전)이면 어제 움직임: 어제 저녁 정리 기사도 쓰지만, 그제 장중 기사는 그제 움직임이다
    early = datetime(2026, 12, 8, 8, 0, tzinfo=clock.KST)
    eve = _news("SK하이닉스, 수주 소식에 급등", "202612071700")
    assert _why(6.0, 3.0, [], [eve], now=early).item.title == eve.title
    assert _why(6.0, 3.0, [], [_news("SK하이닉스, 수주 소식에 급등", "202612041100")], now=early).kind == "unknown"


def test_related_news_skips_price_only_and_opposite_direction():
    price = _news("SK하이닉스 5% 상승 마감", "202612081500")
    opposite = _news("SK하이닉스, 실적 우려에 급락", "202612081100")
    assert _why(6.0, 3.0, [], [price, opposite]).kind == "unknown"
    assert _why(-6.0, 3.0, [], [opposite]).kind == "news"


def test_related_news_prefers_reasoned_move_story_and_groups_copies():
    plain = _news("SK하이닉스 대표, 반도체 행사서 기조연설", "202612080900")
    reason = _news("SK하이닉스, HBM 공급 계약 체결", "202612081000")
    copies = [_news("[특징주] SK하이닉스, 엔비디아 수주 소식에 급등", "202612081040"),
              _news("SK하이닉스 엔비디아 수주 소식에 급등", "202612081045"),
              _news("SK하이닉스, 엔비디아 수주 소식에 '급등'", "202612081050")]
    c = _why(6.0, 3.0, [], [plain, reason, *copies])
    assert c.item.title == copies[0].title                 # 이유 + 같은 방향 움직임, 묶음에서 가장 먼저 나온 기사
    assert "같은 내용 기사가 3건 나왔어요" in c.text
    assert [n.title for n in c.related] == [copies[0].title, reason.title]
    assert cause.same_story(copies[0].title, copies[2].title) and not cause.same_story(plain.title, reason.title)


def test_cause_short_is_for_bundled_alerts():
    disc = _n(EARN, "disclosure", "202612081012")
    assert _why(6.0, 3.0, [disc]).short == "잠정 실적 공시가 먼저 나왔어요"
    assert _why(6.0, 3.0, [], [_news("SK하이닉스, HBM 수주", "202612081030")]).short == "SK하이닉스, HBM 수주, 이런 보도가 있었어요"
    assert _why(2.0, 1.2, [], [], _idx(1.5)).short == "" and _why(5.0, 3.0, [], []).short == ""


def test_related_news_reads_naver_pubdate():
    n = NewsItem(code="000660", title="SK하이닉스, HBM 수주", source="news", published="Tue, 08 Dec 2026 10:30:00 +0900")
    assert cause.news_time(n) == datetime(2026, 12, 8, 10, 30, tzinfo=clock.KST)
    assert _why(6.0, 3.0, [], [n]).kind == "news"


def test_briefing_merges_cause_disclosure_into_anomaly(monkeypatch):
    """움직임 전에 나온 공시를 이상 변동의 원인으로 말하면, 그 공시는 따로 또 읽지 않고 과거 반응만 붙인다."""
    from app.services.market import market
    from tests import fixtures
    install(monkeypatch)
    now = clock.now_kst()
    posted = now.replace(hour=10, minute=12).strftime("%Y%m%d%H%M")
    earn = NewsItem(code="000660", title=EARN, source="disclosure", published=posted[:8], posted_at=posted)

    async def disclosures(codes):
        return [dr.enrich(earn, fixtures.dr_table())] if "000660" in codes else []

    async def timed(codes):
        return await disclosures(codes)
    monkeypatch.setattr(market, "disclosures", disclosures)
    monkeypatch.setattr(market, "timed_disclosures", timed)
    monkeypatch.setattr(market, "precedent", fixtures.precedent)
    if not clock.is_trading_day(now.date()):
        return  # 휴장일에는 그날 움직임이 없다
    b = asyncio.run(briefing.build_briefing("insight-test", "close", mark=False))
    a = next(i for i in b.items if i.kind == "anomaly")
    assert a.data["cause"] == "disclosure" and "공시 영향으로 보여요" in a.speech
    assert a.data["precedent"] and "참고용 과거 기록" in a.speech
    assert not [i for i in b.items if i.kind == "disclosure" and i.data["code"] == "000660"]


def test_local_anomaly_is_labelled_as_own_rule(monkeypatch):
    install(monkeypatch)
    b = asyncio.run(briefing.build_briefing("label-test", "close", mark=False))
    a = next(i for i in b.items if i.kind == "anomaly")
    assert a.data["source"] == "local" and a.title.endswith("· 자체 판정")
    assert "자체" not in a.speech  # 자체 판정은 화면에만, 음성으로는 말하지 않는다 (12-08)
    alerts = asyncio.run(briefing.build_alerts("label-test", mark=False))
    for x in (x for x in alerts if x.kind == "anomaly" and x.data.get("source") == "local"):
        assert "자체 판정" in x.title and "자체" not in x.speech


def test_anomaly_alert_carries_related_news(monkeypatch):
    """이상치 알림(build_alerts)에도 cause 의 관련 보도가 붙는다: 음성 한 문장 + data.related_news."""
    from app.services.market import market
    install(monkeypatch)
    now = clock.now_kst()
    if not clock.is_trading_day(now.date()):
        return  # 휴장일에는 그날 움직임이 없다
    at = now.replace(hour=10, minute=40).strftime("%a, %d %b %Y %H:%M:%S +0900")

    async def news(code, name, price=False):
        if code != "000660":
            return []
        return [NewsItem(code=code, source="news", title=t, published=at)
                for t in ("SK하이닉스 5% 상승 마감", "[특징주] SK하이닉스, 엔비디아 수주 소식에 급등")]
    async def no_disclosures(codes):
        return []
    monkeypatch.setattr(market, "news", news)
    monkeypatch.setattr(market, "disclosures", no_disclosures)  # 공시가 있으면 공시가 먼저다
    monkeypatch.setattr(market, "timed_disclosures", no_disclosures)
    alerts = asyncio.run(briefing.build_alerts("alert-news", mark=False))
    a = next(x for x in alerts if x.kind == "anomaly")
    data = a.data if "code" in a.data else next(d for d in a.data["items"] if d["code"] == "000660")
    assert data["cause"] == "news" and data["related_news"][0]["title"].endswith("수주 소식에 급등")
    assert "엔비디아 수주 소식에 급등" in a.speech and "상승 마감" not in a.speech


def test_new_measured_disclosure_types_follow_team_cells():
    """12-10 데이터팀 측정 추가 (disclosure-v2, 위약 T-10 대비): 전환사채 1.51 (1.37~1.66) strong,
    신규시설투자 1.30 (1.05~1.61) weak, 신주인수권부사채 1.34 (0.81~2.21) none. 분할·최대주주변경은 그대로 1.0."""
    assert dr.event_type("주요사항보고서(전환사채권발행결정)") == "전환사채발행"
    assert dr.event_type("주요사항보고서(신주인수권부사채권발행결정)") == "신주인수권부사채발행"
    assert dr.event_type("신규시설투자등") == "신규시설투자"
    assert [dr.level_of(1.510, 1.372), dr.level_of(1.296, 1.046), dr.level_of(1.335, 0.806)] == ["strong", "weak", "none"]
    cb = NewsItem(code="000660", source="disclosure", title="주요사항보고서(전환사채권발행결정)",
                  reaction_level="strong", typical=1.51, reaction_type="전환사채발행", reaction_basis="cell")
    assert importance.base_score(cb) == 0.751 and cause._label(cb) == "전환사채 발행"
    split = NewsItem(code="000660", source="disclosure", title="주요사항보고서(회사분할결정)", reaction_basis="unmeasured")
    assert importance.base_score(split) == 1.0


def test_related_news_skips_articles_without_a_reason():
    """이유 단서 없는 종목 기사('채용 설명회')는 관련 보도로도 쓰지 않는다 (12-10)."""
    now = datetime(2026, 12, 9, 18, 0, tzinfo=clock.KST)
    at = "Wed, 09 Dec 2026 11:00:00 +0900"
    news = [NewsItem(code="005930", source="news", title=t, published=at)
            for t in ("삼성전자 채용 설명회 개최", "삼성전자, 대형 수주 소식에 강세")]
    picked = [n.title for n, _ in cause.related_news(news, 2.0, date(2026, 12, 9), now)]
    assert picked == ["삼성전자, 대형 수주 소식에 강세"]


def test_cause_hedges_types_with_low_probability_of_causation():
    """원인일 확률 58% 인 전환사채는 '공시 영향일 수 있어요', 잠정실적(80%)은 '공시 영향으로 보여요' (12-10)."""
    now = datetime(2026, 12, 9, 18, 0, tzinfo=clock.KST)
    at = "202612091000"
    cb = NewsItem(code="000660", source="disclosure", title="주요사항보고서(전환사채권발행결정)", published="20261209",
                  posted_at=at, reaction_level="strong", typical=1.51, reaction_type="전환사채발행", reaction_basis="cell")
    earn = NewsItem(code="000660", source="disclosure", title="연결재무제표기준영업(잠정)실적(공정공시)", published="20261209",
                    posted_at=at, reaction_level="strong", typical=1.70, reaction_type="잠정실적", reaction_basis="cell")
    c = cause.explain(-6.0, 4.0, [cb], [], move_day=date(2026, 12, 9), now=now)
    assert c.kind == "disclosure" and c.text.endswith("전환사채 발행 공시 영향일 수 있어요"), c.text
    c = cause.explain(-6.0, 4.0, [earn], [], move_day=date(2026, 12, 9), now=now)
    assert c.text.endswith("잠정 실적 공시 영향으로 보여요"), c.text


def test_cause_group_flow_for_small_caps_and_sectors():
    """시장 지수만 빼는 판정에 남는 업종·규모 흐름 (12-10, 2026-06-29 코스피 −0.2% 인데 소형주 동반 상승)."""
    small = _idx(6.1, "코스피 소형주")
    sector = _idx(2.0, "전기·전자 업종")
    c = cause.explain(8.6, 4.0, [], [], _idx(-0.2), move_day=None, now=TUE_2PM, market_removed=True, groups=[sector, small])
    assert c.kind == "group" and c.text == ("코스피 소형주 지수도 +6.1% 움직여서, 개별 이슈보다는 소형주 전반의 흐름을 "
                                            "따라 움직인 것으로 보여요"), c.text
    c = cause.explain(-4.0, 3.0, [], [], _idx(-0.3), now=TUE_2PM, groups=[_idx(-2.5, "전기·전자 업종")])
    assert c.kind == "group" and "같은 업종 전반의 흐름" in c.text
    # 시장 지수로 설명되면 시장이 먼저, 공시·보도가 있으면 그게 먼저, 반대 방향·작은 움직임은 쓰지 않는다
    assert cause.explain(2.0, 1.2, [], [], _idx(1.5), now=TUE_2PM, groups=[small]).kind == "market"
    assert cause.explain(6.0, 3.0, [_n(EARN, "disclosure", "202612081012")], [], None, now=TUE_2PM,
                         groups=[small]).kind == "disclosure"
    assert cause.explain(-5.0, 3.0, [], [], None, now=TUE_2PM, groups=[small]).kind == "unknown"
    assert cause.explain(8.0, 3.0, [], [], None, now=TUE_2PM, groups=[_idx(0.8, "코스피 소형주")]).kind == "unknown"

import asyncio

import httpx
import pytest

from app.clients import dart, news


def _mock_http(monkeypatch, handler):
    """httpx.AsyncClient가 MockTransport를 쓰도록 바꾼다 (실제 네트워크 호출 없음)."""
    real = httpx.AsyncClient

    def factory(**kw):
        return real(transport=httpx.MockTransport(handler), **kw)

    monkeypatch.setattr(httpx, "AsyncClient", factory)


def test_dart_keeps_only_wanted_codes(monkeypatch):
    def handler(request):
        assert request.url.params["crtfc_key"] == "dartkey"
        return httpx.Response(200, json={
            "status": "000", "total_page": 1,
            "list": [
                {"stock_code": "005930", "report_nm": "주요사항보고서 ", "rcept_no": "111", "rcept_dt": "20261205"},
                {"stock_code": "999999", "report_nm": "다른 종목", "rcept_no": "222", "rcept_dt": "20261205"},
            ],
        })

    _mock_http(monkeypatch, handler)
    items = asyncio.run(dart.recent_disclosures("dartkey", ["005930"]))
    assert len(items) == 1
    assert items[0].code == "005930"
    assert items[0].title == "주요사항보고서"  # 앞뒤 공백 제거
    assert items[0].url.endswith("rcpNo=111")


def test_dart_listed_names_keeps_only_listed(monkeypatch):
    import io
    import zipfile

    xml = ("<result><list><corp_name>삼성전자</corp_name><stock_code>005930</stock_code></list>"
           "<list><corp_name>비상장사</corp_name><stock_code> </stock_code></list></result>").encode("utf-8")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("CORPCODE.xml", xml)
    req = httpx.Request("GET", "https://opendart.fss.or.kr/api/corpCode.xml")
    monkeypatch.setattr(dart.httpx, "get", lambda *a, **k: httpx.Response(200, content=buf.getvalue(), request=req))
    assert dart.listed_names("k") == {"삼성전자": "005930"}


def test_krx_latest_names_stops_at_older_date_and_strips_prefix(monkeypatch):
    from app.clients import krx

    pages = {
        1: [{"basDt": "20261203", "srtnCd": "A900110", "itmsNm": "딥커머스"},
            {"basDt": "20261203", "srtnCd": "005930", "itmsNm": "삼성전자"},
            {"basDt": "20261202", "srtnCd": "000660", "itmsNm": "옛날이름"}]
    }

    def fake_get(url, params, timeout):
        items = pages.get(params["pageNo"], [])
        return httpx.Response(200, json={"response": {"body": {"items": {"item": items}}}},
                              request=httpx.Request("GET", url))

    monkeypatch.setattr(krx.httpx, "get", fake_get)
    assert krx.latest_listed_names("k") == {"딥커머스": "900110", "삼성전자": "005930"}


def test_dart_no_data_returns_empty(monkeypatch):
    _mock_http(monkeypatch, lambda r: httpx.Response(200, json={"status": "013"}))
    assert asyncio.run(dart.recent_disclosures("dartkey", ["005930"])) == []


def test_naver_news_uses_api_hub_headers_and_cleans_title(monkeypatch):
    def handler(request):
        # API HUB 인증 헤더가 제대로 붙는지 확인 (이전 버그 회귀 방지)
        assert request.headers["X-NCP-APIGW-API-KEY-ID"] == "myid"
        assert request.headers["X-NCP-APIGW-API-KEY"] == "mysecret"
        assert request.url.params["sort"] == "date"
        assert request.url.params["display"] == "100"
        return httpx.Response(200, json={"items": [
            {"title": "<b>삼성</b>전자 &amp; 테스트", "originallink": "https://origin", "link": "https://naver", "pubDate": "d"},
        ]})

    _mock_http(monkeypatch, handler)
    items = asyncio.run(news.search_news("myid", "mysecret", "005930", "삼성전자"))
    assert len(items) == 1
    assert items[0].title == "삼성전자 & 테스트"
    assert items[0].url == "https://origin"  # 원문 링크 우선


def test_naver_news_http_error_raises(monkeypatch):
    _mock_http(monkeypatch, lambda r: httpx.Response(401, json={"errorMessage": "Authentication failed"}))
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(news.search_news("bad", "bad", "005930", "삼성전자"))


def test_disclosures_read_every_page(monkeypatch):
    def handler(req):
        page = req.url.params["page_no"]
        return httpx.Response(200, json={"status": "000", "total_page": 7, "list": [{"stock_code": "005930", "report_nm": page}]})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    assert [i.title for i in asyncio.run(dart.recent_disclosures("k", ["005930"]))] == list("1234567")


def test_disclosures_by_company_when_corp_code_known(monkeypatch):
    """고유번호를 아는 종목은 회사별로, 모르는 종목만 전체 목록에서 거른다 (briefing 판에서 가져옴)."""
    calls = []

    def handler(req):
        corp = req.url.params.get("corp_code")
        calls.append(corp)
        rows = ([{"stock_code": "005930", "report_nm": "삼성 공시", "rcept_no": "2"}] if corp == "00126380"
                else [{"stock_code": "000660", "report_nm": "하이닉스 공시", "rcept_no": "1"},
                      {"stock_code": "005930", "report_nm": "전체 목록에서 또", "rcept_no": "2"}])
        return httpx.Response(200, json={"status": "000", "total_page": 1, "list": rows})

    _mock_http(monkeypatch, handler)
    items = asyncio.run(dart.recent_disclosures("k", ["005930", "000660"], {"005930": "00126380"}))
    assert sorted(calls, key=lambda c: c or "") == [None, "00126380"]
    # 전체 목록에서는 회사별로 받지 않은 종목만 남긴다 (같은 공시가 두 번 들어가지 않게)
    assert [(i.code, i.title) for i in items] == [("005930", "삼성 공시"), ("000660", "하이닉스 공시")]

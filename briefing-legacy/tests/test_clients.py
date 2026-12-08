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


def test_dart_queries_each_company_by_corp_code(monkeypatch):
    """전 종목 목록은 쪽 상한에서 잘린다 → 고유번호가 있으면 종목별로 조회한다."""
    seen = []

    def handler(request):
        corp = request.url.params.get("corp_code")
        seen.append(corp)
        rows = {"00126380": [{"stock_code": "005930", "report_nm": "공급계약", "rcept_no": "20261208000001",
                              "rcept_dt": "20261208"}],
                "00164779": [{"stock_code": "000660", "report_nm": "배당", "rcept_no": "20261208000002",
                              "rcept_dt": "20261208"}]}.get(corp, [])
        return httpx.Response(200, json={"status": "000" if rows else "013", "total_page": 1, "list": rows})

    _mock_http(monkeypatch, handler)
    items = asyncio.run(dart.recent_disclosures("k", ["005930", "000660"], 3,
                                                {"005930": "00126380", "000660": "00164779"}))
    assert sorted(seen) == ["00126380", "00164779"]  # 전체 목록(코드 없음)은 부르지 않는다
    assert [i.code for i in items] == ["000660", "005930"]  # 최근 접수번호부터

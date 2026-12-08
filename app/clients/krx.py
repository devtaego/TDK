"""금융위원회 KRX상장종목정보 (data.go.kr). 최신 기준일의 종목명→단축코드 목록을 받는다."""
import httpx

URL = "https://apis.data.go.kr/1160100/GetKrxListedInfoService_V2/getItemInfo_V2"


# KRX 종목 목록(종목명→코드)을 받음
def latest_listed_names(api_key: str) -> dict[str, str]:
    """기준일이 가장 최근인 종목 목록 (응답이 최신 날짜부터 오므로 날짜가 바뀌면 멈춘다)."""
    out: dict[str, str] = {}
    day = None
    for page in range(1, 11):  # 최대 1만 건까지만 (상장 종목은 이보다 적음)
        r = httpx.get(URL, params={"serviceKey": api_key, "numOfRows": 1000, "pageNo": page, "resultType": "json"}, timeout=30)
        r.raise_for_status()
        items = r.json()["response"]["body"].get("items", {}).get("item", [])
        if isinstance(items, dict):
            items = [items]
        if not items:
            break
        for it in items:
            if day is None:
                day = it.get("basDt")
            if it.get("basDt") != day:
                return out
            code = (it.get("srtnCd") or "").strip()
            code = code[1:] if code[:1].isalpha() else code  # 'A900110' → '900110'
            name = (it.get("itmsNm") or "").strip()
            if name and code:
                out[name] = code
    return out

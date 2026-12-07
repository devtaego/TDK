# 네이버 뉴스 검색 API 실시간 조회 연결

유효한 키로 네이버 뉴스 검색 결과를 조회할 수 있다. 현재 구현은 API 결과를 파일·Parquet·DuckDB·Supabase에 저장하거나 사건 분류기로 전달하지 않는다. 결과 원문 JSON을 사용자 터미널에 표시하며 검색 결과의 순서·내용을 바꾸지 않는다. `--check`는 기사 내용을 출력하지 않고 연결·응답 형식만 확인한다. 기사 본문 크롤링과 LLM 전달은 없다.

## 키 입력

같은 폴더 `.env`에 입력한다. 키를 채팅에 보내지 않는다. 두 발급 경로 모두 화면의 Client ID/Client Secret을 아래 변수에 넣되 `NAVER_NEWS_API`로 발급처를 구분한다.

```dotenv
NAVER_NEWS_API=hub
NAVER_CLIENT_ID=
NAVER_CLIENT_SECRET=
```

- `hub`: 네이버 클라우드 **NAVER API HUB**에서 발급받은 키. 현재 신규 검색 API 신청 경로다. 콘솔의 Application에서 검색 API를 선택한다. 유료 상품 신청·결제는 이 코드에서 수행하지 않는다.
- `developers`: 기존 **NAVER Developers**에서 이미 발급받은 뉴스 검색 키. 공식 공지상 기존 이용자는 2027-06-30까지 기존 API를 이용할 수 있다. 해당 키의 상태와 권한은 실제 호출로 확인해야 한다.

새 키가 있다면 발급처에 맞게 선택한다. 사이트 로그인은 네이버 계정으로 직접 진행하며 이 코드가 계정을 만들거나 키를 발급하지 않는다.

## 실행

```powershell
Set-Location -LiteralPath 'C:\Users\KDA\Documents\ChatGPT\2차 프로젝트(air)'
python air-news/naver_news_live.py --check
python air-news/naver_news_live.py --query '한국은행 기준금리' --limit 20
```

첫 명령은 기사 내용을 표시하지 않는다. 두 번째 명령은 사용자가 자신의 터미널에서 검색 결과를 직접 보는 용도다. 자동 분류·DB 적재 명령이 아니다. 네이버 결과의 `pubDate`는 네이버에 제공된 시각이며 언론사 최초 발행시각으로 자동 승격하지 않는다.

## 현재 검증 상태

공식 API의 두 인증 헤더·엔드포인트, 키 미설정 시 미호출, 원본 결과 보존, 키를 URL/오류에 남기지 않는 처리, 리다이렉트 차단을 합성 응답으로 테스트했다. 실제 인증 키가 없어 실호출은 아직 하지 않았다.

네이버 공식 고객센터는 비상업적 용도에도 API 결과의 별도 저장·가공을 허용하지 않는다고 안내한다. AIR의 기존 장기 보관·사건 분류·근거 적재에 연결하려면 그 이용 범위의 별도 허용이 확인돼야 한다. 키 발급만으로 해당 권한을 확인했다고 취급하지 않는다.

## 공식 근거

- [NAVER API HUB 키 발급·공통 인증](https://api.ncloud-docs.com/docs/naver-api-hub-overview)
- [뉴스 검색 요청·응답](https://api.ncloud-docs.com/docs/naver-api-hub-search-news)
- [NAVER Developers 검색 API 이관 공지](https://developers.naver.com/notice/article/32973)
- [API 결과 저장·가공 안내](https://help.naver.com/service/30015/contents/17128?lang=ko&osType=COMMONOS)

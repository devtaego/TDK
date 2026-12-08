"""환경설정. .env 파일 또는 환경변수에서 읽는다.

키가 비어 있는 데이터 소스는 호출하지 않고 빈 값을 돌려준다 (목업 데이터는 쓰지 않는다).
"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # 키움 REST API (openapi.kiwoom.com 에서 발급)
    kiwoom_appkey: str = ""
    kiwoom_secretkey: str = ""
    kiwoom_use_mock_server: bool = True  # true: 모의투자 도메인 사용

    # OpenDART (opendart.fss.or.kr)
    dart_api_key: str = ""

    # 금융위원회 KRX상장종목정보 (data.go.kr) - 종목명→코드 보완용
    krx_api_key: str = ""

    # 네이버 검색 API (developers.naver.com) - 뉴스 검색
    naver_client_id: str = ""
    naver_client_secret: str = ""

    # FRED (fred.stlouisfed.org) - 미국 경제지표 발표 일정
    fred_api_key: str = ""

    # LLM (없으면 규칙 기반 응답으로 동작)
    anthropic_api_key: str = ""
    llm_model: str = "claude-haiku-5-5"  # 음성은 응답 속도가 중요해서 가벼운 모델 기본
    briefing_llm_model: str = ""
    daily_llm_limit: int = 300  # 하루 LLM 호출 상한 (비용 관리). 넘으면 규칙 기반. 0이면 무제한
    chat_per_min: int = 10  # 사용자별 1분 대화 요청 상한. 넘으면 429 + "잠깐 쉬었다가" 안내. 0이면 무제한
    chat_per_day: int = 200  # 사용자별 하루 대화 요청 상한


    # 공시 게시 시각을 DART 웹 목록에서 받을지 (OpenDART 는 날짜만 준다). 데이터팀 정본과 같은 원천
    dart_web_time: bool = True
    # 팀 AIR 데이터베이스(Supabase, 스키마 air). PostgREST 로 GET 만 한다. 서버용 secret 키 필요
    supabase_url: str = ""
    supabase_key: str = ""

    # 모의계좌 주문 (기본 꺼짐). 모의투자 서버(KIWOOM_USE_MOCK_SERVER=true)이고 API_TOKEN이 있을 때만 열린다.
    # 주문 화면에서 손으로 누르고 확인 창에서 한 번 더 눌러야 나간다. 음성으로는 주문하지 않는다
    order_enabled: bool = False

    # 앱 → 서버 인증 토큰. 비워두면 인증 없이 열림(로컬 개발용)
    api_token: str = ""

    db_path: str = "air.db"

    @property
    def kiwoom_enabled(self) -> bool:
        return bool(self.kiwoom_appkey and self.kiwoom_secretkey)

    @property
    def dart_enabled(self) -> bool:
        return bool(self.dart_api_key)

    @property
    def krx_enabled(self) -> bool:
        return bool(self.krx_api_key)

    @property
    def naver_enabled(self) -> bool:
        return bool(self.naver_client_id and self.naver_client_secret)

    @property
    def fred_enabled(self) -> bool:
        return bool(self.fred_api_key)


    @property
    def supabase_read_enabled(self) -> bool:
        return bool(self.supabase_url and self.supabase_key)

    @property
    def supabase_http(self) -> dict:
        """Supabase REST(air 스키마)용 httpx 클라이언트 옵션. backend 브랜치와 같은 모양으로 맞춘다."""
        return {"base_url": self.supabase_url.rstrip("/") + "/rest/v1", "timeout": 10, "headers": {
            "apikey": self.supabase_key, "Authorization": "Bearer " + self.supabase_key,
            "Accept-Profile": "air", "Content-Profile": "air"}}

    @property
    def order_ready(self) -> bool:
        """실전 서버에서는 어떤 설정이어도 주문하지 않는다."""
        return bool(self.order_enabled and self.kiwoom_enabled and self.kiwoom_use_mock_server and self.api_token)

    @property
    def llm_enabled(self) -> bool:
        return bool(self.anthropic_api_key)


settings = Settings()

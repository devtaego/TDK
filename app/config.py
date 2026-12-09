"""환경설정. .env 파일 또는 환경변수에서 읽는다.

키가 비어 있는 데이터 소스는 호출하지 않고 빈 값을 돌려준다 (목업 데이터는 쓰지 않는다).
"""
from pydantic_settings import BaseSettings, SettingsConfigDict


# 환경변수(.env)를 읽는 설정 모음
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

    # FRED (fred.stlouisfed.org) - 미국 지수 종가, 경제지표 발표 일정
    fred_api_key: str = ""

    # Claude API (platform.claude.com) - 규칙이 모르는 질문의 종류만 고른다. 없으면 규칙만으로 동작
    anthropic_api_key: str = ""
    llm_model: str = "claude-haiku-5-5"  # 종류만 고르므로 가장 가벼운 모델

    # ElevenLabs (elevenlabs.io) - 모의투자면 모두, 실서버면 잔고 없는 공개 문장만 읽는다. 키가 없으면 모두 서버 안에서 읽는다
    elevenlabs_api_key: str = ""
    elevenlabs_voice_female: str = "uyVNoMrnUku1dZyVEXwD"  # Anna Kim
    elevenlabs_voice_male: str = "0mlAtfsvMzFpppUuNWkV"  # Seunghyeon

    # 앱 → 서버 인증 토큰. 비워두면 인증 없이 열림(로컬 개발용)
    api_token: str = ""

    db_path: str = "air.db"

    # 공시 게시 시각을 DART 웹 목록에서 받을지 (OpenDART 는 날짜만 준다). 데이터팀 정본과 같은 원천
    dart_web_time: bool = True

    # Supabase (supabase.com) - SQL로 만든 테이블을 올릴 프로젝트. 키는 .env에만 넣는다
    supabase_url: str = ""
    supabase_key: str = ""
    supabase_demo_user_id: str = ""  # 데모 사용자의 UUID (Authentication → Users에서 확인)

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
    def llm_enabled(self) -> bool:
        return bool(self.anthropic_api_key)

    @property
    def supabase_enabled(self) -> bool:
        return bool(self.supabase_url and self.supabase_key and self.supabase_demo_user_id)

    @property
    def supabase_http(self) -> dict:
        """Supabase REST(air 스키마)용 httpx 클라이언트 옵션."""
        return {"base_url": self.supabase_url.rstrip("/") + "/rest/v1", "timeout": 10, "headers": {
            "apikey": self.supabase_key, "Authorization": "Bearer " + self.supabase_key,
            "Accept-Profile": "air", "Content-Profile": "air"}}


settings = Settings()

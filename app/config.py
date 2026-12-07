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

    # 네이버 클로바 보이스 Premium (console.ncloud.com) - 서버 음성 합성. 없으면 앱이 기기 TTS 사용
    ncp_clova_id: str = ""
    ncp_clova_secret: str = ""
    clova_speaker: str = "vyuna"  # vyuna 유나, vara 아라, vgoeun 고은, vdaeseong 대성 등

    # 팀 AIR 데이터베이스 (Supabase Postgres, 스키마 air). 서버 측 연결 문자열. 읽기 전용으로만 연다
    # 예정 경제 일정 × 내 종목 업종 반응(별점), 기준금리, 이상치 판정을 여기서 읽는다
    air_database_url: str = ""

    # 앱 → 서버 인증 토큰. 비워두면 인증 없이 열림(로컬 개발용)
    api_token: str = ""

    db_path: str = "air.db"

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
    def tts_enabled(self) -> bool:
        return bool(self.ncp_clova_id and self.ncp_clova_secret)

    @property
    def air_db_enabled(self) -> bool:
        return bool(self.air_database_url)

    @property
    def llm_enabled(self) -> bool:
        return bool(self.anthropic_api_key)

    @property
    def supabase_enabled(self) -> bool:
        return bool(self.supabase_url and self.supabase_key and self.supabase_demo_user_id)


settings = Settings()

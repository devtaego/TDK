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
    # 구조화 브리핑(/v1/briefing/structured) 문장 생성 모델. 비우면 llm_model
    briefing_llm_model: str = ""
    daily_llm_limit: int = 300  # 하루 LLM 호출 상한 (비용 관리). 넘으면 규칙 기반. 0이면 무제한
    chat_per_min: int = 10  # 사용자별 1분 대화 요청 상한. 넘으면 429 + "잠깐 쉬었다가" 안내. 0이면 무제한
    chat_per_day: int = 200  # 사용자별 하루 대화 요청 상한

    # 네이버 클로바 보이스 Premium (console.ncloud.com) - 서버 음성 합성. 없으면 앱이 기기 TTS 사용
    ncp_clova_id: str = ""
    ncp_clova_secret: str = ""
    tts_engine: str = "auto"  # auto: 클로바 키가 있으면 클로바, 없고 맥이면 맥 내장 목소리 / clova / macos / off
    macos_voice: str = "Yuna"  # 맥 say 목소리 (한국어: Yuna)
    clova_speaker: str = "vyuna"  # vyuna 유나, vara 아라, vgoeun 고은, vdaeseong 대성 등
    daily_tts_chars: int = 20000  # 하루 클로바 합성 글자 상한 (비용 관리). 넘으면 맥 목소리·기기 음성. 0이면 무제한

    # 팀 AIR 데이터베이스 (Supabase Postgres, 스키마 air). 서버 측 연결 문자열. 읽기 전용으로만 연다
    # 예정 경제 일정 × 내 종목 업종 반응(별점), 기준금리, 이상치 판정을 여기서 읽는다
    air_database_url: str = ""
    # 공시 게시 시각을 DART 웹 목록에서 받을지 (OpenDART 는 날짜만 준다). 데이터팀 정본과 같은 원천
    dart_web_time: bool = True
    # 위 연결 문자열이 없을 때: Supabase REST(PostgREST)로 같은 표를 GET으로만 읽는다. 서버용 secret 키 필요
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
    def tts_kind(self) -> str:
        """서버 음성 합성 엔진: clova / macos / '' (없음 → 앱이 기기 TTS로 읽음)."""
        import shutil
        import sys
        eng = (self.tts_engine or "auto").lower()
        if eng in ("auto", "clova") and self.ncp_clova_id and self.ncp_clova_secret:
            return "clova"
        if eng in ("auto", "macos") and sys.platform == "darwin" and shutil.which("say") and shutil.which("afconvert"):
            return "macos"
        return ""

    @property
    def tts_enabled(self) -> bool:
        return bool(self.tts_kind)

    @property
    def air_db_enabled(self) -> bool:
        return bool(self.air_database_url) or bool(self.supabase_url and self.supabase_key)

    @property
    def order_ready(self) -> bool:
        """실전 서버에서는 어떤 설정이어도 주문하지 않는다."""
        return bool(self.order_enabled and self.kiwoom_enabled and self.kiwoom_use_mock_server and self.api_token)

    @property
    def llm_enabled(self) -> bool:
        return bool(self.anthropic_api_key)


settings = Settings()

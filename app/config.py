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
    daily_llm_limit: int = 300  # 하루 LLM 호출 상한 (비용 관리). 넘으면 규칙 기반. 0이면 무제한
    chat_per_min: int = 20  # 사용자별 1분 대화 요청 상한. 넘으면 429 + "잠깐 쉬었다가" 안내. 0이면 무제한
    chat_per_day: int = 2000  # 사용자별 하루 대화 요청 상한 (12/9: 200이면 하루 시연·연습에 막힘 — 14시에 429 226번. 비용은 daily_llm_limit이 막음)

    # 네이버 클로바 보이스 Premium (console.ncloud.com) - 서버 음성 합성. 없으면 앱이 기기 TTS 사용
    ncp_clova_id: str = ""
    ncp_clova_secret: str = ""
    tts_engine: str = "auto"  # auto: 클로바 키가 있으면 클로바, 없고 맥이면 맥 내장 목소리 / clova / macos / off
    macos_voice: str = "Yuna"  # 맥 say 목소리 (한국어: Yuna)
    clova_speaker: str = "vyuna"  # vyuna 유나, vara 아라, vgoeun 고은, vdaeseong 대성 등
    # ElevenLabs 음성 합성 (키가 있으면 클로바·맥보다 먼저). 실패·상한 초과·키 만료면 기기 음성으로
    elevenlabs_api_key: str = ""
    eleven_voice_id: str = "aiUUgjHa4mpHf6UenZuf"  # 기본: 미나(차분한 젊은 여성). 바꾸려면 .env ELEVEN_VOICE_ID
    eleven_model: str = "eleven_flash_v2_5"  # 한국어 지원, 가장 빠른 모델
    eleven_format: str = "mp3_22050_32"
    eleven_stt_model: str = "scribe_v2"  # 질문 받아쓰기 (키바야 다음 말)
    daily_stt_calls: int = 800  # 질문 받아쓰기 하루 호출 상한 (0이면 상한 없음)
    kiba_diag_text: bool = False  # 시험 동안만(.env KIBA_DIAG_TEXT=1): 진단 로그에 들은 말 글자를 남김. 기본은 글자 수만
    wake_backup: str = "~/Documents/KIBA-wake"  # 녹음을 저장소 밖에도 한 벌 더 (저장소를 다시 받아도 남게). 비우면 안 함
    wake_rec: bool = True  # 설정 › 호출어 녹음: 사용자가 직접 녹음한 "키바야"를 data/wake/rec에 저장 (학습용). 끄려면 WAKE_REC=false
    daily_tts_chars: int = 20000  # 하루 클로바 합성 글자 상한 (비용 관리). 넘으면 맥 목소리·기기 음성. 0이면 무제한

    # 맥에서 돌리는 Whisper(whisper.cpp server) 받아쓰기 주소. 예: http://127.0.0.1:8178/inference
    # 키바가 말하는 동안(아이폰 받아쓰기가 멈추는 때) 들린 소리에 '키바야'가 있는지 확인하는 데 쓴다. 비우면 꺼짐
    whisper_url: str = ""

    # 팀 AIR 데이터베이스 (Supabase Postgres, 스키마 air). 서버 측 연결 문자열. 읽기 전용으로만 연다
    # 예정 경제 일정 × 내 종목 업종 반응(별점), 기준금리, 이상치 판정을 여기서 읽는다
    air_database_url: str = ""
    # 위 연결 문자열이 없을 때: Supabase REST(PostgREST)로 같은 표를 GET으로만 읽는다. 서버용 secret 키 필요
    supabase_url: str = ""
    supabase_key: str = ""

    # 모의계좌 주문 (기본 꺼짐). 모의투자 서버(KIWOOM_USE_MOCK_SERVER=true)이고 API_TOKEN이 있을 때만 열린다.
    # 주문 화면에서 손으로 누르고 확인 창에서 한 번 더 눌러야 나간다. 음성으로는 주문하지 않는다
    order_enabled: bool = False

    # 앱 → 서버 인증 토큰. 비워두면 인증 없이 열림(로컬 개발용)
    api_token: str = ""
    # 팀원 공유용 보기 전용 토큰. 이 토큰으로는 주문·관리자·설정 저장·녹음 업로드가 막힌다 (비워두면 공유 링크 없음)
    guest_token: str = ""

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
        if eng in ("auto", "eleven", "elevenlabs") and self.elevenlabs_api_key:
            from . import tts as _t
            from . import budget as _b
            left = _b.tts_left()
            # 하루 글자 상한이 거의 찼으면 일레븐을 건너뜀 → /health가 기기 음성으로 알려 앱이 무음 대신 아이폰 목소리로 읽음 (12/9 20:09)
            if not _t.eleven_down() and (left is None or left >= 300):
                return "eleven"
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

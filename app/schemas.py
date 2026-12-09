from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, PlainSerializer

Mode = Literal["easy", "normal", "investor"]  # 설명 방식: 쉬움 / 일반 / 투자자
Tone = Literal["calm", "bright", "urgent"]  # 말투: 차분하게 / 밝게 / 긴급하게
Pitch = Literal["low", "normal", "high"]  # 음정
Slot = Literal["morning", "lunch", "close", "night", "weekend"]
# 초 단위 시각. Swift ISO8601 디코더가 마이크로초를 못 읽는다
Seconds = Annotated[datetime, PlainSerializer(lambda v: v.isoformat(timespec="seconds"), return_type=str)]


# ---------- 시장 데이터 ----------
class Quote(BaseModel):
    code: str
    name: str
    price: float
    change_rate: float  # 전일 대비 등락률(%)
    currency: str = "KRW"  # 미국 종목은 USD


# 보유 종목 한 줄
class Holding(BaseModel):
    code: str
    name: str
    qty: int
    avg_price: float
    price: float
    change_rate: float

    @property
    def value(self) -> float:
        return self.qty * self.price

    @property
    def profit_rate(self) -> float:
        return (self.price / self.avg_price - 1) * 100 if self.avg_price else 0.0


# 뉴스·공시 한 건
class NewsItem(BaseModel):
    code: str
    title: str
    source: Literal["news", "disclosure"]
    url: str = ""
    published: str = ""
    posted_at: str = ""  # 공시 게시 시각 'YYYYMMDDHHMM' (DART 웹 목록). 모르면 빈 값 — 지어내지 않는다
    # 공시 반응 측정 (analysis/disclosure_reaction.py). 측정 안 된 공시·뉴스는 비어 있다
    reaction_type: str = ""  # 잠정실적·공급계약체결·… (데이터팀 event_type)
    reaction_level: str = ""  # strong / weak / none
    typical: float | None = None  # 칸 전형값: 평소 대비 몇 배 움직였나 (1일)
    reaction_basis: str = ""  # cell / no_sector / no_size / unmeasured / table_missing


# 지수 값과 등락률
class IndexQuote(BaseModel):
    name: str
    value: float
    change_rate: float
    as_of: str = ""  # 종가 날짜 (YYYY-MM-DD). FRED는 지수마다 올라오는 날이 다르다


# 경제 일정 한 건
class ScheduleEvent(BaseModel):
    date: str
    title: str
    # 종목 공시 일정(유상증자·주총·IR)일 때만: 공시 유형과 이 일정에 걸린 내 보유 종목 (2026-12-09)
    type_code: str = ""
    codes: list[str] = []
    # 국내 거시 일정의 달력 중요도 별 1~3 (팀 DB calendar_stars). 모르면 None (미국 일정·공시 일정)
    stars: int | None = None
    # 국내 거시 일정 × 내 종목 업종의 과거 반응 (supabase.sector_reactions)
    impacts: list[dict] = []


# ---------- 사용자 설정 ----------
class UserSettings(BaseModel):
    weekday_alarms: list[str] = Field(default_factory=lambda: ["07:00", "12:10", "18:30", "23:00"])
    weekend_alarms: list[str] = Field(default_factory=lambda: ["10:00"])
    watchlist: list[str] = Field(default_factory=lambda: ["373220"])
    mode: Mode = "normal"
    voice: str = "default"  # female / male. default는 여성
    tone: Tone = "calm"
    pitch: Pitch = "normal"
    speech_rate: float = 1.0
    alerts_enabled: bool = True
    alerts_daily_max: int = Field(default=2, ge=0, le=5)  # 하루 알림(푸시) 최대 개수. 넘친 건 다음 브리핑으로. 0이면 제한 없음
    # 화면(air-voice-integration 설정 화면)이 저장하고 다시 읽는 값. 서버는 보관만 한다 (briefing 판에서 가져옴)
    handsfree: bool = True  # 답한 뒤 자동으로 다시 듣기
    wake_word: bool = False  # "키바야" 호출어 대기
    work_quiet: bool = True  # 근무 시간엔 소리 대신 진동·알림만
    work_hours: list[str] = Field(default_factory=lambda: ["09:00", "18:00"])


# ---------- API 응답 ----------
class BriefingItem(BaseModel):
    key: str  # 중복 판단용 고유 키
    kind: str  # summary / impact / anomaly / disclosure / news / overseas / macro / watch / schedule / weekly
    title: str  # 화면(워치·앱)에 띄울 짧은 제목
    speech: str  # TTS로 읽을 문장
    score: float  # 전달 우선순위 (높을수록 먼저)
    data: dict = {}


# 브리핑 응답
class BriefingResponse(BaseModel):
    slot: Slot
    generated_at: Seconds
    mode: Mode
    items: list[BriefingItem]
    script: str  # 처음부터 끝까지 이어 읽을 전체 대본


# 대화 요청
class ChatRequest(BaseModel):
    user_id: str = "demo"
    message: str = Field(max_length=500)  # 아주 긴 문장은 규칙 검사가 오래 걸려 서버가 멈춘다
    session_id: str | None = None


# 대화 응답
class ChatResponse(BaseModel):
    session_id: str
    reply: str
    end_conversation: bool
    tools_used: list[str]


# 음성 합성 요청. 비운 항목은 저장된 사용자 설정을 쓴다
class TTSRequest(BaseModel):
    user_id: str = "demo"
    text: str = Field(max_length=2000)
    voice: Literal["female", "male"] | None = None
    tone: Tone | None = None
    pitch: Pitch | None = None


# 알림 응답
class AlertsResponse(BaseModel):
    generated_at: Seconds
    alerts: list[BriefingItem]

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_serializer

Mode = Literal["easy", "normal", "investor"]  # 설명 방식: 쉬움 / 일반 / 투자자
Slot = Literal["morning", "lunch", "close", "night", "weekend"]


# ---------- 시장 데이터 ----------
class Quote(BaseModel):
    code: str
    name: str
    price: float
    change_rate: float  # 전일 대비 등락률(%)
    currency: str = "KRW"  # 미국 종목은 USD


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


class NewsItem(BaseModel):
    code: str
    title: str
    source: Literal["news", "disclosure"]
    url: str = ""
    published: str = ""
    summary: str = ""  # 뉴스 검색이 주는 본문 앞부분(네이버 description). 한 줄 요약의 근거로만 씀


class IndexQuote(BaseModel):
    name: str
    value: float
    change_rate: float


class ScheduleEvent(BaseModel):
    date: str
    title: str
    related_codes: list[str] = []


# ---------- 사용자 설정 ----------
class UserSettings(BaseModel):
    weekday_alarms: list[str] = Field(default_factory=lambda: ["07:00", "12:10", "18:30", "23:00"])
    weekend_alarms: list[str] = Field(default_factory=lambda: ["10:00"])
    watchlist: list[str] = Field(default_factory=lambda: ["373220"])
    mode: Mode = "normal"
    voice: str = "default"
    speech_rate: float = 1.0
    alerts_enabled: bool = True
    alerts_daily_max: int = Field(default=2, ge=0, le=5)  # 하루 알림(푸시) 최대 개수. 넘친 건 다음 브리핑으로
    handsfree: bool = True  # 답한 뒤 자동으로 다시 듣기
    wake_word: bool = False  # "키바야" 호출어 대기
    work_quiet: bool = True  # 근무 시간엔 소리 대신 진동·알림만
    work_hours: list[str] = Field(default_factory=lambda: ["09:00", "18:00"])
    # 화면 표시 설정(간편모드, Whisper 끊기 등). 주소·기기가 바뀌어도 유지되게 서버에도 둠. 대화 기록은 넣지 않음(기기에만)
    ui: dict[str, str] = Field(default_factory=dict, max_length=20)


# ---------- API 응답 ----------
class BriefingItem(BaseModel):
    key: str  # 중복 판단용 고유 키
    kind: str  # summary / impact / anomaly / disclosure / news / overseas / schedule / weekly
    title: str  # 화면(워치·앱)에 띄울 짧은 제목
    speech: str  # TTS로 읽을 문장
    score: float  # 전달 우선순위 (높을수록 먼저)
    data: dict = {}


class BriefingResponse(BaseModel):
    slot: Slot
    generated_at: datetime
    mode: Mode
    items: list[BriefingItem]
    script: str  # 처음부터 끝까지 이어 읽을 전체 대본

    @field_serializer("generated_at")
    def _seconds(self, v: datetime) -> str:  # Swift ISO8601 디코더가 마이크로초를 못 읽어서 초 단위로 맞춤
        return v.isoformat(timespec="seconds")


class ChatRequest(BaseModel):
    user_id: str = "demo"
    message: str
    session_id: str | None = None
    device: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{4,40}$")  # 기기별 대화 횟수 제한용 (모든 폰이 demo를 같이 써도 따로 셈)
    mode: Literal["easy", "normal", "investor"] | None = None  # 이 질문에만 쓸 설명 방식 (답 아래 '더 쉽게·더 자세히'). 없으면 사용자 설정


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    end_conversation: bool
    tools_used: list[str]
    view: dict | None = None  # 화면용 카드 데이터 (app/view.py). 말로 읽는 reply와 별개
    heard: str | None = None  # 받아쓰기를 보정했으면 보정된 문장 (화면에 "이렇게 알아들었어요"로 표시)


class AlertsResponse(BaseModel):
    generated_at: datetime
    alerts: list[BriefingItem]

    @field_serializer("generated_at")
    def _seconds(self, v: datetime) -> str:  # Swift ISO8601 디코더가 마이크로초를 못 읽어서 초 단위로 맞춤
        return v.isoformat(timespec="seconds")

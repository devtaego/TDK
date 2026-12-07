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


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    end_conversation: bool
    tools_used: list[str]


class AlertsResponse(BaseModel):
    generated_at: datetime
    alerts: list[BriefingItem]

    @field_serializer("generated_at")
    def _seconds(self, v: datetime) -> str:  # Swift ISO8601 디코더가 마이크로초를 못 읽어서 초 단위로 맞춤
        return v.isoformat(timespec="seconds")

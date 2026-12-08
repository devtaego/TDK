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
    posted_at: str = ""  # 공시 게시 시각 'YYYYMMDDHHMM' (DART 웹 목록). 모르면 빈 값 — 지어내지 않는다
    # 공시 반응 측정 (analysis/disclosure_reaction.py). 측정 안 된 공시·뉴스는 비어 있다
    reaction_type: str = ""  # 잠정실적·공급계약체결·… (데이터팀 event_type)
    reaction_level: str = ""  # strong / weak / none (disclosure_reaction.level_of)
    typical: float | None = None  # 칸 전형값: 평소 대비 몇 배 움직였나 (1일)
    reaction_basis: str = ""  # cell / no_sector / no_size / unmeasured / table_missing


class IndexQuote(BaseModel):
    name: str
    value: float
    change_rate: float
    as_of: str | None = None  # 값의 기준일 (FRED 처럼 날짜가 오는 소스만). 키움 실시간은 None
    prev: float | None = None  # 직전 값 (금리 bp 변화 계산용)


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
    heard: str | None = None  # 받아쓰기를 보정했으면 보정된 문장 (화면에 "이렇게 알아들었어요"로 표시)


class AlertsResponse(BaseModel):
    generated_at: datetime
    alerts: list[BriefingItem]

    @field_serializer("generated_at")
    def _seconds(self, v: datetime) -> str:  # Swift ISO8601 디코더가 마이크로초를 못 읽어서 초 단위로 맞춤
        return v.isoformat(timespec="seconds")

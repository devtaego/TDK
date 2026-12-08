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


# ---------- 구조화 브리핑 (/v1/briefing/structured) ----------
# 기존 /v1/briefing 응답(items·script)은 그대로 두고, 화면용 섹션·근거 사실을 따로 내린다.
# 앱은 sections 를 화면에, script 를 TTS 에 쓴다. 문장마다 cite 로 근거 사실 id 가 붙는다.
class BriefingFact(BaseModel):
    id: str  # Q1, F2, D3 ... (접두어: Q 시세 / I 지수·금리·환율 / F 수급 / P 보유 / D 공시 / N 뉴스 / S 일정 / A 이상변동 / R 근거문서)
    kind: str
    subject: str = ""  # 종목코드 또는 지표 이름
    display: str  # 화면에 쓰는 한 줄 (숫자·기준시각·단위 포함)
    speech: str  # TTS 로 읽는 한 줄
    as_of: str | None = None  # ISO 시각 또는 날짜
    provisional: bool = False  # 장중·조회 시점 값이면 true
    stale: bool = False  # 기대한 세션보다 오래된 값
    source: str = ""
    url: str = ""
    links: dict = {}  # 종목코드 → {"impact": "..."} (일정의 과거 반응 별점 등)


class BriefingLine(BaseModel):
    text: str  # 화면 문장
    speech: str  # TTS 문장
    cite: list[str] = []
    kind: Literal["fact", "interpretation", "note"] = "fact"


class HoldingSection(BaseModel):
    code: str
    name: str
    role: Literal["held", "watch"]
    lines: list[BriefingLine]


class StructuredBriefingResponse(BaseModel):
    slot: Slot
    generated_at: datetime
    cutoff_at: datetime  # 이 시각까지 알 수 있었던 것만 썼다
    events_from: datetime  # 공시·뉴스를 이 시각부터 봤다
    mode: Mode
    headline: str  # 푸시 제목
    market: list[BriefingLine]  # ① 시장 전체
    holdings: list[HoldingSection]  # ② 내 종목
    watch: list[BriefingLine]  # 오늘(다음 거래일) 확인할 것
    missing: list[str]  # 넣어야 하는데 못 가져온 것
    facts: list[BriefingFact]
    script: str  # TTS 로 이어 읽을 전체 대본
    generator: Literal["llm", "rules"]
    verification: dict = {}

    @field_serializer("generated_at", "cutoff_at", "events_from")
    def _seconds(self, v: datetime) -> str:  # Swift ISO8601 디코더가 마이크로초를 못 읽어서 초 단위로 맞춤
        return v.isoformat(timespec="seconds")

"""KIWOOM AIR 백엔드 서버.

실행:  uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
문서:  http://localhost:8000/docs  (Swagger에서 바로 호출해볼 수 있음)
"""
import asyncio
import secrets
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import storage, tts
from .briefing import KST, build_alerts, build_briefing, issuer_reaction
from .chat import handle_chat
from .clients.supabase import impacts_for
from .config import settings
from .schemas import AlertsResponse, BriefingResponse, ChatRequest, ChatResponse, Slot, TTSRequest, UserSettings
from .services.market import market


# 서버 시작·종료 때 실행할 준비와 정리
@asynccontextmanager
async def lifespan(_app: FastAPI):
    market.names()  # 종목 이름을 미리 받는다 (약 20초). 첫 질문 때 받으면 그동안 서버가 멈춘다
    yield
    if market.kiwoom:  # 서버 종료 시 HTTP 커넥션 정리
        await market.kiwoom.aclose()


app = FastAPI(title="KIWOOM AIR API", version="0.1.0",
              description="영웅문 내 음성 기반 증권 인터페이스 'AIR'의 백엔드", lifespan=lifespan)


# 저장소(Supabase) 등 외부 서버가 응답하지 않을 때
@app.exception_handler(httpx.HTTPError)
async def upstream_error(_request, _exc):
    return JSONResponse(status_code=503, content={"detail": "잠시 연결이 안 돼요. 조금 뒤에 다시 시도해 주세요."})


# API_TOKEN이 설정돼 있으면 토큰 확인
def auth(authorization: str = Header(default="")):
    """앱 → 서버 인증. API_TOKEN을 설정하면 'Authorization: Bearer <토큰>' 필수."""
    if not settings.api_token:
        return
    token = authorization.removeprefix("Bearer ").strip()
    if not secrets.compare_digest(token.encode(), settings.api_token.encode()):
        raise HTTPException(status_code=401, detail="인증 실패")


# 서버와 데이터 소스 상태 확인
@app.get("/health")
async def health():
    return {
        "status": "ok",
        "time": datetime.now(KST).isoformat(timespec="seconds"),
        "sources": {
            "kiwoom": "real" if settings.kiwoom_enabled else "off",
            "dart": "real" if settings.dart_enabled else "off",
            "krx": "real" if settings.krx_enabled else "off",
            "naver_news": "real" if settings.naver_enabled else "off",
            "fred": "real" if settings.fred_enabled else "off",
            "supabase": "real" if settings.supabase_enabled else "off",
            "elevenlabs": "real" if settings.elevenlabs_api_key else "off",
            "llm": settings.llm_model if settings.llm_enabled else "rule-based",
        },
    }


# 브리핑 API
@app.get("/v1/briefing", response_model=BriefingResponse, dependencies=[Depends(auth)])
async def briefing(
    user_id: str = "demo",
    slot: Slot | None = Query(default=None, description="비우면 현재 시각으로 자동 선택"),
    mark: bool = Query(default=True, description="전달한 뉴스·공시를 '전달 완료'로 기록할지"),
):
    """예약 브리핑. 알람이 울리고 사용자가 받으면 앱이 호출 → script를 TTS로 읽는다."""
    return await build_briefing(user_id, slot, mark)


# 음성 대화 API
@app.post("/v1/chat", response_model=ChatResponse, dependencies=[Depends(auth)])
async def chat(req: ChatRequest):
    """음성 대화 한 턴. 같은 대화는 응답의 session_id를 다음 요청에 넣어 이어간다."""
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="message가 비어 있어요")
    return await handle_chat(req)


# 음성 합성 API
@app.post("/v1/tts", response_class=Response, responses={200: {"content": {"audio/wav": {}}}},
          dependencies=[Depends(auth)])
def speak(req: TTSRequest):
    """문장을 WAV로. 길수록 오래 걸리므로 브리핑은 script 전체보다 items의 speech를 하나씩 보내는 편이 빨리 시작된다."""
    s = storage.or_default(UserSettings(), storage.get_settings, req.user_id)
    try:
        audio = tts.speak(req.text, req.voice or s.voice, req.tone or s.tone, req.pitch or s.pitch, s.speech_rate)
    except ValueError as e:
        raise HTTPException(status_code=400, detail="읽을 글자가 없어요") from e
    except tts.TTSUnavailable as e:
        raise HTTPException(status_code=503, detail="지금은 음성을 만들 수 없어요") from e
    return Response(audio, media_type="audio/wav")


# 알림 API
@app.get("/v1/alerts", response_model=AlertsResponse, dependencies=[Depends(auth)])
async def alerts(user_id: str = "demo", mark: bool = True):
    """중요 변화 알림 (이상 변동 + 중요 공시). 앱이 주기적으로 호출하거나 서버 스케줄러가 푸시."""
    return AlertsResponse(generated_at=datetime.now(KST), alerts=await build_alerts(user_id, mark))


# 종목별 사건 영향 API
@app.get("/v1/impacts/{code}", dependencies=[Depends(auth)])
async def impacts(code: str):
    """종목별 사건 영향 별점 (Supabase 읽기 전용). 업종 기반 사전 분포라 종목 고유 예측이 아니다."""
    return {"code": code, "impacts": await impacts_for(code)}


# 보유 종목 API
@app.get("/v1/portfolio", dependencies=[Depends(auth)])
async def portfolio():
    """영웅문 AIR 화면용 보유 종목 목록."""
    hs = await market.holdings()
    return {
        "holdings": [
            {**h.model_dump(), "value": round(h.value), "profit_rate": round(h.profit_rate, 2)} for h in hs
        ],
    }


# 이번 주 일정 API
@app.get("/v1/schedule", dependencies=[Depends(auth)])
async def schedule(user_id: str = "demo"):
    """키바 화면 '이번 주 일정' 카드용, 7일 안 (briefing 브랜치에서 인수인계, 2026-12-09).
    내 종목 공시 일정은 별 대신 반응도: imp 는 null, react = {level, times, text}
    (그 공시 유형이 평소보다 몇 배 움직였나. 주총·IR 은 아직 재지 않아 '반응 측정 전').
    국내 거시 일정은 별(imp) = 팀 DB 달력 중요도(calendar_stars 1~3). 달력 별이 없는 미국 일정은 연준 3, 나머지 2."""
    user = await asyncio.to_thread(storage.or_default, UserSettings(), storage.get_settings, user_id)
    codes = list(dict.fromkeys([h.code for h in await market.holdings()] + user.watchlist))  # 보유·관심 종목 공시 일정
    evs = await market.schedule(codes=codes)
    mine = sorted({c for ev in evs for c in ev.codes})
    table = await market.disclosure_table(mine) if mine else None
    out = []
    for ev in evs:
        if ev.codes:
            out.append({"n": ev.title, "t": ev.date, "imp": None, "kind": "disclosure", "codes": ev.codes,
                        "react": issuer_reaction(ev, table)})
        else:
            imp = ev.stars or (3 if "연준" in ev.title else 2)
            out.append({"n": ev.title, "t": ev.date, "imp": imp, "kind": "macro"})
    return {"events": out[:6]}


# 사용자 설정 조회 API
@app.get("/v1/users/{user_id}/settings", response_model=UserSettings, dependencies=[Depends(auth)])
def get_settings(user_id: str):
    return storage.get_settings(user_id)


# 사용자 설정 저장 API
@app.put("/v1/users/{user_id}/settings", response_model=UserSettings, dependencies=[Depends(auth)])
def put_settings(user_id: str, body: UserSettings):
    """보내지 않은 항목은 기본값으로 바뀌므로 전체 설정을 보낸다. 알람 시간, 관심 종목, 설명 방식, 목소리·말투·음정·속도, 알림 수신 여부 저장."""
    return storage.save_settings(user_id, body)


# 전달 기록 초기화 API
@app.post("/v1/users/{user_id}/reset-delivered", dependencies=[Depends(auth)])
def reset_delivered(user_id: str):
    """시연용: '이미 전달한 정보' 기록 초기화."""
    storage.reset_delivered(user_id)
    return {"ok": True}


# 마스코트 그림 파일
app.mount("/mascot", StaticFiles(directory=Path(__file__).resolve().parent.parent / "mascot"), name="mascot")

"""키바(키움 음성 투자 비서, 기획명 KIWOOM AIR) 백엔드 서버.

실행:  uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
문서:  http://localhost:8000/docs  (Swagger에서 바로 호출해볼 수 있음)
"""
import asyncio
import json
import secrets
from contextlib import asynccontextmanager
from datetime import datetime

from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from fastapi.staticfiles import StaticFiles

from . import storage
from .briefing import KST, build_alerts, build_briefing
from .config import settings
from .schemas import (AlertsResponse, BriefingResponse, Slot,
                      UserSettings)
from .services.market import market

@asynccontextmanager
async def lifespan(_app: FastAPI):
    from .services.market import warm_up
    warm = asyncio.create_task(asyncio.to_thread(warm_up))  # 종목 목록 미리 받기 (첫 질문 20초 → 바로)

    async def _warm_quotes():  # 잔고를 한 번 받아 두면 보유 종목 이름·시세가 바로 잡힘 (첫 시세 질문 4~6초 → 즉시)
        try:
            await market.holdings()
        except Exception:
            pass
    wq = asyncio.create_task(_warm_quotes())
    yield
    warm.cancel()
    wq.cancel()
    if market.kiwoom:  # 서버 종료 시 HTTP 커넥션 정리
        await market.kiwoom.aclose()


app = FastAPI(title="키바 API", version="0.1.0",
              description="영웅문 내 음성 투자 비서 '키바'의 백엔드", lifespan=lifespan)


def auth(authorization: str = Header(default="")):
    """앱 → 서버 인증. API_TOKEN을 설정하면 'Authorization: Bearer <토큰>' 필수."""
    if not settings.api_token:
        return
    token = authorization.removeprefix("Bearer ").strip()
    if not secrets.compare_digest(token, settings.api_token):
        raise HTTPException(status_code=401, detail="인증 실패")


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "time": datetime.now(KST).isoformat(timespec="seconds"),
        "sources": {
            "kiwoom": "real" if settings.kiwoom_enabled else "off",
            "dart": "real" if settings.dart_enabled else "off",
            "naver_news": "real" if settings.naver_enabled else "off",
            "llm": settings.llm_model if settings.llm_enabled else "rule-based",
            "supabase": "real" if settings.supabase_read_enabled else "off",
            "order": "mock" if settings.order_ready else "off",
        },
    }


@app.get("/v1/briefing", response_model=BriefingResponse, dependencies=[Depends(auth)])
async def briefing(
    user_id: str = "demo",
    slot: Slot | None = Query(default=None, description="비우면 현재 시각으로 자동 선택"),
    mark: bool = Query(default=True, description="전달한 뉴스·공시를 '전달 완료'로 기록할지"),
):
    """예약 브리핑. 알람이 울리고 사용자가 받으면 앱이 호출 → script를 TTS로 읽는다."""
    return await build_briefing(user_id, slot, mark)








@app.get("/v1/alerts", response_model=AlertsResponse, dependencies=[Depends(auth)])
async def alerts(user_id: str = "demo", mark: bool = True):
    """중요 변화 알림 (이상 변동 + 중요 공시). 앱이 주기적으로 호출하거나 서버 스케줄러가 푸시."""
    return AlertsResponse(generated_at=datetime.now(KST), alerts=await build_alerts(user_id, mark))


@app.get("/v1/portfolio", dependencies=[Depends(auth)])
async def portfolio():
    """영웅문 키바 화면용 보유 종목 목록."""
    hs = await market.holdings()
    return {
        "holdings": [
            {**h.model_dump(), "value": round(h.value), "profit_rate": round(h.profit_rate, 2)} for h in hs
        ],
    }


@app.get("/v1/schedule", dependencies=[Depends(auth)])
async def schedule():
    """키바 화면 '이번 주 중요 일정' 카드용. 국내(팀 DB, 달력 중요도) + 미국 일정, 7일 안."""
    from datetime import date as _date
    from .analysis.event_impact import spoken_date
    hs = await market.holdings()
    kr, us = await asyncio.gather(market.kr_schedule([h.code for h in hs]), market.schedule())
    out = []
    for e in kr:
        if (e["date"] - _date.today()).days > 7:
            continue
        # 중요도 = 달력 중요도 (family 단위 1~3). 반응 배율로 만든 별점은 쓰지 않는다 (마이그레이션 23)
        out.append({"n": e["title"], "t": spoken_date(e["date"]), "imp": e.get("calendar_stars") or 1})
    for e in us:
        out.append({"n": e.title, "t": e.date, "imp": 3 if "연준" in e.title else 2})
    return {"events": out[:6]}


class OrderReq(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")
    side: str = Field(pattern="^(buy|sell)$")
    qty: int = Field(ge=1, le=10000)
    price: float | None = Field(default=None, gt=0)  # 없으면 시장가


class CancelReq(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")
    ord_no: str = Field(pattern=r"^\d{1,10}$")


def _order_guard():
    if not settings.order_ready:
        raise HTTPException(status_code=403, detail="모의계좌 주문이 꺼져 있어요 (모의투자 서버 + ORDER_ENABLED + API_TOKEN 필요)")


@app.get("/v1/orderbook/{code}", dependencies=[Depends(auth)])
async def orderbook(code: str):
    if not (market.kiwoom and code.isdigit() and len(code) == 6):
        raise HTTPException(status_code=404, detail="호가를 가져올 수 없어요")
    try:
        return await market.kiwoom.orderbook(code)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"호가 조회 실패: {e}")


@app.get("/v1/chart/{code}", dependencies=[Depends(auth)])
async def chart(code: str):
    """답변 화면 [차트 보기]: 최근 20거래일 종가 (오래된 것 → 최근). 10분 캐시라 눌러도 키움을 매번 부르지 않는다."""
    if not (code.isdigit() and len(code) == 6):
        raise HTTPException(status_code=404, detail="차트를 가져올 수 없어요")
    return {"code": code, "closes": await market.history(code, 20)}


@app.post("/v1/order", dependencies=[Depends(auth)])
async def order(req: OrderReq):
    """모의계좌 현금 주문. 주문 화면의 확인 창에서만 부른다 (음성 대화는 이 경로를 쓰지 않는다)."""
    _order_guard()
    try:
        r = await market.kiwoom.place_order(req.side, req.code, req.qty, req.price)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    market.cache.drop("holdings")  # 잔고를 다시 받게
    return r


@app.post("/v1/order/cancel", dependencies=[Depends(auth)])
async def order_cancel(req: CancelReq):
    _order_guard()
    try:
        r = await market.kiwoom.cancel_order(req.code, req.ord_no)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    market.cache.drop("holdings")
    return r




@app.get("/v1/users/{user_id}/settings", response_model=UserSettings, dependencies=[Depends(auth)])
async def get_settings(user_id: str):
    return storage.get_settings(user_id)


@app.put("/v1/users/{user_id}/settings", response_model=UserSettings, dependencies=[Depends(auth)])
async def put_settings(user_id: str, body: UserSettings):
    """알람 시간, 관심 종목, 설명 방식, 목소리·속도, 알림 수신 여부 저장."""
    return storage.save_settings(user_id, body)


@app.post("/v1/users/{user_id}/reset-delivered", dependencies=[Depends(auth)])
async def reset_delivered(user_id: str):
    """시연용: '이미 전달한 정보' 기록 초기화."""
    storage.reset_delivered(user_id)
    return {"ok": True}


# 마스코트(mascot/)만 같은 서버에서 서빙한다. 화면(web/)은 이 저장소에서 빼서
# air-voice-integration 브랜치가 들고 있다 (2026-12-08 결정).
ROOT = Path(__file__).resolve().parent.parent


app.mount("/mascot", StaticFiles(directory=ROOT / "mascot"), name="mascot")

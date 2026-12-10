"""키바(키움 음성 투자 비서, 기획명 KIWOOM AIR) 백엔드 서버.

실행:  uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
문서:  http://localhost:8000/docs  (Swagger에서 바로 호출해볼 수 있음)
"""
import asyncio
import os
import time
import json
import secrets
from contextlib import asynccontextmanager
from datetime import datetime

from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

import logging as _logging
import time as _time
import re as _re

# 로그에 API 키가 남지 않게: 외부 호출 주소의 키 값(api_key=…, crtfc_key=… 등)은 가림 (팀 backend 브랜치의 키 노출 수정과 같은 목적)
_KEY_RE = _re.compile(r"((?:api_?key|crtfc_key|servicekey|appkey|secretkey|client_secret|token)=)[^&\s'\"]+", _re.I)
_old_factory = _logging.getLogRecordFactory()


def _redact_factory(*a, **kw):
    rec = _old_factory(*a, **kw)
    try:
        # 포맷 문자열과 인자를 따로 가린다. uvicorn 접근 로그는 args 튜플 모양을 그대로 쓰므로 args를 없애면 포맷 에러가 난다.
        if isinstance(rec.msg, str) and _KEY_RE.search(rec.msg):
            rec.msg = _KEY_RE.sub(r"\1***", rec.msg)
        if isinstance(rec.args, tuple) and any(isinstance(x, str) and _KEY_RE.search(x) for x in rec.args):
            rec.args = tuple(_KEY_RE.sub(r"\1***", x) if isinstance(x, str) else x for x in rec.args)
    except Exception:
        pass
    return rec


_logging.setLogRecordFactory(_redact_factory)
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from . import storage
from .briefing import KST, build_alerts, build_briefing
from .chat import handle_chat
from .config import settings
from .speech import tone
from .schemas import AlertsResponse, BriefingResponse, ChatRequest, ChatResponse, Slot, UserSettings
from .services.market import market, is_us as market_is_us, is_kr as _is_kr
from . import order_intent
from .services.realtime import realtime
from .analysis import alert_budget
from . import tts
from . import stt_whisper
from . import budget

@asynccontextmanager
async def lifespan(_app: FastAPI):
    from .services.market import warm_up
    warm = asyncio.create_task(asyncio.to_thread(warm_up))  # 종목 목록 미리 받기 (첫 질문 20초 → 바로)
    from .spk import SPK
    spk_task = asyncio.create_task(SPK.start())  # 내 목소리에만 반응: 화자 확인 작업자 (설치 안 됐으면 조용히 꺼짐)

    async def _warm_quotes():  # 잔고를 한 번 받아 두면 보유 종목 이름·시세가 바로 잡힘 (첫 시세 질문 4~6초 → 즉시)
        n = 0
        while market.kiwoom:  # 이후 2분마다 다시 받아 둬서, 앱을 처음 열 때 평가금액·오늘 한눈에가 기다림 없이 뜸
            try:
                await market.holdings()
                await market.market_glance()
                if n == 0:  # 키움 종목 마스터(우선주·ETF 포함, 상장 중인 것만)로 종목 목록 교체
                    from .services.market import load_kiwoom_master
                    k = await load_kiwoom_master(market.kiwoom)
                    _logging.getLogger(__name__).info("키움 종목 마스터 %d개", k)
                if n == 0:  # 영어로 받아쓴 종목명용 영문 목록을 미리 (처음 물을 때 3초 멈추지 않게)
                    await asyncio.to_thread(market._resolve_eng, "warmup")
                if n % 2 == 0:  # 브리핑 탭 미리 보기: 네 시간대 모두 (탭을 바꿔도 바로 뜸)
                    if n == 0:
                        await asyncio.sleep(15)  # 켜자마자 키움 대기열이 몰리지 않게 잔고·시장 다음에 조금 쉬었다가
                    for sl in ("morning", "lunch", "close", "night"):
                        await _preview("demo", sl)
                        await asyncio.sleep(2)
            except Exception:
                pass
            n += 1
            await asyncio.sleep(120)
    async def _warm_prices():  # 보유 종목 시세를 25초마다 미리 받아 둠 (시세 질문이 바로 답하게)
        await asyncio.sleep(45)  # 첫 잔고·브리핑 미리 받기가 끝난 뒤 시작 (재시작 직후 대기 초과 방지)
        while market.kiwoom:
            try:
                hs = await market.holdings(stale_ok=600)
                await market.prefetch_quotes([h.code for h in hs][:12])
            except Exception:
                pass
            # 국내 시세가 멈춘 시간(평일 20시~8시, 주말)엔 5분마다만: 밤엔 미국 시세 요청이 키움 대기열에서 밀리지 않게
            n = datetime.now(KST)
            await asyncio.sleep(25 if n.weekday() < 5 and 8 <= n.hour < 20 else 300)
    wq = asyncio.create_task(_warm_quotes())
    wp = asyncio.create_task(_warm_prices())
    yield
    spk_task.cancel()
    await SPK.stop()
    warm.cancel()
    wq.cancel()
    wp.cancel()
    if market.kiwoom:  # 서버 종료 시 HTTP 커넥션 정리
        await market.kiwoom.aclose()


app = FastAPI(title="키바 API", version="0.1.0",
              description="영웅문 내 음성 투자 비서 '키바'의 백엔드", lifespan=lifespan)


# 보기 전용(팀원 공유) 토큰으로 막는 요청: 주문·주문 비밀번호·관리자·설정 저장·전달 기록 초기화·호출어 녹음·진단 로그
_GUEST_BLOCK = _re.compile(r"^/v1/(order|admin|wake/sample|diag)|^/v1/users/[^/]+/(settings|reset-delivered)$")


def is_guest(token: str) -> bool:
    return bool(settings.guest_token) and secrets.compare_digest(token, settings.guest_token)


def auth(request: Request, authorization: str = Header(default="")):
    """앱 → 서버 인증. API_TOKEN을 설정하면 'Authorization: Bearer <토큰>' 필수. GUEST_TOKEN은 보기 전용."""
    if not settings.api_token:
        return
    token = authorization.removeprefix("Bearer ").strip()
    if is_guest(token):
        if request.method != "GET" and _GUEST_BLOCK.search(request.url.path):
            raise HTTPException(status_code=403, detail="보기 전용 링크에서는 주문과 설정 변경을 할 수 없어요")
        return
    if not secrets.compare_digest(token, settings.api_token):
        raise HTTPException(status_code=401, detail="인증 실패")


_UI = {"m": 0.0, "v": ""}


def ui_version() -> str:
    """화면 파일(web/voice/index.html) 버전: 바뀌면 앱이 쉬는 때 새로 불러온다."""
    import hashlib
    f = ROOT / "web" / "voice" / "index.html"
    try:
        m = f.stat().st_mtime
        if m != _UI["m"]:
            _UI.update(m=m, v=hashlib.sha1(f.read_bytes()).hexdigest()[:10])
    except OSError:
        pass
    return _UI["v"]


@app.middleware("http")
async def _no_cache_ui(request: Request, call_next):
    """화면 HTML·sw.js는 매번 서버에 확인 (아이폰 웹뷰가 예전 화면을 붙잡지 않게)."""
    t0 = _time.monotonic()
    resp = await call_next(request)
    path = request.url.path
    ms = int((_time.monotonic() - t0) * 1000)
    if ms >= 800 and path.startswith("/v1/") and path not in ("/v1/stream", "/v1/chat", "/v1/tts", "/v1/stt/ask"):  # 느린 화면 요청 찾기 (12/10 '너무 느려')
        _logging.getLogger("kiba.timing").warning("slow %s %dms", path, ms)
    if path.startswith("/app/") and (path.endswith("/") or path.endswith(".html") or path.endswith("sw.js")):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


def _wake_thr() -> dict | None:
    """모델마다 확률 눈금이 달라서, 모델 옆 KibaWake.json {"idle": 0.5, "talk": 0.7}의 기준값을 웹에 알려 줌 (없으면 웹 기본값). solo: 이 값 이상 두 창이면 받아쓰기 확인 없이 깸(발표자 목소리 모델용)."""
    try:
        j = json.loads((WAKE_DIR / "KibaWake.json").read_text(encoding="utf-8"))
        return {k: float(j[k]) for k in ("idle", "talk", "solo", "mid", "pairHi", "pairLo") if k in j and 0.05 <= float(j[k]) <= 0.99} or None
    except Exception:
        return None


def _spk_brief() -> dict | None:
    """내 목소리에만 반응: 웹이 깨기 전 확인을 할지 (작업자 준비 + 등록 완료일 때만 ready)."""
    try:
        from .spk import SPK, conf
        return {"on": conf()["on"], "ready": SPK.state == "ready" and SPK.owner is not None, "worker": SPK.state}
    except Exception:
        return None


def _diag_text() -> bool:
    return os.getenv("KIBA_DIAG_TEXT") == "1" or settings.kiba_diag_text


def _factcheck_stats() -> dict:
    from .factcheck import STATS
    return dict(STATS)


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "ui": ui_version(),
        "wake_model": (WAKE_DIR / "KibaWake.mlmodel").is_file(),
        "wake_thr": _wake_thr(),
        "spk": _spk_brief(),
        "diag_text": _diag_text(),
        "disk_free_gb": round(__import__("shutil").disk_usage(str(WAKE_DIR.parent if WAKE_DIR.parent.exists() else ".")).free / 1e9, 1),  # 12/9 맥 저장 공간이 꽉 차 호출어 모델·로그가 멈춘 일
        "factcheck": _factcheck_stats(),  # 오너가 동의한 시험 동안만: 앱 진단 로그에 들은 말 글자를 남김
        "time": datetime.now(KST).isoformat(timespec="seconds"),
        # 오늘 남은 서버 음성 글자·LLM 호출 (시연 전 리허설 때 설정 › 관리자에서 확인, 12/10). 숫자만
        "budget": {"tts_left": budget.tts_left(), "tts_limit": settings.daily_tts_chars or None,
                   "llm_left": (max(0, settings.daily_llm_limit - budget._today()["llm"]) if settings.daily_llm_limit else None)},
        "sources": {
            "kiwoom": "real" if settings.kiwoom_enabled else "off",
            "dart": "real" if settings.dart_enabled else "off",
            "naver_news": "real" if settings.naver_enabled else "off",
            "llm": settings.llm_model if settings.llm_enabled else "rule-based",
            "tts": {"eleven": "eleven", "clova": f"clova:{settings.clova_speaker}", "macos": f"macos:{settings.macos_voice}"}.get(settings.tts_kind, "device"),
            "air_db": "real" if settings.air_db_enabled else "off",
            "realtime": realtime.status if settings.kiwoom_enabled else "off",
            "order": "mock" if settings.order_ready else "off",
            "stt": "whisper" if settings.whisper_url else "off",
            "stt_ask": "eleven" if settings.elevenlabs_api_key else "off",
        },
    }


@app.get("/v1/briefing", response_model=BriefingResponse, dependencies=[Depends(auth)])
async def briefing(
    user_id: str = "demo",
    slot: Slot | None = Query(default=None, description="비우면 현재 시각으로 자동 선택"),
    mark: bool = Query(default=True, description="전달한 뉴스·공시를 '전달 완료'로 기록할지"),
):
    """예약 브리핑. 알람이 울리고 사용자가 받으면 앱이 호출 → script를 TTS로 읽는다."""
    if not mark:  # 브리핑 탭 미리 보기: 10분 안에 만든 게 있으면 바로 주고 뒤에서 새로 만듦 (첫 진입 3~4초 → 즉시)
        return await _preview(user_id, slot)
    return await build_briefing(user_id, slot, mark)


_PV: dict = {}  # (user, slot, mode) -> (만든 시각, 응답, 만드는 중인 task)


async def _preview(user_id: str, slot):
    from .briefing import auto_slot
    sl = slot or auto_slot()
    key = (user_id, sl, storage.get_settings(user_id).mode)
    at, res, task = _PV.get(key, (0.0, None, None))
    age = time.monotonic() - at

    async def make():
        r = await build_briefing(user_id, sl, False)
        _PV[key] = (time.monotonic(), r, None)
        return r
    if res is not None and age < 300:  # 5분 안에 만든 게 있으면 바로 (뒤에서 새로 만듦). 30분이던 것: 브리핑 등락률이 대화·종목 카드와 달라 보였음 (12/10)
        if age > 60 and not (task and not task.done()):
            _PV[key] = (at, res, asyncio.create_task(make()))
        return res
    if task and not task.done():
        return await task
    return await make()


CHAT_TIMEOUT = 12.0  # 초. 휴대폰은 15초에 끊으므로 그 전에 답


@app.post("/v1/chat", response_model=ChatResponse, dependencies=[Depends(auth)])
async def chat(req: ChatRequest):
    """음성 대화 한 턴. 같은 대화는 응답의 session_id를 다음 요청에 넣어 이어간다."""
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="message가 비어 있어요")
    if not budget.take_chat(f"{req.user_id}:{req.device or '-'}"):
        _logging.getLogger("kiba.timing").warning("chat 429 limit")
        raise HTTPException(status_code=429, detail="질문이 너무 많이 몰렸어요. 잠깐 쉬었다가 다시 물어봐 주세요.")
    import time as _time
    t0 = _time.monotonic()
    try:  # 키움이 밀려도 대화가 무한히 기다리지 않게: 상한을 넘으면 짧게 사과하고 다음 질문을 받음
        r = await asyncio.wait_for(handle_chat(req), CHAT_TIMEOUT)
        _logging.getLogger("kiba.timing").warning("chat %dms tools=%s", int((_time.monotonic() - t0) * 1000), ",".join(r.tools_used or [])[:80])  # 응답 지연 분석용 (문장은 남기지 않음)
        return r
    except asyncio.TimeoutError:
        _logging.getLogger("kiba").warning("chat timeout")
        return ChatResponse(session_id=req.session_id or secrets.token_hex(8), reply="지금 시세를 불러오는 게 늦어지고 있어요. 잠시 뒤에 다시 물어봐 주세요.",
                            end_conversation=False, tools_used=[])


class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    rate: float = Field(default=1.0, ge=0.5, le=2.0)
    speaker: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_]{2,40}$")  # 클로바 화자 이름 또는 ElevenLabs 목소리 ID


@app.get("/v1/tts/voices", dependencies=[Depends(auth)])
async def tts_voices():
    """설정 화면 목소리 고르기용: ElevenLabs 계정의 목소리 목록 (한국어 먼저). ElevenLabs가 아니면 빈 목록."""
    if settings.tts_kind != "eleven":
        return {"engine": settings.tts_kind or "device", "voices": [], "default": ""}
    try:
        vs = await tts.eleven_voices()
    except Exception:
        vs = []
    return {"engine": "eleven", "voices": vs, "default": settings.eleven_voice_id or tts.ELEVEN_DEFAULT}


@app.post("/v1/tts", dependencies=[Depends(auth)], responses={200: {"content": {"audio/mpeg": {}, "audio/mp4": {}}}})
async def speak(body: TTSRequest):
    """문장을 클로바 mp3(또는 맥 내장 목소리 m4a)로. 엔진이 없거나 실패하면 503 → 앱은 기기 TTS로 읽는다."""
    if not settings.tts_enabled:
        raise HTTPException(status_code=503, detail="서버 음성 합성이 꺼져 있어요 (클로바 키 없음, 맥 아님)")
    import time as _time
    t0 = _time.monotonic()
    try:
        audio = await tts.synthesize(body.text, body.rate, body.speaker)
        _logging.getLogger("kiba.timing").warning("tts %dms %dch", int((_time.monotonic() - t0) * 1000), len(body.text))
    except Exception as e:
        _logging.getLogger("kiba.timing").warning("tts fail %dms %s", int((_time.monotonic() - t0) * 1000), type(e).__name__)
        # 503은 '서버 음성 없음'(앱이 이번 실행 동안 기기 음성으로 고정), 일시 실패는 502로 이번 문장만 기기 음성
        raise HTTPException(status_code=503 if isinstance(e, tts.BudgetOut) or not settings.tts_enabled else 502, detail="음성 합성에 실패했어요")
    return Response(content=audio, media_type=tts.media_type(), headers={"Cache-Control": "private, max-age=86400"})


class DiagReq(BaseModel):
    m: str = Field(max_length=200)
    d: str = Field(default="", max_length=24, pattern=r"^[A-Za-z0-9 ._-]*$")  # 기기 구분 (앱 판·짧은 기기 id). 아이폰 두 대 로그가 섞여서 (12/10)


@app.post("/v1/diag", dependencies=[Depends(auth)], include_in_schema=False)
async def diag(req: DiagReq):
    """아이폰 앱 진단 한 줄 (마이크·받아쓰기 상태). 소리나 대화 내용은 받지 않는다."""
    import logging
    m = req.m
    if not _diag_text():  # 들은 말은 기본으로 남기지 않음: 한글·숫자 덩어리는 글자 수로만
        import re
        k = re.match(r"(ns final |ns order |ns barge |wd text |ns (?!state |err |eleven |mode |log |wake ))", m)
        if re.search(r"\[\d+자\]", m):  # 앱이 이미 글자 수로 가린 줄은 그대로 (뒤의 [srv c=.. ms] 수치 유지)
            m = re.sub(r"\((후보|알아들은)[^)]*\)", "", m)
        else:
            m = k.group(1) + f"[{len(''.join(m[k.end():].split()))}자]" if k else re.sub(r"[가-힣][가-힣0-9\s,.?!]*", lambda x: "[" + str(len("".join(x.group().split()))) + "자]", m)
    import datetime as _dt
    logging.getLogger("kiba.diag").warning("app %s: %s%s", _dt.datetime.now().strftime("%H:%M:%S.%f")[:-3], m, f" {{{req.d}}}" if req.d else "")
    return {"ok": True}


@app.post("/v1/stt", dependencies=[Depends(auth)])
async def stt(request: Request):
    """짧은 음성(16kHz 모노 WAV, 최대 약 1MB)을 맥 Whisper로 받아 적어 돌려준다. 키바가 말하는 중 '키바야' 확인용.
    소리는 저장하지 않는다. Whisper가 없거나 실패하면 503."""
    if not settings.whisper_url:
        raise HTTPException(status_code=503, detail="Whisper가 꺼져 있어요")
    body = await request.body()
    if not body or len(body) > 1_200_000 or body[:4] != b"RIFF":
        raise HTTPException(status_code=400, detail="16kHz WAV만 받아요")
    _diag_wav(body)
    from .services import market as _mk
    names = " ".join(sorted(_mk._held_names)[:8])  # 마지막으로 받은 보유 종목 이름 (새로 부르지 않아 늘 빠름)
    try:
        text = stt_whisper.drop_prompt_echo(await stt_whisper.transcribe(body, prompt=("키바야. " + names).strip()), names)
    except Exception:
        raise HTTPException(status_code=503, detail="받아쓰기에 실패했어요")
    return {"text": text}


@app.post("/v1/stt/ask", dependencies=[Depends(auth)])
async def stt_ask(request: Request):
    """질문 받아쓰기: '키바야' 다음 질문 소리(16kHz 모노 WAV, 최대 약 15초)를 일레븐랩스로 받아 적는다.
    쿼리 w=힌트 단어(여러 번). 소리는 저장하지 않는다. 키가 없거나 실패하면 503 → 앱은 아이폰 인식 결과를 쓴다."""
    from . import stt_eleven
    if not stt_eleven.ready():
        raise HTTPException(status_code=503, detail="질문 받아쓰기가 꺼져 있어요")
    try:
        body = await request.body()
    except Exception:  # 앱이 올리다 끊은 경우 (화면 전환 등): 조용히 끝냄
        raise HTTPException(status_code=499, detail="끊김")
    if not body or len(body) > 520_000 or body[:4] != b"RIFF":
        raise HTTPException(status_code=400, detail="16kHz WAV만 받아요")
    from .services import market as _mk
    words = [w for w in request.query_params.getlist("w")][:100]
    apple = [a for a in request.query_params.getlist("a")][:4]  # 아이폰 인식 후보 (종목 사전으로 함께 비교)
    # 두 단계 힌트: 아이폰 후보에서 짐작한 종목 이름을 일레븐랩스 힌트 맨 앞에 넣음 (보유 종목이 아니어도 그 종목을 잘 받아 적게)
    from .chat import pick_text
    guess = []
    for a in apple:
        _, c = pick_text(a)
        if c and _mk.market.name_of(c) not in guess:
            guess.append(_mk.market.name_of(c))
    terms = stt_eleven.keyterms(guess + words, sorted(_mk._held_names)[:30])
    import time as _time
    t0 = _time.monotonic()
    try:
        text = await stt_eleven.transcribe(body, terms)
    except Exception as e:
        _logging.getLogger("kiba.timing").warning("stt fail %dms %s", int((_time.monotonic() - t0) * 1000), type(e).__name__)
        raise HTTPException(status_code=503, detail="받아쓰기에 실패했어요")
    if not text:
        _logging.getLogger("kiba.timing").warning("stt empty %dms %dB", int((_time.monotonic() - t0) * 1000), len(body))
        raise HTTPException(status_code=503, detail="받아쓰기 결과가 없어요")
    _logging.getLogger("kiba.timing").warning("stt %dms %dB", int((_time.monotonic() - t0) * 1000), len(body))
    pick, src = text, "eleven"
    if apple:
        from .stt_pick import choose
        pick, src = choose(text, apple)
    return {"text": pick, "eleven": text, "src": src, "ms": int((_time.monotonic() - t0) * 1000)}


@app.get("/v1/stt/lm", dependencies=[Depends(auth)])
async def stt_lm():
    """아이폰 기기 안 받아쓰기에 붙일 '키바 전용 언어 모델' 학습 문장 (iOS 17+). 앱이 version이 바뀔 때만 다시 만든다."""
    from .stt_lm import payload
    return await asyncio.to_thread(payload)


@app.get("/v1/admin/asr/sentences", dependencies=[Depends(auth)])
async def asr_sentences():
    from .asr_eval import SENTENCES
    return {"sentences": SENTENCES}


@app.post("/v1/admin/asr", dependencies=[Depends(auth)])
async def asr_record(row: dict):
    """음성 인식 측정 한 문장: 읽은 문장(ref)과 받아쓴 결과들. 소리는 받지 않는다."""
    from . import asr_eval
    asr_eval.record(row)
    return {"ok": True}


@app.get("/v1/admin/asr/summary", dependencies=[Depends(auth)])
async def asr_summary(run: str | None = None):
    from . import asr_eval
    return asr_eval.summary(run)


WAKE_DIR = Path(__file__).resolve().parent.parent / "data" / "wake"
WAKE_LABELS = ("kibaya", "other", "background", "owner")  # owner: 내 목소리 등록용 (내 목소리에만 반응, app/spk.py)


@app.get("/v1/wake/model", dependencies=[Depends(auth)])
async def wake_model():
    """'키바야' 전용 호출어 모델(Create ML 소리 분류, tools/wake/train.swift로 맥에서 학습). 앱이 켜질 때 받아 기기 안에서 돌린다.
    아직 학습 전이면 404 → 앱은 지금의 받아쓰기 방식으로만 '키바야'를 찾는다."""
    f = WAKE_DIR / "KibaWake.mlmodel"
    if not f.is_file():
        raise HTTPException(status_code=404, detail="호출어 모델이 아직 없어요")
    return FileResponse(f, media_type="application/octet-stream",
                        headers={"X-Wake-Ver": str(int(f.stat().st_mtime)), "Cache-Control": "no-cache"})


_EL_QUOTA: dict = {"t": 0.0, "v": None}


async def _eleven_quota() -> dict | None:
    """일레븐랩스 이번 달 사용량 (1분 캐시). 키는 서버 안에서만 씀."""
    import time
    if not settings.elevenlabs_api_key:
        return None
    if time.time() - _EL_QUOTA["t"] < 60:
        return _EL_QUOTA["v"]
    try:
        import httpx
        async with httpx.AsyncClient(timeout=8) as c:
            r = await c.get("https://api.elevenlabs.io/v1/user/subscription", headers={"xi-api-key": settings.elevenlabs_api_key})
        j = r.json() if r.status_code == 200 else {}
        v = {"used": j.get("character_count"), "limit": j.get("character_limit")} if j else None
    except Exception:
        v = None
    _EL_QUOTA.update(t=time.time(), v=v)
    return v


@app.get("/v1/wake/loop", dependencies=[Depends(auth)])
async def wake_loop():
    """호출어 자동 개선 루프(tools/wake/kws/auto_loop.py)의 진행 상태: /app/wake-lab/ 실시간 화면용. 사람 목소리·키는 없음."""
    auto = WAKE_DIR / "auto"
    try:
        prog = json.loads((auto / "progress.json").read_text(encoding="utf-8"))
    except Exception:
        prog = {"stage": "none"}
    try:
        tail = (auto / "loop.log").read_text(encoding="utf-8").splitlines()[-30:]
    except Exception:
        tail = []
    d = WAKE_DIR / "cache" / "design"
    model = WAKE_DIR / "KibaWake.mlmodel"
    return {**prog, "stop_file": (auto / "STOP").exists(), "design_dirs": sum(1 for _ in d.iterdir()) if d.is_dir() else 0,
            "model_at": int(model.stat().st_mtime) if model.is_file() else None, "wake_thr": _wake_thr(),
            "eleven": await _eleven_quota(), "log": tail}


@app.post("/v1/wake/sample", dependencies=[Depends(auth)])
async def wake_sample(request: Request, label: str = "kibaya"):
    """설정 › 호출어 녹음: 사용자가 직접 누르고 녹음한 짧은 소리(16kHz WAV)를 학습용으로 맥의 data/wake/rec/<label>에 저장한다.
    이 화면에서 녹음할 때만 저장되고, 평소 대화 소리는 저장하지 않는다. WAKE_REC=false면 꺼짐."""
    if not settings.wake_rec:
        raise HTTPException(status_code=403, detail="호출어 녹음이 꺼져 있어요")
    if label not in WAKE_LABELS:
        raise HTTPException(status_code=400, detail="label은 kibaya·other·background·owner")
    body = await request.body()
    if not body or len(body) > 520_000 or body[:4] != b"RIFF":
        raise HTTPException(status_code=400, detail="16kHz WAV만 받아요")
    d = WAKE_DIR / "rec" / label
    d.mkdir(parents=True, exist_ok=True)
    name = f"{int(time.time() * 1000)}.wav"
    (d / name).write_bytes(body)
    if settings.wake_backup:  # 저장소 밖 백업 (실패해도 녹음은 저장됨)
        try:
            bk = Path(settings.wake_backup).expanduser() / "rec" / label
            bk.mkdir(parents=True, exist_ok=True)
            (bk / name).write_bytes(body)
        except OSError:
            pass
    n = sum(1 for _ in d.glob("*.wav"))
    if label == "owner":  # 내 목소리 등록: 다섯 개가 넘으면 바로 다시 등록 (다음 '키바야'부터 적용)
        from .spk import SPK, MIN_OWNER
        if n >= MIN_OWNER and SPK.state == "ready":
            asyncio.create_task(SPK.enroll())
    return {"ok": True, "label": label, "count": n}


@app.get("/v1/wake/sample", dependencies=[Depends(auth)])
async def wake_counts():
    """녹음한 개수 (설정 화면 표시용)."""
    return {lb: sum(1 for _ in (WAKE_DIR / "rec" / lb).glob("*.wav")) for lb in WAKE_LABELS} | {"model": (WAKE_DIR / "KibaWake.mlmodel").is_file()}


@app.post("/v1/wake/verify", dependencies=[Depends(auth)])
async def wake_verify(request: Request):
    """내 목소리에만 반응: '키바야'로 깨기 직전의 최근 2~3초 소리(16kHz WAV)가 등록한 목소리인지.
    {"ok": bool, "score", "thr"} · 준비 전·등록 전·늦으면 {"ok": true, "skipped": 이유} (막지 않음). 소리는 저장하지 않는다."""
    from .spk import SPK
    body = await request.body()
    if not body or len(body) > 200_000 or body[:4] != b"RIFF":
        raise HTTPException(status_code=400, detail="16kHz WAV만 받아요")
    try:
        return await asyncio.wait_for(SPK.verify(body), timeout=1.5)
    except asyncio.TimeoutError:
        return {"ok": True, "skipped": "timeout"}


_ACCT: dict = {"v": None, "t": 0.0}


def mask_acct(no: str) -> str:
    """계좌번호 가운데를 가림: 0123456789 → 0123-****-89 (설정 화면 표시용, 전체 번호는 내보내지 않음)."""
    d = _re.sub(r"\D", "", no or "")
    if len(d) < 6:
        return ""
    return f"{d[:4]}-{'*' * max(2, len(d) - 6)}-{d[-2:]}"


@app.get("/v1/account", dependencies=[Depends(auth)])
async def account():
    """설정 › 계좌 연결 표시: 가린 계좌번호만 (10분 캐시). 키움이 꺼져 있거나 실패하면 빈 값."""
    if not market.kiwoom:
        return {"connected": False, "masked": "", "mock": settings.kiwoom_use_mock_server}
    if _ACCT["v"] is None or time.time() - _ACCT["t"] > 600:
        try:
            _ACCT["v"] = mask_acct(await market.kiwoom.account_no())
        except Exception:
            _ACCT["v"] = _ACCT["v"] or ""
        _ACCT["t"] = time.time()
    return {"connected": True, "masked": _ACCT["v"], "mock": settings.kiwoom_use_mock_server}


@app.get("/v1/wake/verify", dependencies=[Depends(auth)])
async def wake_verify_status():
    """화자 확인 상태 (설정 화면·맥 점검용): 작업자 상태, 등록 녹음 수, 기준값, 마지막 점수."""
    from .spk import SPK
    return SPK.status()


def _diag_wav(body: bytes) -> None:
    """디버그 전용: 환경변수 KIBA_DIAG_WAV=1일 때만 최근 5개 WAV를 /tmp/kiba_wav에 남긴다 (기본 꺼짐, 평소엔 저장 안 함)."""
    import os
    if os.environ.get("KIBA_DIAG_WAV") != "1":
        return
    d = Path("/tmp/kiba_wav")
    d.mkdir(exist_ok=True)
    (d / f"{int(time.time() * 1000)}.wav").write_bytes(body)
    for old in sorted(d.glob("*.wav"))[:-5]:
        old.unlink(missing_ok=True)


@app.get("/v1/alerts", response_model=AlertsResponse, dependencies=[Depends(auth)])
async def alerts(user_id: str = "demo", mark: bool = True):
    """중요 변화 알림 (이상 변동 + 중요 공시). 앱이 주기적으로 호출하거나 서버 스케줄러가 푸시."""
    items = await build_alerts(user_id, mark)
    if not mark:  # 앱의 알림 목록: 장중 실시간으로 잡은 이상 변동(오늘분)도 함께 보여 줌 (하루 푸시 한도와 무관)
        items = merge_live_alerts(items, realtime.alerts)
    return AlertsResponse(generated_at=datetime.now(KST), alerts=items)


def merge_live_alerts(items: list, live: list[dict]) -> list:
    from datetime import date as _date
    from .schemas import BriefingItem
    today = _date.today().isoformat()
    have = {(i.data or {}).get("code") for i in items if i.kind == "anomaly"}
    for a in reversed(live):
        if a.get("date") != today or a["code"] in have:
            continue
        have.add(a["code"])
        items.append(BriefingItem(key=f"live:{a['code']}:{today}", kind="anomaly",
                                  title=f"{a['name']} {a['change_rate']:+.1f}% 평소보다 큰 움직임",
                                  speech=a.get("speech", ""), score=50 + abs(a.get("z", 0)) * 5,
                                  data={"code": a["code"], "name": a["name"], "change_rate": a["change_rate"], "z": a.get("z")}))
    return sorted(items, key=lambda x: x.score, reverse=True)


@app.get("/v1/portfolio", dependencies=[Depends(auth)])
async def portfolio():
    """영웅문 키바 화면용 보유 종목 목록. 앱 첫 화면이 기다리지 않게 10분 안에 받은 잔고면 바로 주고
    뒤에서 새로 받는다 (age_s가 크면 앱이 몇 초 뒤 한 번 더 부름)."""
    hs = await market.holdings(stale_ok=600)
    age = time.monotonic() - getattr(market, "_holdings_at", 0.0) if hs else 0
    return {
        "age_s": round(age, 1),
        "holdings": [
            {**h.model_dump(), "value": round(h.value), "profit_rate": round(h.profit_rate, 2)} for h in hs
        ],
    }


@app.get("/v1/watch", dependencies=[Depends(auth)])
async def watch(user_id: str = "demo"):
    """관심 종목 현재가·등락 (홈 '지금 이 순간' 관심 탭)."""
    wl = storage.get_settings(user_id).watchlist[:10]
    qs = await asyncio.gather(*(market.quote(c) for c in wl), return_exceptions=True)
    return {"quotes": [{"code": q.code, "name": q.name, "price": q.price, "change_rate": q.change_rate} for q in qs if q and not isinstance(q, Exception)]}


@app.get("/v1/indices", dependencies=[Depends(auth)])
async def indices():
    """영웅문 홈 아래 지수 띠용 코스피·코스닥 (키움 ka20001, 1분 캐시). 키가 없으면 빈 목록."""
    qs = await market.kr_indices()
    return {"indices": [{"name": q.name, "value": round(q.value, 2), "change_rate": round(q.change_rate, 2)} for q in qs]}


@app.get("/v1/stocks/search", dependencies=[Depends(auth)])
async def stocks_search(q: str = Query(min_length=1, max_length=20)):
    """관심 종목 추가 화면의 종목 이름 검색 (코스피·코스닥 상장사 + 미국 주요 종목)."""
    return {"items": await market.search(q)}


@app.get("/v1/stocks/resolve", dependencies=[Depends(auth)])
async def stocks_resolve(q: str = Query(min_length=1, max_length=60)):
    """말한 문장에서 종목 하나를 찾아 현재가와 함께 돌려줌 (보유·관심에 없는 종목을 말로 주문 화면에 채울 때). 못 찾으면 빈 값."""
    code = market.resolve_code(q)
    if not code or market_is_us(code):
        return {}
    from .services.market import spoken as _spoken
    said = _spoken(q.replace(" ", "").lower())  # 영문 약자는 읽는 소리로 맞춰 비교 (삼성SDS = 삼성에스디에스)
    if _spoken(market.name_of(code).replace(" ", "").lower()) not in said and not order_intent.wants_order(q):
        return {}  # 비슷한 발음으로만 찾았고 주문하는 말도 아니면 버림 ("제일 많이 오른 종목은" → 제일바이오)
    qt = await market.quote(code)
    if not qt or not qt.price:
        return {}
    return {"code": code, "name": qt.name or market.name_of(code), "price": qt.price, "change_rate": qt.change_rate}


@app.get("/v1/market/glance", dependencies=[Depends(auth)])
async def market_glance(user_id: str = "demo"):
    """키바 홈 '오늘 한눈에' 카드용 오늘의 시장 (키움 ka20003·ka90001·ka90009, 3분 캐시). 키가 없거나 실패하면 빈 값."""
    from .analysis.glance import glance_line, glance_speech
    g = await market.market_glance()
    if not g:
        return {"line": "", "speech": ""}
    hs = await market.holdings(stale_ok=600)
    md = storage.get_settings(user_id).mode
    return {"line": glance_line(g), "speech": tone(glance_speech(g, md, {h.name for h in hs}), md), "data": g}


@app.get("/v1/schedule", dependencies=[Depends(auth)])
async def schedule():
    """키바 화면 '이번 주 중요 일정' 카드용. 국내(팀 DB, 내 종목 업종 반응 별점) + 미국 일정, 7일 안."""
    from datetime import date as _date
    from .analysis.event_impact import spoken_date
    hs = await market.holdings(stale_ok=600)  # 종목 코드만 쓰므로 받아 둔 잔고로 충분 (키움 잔고·시세 재조회 안 함)
    kr, us = await asyncio.gather(market.kr_schedule([h.code for h in hs]), market.schedule())
    out = []
    for e in kr:
        if (e["date"] - _date.today()).days > 7:
            continue
        stars = max((i["stars"] or 0 for i in e["impacts"] if i.get("status") == "ready"), default=0)
        out.append({"n": e["title"], "t": spoken_date(e["date"]), "imp": max(1, min(3, round(stars)))})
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


# ----- 주문 비밀번호 (영웅문의 계좌 비밀번호 단계를 키바 주문용 4자리로 재현) -----
# 키움 REST 주문은 서버 키로 인증돼 실제 계좌 비밀번호를 받지 않는다. 그래서 실제 비밀번호는 받지도 저장하지도 않고,
# 키바 주문용 숫자 4자리를 처음 한 번 정해 서버에 소금 친 해시로만 둔다. 맞히면 5분짜리 주문 토큰을 주고, /v1/order는 그 토큰이 있어야 받는다.
# 5번 틀리면 10분 잠금. 음성·대화 경로는 이 토큰을 만들 수 없다 (숫자 키패드는 손으로만).
_PIN = {"fails": 0, "lock_until": 0.0, "tokens": {}}
PIN_TTL, PIN_MAX_FAIL, PIN_LOCK = 300, 5, 600


class PinReq(BaseModel):
    pin: str = Field(pattern=r"^\d{4}$")
    new_pin: str | None = Field(default=None, pattern=r"^\d{4}$")  # 있으면 pin 확인 뒤 이 번호로 바꿈


DEFAULT_PIN = "0000"  # 시연용 기본값 (오너 결정 12/9). 설정 › 고급에서 바꾸면 그 번호로


def _pin_stored() -> str:
    """저장된 'salt:hash'. 아직 없으면 기본 0000을 해시로 만들어 둔다."""
    v = storage.kv_get("order_pin")
    if not v:
        salt = secrets.token_hex(8)
        v = salt + ":" + _pin_hash(DEFAULT_PIN, salt)
        storage.kv_set("order_pin", v)
        storage.kv_set("order_pin_default", "1")
    return v


def _pin_hash(pin: str, salt: str) -> str:
    import hashlib
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 100_000).hex()


@app.get("/v1/order/pin", dependencies=[Depends(auth)])
async def order_pin_state():
    now = time.time()
    _pin_stored()
    return {"set": True, "default": storage.kv_get("order_pin_default") == "1", "locked_s": max(0, int(_PIN["lock_until"] - now)),
            "left": PIN_MAX_FAIL - _PIN["fails"]}


@app.post("/v1/order/pin", dependencies=[Depends(auth)])
async def order_pin(req: PinReq):
    """비밀번호를 확인하고 5분짜리 주문 토큰을 준다. new_pin이 있으면 확인 뒤 그 번호로 바꾼다."""
    now = time.time()
    if now < _PIN["lock_until"]:
        raise HTTPException(status_code=423, detail=f"비밀번호를 여러 번 틀려서 {int(_PIN['lock_until'] - now) // 60 + 1}분 동안 주문할 수 없어요")
    salt, h = _pin_stored().split(":", 1)
    if not secrets.compare_digest(_pin_hash(req.pin, salt), h):
        _PIN["fails"] += 1
        if _PIN["fails"] >= PIN_MAX_FAIL:
            _PIN["fails"], _PIN["lock_until"], _PIN["tokens"] = 0, now + PIN_LOCK, {}  # 잠기면 이미 받은 토큰도 무효
            raise HTTPException(status_code=423, detail=f"비밀번호를 5번 틀려서 {datetime.fromtimestamp(_PIN['lock_until'], KST):%H:%M}까지 주문할 수 없어요")
        left = PIN_MAX_FAIL - _PIN["fails"]
        raise HTTPException(status_code=403, detail="비밀번호가 맞지 않아요. 한 번 더 틀리면 10분 동안 주문이 막혀요" if left == 1 else f"비밀번호가 맞지 않아요 ({left}번 남았어요)")
    if req.new_pin:
        salt = secrets.token_hex(8)
        storage.kv_set("order_pin", salt + ":" + _pin_hash(req.new_pin, salt))
        storage.kv_set("order_pin_default", "1" if req.new_pin == DEFAULT_PIN else "0")
    _PIN["fails"] = 0
    _PIN["tokens"] = {t: e for t, e in _PIN["tokens"].items() if e > now}
    tok = secrets.token_urlsafe(18)
    _PIN["tokens"][tok] = now + PIN_TTL
    return {"token": tok, "ttl": PIN_TTL}
# (틀림·토큰 없음은 403: 401은 웹이 접속 코드를 다시 묻는 데 씀)


@app.post("/v1/admin/order-unlock", dependencies=[Depends(auth)])
async def admin_order_unlock():
    """시연 관리자: 주문 비밀번호 10분 잠금을 바로 풂 (틀린 횟수도 0으로)."""
    _PIN.update(fails=0, lock_until=0.0)
    return {"ok": True}


@app.post("/v1/admin/order-pin-reset", dependencies=[Depends(auth)])
async def admin_order_pin_reset():
    """시연 관리자: 주문 비밀번호를 기본 0000으로 되돌리고 잠금·토큰을 비움."""
    salt = secrets.token_hex(8)
    storage.kv_set("order_pin", salt + ":" + _pin_hash(DEFAULT_PIN, salt))
    storage.kv_set("order_pin_default", "1")
    _PIN.update(fails=0, lock_until=0.0, tokens={})
    return {"ok": True}


def _order_token_ok(tok: str) -> bool:
    if time.time() < _PIN["lock_until"]:  # 잠금 중엔 어떤 주문·취소도 받지 않음
        return False
    e = _PIN["tokens"].get(tok or "")
    return bool(e and e > time.time())


@app.get("/v1/orderbook/{code}", dependencies=[Depends(auth)])
async def orderbook(code: str):
    if not (market.kiwoom and _is_kr(code)):
        raise HTTPException(status_code=404, detail="호가를 가져올 수 없어요")
    try:
        return await market.kiwoom.orderbook(code)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"호가 조회 실패: {e}")


@app.get("/v1/chart/{code}", dependencies=[Depends(auth)])
async def chart(code: str, p: str = "d"):
    """답변 화면 [차트 보기]: 최근 20거래일 종가 (오래된 것 → 최근). 10분 캐시라 눌러도 키움을 매번 부르지 않는다."""
    if not _is_kr(code):
        raise HTTPException(status_code=404, detail="차트를 가져올 수 없어요")
    closes, ohlc = await asyncio.gather(market.history(code, 20), market.ohlc(code, p if p in ("d", "w", "m") else "d", 60))
    # 12/10: history는 어제까지라 선 차트 끝이 실제(오늘 +2%)와 반대로 '떨어진' 모양이었음 → 오늘 포함 일봉 종가로 그리고, 오늘 칸은 지금 가격으로
    dly = ohlc if p == "d" else await market.ohlc(code, "d", 60)
    if dly:
        dly = [list(r) for r in dly]
        today = datetime.now(KST).strftime("%Y%m%d")
        try:
            q = await asyncio.wait_for(market.quote(code), timeout=3)
        except Exception:
            q = None
        if q and getattr(q, "price", 0) and str(dly[-1][0]) == today:
            r = dly[-1]
            r[4] = float(q.price)
            r[2], r[3] = max(r[2], r[4]), min(r[3], r[4])
        closes = [r[4] for r in dly][-20:]
        if p == "d":
            ohlc = dly
    hs = await market.holdings(stale_ok=600)
    avg = next((h.avg_price for h in hs if h.code == code and h.qty), None)
    return {"code": code, "p": p, "closes": closes, "ohlc": ohlc, "avg": avg}


@app.post("/v1/order", dependencies=[Depends(auth)])
async def order(req: OrderReq, x_order_token: str = Header(default="")):
    """모의계좌 현금 주문. 주문 화면의 확인 창에서 비밀번호를 거친 뒤에만 부른다 (음성 대화는 이 경로를 쓰지 않는다)."""
    _order_guard()
    if not _order_token_ok(x_order_token):
        raise HTTPException(status_code=403, detail="주문 비밀번호를 다시 입력해 주세요")
    try:
        r = await market.kiwoom.place_order(req.side, req.code, req.qty, req.price)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    market.cache.drop("holdings")  # 잔고를 다시 받게
    return r


@app.post("/v1/order/cancel", dependencies=[Depends(auth)])
async def order_cancel(req: CancelReq, x_order_token: str = Header(default="")):
    _order_guard()
    if not _order_token_ok(x_order_token):
        raise HTTPException(status_code=403, detail="주문 비밀번호를 다시 입력해 주세요")
    try:
        r = await market.kiwoom.cancel_order(req.code, req.ord_no)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    market.cache.drop("holdings")
    return r


@app.get("/v1/stream")
async def stream(request: Request, user_id: str = "demo", token: str = ""):
    """실시간 체결 시세·장중 이상 변동 알림 (Server-Sent Events).

    브라우저 EventSource는 헤더를 못 붙여서, API_TOKEN을 켰다면 ?token= 으로 받는다.
    이벤트: quote {code, price, change_rate, time} / alert {code, name, change_rate, z, speech} / status {status}
    """
    if settings.api_token and not secrets.compare_digest(token, settings.api_token) and not is_guest(token):
        raise HTTPException(status_code=401, detail="인증 실패")
    hs = await market.holdings(stale_ok=600)  # 구독할 종목 코드만 필요
    codes = {h.code: h.name for h in hs}
    for c in storage.get_settings(user_id).watchlist:
        q = await market.quote(c)
        codes.setdefault(c, q.name if q and q.name else market.name_of(c))  # 시세를 못 받아도 알림에서 코드 대신 이름
    await realtime.ensure(codes)
    q = realtime.subscribe()
    cap = storage.get_settings(user_id).alerts_daily_max

    def allowed(a: dict) -> bool:  # 실시간 이상 변동도 같은 하루 알림 예산(기본 2개)을 쓴다
        return storage.get_settings(user_id).alerts_enabled and storage.claim_push(
            user_id, f"live:{a['code']}:{a['date']}:{'up' if a['change_rate'] > 0 else 'down'}", cap,
            alert_budget.anomaly_score(a.get("z", 0)))

    def sse(event: str, data: dict) -> str:
        return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    async def gen():
        try:
            yield "retry: 3000\n\n" + sse("status", {"status": realtime.status if settings.kiwoom_enabled else "off"})
            for c in codes:
                if c in realtime.last:
                    yield sse("quote", realtime.last[c])
            today = datetime.now(KST).date().isoformat()
            for a in realtime.alerts[-1:]:  # 접속 전에 울린 오늘 알림 중 가장 최근 것
                if a["date"] == today and a["code"] in codes and allowed(a):
                    yield sse("alert", a)
            end = time.monotonic() + 300  # 5분마다 끊고 브라우저가 3초 뒤 다시 연결: 서버 재시작 때 옛 서버가 연결에 붙잡혀 안 꺼지는 일 방지
            while not await request.is_disconnected() and time.monotonic() < end:
                try:
                    event, data = await asyncio.wait_for(q.get(), timeout=15)
                    if event == "alert" and (data.get("code") not in codes or not allowed(data)):
                        continue  # 예산을 다 썼으면 알림 대신 다음 브리핑에서
                    yield sse(event, data)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"  # 프록시·터널이 연결을 끊지 않게
        finally:
            realtime.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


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


# 앱 프로토타입(web/)과 마스코트(mascot/)를 같은 서버에서 서빙.
# 기본 화면은 키바 음성 앱(/app/voice/). 홈 화면 아이콘이 주소 맨 앞(/)으로 저장돼도 키바로 가도록
# /, /app, /app/ 는 쿼리(token 등)를 그대로 붙여 /app/voice/ 로 보낸다.
ROOT = Path(__file__).resolve().parent.parent


def _to_voice(request: Request) -> RedirectResponse:
    q = request.url.query
    return RedirectResponse("/app/voice/" + ("?" + q if q else ""))


@app.get("/", include_in_schema=False)
async def index(request: Request):
    return _to_voice(request)


@app.get("/app", include_in_schema=False)
@app.get("/app/", include_in_schema=False)
async def app_index(request: Request):
    return _to_voice(request)


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return Response((ROOT / "web" / "voice" / "icon-192.png").read_bytes(), media_type="image/png")


@app.get("/apple-touch-icon.png", include_in_schema=False)
@app.get("/apple-touch-icon-precomposed.png", include_in_schema=False)
async def touch_icon():
    return Response((ROOT / "web" / "voice" / "apple-touch-icon.png").read_bytes(), media_type="image/png")


app.mount("/app", StaticFiles(directory=ROOT / "web", html=True), name="web")
app.mount("/mascot", StaticFiles(directory=ROOT / "mascot"), name="mascot")

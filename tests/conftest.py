"""테스트는 .env의 실제 키를 쓰지 않는다 (맥처럼 .env가 있는 PC에서도 같은 결과가 나오게).

환경 변수가 .env보다 우선하므로, 앱을 불러오기 전에 외부 연동 값을 비워 둔다.
"""
import os
import tempfile

for k in (
    "KIWOOM_APPKEY", "KIWOOM_SECRETKEY", "DART_API_KEY", "KRX_API_KEY",
    "NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET", "FRED_API_KEY", "ANTHROPIC_API_KEY",
    "NCP_CLOVA_ID", "NCP_CLOVA_SECRET", "AIR_DATABASE_URL", "SUPABASE_URL", "SUPABASE_KEY",
    "API_TOKEN", "ELEVENLABS_API_KEY", "WHISPER_URL",
):
    os.environ[k] = ""
os.environ["ORDER_ENABLED"] = "false"
os.environ["TTS_ENGINE"] = "auto"
os.environ["WAKE_BACKUP"] = os.path.join(tempfile.mkdtemp(), "wake-backup")  # 테스트 녹음이 ~/Documents로 새지 않게
os.environ.setdefault("DB_PATH", "test_air.db")
# 실행 중인 서버의 하루 사용량 파일을 건드리지 않게
os.environ["BUDGET_FILE"] = os.path.join(tempfile.mkdtemp(), "budget_usage.json")

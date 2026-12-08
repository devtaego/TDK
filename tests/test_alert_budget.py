"""하루 알림 예산: 마지막 칸은 더 큰 변동을 위해 아껴 두고, 동시에 생긴 이상 변동은 하나로 묶는다."""
import os
from datetime import datetime, time

os.environ.setdefault("DB_PATH", "test_air.db")

from app import storage  # noqa: E402
from app.analysis.alert_budget import allow, anomaly_score  # noqa: E402


def test_first_slot_free_last_slot_reserved():
    assert allow([], 2, 60, time(10, 0))                    # 첫 칸은 기준만 넘으면
    assert not allow([65], 2, 70, time(10, 30))             # 마지막 칸: 65의 1.2배(78) 미만이면 아껴 둠
    assert allow([65], 2, 80, time(13, 0))                  # 확실히 더 큰 변동이면 씀
    assert allow([65], 2, 66, time(14, 40))                 # 장 마감 무렵엔 아끼지 않음
    assert not allow([65, 90], 2, 200, time(15, 0))         # 두 개를 넘지는 않음
    assert anomaly_score(3.0) == 65


def test_morning_small_move_does_not_block_afternoon_big_move():
    u = "budget-test"
    storage.reset_delivered(u)
    d = datetime(2026, 12, 7)
    assert storage.claim_push(u, "live:A:up", 2, anomaly_score(2.6), d.replace(hour=9, minute=30))   # 아침 작은 변동
    assert not storage.claim_push(u, "live:B:up", 2, anomaly_score(2.8), d.replace(hour=10))         # 비슷한 크기 → 브리핑으로
    assert storage.claim_push(u, "live:C:down", 2, anomaly_score(6.0), d.replace(hour=13))           # 오후 큰 변동 → 알림
    assert not storage.claim_push(u, "live:D:up", 2, anomaly_score(9.0), d.replace(hour=14))         # 그래도 하루 2개
    storage.reset_delivered(u)


def test_bundle_same_time_anomalies():
    from app.briefing import bundle_anomalies
    from app.schemas import BriefingItem
    it = [BriefingItem(key="a", kind="anomaly", title="t", score=70, speech="", data={"code": "000660", "name": "SK하이닉스", "change_rate": 6.8, "z": 4}),
          BriefingItem(key="b", kind="anomaly", title="t", score=63, speech="", data={"code": "005930", "name": "삼성전자", "change_rate": 4.1, "z": 2.6})]
    b = bundle_anomalies(it, "normal", "2026-12-07")
    assert b.speech.startswith("보유 종목 두 개가 평소보다 크게 움직이고 있어요. 같은 방향이라 시장 전체 흐름일 수 있어요.")
    assert b.score == 75 and b.key == "anomaly-bundle:2026-12-07:000660,005930"


def test_anomaly_and_its_disclosure_become_one_alert(monkeypatch):
    """같은 종목의 이상 변동과 중요 공시는 알림 하나 (12-08 결정). 공시 키도 같이 '전달' 로 남아 따로 다시 오지 않는다."""
    import asyncio
    from datetime import date, datetime, time, timedelta
    from app import briefing, clock, storage
    from tests.fixtures import install
    install(monkeypatch)
    d = date.today()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    monkeypatch.setattr(clock, "now_kst", lambda: datetime.combine(d, time(16, 10), clock.KST))
    storage.reset_delivered("merge")
    al = asyncio.run(briefing.build_alerts("merge", mark=False))
    sk = [a for a in al if (a.data.get("code") == "000660")]
    assert len(sk) == 1 and sk[0].kind == "anomaly"
    assert "공시 영향으로 보여요" in sk[0].speech and sk[0].data["merged_keys"][0].startswith("disclosure:000660:")
    sent = asyncio.run(briefing.build_alerts("merge", mark=True))
    assert sent and storage.already_delivered("merge", sk[0].data["merged_keys"])
    assert not [a for a in asyncio.run(briefing.build_alerts("merge", mark=False)) if a.data.get("code") == "000660"]

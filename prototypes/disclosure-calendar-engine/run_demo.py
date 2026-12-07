"""시연: 가상 샘플 공시로 엔진 전체 흐름을 보여 준다. (API 키 불필요)

  python run_demo.py
  - 1회차(11/01 기준): 실적은 '추정'으로 채워짐
  - 2회차(12/04 기준): 실제 공시가 들어오며 추정→확정, 배당 정정 반영, 이상 공시는 '확인 필요'로 격리
"""
from datetime import date

from engine.corpmap import CorpMap
from engine.dart_client import FixtureClient
from engine.extractor import RuleExtractor, default_extractors
from engine.pipeline import CalendarEngine
from engine.store import EventStore

HOLDINGS = ["900010", "900020"]
client = FixtureClient("fixtures")
engine = CalendarEngine(client, CorpMap.from_csv("fixtures/corpmap.csv"), EventStore("calendar.db"),
                        extractors=default_extractors())

def show(title, rep):
    print(f"\n===== {title} =====")
    for line in rep.log:
        print(" ", line)
    print("  →", rep.counts)

show("1회차: 2026-11-01 기준", engine.run_holdings(HOLDINGS, date(2025, 10, 1), date(2026, 11, 1)))
show("2회차: 2026-12-04 기준", engine.run_holdings(HOLDINGS, date(2025, 10, 1), date(2026, 12, 4)))
show("공모주", engine.run_ipos(["90000099"], date(2026, 11, 1), date(2026, 12, 31)))

print("\n===== 확인 필요(캘린더 미노출) =====")
for r in engine.store.reviews():
    print(" ", r["stock_code"], r["report_nm"], "→", r["errors"])

events = engine.export_json("calendar.json")
print(f"\n===== 캘린더 ({len(events)}건, 2026-11 이후) =====")
for e in events:
    if e["event_date"] >= "2026-11-01":
        tag = {"CONFIRMED": "확정", "ESTIMATED": "추정"}[e["status"]]
        corr = " [정정됨 v%d]" % e["version"] if e["corrected"] else ""
        print(f"  {e['event_date']}  [{tag}] {e['title']}{corr}  ← {e['basis']}")

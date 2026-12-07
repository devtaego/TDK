"""실제 DART 데이터로 실행 (본인 PC에서).

  pip install -r requirements.txt
  set DART_API_KEY=발급받은키        (mac/linux: export DART_API_KEY=...)
  set ANTHROPIC_API_KEY=...          (선택: 있으면 배당 추출에 LLM 사용, 없으면 규칙 기반)
  python run_live.py 005930 000660 035420
"""
import os
import sys
from datetime import date, timedelta
from pathlib import Path

from engine.corpmap import CorpMap, parse_corpcode_zip
from engine.dart_client import DartClient
from engine.pipeline import CalendarEngine
from engine.store import EventStore

key = os.environ["DART_API_KEY"]
holdings = sys.argv[1:] or ["005930"]
client = DartClient(key)

map_path = Path("corpmap.csv")
if not map_path.exists():                         # 최초 1회만 다운로드
    CorpMap(parse_corpcode_zip(client.corpcode_zip())).save_csv(map_path)
corpmap = CorpMap.from_csv(map_path)

today = date.today()
engine = CalendarEngine(client, corpmap, EventStore("calendar.db"))
rep = engine.run_holdings(holdings, today - timedelta(days=400), today)
print("\n".join(rep.log), "\n", rep.counts)

ipo_corps = client.discover_ipo_corps((today - timedelta(days=60)).strftime("%Y%m%d"), today.strftime("%Y%m%d"))
rep = engine.run_ipos(ipo_corps, today - timedelta(days=60), today + timedelta(days=60))
print("\n".join(rep.log), "\n", rep.counts)

for r in engine.store.reviews():
    print("확인 필요:", r)
events = engine.export_json("calendar.json")
print(f"calendar.json 저장 ({len(events)}건)")

# -*- coding: utf-8 -*-
"""5분봉 라벨·세션 점검과 일봉 거래량 확인 (읽기 전용).

원천인 parquet 을 직접 읽는다 (2026-12-07 결정: market.duckdb 를 운영 경로에서 뺐다).
AIR_DATA_ROOT(= analysis-data/parquet/prices) 아래 hist_min5/<venue>/*.parquet, hist_daily/<코드>.parquet.
"""
import os
from pathlib import Path
import duckdb

root = os.environ.get("AIR_DATA_ROOT")
if not root:
    raise SystemExit("AIR_DATA_ROOT 를 설정하세요 (받은 analysis-data/parquet/prices 폴더).")
ROOT = Path(os.path.expanduser(root)).resolve()
MIN5 = (ROOT / "hist_min5" / "*" / "*.parquet").as_posix()
SAMSUNG_DAILY = ROOT / "hist_daily" / "005930.parquet"
if not any((ROOT / "hist_min5").glob("*/*.parquet")):
    raise SystemExit(f"5분봉 parquet 이 없습니다: {ROOT / 'hist_min5'}")

con = duckdb.connect()
# 점검에 필요한 세 열만 한 번 읽어 둔다 (파일 2천여 개를 점검마다 다시 훑지 않게).
con.execute(f"""CREATE TEMP TABLE min5_bars AS
    SELECT CAST(ts AS TIMESTAMP) AS ts, volume, session_code
    FROM read_parquet('{MIN5}', union_by_name=true)""")
print(f"5분봉 {con.execute('SELECT count(*) FROM min5_bars').fetchone()[0]:,}행 읽음 ({ROOT / 'hist_min5'})")
con.execute(f"""CREATE VIEW daily_prices AS
    SELECT code, CAST(date AS DATE) AS date, volume, amount_mil FROM read_parquet('{SAMSUNG_DAILY.as_posix()}')""")

print("=== 1) 날짜별 거래량 최대 봉 (최근 5거래일) ===")
print(con.sql("""
    SELECT date_trunc('day', ts) AS d, arg_max(ts, volume) AS top_bar, max(volume) AS vol
    FROM min5_bars GROUP BY 1 ORDER BY 1 DESC LIMIT 5
"""))

print("=== 2) 세션별 행 수 ===")
print(con.sql("""
    SELECT session_code, count(*) AS n FROM min5_bars GROUP BY 1 ORDER BY 1
"""))

print("=== 3) 일봉 거래량 (2026-12-04, 삼성전자) ===")
print(con.sql("""
    SELECT date, volume, amount_mil FROM daily_prices
    WHERE code = '005930' AND date = DATE '2026-12-04'
"""))

print("=== 4) 마감·개장 근처 봉별 평균 거래량 (2026-11-01 이후, 봉 끝 시각 라벨) ===")
print(con.sql("""
    SELECT strftime(ts, '%H:%M') AS label, count(*) AS n, round(avg(volume), 0) AS avg_vol
    FROM min5_bars
    WHERE ts >= TIMESTAMP '2026-11-01'
      AND strftime(ts, '%H:%M') IN ('08:55','09:00','09:05','15:20','15:25','15:30','15:35','15:40')
    GROUP BY 1 ORDER BY 1
"""))

print("=== 5) 2026-12-04 세션별 거래량 합 (일봉 거래량과 비교) ===")
print(con.sql("""
    SELECT session_code, sum(volume) AS vol, count(*) AS n
    FROM min5_bars WHERE CAST(ts AS DATE) = DATE '2026-12-04'
    GROUP BY 1 ORDER BY 1
"""))

print("=== 6) 9월 14일 이전 16~18시 봉 개수 (시간외단일가 여부) ===")
print(con.sql("""
    SELECT count(*) AS n FROM min5_bars
    WHERE ts < TIMESTAMP '2026-09-14' AND strftime(ts, '%H:%M') BETWEEN '16:00' AND '18:00'
"""))

con.close()

# -*- coding: utf-8 -*-
"""DuckDB 5분봉 라벨·세션 점검과 일봉 거래량 확인 (읽기 전용)."""
from pathlib import Path
import duckdb
from air_paths import duckdb_path

DB = duckdb_path("market.duckdb", must_exist=True)
con = duckdb.connect(str(DB), read_only=True)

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

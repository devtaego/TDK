# 앱 자체 이상 변동 규칙 빈도 점검 (2026-12-08)

앱(TDK `app/analysis/anomaly.py`, `app/services/realtime.py`)이 데이터팀 판정(흐름 5·6)이 없는 종목에 쓰는 자체 규칙이
과거에 얼마나 자주, 언제 울렸을지 센다. 판정 규칙을 바꾸지 않는다 — 점검만.

규칙: 평소 변동폭 = 직전 20개 종가 일간 수익률(19개) 모표준편차. |등락률| ≥ 3% 이고 |등락률| ÷ 평소 변동폭 ≥ 2.5
- 종가 판정: 종가 등락률로
- 장중 판정: 전일 종가 대비 고가·저가가 선을 넘으면 그날 그 방향 한 번 (실시간 틱 기준과 같다)

입력: `analysis-data/parquet/prices` (hist_daily 고가·저가·종가, daily_clean ETF·스팩·펀드 표시, index_daily 001·101, beta_daily)
기간: 2022-01-03 ~ 2026-12-04, 보통주 2,682종목 (ETF·ETN·스팩·펀드 제외, 거래 없는 날·|등락| > 30.5% 제외)

실행 (PC 의 리눅스 작업 공간에서 돌렸다. 윈도우에서는 경로만 바꾸면 된다):
    python load.py      # hist_daily → ~/bt/panel.parquet (약 1분)
    python rule.py      # 규칙 계산 → ~/bt/scored.parquet
    python summary.py   # 빈도·몰림 → result_summary.txt
    python variants.py  # 시장 조정판·데이터팀식 참고 → result_variants.txt

결과 요약은 프로젝트 문서 `자체이상변동_빈도점검_2026-12-08.md`.

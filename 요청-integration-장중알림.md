# 요청: 장중 이상 변동 알림을 데이터팀 장중 판정(흐름 6)으로 바꿔 주세요 (2026-12-10)

받는 곳: air-voice-integration 브랜치 담당
보내는 곳: briefing·데이터 분석 담당

## 한 줄 요약
지금 앱이 장중에 저절로 울리는 이상 변동 알림은 서버가 체결마다 직접 계산한 단순 규칙입니다(시장 영향을 빼지 않음).
이것을 **데이터팀이 5분봉으로 판정해 Supabase 에 올리는 장중 판정(`air.anomaly_signals`, `signal_scope='intraday'`)** 으로 바꿔 주세요.
실시간 체결 스트림은 시세 표시용으로 그대로 둡니다.

## 왜
| | 지금 실시간 판정 (`app/services/realtime.py` `intraday_alert`) | 데이터팀 장중 판정 (흐름 6) |
|---|---|---|
| 시장 영향 | 빼지 않음 (종목 등락률 그대로) | β 로 지수 대용 ETF 움직임을 뺌 |
| 평소 변동폭 | 최근 20일 일간 변동폭 하나 | 그 시각까지 보통 움직이는 폭 (시간대별) |
| 기준 | 2.5배 + 3% | 시간대 × 규모별 k (대형주 장 시작 8.0 ~ 오후 4.0, 검증된 값) |
| 결과 | 시장이 크게 빠지는 날 보유 종목이 한꺼번에 기준을 넘는다. 같은 규칙을 장중에 쓰면 종목당 월 2.3회, 58% 가 시장 급변일에 몰렸다 (데이터팀 점검) | 평가 구간 종목당 월 0.44회, 종가까지 유지 0.94, 지수 급변일 비중 5.4% (무작위 5%) |

- 발표 대본의 "베타로 시장 영향을 제거하고 평소 변동폭 대비 판단" 은 흐름 6 에 맞는 설명입니다. 지금 실시간 알림과는 맞지 않습니다
- 근거 문서: briefing `자체-기준-근거.md` A2, data_analysis `flows/06-anomaly-intraday/README.md`, `prototype/k_criteria/RESULT.md`

## 바꿔 주실 것

1. **`realtime.on_tick` 의 자체 판정 알림을 끈다.** `intraday_alert` 호출과 `self.alerts`·`publish("alert")` 를 뺀다. 체결 `quote` 이벤트는 그대로
2. **장중 판정을 주기적으로 읽어 같은 SSE 로 보낸다.** `/v1/stream` 의 `gen()` 안에서 장중(09:00~15:30)에만 1분마다
   - `briefing.find_anomalies([(code, rate) ...])` (slot `''`) 로 구독 종목 판정을 읽고
   - 결과가 **팀 판정 행(dict, `signal_scope == 'intraday'`)일 때만** `team_anomaly.speech(...)` 로 문장을 만들어 `alert` 이벤트로 보낸다
   - 예산 키는 `/v1/alerts` 와 같게: `anomaly:{code}:{trade_date}` 로 `storage.claim_push`. 그래야 `/v1/alerts` 와 SSE 에서 같은 움직임이 두 번 울리지 않는다
   - 팀 장중 판정은 5분봉 마감 뒤 올라오므로 1분 간격이면 충분하다 (`market.anomaly_signals` 는 이미 60초 캐시)
3. **`find_anomalies` 의 장중 자체 판정을 뺀다.** 팀 판정 대상(코스피 보통주, `air.anomaly_universe`)은 팀 판정만 쓰고, 판정이 없으면 이상 없음. 대상이 아닌 종목(코스닥 등)은 장중엔 판정하지 않고 장 마감 뒤 종가로만 자체 판정 (briefing 브랜치 `app/briefing.py` `find_anomalies` 와 같은 규칙. 그대로 가져가셔도 됩니다)
4. **`main.merge_live_alerts` 정리.** 실시간 자체 알림이 없어지면 `live:` 항목을 합칠 필요가 없다. `/v1/alerts` 는 `build_alerts` 결과만 쓰면 된다
5. README 133행 ("`/v1/alerts`와 실시간 알림이 같은 예산") 문구를 "장중 알림은 데이터팀 장중 판정" 으로

## 확인 방법
- 장중에 `air.anomaly_signals` 에 `signal_scope='intraday'` 행을 하나 넣고(param_version 을 `test…` 로), `/v1/stream` 에 `alert` 가 한 번만 오는지, 같은 시간 `/v1/alerts` 에는 이미 전달됨으로 안 나오는지
- 시장 급락일처럼 보유 종목이 모두 3% 넘게 빠져도 팀 판정 행이 없으면 알림이 없는지
- 테스트 전부 통과

## 이쪽(데이터 쪽)에서 할 것
- 흐름 6 장중 판정(`AIR-Intraday-Realtime`, 평일 08:45~15:35)과 새벽 기준(`AIR-Intraday-Baseline`, 05:30)은 데이터 쪽 PC 에 Windows 작업으로 등록돼 있다 (12-10 확인). 12-10 은 전원 문제로 09:00 봉 뒤 멈췄고, 배터리에서도 돌게 고쳤다. 판정 PC 가 켜져 있어야 장중 판정이 올라온다 (상시 런너로 옮기는 건 데이터 쪽 남은 일)
- 코스닥은 5분봉 수집 뒤 흐름 6 을 따로 보정할 때까지 장중 알림이 없다 (장 마감 뒤 자체 판정만)

궁금한 점은 briefing 담당에게 주세요.

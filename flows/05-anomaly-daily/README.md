# 흐름 5 — 장마감 후 이상치 판정

일봉 종가로 종목별 초과수익률 이상치를 판정한다. 판정 규칙은 [docs/06-anomaly-rules.md](../../docs/06-anomaly-rules.md)에 있다.

**2026-12-08: 대상을 파일럿 10종목 → 코스피 보통주 791종목으로 넓혔다** (흐름 6 장중 판정과 같은 유니버스, `air_anomaly/universe.py`).
791종목으로 기준값을 다시 골라 **N 120, k_on 3.5, k_off 2.0** (파일럿: N 60, 3.5, 1.0). 알림은 `--publish` 로 Supabase `anomaly_signals` (signal_scope='close') 에 넣는다.

## 두 가지 역할이 한 폴더에 있다
| 파일 | 역할 | 주기 |
|---|---|---|
| `daily_check.py` | **운영.** 기준일 종가로 알림 후보를 만든다 | 매 거래일 장마감 후 |
| `run_validation.py` | **오프라인.** 격자 탐색으로 파라미터를 고르고 평가한다 | 파라미터를 바꿀 때만 |

`daily_check.py`가 `run_validation.py`의 `load_universe`·`prepare`를 import한다. **두 파일을 함께 배포해야 한다.**

## 실행
```powershell
pip install -r requirements.txt
python test_detect.py                                    # 단위 테스트 12개

# 운영
python daily_check.py --config config.json               # 최신 거래일, 장부 미기록
python daily_check.py --config config.json --date 2026-12-04
python daily_check.py --config config.json --date 2026-12-04 --commit   # 장부 기록
python daily_check.py --config config.json --verify-eval --sample 40    # run_validation 산출물과 대조 (먼저 돌려야 한다)
python daily_check.py --config config.json --publish     # 최신 거래일 → Supabase (지난번 올린 날 다음부터 밀린 날도 같이)

# 파라미터 재선택
python run_validation.py --config config.json            # 약 50초 (791종목). config 의 universe 를 "stocks" 로 바꾸면 파일럿 10종목
```

**작업 스케줄러 (아직 등록 안 함, 2026-12-08):** PC 에서 `flows/06-anomaly-intraday/register_intraday_tasks.ps1` 을 실행해야 자동으로 돈다. `AIR-Close-Judge`(평일 21:30, `-CloseAt` 로 바꿈)를 같이 등록한다.
`run_intraday.ps1 -Mode close` = 10 클린 → 13 β → `daily_check.py --publish`. **일봉·5분봉 갱신(11)이 끝난 뒤여야 한다.**
하루를 빠뜨려도 다음 실행이 `out/publish_state.json` 다음 날부터 밀린 날을 모두 판정해 올린다.

## 입력 계약
| 경로 | 컬럼 |
|---|---|
| `<data_dir>/hist_daily/<종목코드>.parquet` | `date`, `close` (수정주가) |
| `<data_dir>/index_daily/<001\|101>.parquet` | `date`, `close` (원본은 100배 정수) |
| `<clean_path>` | 클린 플래그 + **`close_regular`, `volume_regular`** (정규장 종가·거래량). 판정은 이 두 컬럼을 쓴다 |

**데이터는 이 저장소에 없다.** 드라이브에서 `analysis-data`를 받고 `config.json`의 두 줄을 고친다.

```json
"data_dir":   "<받은 위치>/analysis-data/parquet/prices",
"clean_path": "<받은 위치>/analysis-data/parquet/prices/daily_clean.parquet"
```

저장소에 들어 있는 `config.json`의 값(`../data/raw`)은 원래 작업 폴더 기준이라 **여기서는 맞지 않는다.** 받는 법은 [docs/02-data-placement.md](../../docs/02-data-placement.md).

## 앞단 의존 (순서를 지킨다)
```
shared/market-data/11_kiwoom_daily_update.py   일봉·지수·5분봉 갱신 (20:10 이후)
  → shared/market-data/10_build_clean_daily.py  클린 플래그 재생성
  → shared/market-data/13_build_beta.py         시장모형 β 재계산 → beta_daily.parquet
    → daily_check.py --commit                    판정 + 장부 기록
```
수정주가가 바뀐 종목(권리락·액면분할)은 **전체 재수집**이 필요하다. `data/raw/daily_update_restated.csv`에 쌓인다.
일봉 갱신 후 클린 파일을 다시 만들지 않으면 판정이 옛 데이터로 돌아간다.

## 시장모형 β (2026-12-07)

ε = r_종목 − β·r_지수. β는 `config.json`의 `beta_path`(`beta_daily.parquet`, `shared/market-data/13_build_beta.py`)에서 읽는다. 없는 종목은 건너뛰고, 그날 β가 없으면 보류.
β 적용 후 격자 재선택으로 `k_on` 3.0 → 3.5, `k_off` 1.5 → 1.0. 근거와 코스피 전체 비교는 [docs/06-anomaly-rules.md](../../docs/06-anomaly-rules.md) "시장모형 β" 절.
β=1과의 코스피 전체 비교 결과는 `results/market_model_comparison.csv` (비교 코드와 β=1 경로는 정리했다. 커밋 `a6ef167`에 있다).

## 종가 기준: 정규장 종가 (15:30)

종목·지수 모두 KRX 정규장 종가로 수익률을 낸다. 상세는 [docs/06-anomaly-rules.md](../../docs/06-anomaly-rules.md) "종가 기준" 절.
- 2026-09-14 이후 정규장 종가는 5분봉에서 나온다. **5분봉이 없는 종목은 그날 판정 보류**다
- 일봉 갱신은 **애프터마켓 종료(20:00) 이후** 돌린다. 그 전에 오늘 일봉을 받으면 미확정 20:00 종가가 저장되어 다음날 겹침 비교에서 수정주가 변경으로 잘못 걸린다. 그래서 판정도 20:10 이후가 된다
- 클린 파일이 옛 버전(정규장 컬럼 없음)이면 `run_validation.py`가 안내하며 멈춘다

## 기준선을 미리 계산할 필요가 있는가
사용자 구상은 "장마감 후 기준선 산출 → **다음 날** 전날 기준으로 판정"이었다.
현재 코드는 판정 시점에 기준선을 그 자리에서 계산하되, **기준선에 쓰는 데이터는 판정일 이전 것만**이다. 그래서 **결과가 동일하다.**

기준선을 미리 저장하는 방식의 이득은 성능뿐이다. 791종목에서 하루 판정이 약 15초라 아직 나눌 이유가 없다.

## 출력
| 파일 | 내용 |
|---|---|
| `out/daily/<날짜>_candidates.csv` | 알림 후보 (종목, 방향, z, 초과수익률) |
| `out/daily/<날짜>_status.csv` | 전 종목 상태 (`alert` / `normal` / `hold` / `no_data`) |
| `out/alert_ledger.csv` | 발송 장부. `--commit`일 때만 기록 |
| `results/report.json` | 선택된 파라미터와 평가 결과 (저장소 포함) |
| `results/grid_selection.csv` | 격자 탐색 결과 |
| `results/eval_per_stock.csv` | 종목별 평가 구간 알림 수 (우리 규칙 vs 한투식) |

`results/report.json`이 현재 기준이다. 이전 기준(클린 적용 전, 20:00 종가, β=1)의 보고서는 git 이력에 있다.

### Supabase 로 올리는 것 (`--publish`)
| 표 | 무엇 | 다시 돌리면 |
|---|---|---|
| `air.anomaly_signals` (signal_scope='close') | 알림 후보 행과 판정 근거 16컬럼 | 같은 종목·날짜·방향·param_version 은 넣지 않는다 |
| `air.anomaly_runs` (마이그레이션 31) | 판정한 거래일마다 1행: 대상·정상·알림·보류 종목 수, 끝난 시각 | 덮어쓴다 |
| `air.anomaly_holds` (마이그레이션 31) | 대상인데 그날 판정하지 못한 종목과 이유: `short_history`(기준선 유효 값이 min_valid 미만) · `no_value`(그날 초과수익률 없음: 거래량 10주 이하·정규장 종가 없음·거래정지) · `no_data`(그날 시세 행 없음) | 그 거래일 것을 지우고 다시 넣는다 |

왜 (2026-12-10): 앱은 대상 종목이면 팀 판정만 쓰고 판정 행이 없으면 '이상 없음' 으로 본다. 보류 종목(12-09 17개: no_value 15, short_history 2)은
팀 판정도 자체 판정도 받지 못했고, 작업이 돌지 않은 날도 '이상 없음' 과 구분되지 않았다. 앱은 `anomaly_holds` 종목과 `anomaly_runs` 행이 없는 날만
자체 판정으로 대신할 수 있다. **마이그레이션 31 을 운영 DB 에 적용한 뒤에** `--publish` 를 돌려야 한다 (표가 없으면 실행 기록 단계에서 실패한다).

`out/`과 `results/`는 역할이 다르다. `out/`은 실행할 때마다 덮어쓰는 작업 폴더로 **커밋하지 않고**, `results/`는 고정본으로 깃에 들어간다 (2026-12-08 791종목 결과로 갱신). 전달 시점에는 내용이 같지만 한 번 실행하면 `out/`만 갱신된다. 자세한 설명은 [`results/README.md`](results/README.md)에 있다.

## 대상 종목 (config `universe`)
- `"kospi_common"` (기본, 2026-12-08~): 코스피 보통주 791개. `stock_universe_flags.csv` 에서 시장 0, ETF·ETN·스팩·리츠·인프라펀드·기본 제외 종목 빼고, 코드 끝자리 0, 5분봉 파일 있음
- `"stocks"`: config 의 `stocks` 목록 (아래 파일럿 10종목)

### 파일럿 설정 (`"stocks"`)
코스피 6: 삼성전자 005930, 현대차 005380, 신한지주 055550, KT&G 033780, 한화에어로스페이스 012450, 이마트 139480
코스닥 4: 에코프로비엠 247540, 알테오젠 196170, HLB 028300, 펄어비스 263750

커버리지: 9종목 2018-04-02~2026-12-04 (2,129행). 에코프로비엠만 2019-03-05부터 (2019년 3월 코스닥 신규상장, 정상).

## 판정 근거를 함께 출력한다

알림 후보와 전 종목 상태 행에 판정 근거가 같이 실린다. 앱이 시세를 다시 읽지 않고도 "왜 알림이 왔는지"를 설명할 수 있다.

| 컬럼 | 뜻 |
|---|---|
| `excess_return` | 초과수익률 = `stock_return − beta × index_return` (판정 대상) |
| `raw_return`, `stock_return` | 단순 수익률, log 수익률 |
| `index_code`, `index_return` | 기준 지수와 그날 지수 수익률 |
| `beta` | 시장모형 β (그날 이전 250일 추정). 2026-12-07 추가 |
| `z_score` | 정규화 값 |
| `baseline_window` | 기준선 창 길이 N |
| `baseline_median`, `baseline_scale` | 기준선 중앙값, 1.4826 × MAD |
| `baseline_count`, `baseline_min_valid` | 기준선 유효 표본 수와 최소 요구치 |
| `threshold_on`, `threshold_off`, `cooldown` | 판정 설정값 |
| `param_version` | 설정값을 굳힌 문자열. 신호 테이블의 같은 이름 컬럼과 대응 |

이 컬럼들이 운영 DB의 `air.anomaly_signals` 근거 16컬럼과 1:1로 맞는다 (마이그레이션 13, `beta`는 18).
β 적용 후 `param_version`에 `-beta250d-`가 붙는다. 지금 값은 `price-exret-beta250d-N120-kon3.5-koff2-cd0-vol10-jump0.305-hist0.8` (2026-12-08). β=1·파일럿 시절 행과 섞이지 않는다.

## 원본과의 차이

같은 코드가 `데이터분석\pipeline`에도 있다. **판정 근거 출력은 양쪽 모두에 넣었고, 차이는 경로 처리 하나뿐이다.**

| | 이 저장소 | 원본 |
|---|---|---|
| 경로 | `${AIR_DATA_ROOT}` 환경변수 | `../data/raw` 상대경로 |
| 판정 로직·근거 출력 | 같다 | 같다 |

2026-12-04을 양쪽에서 판정해 z값과 `param_version`이 정확히 일치하는 것을 확인했다.

## 최근 실행 결과
- 2026-12-04 판정: 10종목 전부 `normal`, 알림 후보 0건. 발송 장부는 아직 없다
- `--verify-eval --sample 30`: 일별 판정 10건 = 검증 결과 10건, **일치**
- `run_validation.py` 재실행: 선택 파라미터와 평가 결과가 수정 전과 같다 (164건, 상승비 1.3252)
- **2026-12-07 정규장 종가 적용 후**: 선택 파라미터 같음 (N=60, k_on=3.0, k_off=1.5). 평가 159건, 상승비 1.3208, 한투식 629건. 2026-12-04 판정 10종목 `normal`, `--verify-eval --sample 40` 일치
- **2026-12-08 코스피 보통주 791종목**: 재선택 N=120, k_on=3.5, k_off=2.0 (월 알림 분모 = 판정 가능 거래일/21). 평가 11,829건, 상승비 1.954, 무작위 p95 1.06, 한투식 35,170건·1.878. 2026-12-04 판정 알림 8 · 보류 19 · 정상 764 (약 15초), `--verify-eval --sample 15` 일치 (368건). 격자 행렬판 = 종목별 루프판 (파일럿 216조합 전부 같음)
- **2026-12-07 시장모형 β 적용 후**: 재선택 N=60, k_on=3.5, k_off=1.0. 평가 109건, 상승비 1.5823 (β 잣대), 무작위 p95 1.21. 2026-12-04 판정 10종목 `normal` (삼성전자 −6.07%, 코스피 −5.14%, β 1.18 → 초과 −0.18%), `--verify-eval --sample 40` 일치

## 미완료
- 파라미터 최종 확정 전 → [docs/07-open-items.md](../../docs/07-open-items.md) B절
- 발송은 흐름 4. 알림 후보는 Supabase 에 올라가지만 로컬 발송 장부(`--commit`)는 남아 있다
- 보유·관심종목 필터 미연결 (흐름 4)
- 코스닥. 규모군별 재검증 (지금은 코스피 전체 한 기준)
- `alert_states` 테이블은 쓰지 않는다. 히스테리시스 상태는 매번 이력에서 다시 계산한다
- 상장폐지 종목 미포함 (생존 편향)

# 시장 전체·업종별 투자자 순매수 일별 (키움 ka10051) — 2026-12-08

구조화 브리핑 '시장 전체' 의 빈칸 "시장 전체 외국인·기관 순매수 (원천 미연결)" 을 채우기 위한 데이터다.
**최근 1년만** 받는다 (사용자 결정 12-08: 5년은 필요 없음). 운영 Supabase 에는 올리지 않는다 — analysis-data 에만 둔다.

## 무엇을 받나

`ka10051` 업종별투자자순매수요청 (`POST /api/dostk/sect`). 시장·날짜마다 한 번 부르면 그 시장의 업종 목록이 오고,
첫 행 '종합'(코스피 `001`, 코스닥 `101`)이 시장 전체다. 업종 행도 같이 저장한다 (업종별 수급).

| 요청 | 값 | 주의 |
|---|---|---|
| `mrkt_tp` | 0 코스피 / 1 코스닥 | |
| `amt_qty_tp` | **0 = 금액** | 다른 투자자 TR(ka10059 등)은 1 이 금액이다. 반대 |
| `base_dt` | 거래일 YYYYMMDD | 빼면 서버 기본 날짜가 무엇인지 명세에 없다. 항상 넣는다 |
| `stex_tp` | 1 KRX | 지수 일봉과 같은 KRX 기준 |

| 응답 | 저장 열 | 단위 |
|---|---|---|
| `inds_cd` (`001`, 통합이면 `001_AL`) | `inds_cd_raw`, `inds_code`(밑줄 앞) | |
| `cur_prc` | `index_value` = 절댓값 / 100 | 지수 ×100 정수 |
| `flu_rt` | `change_pct` = / 100 | |
| 순매수 13칸 `*_netprps` | `<주체>_net_eok` | **억원**, 부호 포함 (ka10059 는 백만원이라 100배 차이) |

주체: 개인 `ind` · 외국인 `frgnr` · 기관계 `orgn` · 기타법인 `etc_corp` · 내국인대우외국인 `native_trmt_frgnr` ·
증권 `sc` · 보험 `insrnc` · 투신 `invtrt` · 은행 `bank` · 종신금 `jnsinkm` · 기금 `endw` · 국가 `natn` · 사모 `samo_fund`

### 실제 응답 확인 (`--probe`, 2026-12-07, 12-08 13:00)

- 응답 키 20개가 위 표와 같다. 코스피 업종 28행, 코스닥 32행
- `inds_cd` 는 `001`·`101` (KRX 요청이라 `_AL` 접미사 없음)
- 종합 지수 코스피 5,223.94 (-0.34%, 전일 대비 -17.61) → 전 거래일 5,241.55 = analysis-data 지수 일봉 2026-12-04 종가와 같다.
  코스닥 707.27 (-4.12) → 711.39 = 12-04 종가와 같다. **base_dt 가 그날을 가리키고 ×100 스케일이 맞다**
- 주체 합(개인+외국인+기관계+기타법인+내국인대우외국인): 코스피 +1억, 코스닥 0억. 기관계 대 세부 8칸 합: 코스피 1억 차이, 코스닥 0
- 그날 코스피 외국인 -5,955억, 기관계 -3,033억, 기타법인 +8,899억

## 검증 (어긋나면 parquet 을 쓰지 않고 멈춘다)

- 거래일마다 두 시장 '종합' 행이 있다 (거래일 = `app/data/krx_holidays.json`)
- **'종합' 지수가 analysis-data 지수 일봉(001·101) 종가와 같다.** base_dt 가 정말 그날을 가리키는지, ×100 스케일이 맞는지 한 번에 확인
- 전날과 순매수가 통째로 같은 날이 여럿이면 base_dt 가 무시된 것으로 보고 멈춘다
- 기록만: 개인+외국인+기관계+기타법인+내국인대우외국인 합(0 근처여야 함), 기관계와 세부 8칸 합의 차이, 하루 순매수 분포(억원 p5~p95)

## 실행 (PC PowerShell, 한 번)

```powershell
cd "$HOME\Documents\TDK-briefing-holiday"
git pull
python -m pip install -r pipeline\kiwoom_flows\requirements.txt
$ad = "C:\Users\KDA\Documents\ChatGPT\2차 프로젝트(air)\analysis-data"

# 1) 하루만 받아 확인 (파일 안 씀)
python pipeline\kiwoom_flows\collect_market_investor.py --out-root $ad --probe

# 2) 1년치 (거래일 약 245일 × 2시장, 0.3초 간격이라 몇 분)
python pipeline\kiwoom_flows\collect_market_investor.py --out-root $ad
```

- 키: `KIWOOM_APPKEY`·`KIWOOM_SECRETKEY`. 기본으로 `2차 프로젝트(air)\dev-handoff\shared\.env` 를 읽는다
  (data_analysis 키움 수집기 `09_kiwoom_index_daily.py` 와 같은 자리). 다른 곳이면 `$env:AIR_KIWOOM_ENV = "<.env 경로>"`.
  못 찾으면 입력창이 뜬다 (값은 화면에 안 나온다)
- 기본 기간: 16시 전이면 어제까지, 뒤면 오늘까지 1년

## 출력 (analysis-data)

| 파일 | 내용 |
|---|---|
| `parquet/flows/market_investor_daily.parquet` | 날짜 × 시장 × 업종 행. 순매수 억원 |
| `evidence/flows/market_investor_check.json` | 검증 결과, 항등식 차이, 하루 순매수 분포 |
| `evidence/flows/raw/ka10051-<시장>-<날짜>.json` | 원본 응답 (토큰·키 없음) |

## 앱 쪽에 필요한 것 (앱 담당, 이 브랜치에서 하지 않음)

- **오늘 값은 앱이 키움 ka10051 을 직접 부른다** (장중 잠정, 장 마감 뒤 확정). 위 요청 값(`amt_qty_tp=0`, 억원, `base_dt` 필수)을 그대로 쓴다
- '평소 대비' 를 말하려면 `market_investor_check.json` 의 분포(1년 p5·p95, 절댓값 p90)를 기준으로 쓸 수 있다. 매일 갱신은 하지 않으므로 기준은 몇 달에 한 번 다시 만든다

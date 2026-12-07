# 참세상·GDELT 외부 뉴스 파일럿

2026-12-05 실행 결과다. 실제 신규 수집, 이전 실수집 자료, 오프라인 검증을 구분한다. 키 발급이나 구매는 필요하지 않다. 이번에는 브라우저 자동화로 기사를 수집하지 않았다.

| 구분 | 참세상 | GDELT |
|---|---:|---:|
| 이번 실호출 신규 적재 | 9 | 0 — 연결 오류·HTTP 429 |
| 이전 실수집 보존 | 0 | 11 |
| 현재 고유 문서 | 9 | 11 |
| 기존 사건 근거 연결 | 기사 5건 → 사건 4개 | 0 |
| 검토 대기 | 4 — 결정일 불명확 | 11 — 발행시각 미제공 |
| 같은 범위 재실행 | 실호출·Supabase 모두 중복 9, 신규 문서·근거·검토 0 | 재실호출 실패. 이전 실제 캡처의 오프라인 2회 재처리는 중복 11, 신규 문서·근거·검토 0 |

참세상은 2022-01-01~2026-12-05, 검색어 `기준금리`의 공식 API 결과 29건에서 한국은행 기준금리 관련 9건을 선별했다. 전체 역사 자료의 완전 수집을 의미하지 않는다. GDELT의 기존 11건은 2026-11-25~2026-11-27 범위에서 같은 날 앞서 실제 수집한 자료다. 누적 20건이며 이번에 20건을 새로 수집한 것은 아니다.

## 연결 예시

- [금리는 두 달 연속 올랐다, 월급은 석 달째 뒷걸음쳤다](https://newscham.net/117121/): 기사 공개 `2026-08-27T08:26:19Z`. 본문의 명시적 `27일`·금리 인상·`3.00%`를 공식 결정과 대조해 `KR:BOK:RATE_DECISION:2026-08-27`에 연결했다.
- [최저임금보다 낮은 기본급, 급식실이 멈춘 이유](https://newscham.net/130233/)와 [미국 ‘과잉생산 관세’, 근거는 “한국 노동자 월급이 너무 낮다”](https://newscham.net/130229/): 두 기사 본문의 `26일`·`3.25%` 인상 언급을 같은 `KR:BOK:RATE_DECISION:2026-11-26`에 각각 보존했다.

연결 5건은 발표 후 해설·맥락 근거인 `context`다. 기사 수만큼 사건을 생성하지 않았으며, 최초 결정 속보로 취급하지 않았다. 기관은 `KR:BOK`, 사건 유형은 기존 `MONETARY_POLICY.RATE_DECISION`을 쓴다. 명시적 날짜·방향을 추출하고 현재 Supabase의 공식 사실과 다시 비교한다. 가까운 금통위 날짜를 추측해서 연결하지 않는다.

기존 금통위 사건 40건·공식 금리 사실 80건은 유지됐고, 사실 행 전체의 전후 해시는 `650047376701e194db1a898316074114`로 동일하다. 문서·승인 근거·검토 항목의 중복 그룹은 각각 0이다. 다른 AIR 작업의 사건·자료는 집계 범위에서 제외했다.

## 새 PowerShell 터미널에서 재실행

```powershell
Set-Location -LiteralPath 'C:\Users\KDA\Documents\ChatGPT\2차 프로젝트(air)'
python -m pip install -r air-news/requirements.txt

python air-news/air_news_collect.py --source-policy air-news/newscham-policy.json --start 2022-01-01 --end 2026-12-05 --limit 20
python air-news/air_news_collect.py --source-policy air-news/newscham-policy.json --start 2022-01-01 --end 2026-12-05 --limit 20

python air-news/air_news_collect.py --source-policy air-news/gdelt-policy.json --start 2026-11-25 --end 2026-11-27 --limit 20
python air-news/air_news_collect.py --source-policy air-news/gdelt-policy.json --start 2026-11-25 --end 2026-11-27 --limit 20

python -m unittest discover -s air-news -p 'test_*.py' -q
```

위 수집 명령은 로컬 저장과 적재용 `service.sql` 생성까지 수행한다. 이번 Supabase 실적재는 연결된 Supabase 도구로 완료했다. 새 터미널에서 DB까지 자동 적재하려면 권한 있는 서버용 `AIR_DATABASE_URL`을 **프로세스 환경변수**로 설정하고 수집 명령 끝에 `--apply-supabase`를 추가한다. 기사 수집 자체에는 API 키가 필요 없다. 뉴스 수집기는 ECOS 키를 읽지 않는다.

이미 수집한 실행을 적재하려면 환경변수가 설정된 터미널에서 아래 명령을 쓴다. `실행_ID`는 수집 명령이 출력한 `run_id`로 바꾼다. 직접 DB 접속 경로는 이번 환경에 연결 문자열이 없어 실접속 검증하지 못했고, 같은 SQL을 연결 도구로 실제 검증했다.

```powershell
python air-news/publish_batch.py --run air-news/data/runs/실행_ID
```

GDELT 실패 응답을 성공으로 처리하지 않는다. HTTP 429 이후에는 `Retry-After`를 읽고 다음 프로세스에도 대기 기한을 보존한다. 헤더가 없거나 올바르지 않으면 60초를 적용한다. 대기 중 실행은 HTTP 요청 없이 `SOURCE_RATE_LIMIT_COOLDOWN` 실패를 기록하며, 성공 체크포인트는 전진하지 않는다. 이번 GDELT 재호출 세 번은 네트워크 실패, HTTP 429, 연결 오류로 끝났으며 모두 Supabase 실행·오류 테이블에 기록했다. 최신 API 어댑터는 연결·TLS·프록시·시간 초과를 구분하고 키나 응답 본문을 오류에 남기지 않는다.

## 저장·이용 범위

- 참세상: [편집규약 제24조](https://newscham.net/about/)의 ‘정보공유라이선스 2.0: 영리금지’와 사용자가 명시한 AIR 비영리 목적을 적용했다. 출처·원문 링크·라이선스를 보존한다. 별도 제한 표시는 본문 분석을 보류하고 인용 블록·이미지·첨부는 제외한다. 허용된 본문은 로컬 Parquet/DuckDB에서만 분석하며 Supabase에는 보내지 않는다.
- GDELT: [공식 이용 조건](https://www.gdeltproject.org/about.html#termsofuse)에 따라 제공 메타데이터와 GDELT 출처 표시를 보존한다. 원 언론사 도메인·기사 URL을 각각 유지하고, 원문 페이지·본문·이미지는 요청하지 않는다. `seendate`는 `source_seen_at`에 저장하고 발행시각은 NULL로 유지한다.
- 원시·분석 데이터: `air-news/data/news.duckdb`, 실행별 `raw_metadata.parquet`, `analysis.parquet`. 서비스 자료: 기존 Supabase 문서·사건 근거·검토 큐·출처·실행·체크포인트·오류 테이블을 재사용했다. 새 스키마는 만들지 않았다.
- 테스트: 합성 응답을 사용한 단위 테스트 64개 통과. 실제 참세상 수집과 실제 Supabase 재실행 검증은 별도다. GDELT 오프라인 검증은 아래 명령으로 이전 실제 수집 자료를 재처리하며, 새 실호출이나 Supabase 적재를 수행하지 않는다.

```powershell
python air-news/verify_gdelt_capture.py --run air-news/data/runs/9a69c5c5-a739-41d0-adb0-35d34ea0b56e --output air-news/data/external-pilot/gdelt-offline-replay.json
```

## 검증 자료

- `external-verification-report.json`: 실제·이전·오프라인 결과를 구분한 요약.
- `verify_external_service.sql`: 출처별 문서·연결·검토·중복·공식 사실 해시·실행·체크포인트의 읽기 전용 확인 SQL.
- `data/external-pilot/`: Supabase 검증 결과, 작업 전 기준값, GDELT 오프라인 재처리 및 동일 실수집 영수증의 `already_applied` 확인 결과.
- 참세상 첫 성공: `39285413-f652-427e-b9a3-ff56c3132d36`. 같은 범위 두 번째 성공: `bb4db330-be1b-4c8e-be40-5c4bfc70a04a`. 실행 폴더마다 manifest·Parquet·적재 SQL·Supabase 영수증이 있다.

ECOS는 `air-ecos/data`와 그 안의 manifest가 아직 없어 완료로 간주하지 않았다. 뉴스 작업 때문에 ECOS를 재호출하거나 키를 읽지 않았다. 자동 실행 스케줄러 배포와 시장 전체 실시간 속보의 전달 보장은 이번 검증 범위에 포함하지 않는다.

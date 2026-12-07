# 흐름 1 — 실시간 뉴스 수집·분류·적재

규칙 버전 `bok-rate-rules-v4`. **실행 중 LLM이 분류하지 않는다.** Python의 표현·날짜·수치 규칙으로 처리한다.

## 실행
```powershell
pip install -r requirements.txt
python air_news_collect.py --source-policy newscham-policy.json --start 2022-01-01 --end 2026-12-05 --limit 20
python air_news_collect.py --source-policy gdelt-policy.json --start 2026-11-25 --end 2026-11-27 --limit 20
python -m unittest discover -p 'test_*.py' -q
```
CLI 기본 출처 정책은 한국은행 RSS다. 외부 뉴스를 받으려면 `--source-policy`를 **반드시** 지정한다.
로컬 저장과 `service.sql` 생성까지 한다. 권한 있는 DB 연결이 있으면 `--apply-supabase`를 붙인다.

이전 GDELT 실자료만 오프라인 재검증:
```powershell
python verify_gdelt_capture.py --run <로컬 data/runs/9a69c5c5-...> --output <결과.json>
```

## 코드 위치
| 함수·파일 | 담당 |
|---|---|
| `normalize_url`, `stable_hash` | 문서 식별과 내용 버전 |
| `rss_metadata`, `gdelt_metadata`, `wordpress_metadata` | 출처별 입력 어댑터 |
| `ArticleTextParser` | 허용 본문에서 스크립트·이미지·인용 블록 제외 |
| `classify`, `extract_document` | **기준금리 전용** 추출·단계 분류 |
| `match`, `read_snapshot` | **기준금리 전용** 공식 자료 대조 |
| `open_store`, `save_local` | DuckDB 중복 방지, 분석 기록, Parquet 발행 |
| `run` | 수집·선별·실행·오류·체크포인트 |
| `service_batch.sql` | DB 재검증과 원자적 적재 |
| `publish_batch.py` | 이미 수집한 실행의 SQL 생성·적재 |
| `record_service_result.py` | 연결 도구로 적용한 결과를 로컬 manifest에 반영 |

## 출처별 이용 범위
| 출처 | 범위 | 시각 처리 |
|---|---|---|
| 참세상 WordPress API | 비영리 범위의 메타데이터와 허용 본문. 출처·원문 링크·라이선스 보존 | `date_gmt`=발행, `modified_gmt`=수정으로 분리 |
| GDELT DOC API | API가 주는 제목·링크·원 언론사. 원 기사 페이지·본문·이미지는 요청하지 않음 | `seendate`는 색인 관측시각(`source_seen_at`). 발행시각으로 쓰지 않음 |
| 한국은행 RSS | 공식 자료 파일럿 | 외부 언론 기사와 구분 |
| 네이버 검색 API | **조회 전용.** 적재·분류 경로에 연결하지 않음 | - |
| 뉴스토어 | **유료 구매 제외로 비활성.** 코드(`newstore_api.py`)는 `air_news_collect.py`가 최상위에서 import 하므로 저장소에 남겨 둔다. 정책 파일로 켜지 않는 한 호출되지 않는다 | - |

출처의 허용 범위를 다른 출처로 확대 해석하지 않는다. 브라우저 자동화와 증권사 리포트는 쓰지 않는다.

## 상태
- 분류 가능: `MONETARY_POLICY.RATE_DECISION` / `KR:BOK` **only**
- 실적: 참세상 9건 적재, 기사 5건 → 기존 사건 4개에 `context` 연결, 4건 검토 대기. GDELT 11건 보존(발행시각 없음)
- `service_batch.sql`에도 `KR:BOK:RATE_DECISION`, `BOK_BASE_RATE` 조건이 박혀 있다. 상수만 바꿔 다른 지표에 쓸 수 있는 범용 구현이 **아니다**
- 상시 스케줄러 미배포. HTTP 429는 `Retry-After`와 프로세스 간 유지되는 대기 기한을 지원하며, 유효 헤더가 없으면 60초를 적용한다
- 실패는 실행·오류 테이블에 남기고 **성공 체크포인트는 전진하지 않는다**

## 다른 유형으로 확장할 때
| 재사용 | 유형마다 새로 만들 것 |
|---|---|
| 인증 비밀 처리, HTTP 오류·호출 제한, 실행 기록, 저장 | API 계약, 본문 이용 범위 |
| 제공사 ID·내용 해시·출처 보존 | 기관·지표·대상 기간·발표 회차·단계의 의미 |
| 후보 생성 → 모호하면 검토 큐 | 지표별 수치·단위·비교 기준·표현 규칙 |
| 공식 값 우선, 충돌 보류, 현재 DB 재확인 | 날짜·방향 대조를 지표별 기간·차원·회차 대조로 교체 |
| Parquet/DuckDB와 서비스 DB 분리, 원자적 적재, 중복 방지 | 사건·버전·사실 작성 규칙 |

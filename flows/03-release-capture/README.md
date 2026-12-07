# 흐름 3 — 예정 시각 도달 → 공식 자료 수집

예정된 발표 시각에 기관 원문을 받아 회차·수치·시각을 확정한다. **현재는 과거 백필만 구현됐고 예정 시각 트리거가 없다.**

## 코드는 `shared/ecos` 에 있다

이 흐름의 코드(`priority_release_times.py`, `official_release_archive.py`, `parse_release_vintages.py`, `yonhap_rate_times.py` 등)는 **`shared/ecos`** 에 있다. ECOS 지표 수집과 같은 헬퍼(`canonical`, `digest`, `period_bounds`, `sql_literal`)를 쓰고 서로를 import 하기 때문에 한 폴더에 둔다. 흐름별로 쪼개면 import 가 끊긴다.

## 전제

- Python 3.10 이상
- `cd ../../shared/ecos && pip install -r requirements.txt`. `olefile` 은 한글(hwp) 첨부 파싱에만 쓰므로 없어도 나머지는 돈다
- `ECOS_API_KEY` (`shared/ecos/.env` 또는 프로세스 환경)

## 실행 (순차 실행. 동시에 돌리지 않는다)
```powershell
cd ../../shared/ecos
python priority_release_times.py                      # 중요 지표 발표 시각
python priority_release_times.py --yonhap-times       # 기준금리: 연합뉴스 1보 시각
python priority_release_times.py --yonhap-times --refresh   # 메타데이터 재요청
python verify_release_times.py
python official_release_archive.py                    # 원 발표문 보관
python parse_release_vintages.py                      # 원문에서 수치 추출
python prepare_macro_service.py                       # 서비스 적재 SQL 생성
python verify_macro_archive.py
```
생성된 `service.sql`을 연결된 Supabase 도구로 적용하고 영수증을 보관한다.
운영 DB에는 `db/migrations/08~10`이 이미 적용되어 있다. **기존 테이블 생성 SQL을 다시 실행하지 않는다.**

## 발표 시각 규칙 (`priority-release-times-v2`)
| 구분 | 처리 |
|---|---|
| 공식 원문에 시각이 있음 | 그 시각을 쓴다. `time_kind='official_document'` |
| 기준금리 | 원 결정 시각 미확정. **연합뉴스 1보 최초 송고 시각을 대용**으로 쓴다. `time_kind='yonhap_first_bulletin_proxy'`, `first_public_posting_proven=false` |
| RSS pubDate | **발표 시각으로 쓰지 않는다.** 참고 메타데이터로만 둔다 |
| 게시판 날짜 ≠ 원문 시점 | `board_date`와 `release_at`을 분리한다 (수출입 25건, CPI 1건에서 발생) |
| 시각 미확인 | 날짜 정밀도를 유지한다. 임의 시각을 붙이지 않는다 |

- `article:published_time`을 초 단위로 보존하고 수정 시각은 따로 보관한다. 수정 시각으로 대체하지 않는다
- PPI는 인터넷 매체 보도 허용 시각과 석간 지면 시각을 구분한다
- 한국은행의 실제 배포 시각이나 시장의 절대 최초 인지 시각을 증명한 것이 **아니다**

## 실적
- 로컬 180건 (공식 원문 시각 140 + 연합뉴스 대용 40), 최초 발표창용 179건
- Supabase 최근 1년 36건 (시각 28 + 금리 대용 8)
- 기준금리 40회 전부 1보 원문 메타데이터 확인. 동결 25·인상 11·인하 4, 공식 결정문과 날짜·금리·방향 일치
- 원 발표문 522개·527회차·명시 수치 1,331건 로컬 보관. Supabase에는 발표일 최근 1년의 103개·104회차·248건
- 오프라인 테스트 71개 통과. 원본/증거 263개 해시 검사 통과

## 미구현
- **예정 시각 트리거.** 지금은 사람이 기간을 주고 돌린다
- 발표 직전 폴링 간격 조절, 발표가 안 나왔을 때 재시도·포기 기준
- 2026년 7월 월간 수출입 최초 발표 자료 미확보. 산업통상부 2026-08-01 11:00 상세 자료는 **최초 발표 시각으로 대체하지 않는다**
- 거시 외 공시 원문 파싱 (실적·배당 등)
- 검색 후보 530개 중 지역별 국제수지 5·기업규모별 무역 2·주택 참고 1은 대상에서 제외했다 (원본은 보존)

-- family -> type_code 매핑 검증용 입력 추출
-- analysis/event-reaction/verify_family_map.py 에 넣는다.
--
--   psql ... -c "\copy (쿼리1) to 'families.csv' csv header"
--   psql ... -c "\copy (쿼리2) to 'type_codes.csv' csv header"
--   python verify_family_map.py --families families.csv --type-codes type_codes.csv

-- 쿼리 1: 반응 분석이 실제로 가진 family
select distinct family
  from air.index_reaction_profiles
 order by 1;

-- 쿼리 2: 사건 유형 (거시발표·통화정책만 추려도 된다)
select type_code
  from air.event_types
 where type_code like 'MACRO_RELEASE.%'
    or type_code = 'MONETARY_POLICY.RATE_DECISION'
 order by 1;

-- 참고: 지금 발행이 막혀 있는 이유를 한눈에 본다
--   horizon_days=2 는 서비스 테이블 CHECK 에 받을 값이 없다
select horizon_days, count(*) as 행수,
       count(*) filter (where stars is not null) as 별점있음
  from air.index_reaction_profiles
 group by horizon_days
 order by horizon_days;

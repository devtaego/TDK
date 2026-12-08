-- 24: 시장 지표(환율·시장금리)용 사건 유형. air.economic_series.type_code 가 event_types 를 참조한다.
-- pipeline/ecos_market 의 KR_USDKRW_CLOSE·KR_KTB_3Y·KR_KTB_10Y 를 올리기 전에 한 번 적용한다.
-- 기존 MARKET_OBSERVATION(이상 신호)·MACRO_RELEASE(발표 통계)와 섞지 않으려고 새 묶음을 쓴다.
begin;
insert into air.event_types (type_code, family_code, label_ko) values
    ('MARKET_DATA.FX_RATE', 'MARKET_DATA', '환율'),
    ('MARKET_DATA.INTEREST_RATE', 'MARKET_DATA', '시장금리')
on conflict (type_code) do nothing;
commit;

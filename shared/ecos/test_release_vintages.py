from decimal import Decimal
import unittest

from official_release_archive import classify_release,source_title,decode_js_href
from parse_release_vintages import extract_values,annual_revision_values,population_thousands
from prepare_macro_service import publication_time
from datetime import date


class ReleaseVintageTests(unittest.TestCase):
    def test_quarter_and_stage(self):
        self.assertEqual(classify_release('2026년 3/4분기 실질 국내총생산(속보)','GDP'),
          [{'period_key':'2026Q3','cycle':'Q','release_stage':'advance'}])
        self.assertEqual(classify_release('2026년 2/4분기 국민소득(잠정)','GNI')[0]['release_stage'],'preliminary')

    def test_two_annual_rounds_remain_separate(self):
        self.assertEqual(classify_release('2024년 국민계정(확정) 및 2025년 국민계정(잠정)','NATIONAL_ACCOUNTS'),
          [{'period_key':'2024','cycle':'A','release_stage':'final'},{'period_key':'2025','cycle':'A','release_stage':'preliminary'}])

    def test_monthly_housing_title(self):
        self.assertEqual(classify_release('26.10월 전국주택가격동향','HOUSING')[0]['period_key'],'202610')
        self.assertEqual(classify_release('「’21.11월 전국주택가격동향」','HOUSING')[0]['period_key'],'202111')
        self.assertEqual(classify_release('[보도참고자료] 24.3월 전국주택가격동향조사','HOUSING')[0]['period_key'],'202403')
        self.assertEqual(classify_release('’21년 연간 및 12월 수출입 현황','TRADE')[0]['period_key'],'202112')

    def test_partial_month_trade_and_commentary_excluded(self):
        self.assertFalse(source_title('2026년 10월 1일~20일 수출입 현황 [잠정치]','TRADE'))
        self.assertFalse(source_title('2026년 3분기 실질 국내총생산(속보) 기자설명회','GDP'))
        self.assertTrue(source_title('2026년 10월 월간 수출입 현황 [확정치]','TRADE'))
        self.assertFalse(source_title('2026년 8월 기업규모별 수출입 현황','TRADE'))
        self.assertFalse(source_title('2025년 지역별 국제수지(잠정)','BOP'))

    def test_direction_stops_at_the_first_stated_direction(self):
        values=extract_values('CPI','소비자물가지수는전년동월대비2.9%상승.전월비는하락','M')
        self.assertEqual(values[0]['value'],'2.9')

    def test_shared_decline_direction(self):
        values={v['metric_code']:v['value'] for v in extract_values('PPI','생산자물가지수는전월대비0.1%,전년동월대비2.5%각각하락','M')}
        self.assertEqual(values['KR_PPI_MOM'],'-0.1')
        self.assertEqual(values['KR_PPI_YOY'],'-2.5')

    def test_only_documented_javascript_wrapper_is_decoded(self):
        self.assertEqual(decode_js_href("javascript:addSearchParam('/board.es?bid=213');"),'/board.es?bid=213')
        self.assertIsNone(decode_js_href("javascript:other('/unsafe')"))

    def test_gdp_gdi_are_not_mixed_and_negative_consumption(self):
        text='실질 국내총생산(GDP)은 전기대비 1.0% 성장, 전년동기대비 3.4% 성장. 실질 국내총소득(GDI)은 전기대비 3.4% 증가. 민간소비는 전기대비 0.2% 감소'
        values={x['metric_code']:Decimal(x['value']) for x in extract_values('GDP',text,'Q')}
        self.assertEqual(values,{'KR_GDP_QOQ':Decimal('1.0'),'KR_GDP_YOY':Decimal('3.4'),'KR_PRIVATE_CONSUMPTION_QOQ':Decimal('-0.2')})

    def test_missing_gdp_rate_is_not_filled_with_gni(self):
        values=extract_values('GDP','실질 국내총생산은 증가하였다. 실질 국민총소득(GNI)은 전기대비 3.1% 증가','Q')
        self.assertNotIn('KR_GDP_QOQ',{x['metric_code'] for x in values})

    def test_revision_note_does_not_take_the_next_sector_rate(self):
        values=extract_values('GNI','민간소비(+0.1%p)상향수정□제조업은전기대비3.9%증가□민간소비는전기대비0.6%증가','Q')
        self.assertEqual(values[0]['value'],'0.6')

    def test_population_unit(self):
        self.assertEqual(population_thousands('취업자는2,917만9천명'),Decimal('29179'))
        self.assertEqual(population_thousands('취업자는2,917만9,000명'),Decimal('29179'))

    def test_adult_employment_does_not_take_oecd_rate(self):
        text=('15세이상취업자는2,917만9천명증가○15~64세계절조정고용률은70.2%'
              '□2026년10월15세이상취업자는2,917만9천명으로13만9천명증가하였고,고용률은63.3%로하락')
        values={v['metric_code']:v['value'] for v in extract_values('LABOR',text,'M')}
        self.assertEqual(values['KR_EMPLOYMENT_RATE_NSA'],'63.3')

    def test_housing_sales_does_not_take_rent_rate(self):
        values=extract_values('HOUSING','매매가격동향 개황(Overview) 주택가격동향 전국 0.28% 수도권0.57% 전세가격동향 전국0.34%','M')
        self.assertEqual(values[0]['metric_code'],'KR_HOUSE_PRICE_ALL_NATIONAL_MOM')
        self.assertEqual(values[0]['value'],'0.28')
        values=extract_values('HOUSING','매매가격동향 주택가격동향 개황(Overview) 전국 -0.77%','M')
        self.assertEqual(values[0]['value'],'-0.77')
        values=extract_values('HOUSING','전국(The Whole Country) -0.77 -0.50 -0.88 -1.00 0.05 1.88','M')
        self.assertEqual(values[0]['value'],'-0.77')

    def test_cpi_rate_and_index_are_separate(self):
        values={x['metric_code']:x for x in extract_values('CPI','소비자물가지수는120.40(2020=100)으로전월대비0.3%하락,전년동월대비2.7%상승','M')}
        self.assertEqual(values['KR_CPI_INDEX']['unit'],'2020=100')
        self.assertEqual(Decimal(values['KR_CPI_MOM']['value']),Decimal('-.3'))
        self.assertEqual(Decimal(values['KR_CPI_YOY']['value']),Decimal('2.7'))

    def test_bop_rounding_and_sign(self):
        value=extract_values('BOP','경상수지는16.1억달러적자를기록','M')[0]
        self.assertEqual(Decimal(value['value']),Decimal('-1610'))
        self.assertEqual(Decimal(value['rounding_tolerance']),Decimal('5'))

    def test_annual_old_and_revised_columns(self):
        text='2024년(종전) 2024년(수정)\nⅠⅡⅢⅣ연간 ⅠⅡⅢⅣ연간\n￭전기대비(SA)\n(%) 1.2 -0.2 0.1 0.1 2.0 1.0 -0.2 0.1 0.2 2.2\n￭전년동기대비\n(%) 3.4 2.2 1.4 1.1 2.0 3.6 2.6 1.6 1.1 2.2\n'
        values=annual_revision_values(text,'2024')
        self.assertEqual(len(values),8)
        self.assertEqual(values[0]['value'],'1.0')
        self.assertEqual(values[3]['value'],'0.2')
        self.assertEqual(values[4]['value'],'3.6')
        self.assertEqual(values[-1]['period_key'],'2024Q4')
        self.assertEqual(annual_revision_values(text,'2025'),[])

    def test_annual_headline_not_assigned_to_two_years(self):
        self.assertEqual(extract_values('NATIONAL_ACCOUNTS','2024년확정및2025년잠정.실질GDP는전년대비1.1%성장','A'),[])

    def test_explicit_publication_time(self):
        self.assertEqual(publication_time('이 자료는 2022년 11월 8일 08:00 이후부터 취급하여 주십시오.',date(2022,11,8)),'2022-11-08T08:00:00+09:00')
        self.assertEqual(publication_time('보도시점 2026.12.2.(수)08:00',date(2026,12,2)),'2026-12-02T08:00:00+09:00')
        self.assertIsNone(publication_time('2026년11월통계',date(2026,12,2)))
        self.assertIsNone(publication_time('이자료는11월8일08:00이후',date(2022,11,9)))

    def test_benchmark_final_years_require_explicit_source_label(self):
        title='국민계정 2020년 기준년 1차 개편 결과(2000~23년)'
        self.assertEqual(classify_release(title,'NATIONAL_ACCOUNTS','2022년 확정, 2023년 잠정 추계결과를 반영'),
          [{'period_key':'2022','cycle':'A','release_stage':'final'},{'period_key':'2023','cycle':'A','release_stage':'preliminary'}])
        self.assertEqual(classify_release(title,'NATIONAL_ACCOUNTS')[0]['release_stage'],'benchmark_revision')


if __name__=='__main__':unittest.main()

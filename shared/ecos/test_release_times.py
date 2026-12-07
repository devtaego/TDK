from datetime import date
import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile
from priority_release_times import timestamp_matches,resolve


class ReleaseTimeTests(unittest.TestCase):
    def one(self,text,day):
        matches=timestamp_matches(text,date.fromisoformat(day))
        self.assertEqual(len(matches),1)
        return matches[0]

    def test_old_cpi_release_label(self):
        r=self.one('보도 일시 2022. 2. 4.(금) 08:00 배포 일시 2022. 2. 3.(목) 12:00','2022-02-04')
        self.assertEqual(r['release_at_kst'],'2022-02-04T08:00:00+09:00')

    def test_bok_embargo_with_year_in_heading(self):
        r=self.one('2022년 1월 25일 공보. 이 자료는 1월 25일 08:00 이후부터 취급 가능','2022-01-25')
        self.assertEqual(r['release_at_utc'],'2022-01-24T23:00:00+00:00')

    def test_board_upload_day_is_preserved_separately(self):
        r=self.one('보도시점 배포즉시 배포 2026.5.1.(금)09:00','2026-05-06')
        self.assertEqual(r['release_at_kst'],'2026-05-01T09:00:00+09:00')
        self.assertEqual(r['time_kind'],'distribution_immediate')

    def test_unlabelled_clock_and_press_conference_not_used(self):
        self.assertEqual(timestamp_matches('배포시부터 취급. 기자간담회 2022.1.14.11:10; 전화 02-759-4015',date(2022,1,14)),[])

    def test_immediate_distribution_without_clock_stays_missing(self):
        self.assertEqual(timestamp_matches('이 자료는 배포시부터 취급하여 주시기 바랍니다.',date(2022,1,14)),[])

    def test_outdated_or_invalid_dates_not_used(self):
        for text in ['보도시점2026.2.30.08:00','보도일시2026.1.1.24:00','보도시점2025.1.1.08:00']:
            self.assertEqual(timestamp_matches(text,date(2026,1,1)),[])

    def test_release_and_distribution_not_mixed(self):
        r=self.one('배포2026.1.1.07:00 보도시점2026.1.2.08:00','2026-01-02')
        self.assertEqual(r['release_at_kst'],'2026-01-02T08:00:00+09:00')

    def test_old_header_has_clock_then_distribution_date(self):
        r=self.one('보도일시09:00시부터보도하여주시기바랍니다.배포일시2022.3.1.(화)','2022-03-02')
        self.assertEqual(r['release_at_kst'],'2022-03-01T09:00:00+09:00')

    def test_immediate_release_with_instruction(self):
        r=self.one('보도일시배포즉시보도해주시기바랍니다.배포일시2022.8.1.(월)09:00','2022-08-01')
        self.assertEqual(r['time_kind'],'distribution_immediate')

    def test_colon_after_release_label(self):
        r=self.one('보도시점:2026.8.1.(토)09:00','2026-08-01')
        self.assertEqual(r['release_at_kst'],'2026-08-01T09:00:00+09:00')

    def test_hwp_preview_table_cell_delimiters(self):
        r=self.one('<보도시점><배포즉시><배포><2023.10.1.(일)09:00>','2023-10-01')
        self.assertEqual(r['release_at_kst'],'2023-10-01T09:00:00+09:00')

    def test_immediate_reporting_permitted_header(self):
        r=self.one('<보도일시><배포즉시보도가능><배포일시><2022.10.1.(토)09:00>','2022-10-04')
        self.assertEqual(r['release_at_kst'],'2022-10-01T09:00:00+09:00')

    def test_board_date_one_month_after_original_header(self):
        r=self.one('보도시점2026.2.3.(화)08:00 배포2026.2.3.(화)07:30 2026년1월소비자물가동향','2026-03-06')
        self.assertEqual(r['release_at_kst'],'2026-02-03T08:00:00+09:00')

    def test_conflicting_official_times_remain_visible(self):
        found=timestamp_matches('보도시점2026.1.2.08:00 보도일시2026.1.2.09:00',date(2026,1,2))
        self.assertEqual(len({x['release_at_kst'] for x in found}),2)

    def resolve_header(self,family,text):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'synthetic-header.txt';path.write_text(text,encoding='utf-8')
            record={'family':family,'board_date':'2026-08-01','text':text,
              'pdf_ref':str(path),'page_ref':None,'canonical_url':'https://www.bok.or.kr/'}
            return resolve(record,{})

    @patch('priority_release_times.rate_feed_references')
    def test_rss_clock_does_not_become_decision_time(self,feeds):
        feeds.return_value={'2026-08-01':{'published_at_kst':'2026-08-01T10:30:00+09:00'}}
        r=self.resolve_header('RATE','이자료는배포시부터취급가능')
        self.assertIsNone(r['release_at_kst'])
        self.assertFalse(r['eligible_for_primary_release_window'])
        self.assertIsNotNone(r['metadata_reference'])

    def test_later_full_report_is_not_the_initial_release(self):
        r=self.resolve_header('TRADE_DETAIL','보도시점2026.8.1.(토)11:00')
        self.assertIsNotNone(r['release_at_kst'])
        self.assertEqual(r['release_role'],'followup_full_report')
        self.assertFalse(r['eligible_for_primary_release_window'])


if __name__=='__main__':unittest.main()

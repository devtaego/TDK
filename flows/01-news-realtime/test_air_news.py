import argparse
import contextlib
from datetime import date
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock
from types import SimpleNamespace

import requests

import air_news_collect as news


def document(title, *, provider='fixture_a', url='https://fixture.invalid/news/1',
             published='2026-11-26T02:00:00+00:00', day='2026-11-26'):
    doc = dict(provider=provider, publisher=provider, source_kind='news', external_id=url,
               canonical_url=news.normalize_url(url), title=title, published_at=published,
               published_date=day, time_precision='second', observed_at='2026-12-05T09:00:00+00:00')
    doc['payload_hash'] = news.stable_hash({k: doc[k] for k in ('title','canonical_url','published_at')})
    return doc


class RulesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.decisions, cls.identities = news.read_snapshot(news.ROOT / 'official-snapshot.json')

    def outcome(self, title, **kwargs):
        doc = document(title, **kwargs)
        return news.match(doc, news.classify(doc), self.decisions, self.identities)

    def test_actual_hike(self):
        a = self.outcome('한국은행 2026년 11월 26일 기준금리 3.25%로 인상 결정')
        self.assertEqual((a['report_phase'],a['direction'],a['disposition']),('decision_report','hike','linked'))

    def test_hold_and_cut(self):
        for title, day, direction in [('한은 2026.10.22 기준금리 3.00% 동결','2026-10-22','hold'),
                                      ('한은 2024.10.11 기준금리 3.25% 인하','2024-10-11','cut')]:
            a = self.outcome(title,day=day,published=day+'T02:00:00+00:00')
            self.assertEqual((a['direction'],a['disposition']),(direction,'linked'))

    def test_forecast_is_not_decision(self):
        a = self.outcome('금통위 2026.11.26 기준금리 동결 전망')
        self.assertEqual(a['report_phase'],'pre_announcement_forecast')
        self.assertIsNone(a['direction'])
        self.assertEqual(a['disposition'],'review')

    def test_mixed_future_claim(self):
        a = self.outcome('한국은행 2026.11.26 금리 인상 결정…추가 인상 전망')
        self.assertEqual(a['report_phase'],'mixed')
        self.assertEqual(a['disposition'],'review')

    def test_commentary(self):
        a = self.outcome('한국은행 2026.11.26 금리 인상 배경 해설',day='2026-11-27',published='2026-11-27T02:00:00+00:00')
        self.assertEqual((a['report_phase'],a['disposition']),('post_announcement_commentary','linked'))

    def test_no_date_no_nearest_meeting(self):
        a = self.outcome('한은 기준금리 인상')
        self.assertIsNone(a['decision_date'])
        self.assertEqual(a['reason'],'AMBIGUOUS_DATE')

    def test_today_is_explicit(self):
        a = self.outcome('오늘 한국은행 기준금리 인상')
        self.assertEqual(a['decision_date'],'2026-11-26')
        self.assertEqual(a['disposition'],'linked')

    def test_conflicts_do_not_link(self):
        self.assertEqual(self.outcome('한국은행 2026.11.26 기준금리 동결')['reason'],'OFFICIAL_DIRECTION_CONFLICT')
        self.assertEqual(self.outcome('한국은행 2026.11.26 기준금리 9.99% 인상')['reason'],'OFFICIAL_RATE_CONFLICT')

    def test_conflicting_directions_ambiguous(self):
        self.assertEqual(self.outcome('한국은행 2026.11.26 금리 인상과 인하')['reason'],'DIRECTION_NOT_IN_METADATA')

    def test_multiple_dates(self):
        a = self.outcome('한국은행 기준금리 2026.11.26 인상, 2026.10.22 동결과 비교')
        self.assertIsNone(a['decision_date'])
        self.assertEqual(a['disposition'],'review')

    def test_invalid_date(self):
        self.assertEqual(self.outcome('한은 2026.02.30 기준금리 인상')['date_basis'],'invalid_explicit_date')

    def test_foreign_bank_ignored(self):
        self.assertEqual(self.outcome('미 연준 오늘 기준금리 인하')['disposition'],'ignored')

    def test_two_central_banks_need_review(self):
        a=self.outcome('오늘 한은과 미 연준 기준금리 동결 비교')
        self.assertEqual(a['institution'],'ambiguous')
        self.assertEqual(a['disposition'],'review')

    def test_official_identity_has_separate_provenance(self):
        doc = document('통화정책방향(2026.11.26)',provider='bok_policy_release',
                       url='https://www.bok.or.kr/portal/bbs/P0000559/view.do?nttId=11067084')
        doc.update(external_id='11067084',source_kind='official_release')
        extracted = news.classify(doc)
        self.assertIsNone(extracted['direction'])
        a = news.match(doc,extracted,self.decisions,self.identities)
        self.assertEqual(a['direction_basis'],'existing_official_evidence')
        self.assertEqual(a['disposition'],'linked')
        self.assertEqual(news.match(doc,extracted,self.decisions,[])['reason'],'DIRECTION_NOT_IN_METADATA')

    def test_external_source_cannot_use_official_identity(self):
        a = self.outcome('한국은행 통화정책방향 2026.11.26')
        self.assertEqual(a['disposition'],'review')


class StorageTest(unittest.TestCase):
    def test_url_identity(self):
        self.assertEqual(news.normalize_url('https://www.bok.or.kr/portal/bbs/P0000559/view.do?menuNo=200690&nttId=11067084&utm_source=x'),
                         'https://www.bok.or.kr/portal/bbs/P0000559/view.do?nttId=11067084')
        self.assertNotEqual(news.normalize_url('https://a.invalid/?id=1'),news.normalize_url('https://a.invalid/?id=2'))
        self.assertEqual(news.normalize_url('https://a.invalid/?id=1&utm_source=x#top'),'https://a.invalid/?id=1')

    def test_cp949_and_body_exclusion(self):
        text = '''<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><item>
        <title>통화정책방향(2026.11.26)</title><link>https://www.bok.or.kr/portal/bbs/P0000559/view.do?nttId=11067084</link>
        <pubDate>Thu, 26 Nov 2026 10:30:00 +0900</pubDate><description>NEVER_STORE_BODY</description></item></channel></rss>'''
        policy=json.loads((news.ROOT/'source-policy.json').read_text(encoding='utf-8'))
        docs,errors,receipt=news.rss_metadata(text.encode('cp949'),policy,'2026-12-05T09:00:00+00:00')
        self.assertEqual(receipt['encoding'],'cp949')
        self.assertFalse(errors)
        self.assertNotIn('NEVER_STORE_BODY',json.dumps(docs))
        self.assertEqual(docs[0]['published_at'],'2026-11-26T01:30:00+00:00')

    def test_unsafe_xml_rejected(self):
        with self.assertRaises(ValueError):
            news.parse_xml(b'<!DOCTYPE rss [<!ENTITY x "secret">]><rss/>')

    def test_two_publishers_and_replay(self):
        decisions,identities=news.read_snapshot(news.ROOT/'official-snapshot.json')
        docs=[document('한국은행 2026.11.26 기준금리 3.25% 인상 결정',url=f'https://fixture.invalid/{i}',provider=f'fixture_{i}') for i in range(2)]
        docs.append(document('금통위 2026.11.26 기준금리 동결 전망',url='https://fixture.invalid/forecast'))
        analyses=[news.match(d,news.classify(d),decisions,identities) for d in docs]
        with tempfile.TemporaryDirectory() as tmp:
            con=news.open_store(Path(tmp)/'news.duckdb')
            for count in range(2):
                run_id=str(count); dest=Path(tmp)/run_id; dest.mkdir()
                manifest=dict(run_id=run_id,stream_key='same',cursor={},errors=[])
                con.execute('INSERT INTO runs VALUES (?, ?, ?)',[run_id,'running','{}'])
                news.save_local(con,docs,analyses,manifest,dest)
                self.assertEqual(manifest['local_documents_written'],3 if count==0 else 0)
                self.assertEqual(manifest['local_links_written'],2 if count==0 else 0)
                self.assertEqual(manifest['local_reviews_written'],1 if count==0 else 0)
            self.assertEqual(con.execute('SELECT count(*) FROM links').fetchone()[0],2)
            self.assertEqual(con.execute('SELECT count(*) FROM reviews').fetchone()[0],1)
            self.assertEqual(con.execute('SELECT run_id FROM checkpoints').fetchone()[0],'1')
            con.close()

    def test_fixtures_cannot_publish(self):
        with self.assertRaises(ValueError):
            news.render_service_sql(dict(manifest=dict(mode='fixture')))

    def test_sql_quotes_untrusted_strings(self):
        sql=news.render_service_sql(dict(manifest=dict(mode='live_rss'),title="x'; DROP TABLE air.events; -- $air_ingest$"))
        # The DO delimiter must not be allowed to end the block from inside JSON.
        self.assertIn("x''; DROP",sql)
        self.assertNotIn('do $air_ingest$',sql)

    def test_collection_failure_is_recorded_without_cursor(self):
        with tempfile.TemporaryDirectory() as tmp:
            args=argparse.Namespace(source_policy=None,limit=20,start=date(2024,7,1),end=date(2026,12,5),
                output=Path(tmp),official_snapshot=news.ROOT/'official-snapshot.json',fixture=None,apply_supabase=False)
            with patch.object(requests.Session,'get',side_effect=requests.ConnectionError('secret_should_not_be_logged')):
                with contextlib.redirect_stdout(io.StringIO()),self.assertRaises(RuntimeError):
                    news.run(args)
            con=news.open_store(Path(tmp)/'news.duckdb')
            self.assertEqual(con.execute('SELECT status FROM runs').fetchone()[0],'failed')
            self.assertEqual(con.execute('SELECT count(*) FROM checkpoints').fetchone()[0],0)
            error=con.execute('SELECT error::VARCHAR FROM errors').fetchone()[0]
            self.assertNotIn('secret_should_not_be_logged',error)
            self.assertEqual(json.loads(error)['error_code'],'SOURCE_CONNECTION_ERROR')
            con.close()

    def test_network_failure_categories_redact_sensitive_details(self):
        for exc,code in [(requests.Timeout('private URL'), 'SOURCE_TIMEOUT'),
                         (requests.exceptions.ProxyError('user:password@proxy'), 'SOURCE_PROXY_ERROR'),
                         (requests.exceptions.SSLError('private certificate path'), 'SOURCE_TLS_ERROR'),
                         (requests.HTTPError('private response body'), 'SOURCE_HTTP_ERROR')]:
            error=news.source_request_error(exc)
            self.assertEqual(error.error_code,code)
            self.assertNotIn(str(exc),str(error))

    def test_retry_after_supports_delay_and_http_date(self):
        self.assertEqual(news.retry_after_seconds('120',now=0),120)
        self.assertEqual(news.retry_after_seconds('Thu, 01 Jan 1970 00:02:00 GMT',now=0),121)
        self.assertEqual(news.retry_after_seconds('private-invalid-header',now=0),60)

    def test_rate_limit_blocks_next_process_without_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            args=argparse.Namespace(source_policy=news.ROOT/'gdelt-policy.json',limit=20,
                start=date(2026,11,25),end=date(2026,11,27),output=Path(tmp),
                official_snapshot=news.ROOT/'official-snapshot.json',fixture=None,apply_supabase=False)
            response=MagicMock(status_code=429,headers={'Retry-After':'120'})
            with patch.object(requests.Session,'get',return_value=response) as get:
                for attempt in range(2):
                    with contextlib.redirect_stdout(io.StringIO()),self.assertRaises(RuntimeError):
                        news.run(args)
                self.assertEqual(get.call_count,1)
            with news.open_store(Path(tmp)/'news.duckdb') as con:
                codes=[json.loads(r[0])['error_code'] for r in con.execute('select error from errors').fetchall()]
                self.assertEqual(codes,['RATE_LIMIT_HTTP_429','SOURCE_RATE_LIMIT_COOLDOWN'])
                self.assertEqual(con.execute('select count(*) from checkpoints').fetchone()[0],0)

    def test_direct_loader_detects_nested_failed_receipt(self):
        cursor=MagicMock()
        cursor.description=[SimpleNamespace(name='result')]
        cursor.fetchall.return_value=[({'run_id':'test','status':'failed','sqlstate':'23503'},)]
        connection=MagicMock()
        connection.cursor.return_value.__enter__.return_value=cursor
        fake=SimpleNamespace(connect=MagicMock())
        fake.connect.return_value.__enter__.return_value=connection
        with tempfile.TemporaryDirectory() as tmp, patch.dict('sys.modules',{'psycopg':fake}), patch.dict(os.environ,{'AIR_DATABASE_URL':'private-dsn-never-print'}):
            output=Path(tmp)/'receipt.json'
            with self.assertRaisesRegex(RuntimeError,'Supabase processing failed'):
                news.apply_service_sql('select 1',output)
            self.assertEqual(json.loads(output.read_text())[0]['status'],'failed')
            self.assertNotIn('private-dsn-never-print',output.read_text())


if __name__=='__main__':
    unittest.main()

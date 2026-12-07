from datetime import date
import argparse
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock,patch

import requests

import air_news_collect as news
import newstore_api as api


class NewsStoreApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policy=json.loads((news.ROOT/'newstore-policy.json').read_text(encoding='utf-8'))

    def row(self,**changes):
        row=dict(news_id='04101008.20261126110000001',title='한은 오늘 기준금리 3.25%로 인상',
                 published_at='2026-11-26T11:00:00+09:00',provider='이데일리',
                 enveloped_at='2026-11-26T11:01:00+09:00',dateline='2026-11-26T10:59:00+09:00',
                 provider_link_page='https://www.edaily.co.kr/News/Read?newsId=fixture-only',
                 provider_news_id='fixture-only',byline='테스트 기자',content='NEVER_COPY_ARTICLE_BODY')
        row.update(changes)
        return row

    def parse(self,rows):
        payload=json.dumps(dict(return_object=dict(total_hits=len(rows),documents=rows))).encode()
        return api.parse_metadata(payload,self.policy,'2026-12-05T10:00:00+00:00',news.normalize_url,news.stable_hash,news.KST)

    def test_key_read_without_interpolation_or_ecos_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'.env'
            path.write_text('ECOS_API_KEY=do-not-use\nNEWSTORE_API_KEY="literal-$value"\n',encoding='utf-8')
            self.assertEqual(api.configured_api_key(path),'literal-$value')

    def test_duplicate_credentials_never_echo(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'.env'
            path.write_text('NEWSTORE_API_KEY=SECRET_A\nNEWSTORE_API_KEY=SECRET_B\n')
            with self.assertRaises(RuntimeError) as error:
                api.configured_api_key(path)
            self.assertNotIn('SECRET_',str(error.exception))

    def test_missing_key_does_not_send_request(self):
        session=MagicMock()
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'NEWSTORE_API_KEY':''}):
            with self.assertRaisesRegex(RuntimeError,'NEWSTORE_API_KEY is missing'):
                api.fetch_metadata(session,self.policy,date(2026,11,25),date(2026,11,27),20,Path(tmp)/'.env')
            session.post.assert_not_called()

    def test_disabled_paid_route_never_calls_api(self):
        args=argparse.Namespace(source_policy=news.ROOT/'newstore-policy.json')
        with patch.object(requests.Session,'post') as post:
            with self.assertRaisesRegex(RuntimeError,'purchases are outside'):
                news.run(args)
            post.assert_not_called()

    def test_key_sent_only_in_post_body_no_redirect(self):
        session=MagicMock()
        session.post.return_value.status_code=200
        session.post.return_value.content=b'{"return_object":{"total_hits":0,"documents":[]}}'
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'.env';path.write_text('NEWSTORE_API_KEY=TEST_ONLY_SECRET\n')
            api.fetch_metadata(session,self.policy,date(2026,11,25),date(2026,11,27),20,path)
        args,kwargs=session.post.call_args
        self.assertNotIn('TEST_ONLY_SECRET',args[0])
        self.assertNotIn('params',kwargs)
        self.assertFalse(kwargs['allow_redirects'])
        self.assertEqual(kwargs['json']['apiKey'],'TEST_ONLY_SECRET')
        self.assertEqual(kwargs['json']['provider'],'04101008')
        self.assertNotIn('content',kwargs['json']['fields'])

    def test_echoed_credential_response_discarded(self):
        session=MagicMock();session.post.return_value.status_code=200
        session.post.return_value.content=b'{"apiKey":"TEST_ONLY_SECRET"}'
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'.env';path.write_text('NEWSTORE_API_KEY=TEST_ONLY_SECRET\n')
            with self.assertRaises(RuntimeError) as error:
                api.fetch_metadata(session,self.policy,date(2026,11,25),date(2026,11,27),20,path)
            self.assertNotIn('TEST_ONLY_SECRET',str(error.exception))

    def test_endpoint_allowlist_prevents_credential_exfiltration(self):
        policy=dict(self.policy,endpoint_url='https://example.invalid/steal')
        with self.assertRaises(ValueError):
            api.request_parameters(policy,date(2026,11,25),date(2026,11,27),20)

    def test_publication_time_not_enveloped_time(self):
        docs,errors,_=self.parse([self.row()])
        self.assertFalse(errors)
        self.assertEqual(docs[0]['published_at'],'2026-11-26T02:00:00+00:00')
        self.assertEqual(docs[0]['source_enveloped_at'],'2026-11-26T11:01:00+09:00')
        self.assertEqual(docs[0]['published_date'],'2026-11-26')
        self.assertNotIn('NEVER_COPY_ARTICLE_BODY',json.dumps(docs))

    def test_missing_link_is_not_invented(self):
        docs,errors,_=self.parse([self.row(provider_link_page=None)])
        self.assertFalse(docs)
        self.assertEqual(errors[0]['error_code'],'INVALID_NEWSTORE_ITEM')

    def test_timezone_missing_requires_review(self):
        docs,errors,_=self.parse([self.row(published_at='2026-11-26T11:00:00')])
        self.assertFalse(docs)
        self.assertTrue(errors)

    def test_unlicensed_publisher_is_not_ingested(self):
        docs,errors,_=self.parse([self.row(provider='다른 매체')])
        self.assertFalse(docs)
        self.assertTrue(errors)

    def test_title_linking_matches_official_event(self):
        docs,_,_=self.parse([self.row()])
        decisions,identities=news.read_snapshot(news.ROOT/'official-snapshot.json')
        result=news.match(docs[0],news.extract_document(docs[0]),decisions,identities)
        self.assertEqual(result['disposition'],'linked')
        self.assertEqual(result['case_key'],'KR:BOK:RATE_DECISION:2026-11-26')

    def test_network_exception_cannot_leak_key(self):
        session=MagicMock();session.post.side_effect=requests.ConnectionError('TEST_ONLY_SECRET')
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'.env';path.write_text('NEWSTORE_API_KEY=TEST_ONLY_SECRET\n')
            with self.assertRaises(RuntimeError) as error:
                api.fetch_metadata(session,self.policy,date(2026,11,25),date(2026,11,27),20,path)
            self.assertNotIn('TEST_ONLY_SECRET',str(error.exception))


if __name__=='__main__':
    unittest.main()

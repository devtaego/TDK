import json
import unittest

import air_news_collect as news


class ExternalApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policy=json.loads((news.ROOT/'gdelt-policy.json').read_text(encoding='utf-8'))
        cls.decisions,cls.identities=news.read_snapshot(news.ROOT/'official-snapshot.json')

    def parse(self,articles):
        return news.gdelt_metadata(json.dumps(dict(articles=articles)).encode(),self.policy,'2026-12-05T10:00:00+00:00')

    def article(self,**changes):
        row=dict(url='https://example.invalid/news/bok-rate?utm_source=feed',
                 title='Bank of Korea raises key rate to 3.25%',seendate='20261126T021500Z',
                 domain='example.invalid',language='English',sourcecountry='South Korea',
                 socialimage='https://example.invalid/image.jpg',content='DO_NOT_KEEP_BODY')
        row.update(changes)
        return row

    def test_seen_date_is_not_publication_date(self):
        docs,errors,receipt=self.parse([self.article()])
        self.assertFalse(errors)
        self.assertEqual(receipt['feed_items'],1)
        self.assertIsNone(docs[0]['published_at'])
        self.assertIsNone(docs[0]['published_date'])
        self.assertEqual(docs[0]['time_precision'],'unknown')
        self.assertEqual(docs[0]['source_seen_at'],'2026-11-26T02:15:00+00:00')

    def test_body_and_images_never_retained(self):
        docs,_,_=self.parse([self.article()])
        serialized=json.dumps(docs)
        self.assertNotIn('DO_NOT_KEEP_BODY',serialized)
        self.assertNotIn('image.jpg',serialized)
        self.assertIn('GDELT',serialized)

    def test_reindexing_is_not_new_version(self):
        first,_,_=self.parse([self.article()])
        second,_,_=self.parse([self.article(seendate='20261127T021500Z')])
        self.assertEqual(first[0]['payload_hash'],second[0]['payload_hash'])

    def test_multiple_publishers_preserved(self):
        docs,_,_=self.parse([self.article(),self.article(url='https://other.invalid/bok-rate')])
        self.assertEqual(len(docs),2)
        self.assertNotEqual(docs[0]['external_id'],docs[1]['external_id'])
        self.assertNotEqual(docs[0]['publisher'],docs[1]['publisher'])

    def test_explicit_title_date_cannot_bypass_missing_publication_time(self):
        docs,_,_=self.parse([self.article(title='Bank of Korea raises key rate 2026-11-26 to 3.25%')])
        result=news.match(docs[0],news.classify(docs[0]),self.decisions,self.identities)
        self.assertEqual(result['direction'],'hike')
        self.assertEqual(result['decision_date'],'2026-11-26')
        self.assertEqual(result['reason'],'PUBLICATION_TIME_UNAVAILABLE')
        self.assertEqual(result['disposition'],'review')

    def test_english_forecast_and_actual_are_distinct(self):
        actual,_,_=self.parse([self.article()])
        forecast,_,_=self.parse([self.article(title='Bank of Korea expected to hold interest rate')])
        self.assertEqual(news.classify(actual[0])['report_phase'],'decision_report')
        self.assertEqual(news.classify(forecast[0])['report_phase'],'pre_announcement_forecast')

    def test_error_html_is_not_silently_empty_success(self):
        with self.assertRaisesRegex(RuntimeError,'non-JSON'):
            news.gdelt_metadata(b'The specified phrase is too short.',self.policy,'2026-12-05T10:00:00+00:00')

    def test_bad_item_records_error(self):
        docs,errors,_=self.parse([self.article(seendate='not-a-date')])
        self.assertFalse(docs)
        self.assertEqual(errors[0]['error_code'],'INVALID_GDELT_ITEM')

    def test_official_release_is_not_counted_as_external_article(self):
        docs,_,_=self.parse([self.article(url='https://www.bok.or.kr/portal/bbs/P0000559/view.do?nttId=11067084')])
        self.assertFalse(docs)


if __name__=='__main__':
    unittest.main()

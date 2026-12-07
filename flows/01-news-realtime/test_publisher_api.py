import json
import unittest

import air_news_collect as news


class PublisherApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policy=json.loads((news.ROOT/'newscham-policy.json').read_text(encoding='utf-8'))
        cls.decisions,cls.identities=news.read_snapshot(news.ROOT/'official-snapshot.json')

    def document(self,text,*,published='2026-08-27T08:26:19',title='금리 결정의 가계 영향'):
        row=dict(id=123,title=dict(rendered=title),link='https://newscham.net/123/',date_gmt=published,
                 modified_gmt='2026-12-01T00:00:00',content=dict(rendered=text),author=42)
        docs,errors,_=news.wordpress_metadata(json.dumps([row]).encode(),self.policy,'2026-12-05T10:00:00+00:00')
        self.assertFalse(errors)
        return docs[0]

    def test_publication_not_modification(self):
        doc=self.document('<p>기사 텍스트</p>')
        self.assertEqual(doc['published_at'],'2026-08-27T08:26:19+00:00')
        self.assertEqual(doc['published_date'],'2026-08-27')
        self.assertEqual(doc['source_modified_at'],'2026-12-01T00:00:00')

    def test_explicit_day_and_actual_rate(self):
        doc=self.document('<p>한국은행이 27일 기준금리를 연 2.75%에서 3.00%로 올렸다.</p>')
        a=news.extract_document(doc)
        self.assertEqual((a['decision_date'],a['direction'],a['rate_pct']),('2026-08-27','hike','3.00'))
        self.assertEqual(a['report_phase'],'post_announcement_commentary')
        self.assertEqual(news.match(doc,a,self.decisions,self.identities)['disposition'],'linked')

    def test_context_after_decision(self):
        doc=self.document('<p>한국은행이 26일 기준금리를 연 3.25%로 올린 날, 소득 통계도 발표됐다.</p>',published='2026-11-27T07:39:35')
        a=news.extract_document(doc)
        self.assertEqual(a['decision_date'],'2026-11-26')
        self.assertEqual(news.match(doc,a,self.decisions,self.identities)['disposition'],'linked')

    def test_no_nearest_meeting_or_publication_day_inference(self):
        doc=self.document('<p>한국은행이 기준금리를 3.00%로 올렸다.</p>')
        self.assertIsNone(news.extract_document(doc)['decision_date'])
        self.assertEqual(news.match(doc,news.extract_document(doc),self.decisions,self.identities)['disposition'],'review')

    def test_forecast_does_not_become_actual(self):
        doc=self.document('<p>한국은행이 27일 기준금리를 3.00%로 올릴 가능성이 있다.</p>')
        self.assertIsNone(news.extract_document(doc)['direction'])

    def test_multiple_body_decisions_need_review(self):
        doc=self.document('<p>한국은행이 26일 기준금리를 3.25%로 올렸다.</p><p>한국은행은 2026년 10월 22일 기준금리를 동결하기로 결정했다.</p>',published='2026-11-27T07:39:35')
        a=news.extract_document(doc)
        self.assertEqual(a['report_phase'],'mixed')
        self.assertIsNone(a['decision_date'])

    def test_quoted_blocks_and_images_excluded(self):
        doc=self.document('<p>자체 기사</p><blockquote>THIRD_PARTY_QUOTE</blockquote><figure><img src="https://x.invalid/p.jpg"><figcaption>IMAGE_CAPTION</figcaption></figure><script>SECRET_SCRIPT</script>')
        self.assertEqual(doc['licensed_text'],'자체 기사')

    def test_rights_override_defers_text_analysis(self):
        doc=self.document('<p>무단전재 금지</p><p>한국은행이 27일 기준금리를 3%로 올렸다.</p>')
        self.assertTrue(doc['rights_review_required'])
        self.assertNotIn('licensed_text',doc)

    def test_service_sql_never_contains_body(self):
        doc=self.document('<p>BODY_ONLY_SENTINEL</p>')
        sql=news.render_service_sql(dict(manifest=dict(mode='live_api'),documents=[doc],analyses=[]))
        self.assertNotIn('BODY_ONLY_SENTINEL',sql)
        self.assertNotIn('licensed_text',sql)

    def test_indexed_spaced_decimal_is_not_twentyfive_percent(self):
        doc=dict(title='Bank of Korea raises key interest rate to 3 . 25 %',provider='gdelt_doc',source_kind='news',published_date=None)
        self.assertEqual(news.classify(doc)['rate_pct'],'3.25')


if __name__=='__main__':
    unittest.main()

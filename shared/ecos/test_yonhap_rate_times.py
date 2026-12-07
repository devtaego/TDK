import unittest
from yonhap_rate_times import validate,decision_headline


class YonhapTimeTests(unittest.TestCase):
    def setUp(self):
        self.decision={'date':'2026-01-15','value':'2.50','direction':'hold'}
        self.meta={'canonical_url':'https://www.yna.co.kr/view/AKR20260115047600002',
          'publisher':'연합뉴스','title':'[1보] 한은, 기준금리 5연속 동결…연 2.50%',
          'datePublished':'2026-01-15T09:50:04+09:00','dateModified':'2026-01-15T10:02:00+09:00',
          'visible_publication_label':'송고 2026-01-15 09:50'}

    def test_uses_first_publication_and_keeps_seconds(self):
        self.assertEqual(validate(self.meta,self.decision).isoformat(),self.meta['datePublished'])

    def test_wrong_date_rate_direction_and_publisher_rejected(self):
        for key,value in [('publisher','연합뉴스TV'),('datePublished','2026-01-16T09:50:04+09:00'),
          ('title','[1보] 한은, 기준금리 2.75%로 동결'),('title','[1보] 한은, 기준금리 2.50%로 인하'),
          ('datePublished','2026-01-15T09:50:04'),('dateModified','2026-01-15T09:00:00+09:00')]:
            with self.subTest(key=key,value=value):
                bad={**self.meta,key:value}
                with self.assertRaises(ValueError):validate(bad,self.decision)

    def test_forecasts_composites_second_bulletins_and_conference_rejected(self):
        for title in ['[2보] 한은, 기준금리 2.50%로 동결',
          '[1보] 한은, 기준금리 2.50%로 동결(종합)',
          '[속보] 한은, 기준금리 2.50% 동결 전망',
          '[속보] 한은 총재, 기준금리 동결 만장일치',
          '[1보] 미국 연준 기준금리 2.50% 동결']:
            self.assertFalse(decision_headline(title))

    def test_destination_rate_beats_change_and_inflation_in_deck(self):
        d={'date':'2026-01-15','value':'1.50','direction':'hike'}
        m={**self.meta,'title':'[1보] 한은, 기준금리 0.25%p 인상…연 1.25→1.50%',
          'decision_deck':'4%대 물가·미국 긴축 고려'}
        validate(m,d)

    def test_bodyless_bulletin_can_use_explicit_rate_in_deck(self):
        d={**self.decision,'value':'2.75','direction':'hike'}
        m={**self.meta,'title':'[1보] 한은, 기준금리 0.25%p 인상…긴축 전환',
          'decision_deck':'연 2.50→2.75%'}
        validate(m,d)

    def test_headline_without_bank_name_supported(self):
        validate({**self.meta,'title':'[1보] 기준금리 연 2.50% 동결'},self.decision)

    def test_visible_clock_must_match_published_not_modified(self):
        with self.assertRaises(ValueError):
            validate({**self.meta,'visible_publication_label':'송고 2026-01-15 10:02'},self.decision)

    def test_unverified_rate_stays_missing(self):
        with self.assertRaises(ValueError):
            validate({**self.meta,'title':'[1보] 한은, 기준금리 동결'},self.decision)


if __name__=='__main__':unittest.main()

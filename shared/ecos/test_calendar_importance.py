import unittest
import pandas as pd
from pandas.testing import assert_frame_equal
from apply_calendar_importance import enrich, make_rule, choose

class CalendarImportanceTests(unittest.TestCase):
    def test_ambiguous_rating_history_is_rejected(self):
        with self.assertRaises(ValueError):
            make_rule(['a'],{'a':{'stars_observed':[1,3]}},'calendar_indicator','test')

    def test_different_indicator_ratings_are_not_silently_averaged(self):
        with self.assertRaises(ValueError):
            make_rule(['a','b'],{'a':{'stars_observed':[1]},'b':{'stars_observed':[3]}},'release_group','test')

    def test_calendar_priority_preserves_empirical_scores_and_values(self):
        original=pd.DataFrame({'family':['CPI','PPI'],'stars':pd.array([None,2],dtype='Int64'),
            'value':[-1.25,0.0],'content_hash':['a','b']})
        rules=[make_rule(['x'],{'x':{'stars_observed':[s]}},'release_group','test') for s in [3,1]]
        got=enrich(original,rules)
        assert_frame_equal(got[original.columns],original)
        self.assertEqual(list(got.importance_stars),[3,1])
        assert_frame_equal(enrich(got,rules),got)

    def test_unknown_family_fails_instead_of_guessing(self):
        from pathlib import Path
        with self.assertRaises(ValueError):
            choose(pd.DataFrame({'family':['UNKNOWN']}),{'families':{}},Path('x'),{})

    def test_proxy_is_identified(self):
        rule=make_rule(['x'],{'x':{'stars_observed':[1]}},'cross_country_proxy','US proxy','us')
        self.assertTrue(rule['importance_is_proxy'])
        self.assertEqual(rule['importance_source_country'],'us')

if __name__=='__main__': unittest.main()

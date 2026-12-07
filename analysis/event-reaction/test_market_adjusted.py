import json
import unittest
import numpy as np
import pandas as pd

from analyze_daily import HERE
from analyze_market_adjusted import adjust_rows,official_parent_markets,rolling_models,window_arrays


class MarketAdjustedTests(unittest.TestCase):
    def setUp(self):
        self.config=json.loads((HERE/'market-adjusted-config.json').read_text(encoding='utf-8'))
        self.config['control_minimum']=2

    def test_ols_recovers_alpha_beta_and_exact_estimation_gap(self):
        x=np.random.default_rng(4).normal(0,.01,400);x[0]=np.nan
        y=.001+1.7*x
        model=rolling_models(y,x,self.config)
        self.assertAlmostEqual(model['alpha'][350],.001,places=12)
        self.assertAlmostEqual(model['beta'][350],1.7,places=12)
        self.assertEqual((model['first'][350],model['last'][350],model['nobs'][350]),(78,329,252))

    def test_gap_and_future_prices_cannot_change_pre_event_fit(self):
        x=np.random.default_rng(5).normal(0,.01,400);y=.002+1.2*x
        before=rolling_models(y,x,self.config)
        x[330:]*=10;y[330:]+=100
        after=rolling_models(y,x,self.config)
        self.assertEqual(before['alpha'][350],after['alpha'][350])
        self.assertEqual(before['beta'][350],after['beta'][350])

    def test_two_day_car_freezes_starting_coefficients(self):
        sector=np.array([100.,103.1,103.1*.991,104.])
        market=np.array([100.,102.,102.*.99,103.])
        models={'alpha':np.array([0.,.001,88.,0.]),'beta':np.array([1.,1.5,999.,1.])}
        data=window_arrays(sector,market,models,2)
        self.assertAlmostEqual(data['car'][1],.005,places=12)
        self.assertAlmostEqual(data['expected_daily_return_sum'][1],.017,places=12)

    def test_short_history_has_no_model_before_minimum_observations(self):
        x=np.random.default_rng(6).normal(0,.01,250);y=.001+1.2*x;y[:31]=np.nan
        model=rolling_models(y,x,self.config)
        self.assertTrue(np.isnan(model['beta'][:171]).all())
        self.assertTrue(np.isfinite(model['beta'][171]))

    def test_degenerate_market_model_is_withheld(self):
        model=rolling_models(np.arange(400)/1000,np.zeros(400),self.config)
        self.assertTrue(np.isnan(model['beta']).all())

    def setup_controls(self,missing=False):
        calendar=pd.bdate_range('2025-01-02',periods=10)
        car=np.array([np.nan,.02,np.nan if missing else .04,.05,.04,.06,.02,.01,.01,.01])
        arrays={1:{'car':car,'sector_compound_return':np.arange(10)*.01,
            'sector_daily_return_sum':np.arange(10)*.01,'market_daily_return_sum':np.zeros(10),
            'expected_daily_return_sum':np.zeros(10),'market_compound_return':np.zeros(10)}}
        models={**{k:np.ones(10) for k in ('alpha','beta','r_squared')},
            'nobs':np.full(10,120),'first':np.zeros(10,dtype=int),'last':np.zeros(10,dtype=int)}
        day=calendar[5].date().isoformat()
        row={'calendar_key':'e','event_index':5,'horizon':1,'event_date':day,'reaction_multiple':99.,'return':.05}
        controls=[{'calendar_key':'e','horizon':1,'target_event_date':day,'control_start_date':calendar[j].date().isoformat(),'return':j*.01} for j in (1,2)]
        return adjust_rows([row],controls,calendar,arrays,models,'001',self.config)

    def test_each_control_uses_its_own_precomputed_model(self):
        rows,controls=self.setup_controls()
        self.assertEqual([r['control_car'] for r in controls],[.02,.04])
        self.assertAlmostEqual(rows[0]['adjusted_reaction_multiple'],2.)
        self.assertAlmostEqual(rows[0]['paired_raw_reaction_multiple'],.05/.015)
        self.assertEqual(rows[0]['original_v3_raw_multiple'],99.)

    def test_invalid_control_fit_cannot_be_counted_as_valid(self):
        rows,_=self.setup_controls(missing=True)
        self.assertEqual(rows[0]['model_valid_control_count'],1)
        self.assertIsNone(rows[0]['adjusted_reaction_multiple'])
        self.assertIn('insufficient_model_valid_controls',rows[0]['adjustment_status'])

    def test_market_membership_comes_from_official_metadata(self):
        evidence={'requests':[{'rows':[{'code':'013','marketCode':'0'},{'code':'124','marketCode':'1'}]}]}
        self.assertEqual(official_parent_markets(evidence,self.config),{'013':'001','124':'101'})


if __name__=='__main__':unittest.main()

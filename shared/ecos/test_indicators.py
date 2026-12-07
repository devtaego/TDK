from datetime import date, datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest

from collect_indicators import (digest, metadata_contract, normalize, open_store,
                               period_bounds, periods, recover_interrupted, save_series, trim_unreleased)
from collect_official_releases import parse_decision

HERE = Path(__file__).resolve().parent
DEFINITIONS = json.loads((HERE / "series-registry.json").read_text(encoding="utf-8"))["definitions"]


def definition(sid="KR_CPI_INDEX"):
    return next(d for d in DEFINITIONS if d["series_id"] == sid).copy()


def raw(d, period="202610", value="120.4"):
    return {"STAT_CODE": d["table_code"], "UNIT_NAME": d["unit"], "TIME": period, "DATA_VALUE": value,
            **{f"ITEM_CODE{i}": code for i, code in enumerate(d["items"], 1)}}



def _catalog_dir():
    """ECOS 카탈로그 JSON 위치. 저장소에는 데이터를 두지 않으므로 AIR_EVIDENCE_ROOT 를 본다.
    (드라이브에서 받은 analysis-data/evidence 아래 ecos/catalog)"""
    import os
    root = os.environ.get("AIR_EVIDENCE_ROOT")
    return Path(root) / "ecos" / "catalog" if root else HERE / "data" / "catalog"


class IndicatorContractTests(unittest.TestCase):
    def test_five_year_period_end_windows(self):
        self.assertEqual(len(periods(date(2021,12,5),date(2026,12,4),"M")), 60)
        quarters = periods(date(2021,12,5),date(2026,12,4),"Q")
        self.assertEqual((quarters[0],quarters[-1],len(quarters)), ("2021Q4","2026Q3",20))
        self.assertEqual(len(periods(date(2025,12,5),date(2026,12,4),"M")),12)

    def test_leap_day_and_invalid_periods(self):
        self.assertEqual(period_bounds("202402","M")[1],date(2024,2,29))
        for key,cycle in [("202613","M"),("2026Q0","Q"),("20260229","D"),("20261","M")]:
            with self.assertRaises(ValueError):period_bounds(key,cycle)

    @unittest.skipUnless(_catalog_dir().exists(),
                         'ECOS 카탈로그 없음: AIR_EVIDENCE_ROOT 를 설정하세요')
    def test_all_registered_dimensions_and_units_match_captured_metadata(self):
        self.assertEqual(len(DEFINITIONS),39)
        self.assertEqual(len({d['series_id'] for d in DEFINITIONS}),39)
        for d in DEFINITIONS:
            rows=json.loads((_catalog_dir()/f"items-{d['table_code']}.json").read_text(encoding='utf-8'))['rows']
            metadata_contract(d,rows)

    def test_negative_balance_and_zero_growth_are_valid(self):
        for d,p,value in [(definition("KR_CURRENT_ACCOUNT"),"202609","-100"),(definition("KR_GDP_QOQ"),"2026Q3","0")]:
            self.assertEqual(Decimal(normalize(d,[raw(d,p,value)],[p])[0]['value']),Decimal(value))

    def test_nonpositive_index_rejected(self):
        d=definition()
        for v in ['0','-1']:
            with self.assertRaises(ValueError):normalize(d,[raw(d,value=v)],['202610'])

    def test_invalid_numbers_rejected_without_rounding(self):
        d=definition()
        for v in [None,'NaN','Infinity','1.1234567890123','1e26']:
            with self.assertRaises(ValueError):normalize(d,[raw(d,value=v)],['202610'])

    def test_unit_and_dimension_mismatch(self):
        d=definition()
        for r in [dict(raw(d),UNIT_NAME='%'),dict(raw(d),ITEM_CODE2='unexpected'),dict(raw(d),STAT_CODE='other')]:
            with self.assertRaises(ValueError):normalize(d,[r],['202610'])

    def test_duplicates_gaps_and_extra_periods_fail(self):
        d=definition()
        for rows,expected in [([raw(d),raw(d)],['202610']),([raw(d)],['202609','202610']),([raw(d)],['202609'])]:
            with self.assertRaises(ValueError):normalize(d,rows,expected)

    def test_only_explicit_trailing_gni_null_can_be_omitted(self):
        d=definition('KR_GNI_QOQ')
        rows=[raw(d,'2026Q2','3.1'),raw(d,'2026Q3',None)]
        valid,expected,missing=trim_unreleased(d,rows,['2026Q2','2026Q3'])
        self.assertEqual(expected,['2026Q2'])
        self.assertEqual(missing,['2026Q3'])
        normalize(d,valid,expected)
        with self.assertRaises(ValueError):trim_unreleased(d,list(reversed(rows)),['2026Q1','2026Q2'])
        with self.assertRaises(ValueError):trim_unreleased(d,[raw(d,'2026Q2',None),raw(d,'2026Q3','1')],['2026Q2','2026Q3'])
        with self.assertRaises(ValueError):normalize(definition(),[raw(definition(),value=None)],['202610'])

    def test_same_value_format_has_same_hash(self):
        d=definition()
        a=normalize(d,[raw(d,value='120.40')],['202610'])
        b=normalize(d,[raw(d,value='120.400')],['202610'])
        self.assertEqual(a[0]['content_hash'],b[0]['content_hash'])

    def test_official_decision_change_pp_is_not_the_rate(self):
        self.assertEqual(parse_decision('한국은행 기준금리를 1.00%에서 1.25%로 0.25%p 상향 조정'),(Decimal('1.25'),'hike'))
        self.assertEqual(parse_decision('한국은행 기준금리를 3.50%에서 3.25%로 0.25%p 하향 조정'),(Decimal('3.25'),'cut'))
        self.assertEqual(parse_decision('한국은행 기준금리를 현재의 3.50% 수준에서 유지'),(Decimal('3.50'),'hold'))

    def test_abandoned_run_is_recorded_as_failure(self):
        with tempfile.TemporaryDirectory() as tmp, open_store(Path(tmp)/'test.duckdb') as con:
            path=Path(tmp)/'manifest.json'
            con.execute("insert into indicator_runs values('interrupted',now(),null,'running',date '2021-12-05',date '2026-12-04',date '2025-12-05',?)",[str(path)])
            self.assertEqual(recover_interrupted(con),1)
            self.assertEqual(con.execute("select status from indicator_runs").fetchone()[0],'failed')
            self.assertEqual(json.loads(path.read_text())['errors'][0]['code'],'INTERRUPTED')
            self.assertEqual(recover_interrupted(con),0)

    def test_repetition_revision_and_reversion_keep_history(self):
        d=definition()
        with tempfile.TemporaryDirectory() as tmp, open_store(Path(tmp)/'test.duckdb') as con:
            rows=normalize(d,[raw(d)],['202610'])
            stamp=datetime.now(timezone.utc).isoformat()
            self.assertEqual(save_series(con,d,rows,'a',stamp)['new'],1)
            self.assertEqual(save_series(con,d,rows,'b',stamp)['duplicates'],1)
            revision=normalize(d,[raw(d,value='121')],['202610'])
            self.assertEqual(save_series(con,d,revision,'c',stamp)['revised'],1)
            self.assertEqual(save_series(con,d,rows,'d',stamp)['revised'],1)
            self.assertEqual(con.execute('select count(*) from indicator_versions').fetchone()[0],2)
            self.assertEqual(con.execute('select count(*) from indicator_sightings').fetchone()[0],4)
            self.assertEqual(con.execute('select value from indicator_observations').fetchone()[0],Decimal('120.4'))
            other=dict(d,unit='%')
            with self.assertRaises(ValueError):save_series(con,other,rows,'e',stamp)
            self.assertEqual(con.execute('select count(*) from indicator_sightings').fetchone()[0],4)


if __name__=='__main__':unittest.main()

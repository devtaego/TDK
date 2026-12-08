"""publish_sector_impact 가 만드는 SQL 이 저장소의 규칙과 같은지 본다 (DB 없이)."""
import json
import os
import tempfile
import unittest
from pathlib import Path

import publish_sector_impact as m
from family_map import load_map


def fake_evidence(families):
    d = tempfile.mkdtemp()
    (Path(d) / "importance").mkdir()
    (Path(d) / "importance" / "mapping.json").write_text(json.dumps(
        {"rule_version": "calendar-importance-v1", "families": families}), encoding="utf-8")
    return d


class PublishSqlTests(unittest.TestCase):
    def setUp(self):
        fams = {f: {"importance_stars": 2, "importance_is_proxy": f in ("GNI", "HOUSING")}
                for f in load_map()["family_to_type_code"]}
        self._old = os.environ.get("AIR_EVIDENCE_ROOT")
        os.environ["AIR_EVIDENCE_ROOT"] = fake_evidence(fams)

    def tearDown(self):
        if self._old is None:
            os.environ.pop("AIR_EVIDENCE_ROOT", None)
        else:
            os.environ["AIR_EVIDENCE_ROOT"] = self._old

    def test_측정_사용_조건은_표본과_배율만_본다_별점_없음(self):
        sql = m.usable_case("p")
        self.assertIn(f">= {m.MIN_EVENTS}", sql)
        self.assertIn("reaction_multiple is not null", sql)
        self.assertNotIn("1.5", sql)
        self.assertNotIn("1.2", sql)

    def test_매핑된_family_전부와_결합_상태가_들어간다(self):
        rules, horizons, _ = m.load_rules()
        sql = m.calc_cte("00000000-0000-0000-0000-000000000000", rules, horizons)
        for family, type_code in load_map()["family_to_type_code"].items():
            self.assertIn(f"('{family}',2,", sql)
            self.assertIn(type_code, sql)
        for status in ("ready", "research_prior", "low_sample"):
            self.assertIn(f"'{status}'", sql)
        self.assertIn("null::numeric as importance_score", sql)
        self.assertIn("as calendar_stars", sql)
        self.assertIn("when 1 then '1d' when 2 then '2d'", sql)

    def test_달력_별점이_없는_family_는_멈춘다(self):
        os.environ["AIR_EVIDENCE_ROOT"] = fake_evidence({"RATE": {"importance_stars": 3, "importance_is_proxy": False}})
        with self.assertRaises(SystemExit):
            m.load_rules()

    def test_발행_SQL_은_중복_없이_다시_돌릴_수_있다(self):
        rules, horizons, _ = m.load_rules()
        sql = m.build_publish_sql("11111111-1111-1111-1111-111111111111",
                                  "22222222-2222-2222-2222-222222222222",
                                  {"dataset_version": "x", "method": {"a": "b'c"}}, rules, horizons)
        self.assertEqual(sql.count("do nothing"), 2)          # 발행 실행, 업종 중요도
        self.assertEqual(sql.count("do update"), 1)           # 종목 영향 갱신
        self.assertNotIn("stars =", sql)                       # 별점을 쓰지 않는다
        self.assertIn("'reaction-profile-v1'", sql)
        self.assertIn("'{\"a\": \"b''c\"}'::jsonb", sql)


class RefreshImpactsTests(unittest.TestCase):
    def test_종목_영향은_점수_없이_새_발행본을_가리킨다(self):
        sql = m.refresh_impacts_sql()
        self.assertIn("model_version = 'reaction-profile-v1'", sql)
        self.assertIn("null::numeric", sql)
        self.assertNotIn("importance_score", sql)

    def test_종목_영향_갱신은_instrument_impact_sql_을_대상만_바꿔_쓴다(self):
        sql = m.refresh_impacts_sql()
        self.assertNotIn(":event_version_id\n", sql.split("-- ===")[-1])
        self.assertIn(m.IMPACT_REFRESH_TARGET, sql)
        self.assertIn("do update", sql)
        self.assertIn("is distinct from", sql)
        self.assertNotIn("-- 확인", sql)


if __name__ == "__main__":
    unittest.main()

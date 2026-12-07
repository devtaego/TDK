import unittest
from pathlib import Path
from retention import (BY_TABLE, NEVER_DELETE, NotAllowed, POLICIES,
                       count_sql, delete_sql, plan, policy_for)


class TestAllowList(unittest.TestCase):
    def test_정책에_있는_표는_통과(self):
        for p in POLICIES:
            self.assertEqual(policy_for(p.table).table, p.table)

    def test_삭제금지_표는_거부(self):
        for name in NEVER_DELETE:
            with self.assertRaises(NotAllowed) as e:
                policy_for(name)
            self.assertIn("삭제 금지", str(e.exception))

    def test_사건_원장이_금지목록에_있다(self):
        for name in ("events", "event_versions", "event_facts", "source_documents"):
            self.assertIn(name, NEVER_DELETE)

    def test_분류_기준도_금지목록에_있다(self):
        for name in ("instruments", "entities", "instrument_classifications"):
            self.assertIn(name, NEVER_DELETE)

    def test_모르는_표는_거부하고_목록을_알려준다(self):
        with self.assertRaises(NotAllowed) as e:
            policy_for("whatever_table")
        self.assertIn("POLICIES", str(e.exception))

    def test_금지목록과_정책이_겹치지_않는다(self):
        self.assertEqual(set(NEVER_DELETE) & set(BY_TABLE), set())


class TestSql(unittest.TestCase):
    def test_조회와_삭제의_조건이_같다(self):
        for p in POLICIES:
            cond = f"{p.time_column} < now() - interval '{p.keep_days} days'"
            self.assertIn(cond, count_sql(p))
            self.assertIn(cond, delete_sql(p))

    def test_삭제문에_where_가_있다(self):
        for p in POLICIES:
            self.assertIn("where", delete_sql(p))

    def test_스키마를_명시한다(self):
        for p in POLICIES:
            self.assertIn(f"air.{p.table}", delete_sql(p))


class TestPlan(unittest.TestCase):
    def test_내보내기_필요한_표는_경로없이_멈춘다(self):
        with self.assertRaises(SystemExit) as e:
            plan(["anomaly_signals"])
        self.assertIn("--export-dir", str(e.exception))

    def test_경로를_주면_계획이_나온다(self):
        steps = plan(["anomaly_signals"], Path("/tmp/x"))
        self.assertEqual(steps[0]["table"], "anomaly_signals")
        self.assertTrue(steps[0]["export_path"].endswith("anomaly_signals.parquet"))

    def test_이상치_신호는_1년_보관(self):
        self.assertEqual(BY_TABLE["anomaly_signals"].keep_days, 365)

    def test_발송이력은_90일_내보내기_없음(self):
        p = BY_TABLE["notification_deliveries"]
        self.assertEqual(p.keep_days, 90)
        self.assertFalse(p.export_before_delete)

    def test_포트폴리오는_30일(self):
        self.assertEqual(BY_TABLE["portfolio_snapshots"].keep_days, 30)

    def test_기본은_모든_정책(self):
        self.assertEqual(len(plan(None, Path("/tmp/x"))), len(POLICIES))


if __name__ == "__main__":
    unittest.main()

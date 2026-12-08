import datetime as dt
import os
import tempfile
import unittest

import duckdb

from collect_dart_web_time import ensure_schema, parse_page, save_day, seed_kind

D0, D1 = dt.date(2025, 3, 3), dt.date(2025, 3, 4)
NOW = dt.datetime(2026, 12, 7, 18, 0)


def web_row(rcept, day, hm):
    h, m = map(int, hm.split(":"))
    return (rcept, day, dt.datetime.combine(day, dt.time(h, m)), hm, "00126380", "회사", "유가증권시장",
            "보고서", "회사", day, None, NOW)


class TestDartWebTime(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.con = duckdb.connect()
        ensure_schema(self.con)

    def seed(self, rows):
        path = os.path.join(self.tmp, "seed.parquet")
        c = duckdb.connect()
        c.execute("create table s(rcept_no varchar, list_date date, market_disclosed_at timestamp, disclosed_hm varchar,"
                  " kind_acptno varchar, match_rule varchar)")
        c.executemany("insert into s values (?,?,?,?,?,'kind_number')",
                      [(r, d, dt.datetime.combine(d, dt.time(*map(int, hm.split(":")))), hm, "K" + r) for r, d, hm in rows])
        c.execute(f"copy s to '{path}' (format parquet)")
        return seed_kind(self.con, path)

    def times(self):
        return {r[0]: (r[1], r[2]) for r in self.con.execute(
            "select rcept_no, source, strftime(market_disclosed_at, '%Y-%m-%d %H:%M') from dart_web_time").fetchall()}

    def test_예전_DB_는_출처_열을_더하고_웹으로_본다(self):
        con = duckdb.connect()
        con.execute("""create table dart_web_list (rcept_no varchar not null, list_date date not null,
            market_disclosed_at timestamp not null, disclosed_hm varchar not null, corp_code varchar, corp_name varchar,
            market varchar, report_nm varchar, flr_nm varchar, shown_rcept_dt date, rm varchar,
            collected_at timestamp not null, primary key (rcept_no, list_date))""")
        con.execute("insert into dart_web_list values (?,?,?,?,?,?,?,?,?,?,?,?)", web_row("A", D0, "09:10"))
        ensure_schema(con)
        self.assertEqual(con.execute("select source from dart_web_time").fetchall(), [("dart_web",)])

    def test_시드는_웹에_있는_접수번호를_건너뛰고_다시_넣어도_같다(self):
        save_day(self.con, D0, [web_row("A", D0, "09:10")], "done", 1, 1, 0, None, NOW)
        got = self.seed([("A", D0, "09:11"), ("B", D0, "10:00")])
        self.assertEqual(got, {"seed_rows": 2, "inserted": 1, "skipped_already_web": 1})
        self.seed([("A", D0, "09:11"), ("B", D0, "10:00")])
        self.assertEqual(self.times(), {"A": ("dart_web", "2025-03-03 09:10"), "B": ("kind", "2025-03-03 10:00")})

    def test_웹_수집은_이미_있는_접수번호를_건너뛴다(self):
        self.seed([("B", D1, "10:00"), ("C", D0, "18:40")])
        save_day(self.con, D0, [web_row("A", D0, "09:10")], "done", 1, 1, 0, None, NOW)
        got = save_day(self.con, D1, [web_row("A", D1, "09:30"), web_row("B", D1, "10:01"), web_row("C", D1, "07:30"),
                                      web_row("D", D1, "13:00")], "done", 4, 1, 0, None, NOW)
        self.assertEqual(got, (1, 3))                                            # D 만 새로
        self.assertEqual(self.times(), {"A": ("dart_web", "2025-03-03 09:10"),   # 웹 값 유지 (다른 날짜라도)
                                        "B": ("kind", "2025-03-04 10:00"),       # kind 값 유지
                                        "C": ("kind", "2025-03-03 18:40"),
                                        "D": ("dart_web", "2025-03-04 13:00")})
        day = self.con.execute("select status, rows_saved, note from dart_web_day where list_date = ?", [D1]).fetchone()
        self.assertEqual(day, ("done", 1, "이미 있던 접수번호 3건은 그대로 둠"))
        self.assertEqual(save_day(self.con, D1, [web_row("D", D1, "13:00")], "done", 1, 1, 0, None, NOW), (0, 1))

    def test_overwrite_는_그날과_같은_접수번호의_kind_행을_덮어쓴다(self):
        self.seed([("B", D1, "10:00"), ("C", D0, "18:40"), ("X", D1, "11:00"), ("Y", D0, "09:00")])
        # C 는 전날 저녁 접수분이 다음 날 07:30 에 게시됐다
        save_day(self.con, D1, [web_row("B", D1, "10:01"), web_row("C", D1, "07:30")], "done", 2, 1, 0, None, NOW,
                 overwrite=True)
        self.assertEqual(self.times(), {"B": ("dart_web", "2025-03-04 10:01"),   # 같은 날짜 kind → 웹
                                        "C": ("dart_web", "2025-03-04 07:30"),   # 다른 날짜 kind 도 지움
                                        "Y": ("kind", "2025-03-03 09:00")})      # 안 받은 날짜는 kind 유지
        self.assertNotIn("X", self.times())                                      # 받은 날짜의 웹에 없는 kind 행은 지움
        self.assertEqual(self.con.execute("select status from dart_web_day").fetchall(), [("done",)])

    def test_뷰는_웹_출처를_먼저_고른다(self):
        save_day(self.con, D1, [web_row("A", D1, "15:00")], "done", 1, 1, 0, None, NOW)
        self.con.execute("insert into dart_web_list (rcept_no, list_date, market_disclosed_at, disclosed_hm, collected_at,"
                         " source) values ('A', ?, ?, '09:00', ?, 'kind')", [D0, dt.datetime(2025, 3, 3, 9), NOW])
        self.assertEqual(self.times()["A"], ("dart_web", "2025-03-04 15:00"))

    def test_목록_한_쪽을_읽는다(self):
        body = ('<span class="txtCB" id="txtCB">1</span> (2025년 03월 04일) <table><tr>'
                '<td>07:30</td><td><span class="tagCom_kospi" title="유가증권시장"></span>'
                '<a onclick="openCorpInfoNew(\'00126380\')">삼성전자</a></td>'
                '<td><a id="r_20250304800123">결산실적공시예고</a></td><td>삼성전자</td><td>2025.03.03</td>'
                '<td><span title="유가증권시장본부"></span></td></tr></table>')
        total, rows = parse_page(body, D1, NOW)
        self.assertEqual(total, 1)
        r = rows[0]
        self.assertEqual((r[0], r[2], r[4], r[6], r[9]), ("20250304800123", dt.datetime(2025, 3, 4, 7, 30),
                                                          "00126380", "유가증권시장", D0))


if __name__ == "__main__":
    unittest.main()

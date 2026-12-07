"""Archive official decision dates, including holds, against observed ECOS rates."""
from datetime import date, timedelta
from decimal import Decimal
import json
from pathlib import Path

import duckdb

from air_ecos_collect import expected_data
from air_paths import duckdb_path

HERE = Path(__file__).resolve().parent


def main():
    reference = json.loads((HERE / "bok-reference.json").read_text(encoding="utf-8"))
    start, end = (date.fromisoformat(reference[k]) for k in ("start", "end"))
    _, meetings = expected_data(reference, start, end)
    with duckdb.connect(str(duckdb_path("ecos.duckdb"))) as con:
        con.execute("""create table if not exists policy_rate_decisions(
            decision_date date primary key, previous_rate decimal(12,6), actual_rate decimal(12,6),
            change_pp decimal(12,6), direction varchar, calendar_url varchar, rate_history_url varchar,
            source_basis varchar, ecos_observed_at timestamptz)""")
        con.execute("begin")
        for day, previous, actual, change, calendar_url, history_url in meetings:
            observation = con.execute("select value,observed_at from indicator_observations where series_id='BOK_BASE_RATE' and period_key=?", [day.strftime("%Y%m%d")]).fetchone()
            preceding = con.execute("select value from indicator_observations where series_id='BOK_BASE_RATE' and period_key=?", [(day-timedelta(days=1)).strftime("%Y%m%d")]).fetchone()
            if observation is None or preceding is None or observation[0] != actual or preceding[0] != previous:
                raise ValueError("Official decision and ECOS observation do not match.")
            direction = "hold" if change == 0 else "hike" if change > 0 else "cut"
            con.execute("""insert into policy_rate_decisions values(?,?,?,?,?,?,?,?,?)
                on conflict(decision_date) do update set ecos_observed_at=excluded.ecos_observed_at""",
                [day,previous,actual,change,direction,calendar_url,history_url,"official_reference_calendar_plus_verified_ecos",observation[1]])
        con.execute("commit")
        output = HERE / "data/policy-rate-decisions.parquet"
        con.execute("copy policy_rate_decisions to ? (format parquet, compression zstd)", [str(output)])
        print(con.execute("select direction,count(*) from policy_rate_decisions group by direction order by direction").fetchall())


if __name__ == "__main__":
    main()

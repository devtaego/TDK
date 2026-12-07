"""KIND 분 단위 시각 → DART 접수번호 시드 (DART 웹 시각 테이블에 source='kind' 로 넣을 것)

연결 규칙 (2026-12-07 실측)
1. 번호 규칙: KIND 접수번호의 9번째 자리 0 을 8(유가)·9(코스닥)·6(코넥스)으로 바꾼 번호가 DART 목록에 있고,
   같은 날짜·같은 제목 핵심어면 그 공시다. 접수번호를 그대로 맞추면 대부분 남의 공시다 (번호 체계가 달라 우연히 겹침)
2. 나머지(금감원에 먼저 내는 주요사항보고서 등): 같은 종목코드·같은 날짜·제목 핵심어 포함, 후보가 정확히 1건일 때만
3. 모호하거나 없으면 버린다 (시각을 지어 붙이지 않는다)

2026-12-07 결과: KIND 79,172건 → 번호 규칙 68,276 + 종목·날짜·제목 8,410 = 76,686건 (96.9%), 못 붙인 것 2,486건.
DART 웹 시험 11일치와 겹친 840건: 같은 분 786, 1분 차이 51, 그 이상 3 (웹 목록에 옛 공시가 다시 실린 경우).
1회용이다. 시드는 collect_dart_web_time.py --seed-kind 로 넣는다. KIND 원본(kind_timed_v2.duckdb)이 필요하다.

사용: python build_kind_time_seed.py --data-root <analysis-data> --out kind_time_seed.parquet
"""
import argparse, duckdb, json, os
ap = argparse.ArgumentParser(description="KIND 시각 → DART 접수번호 시드")
ap.add_argument("--data-root", required=True, help="analysis-data 폴더 (duckdb/, evidence/ 가 있는 곳)")
ap.add_argument("--out", required=True, help="출력 parquet")
a = ap.parse_args(); A, OUT = a.data_root, a.out
c = duckdb.connect()
c.execute(f"attach '{A}/duckdb/dart_all.duckdb' as d (read_only)")
c.execute(f"attach '{A}/duckdb/kind_timed_v2.duckdb' as k (read_only)")
c.execute("create temp macro tnorm(x) as regexp_replace(regexp_replace(coalesce(x,''), '^\\s*\\[[^\\]]*\\]', ''), '[\\s()ㆍ·\\.,]|안내공시|공정공시|자율공시', '', 'g')")
km = json.load(open(f'{A}/evidence/disclosure/kind_full_map.json', encoding='utf-8'))
c.execute("create temp table kmap(kind_code varchar, stock_code varchar)")
c.executemany("insert into kmap values (?,?)", [(r['kind_code'], r['stock_code']) for r in km if r.get('status') == 'matched'])
c.execute("""create temp table kt as select acptno, strptime(time, '%Y-%m-%d %H:%M') as t, name, title, kind_code,
             tnorm(title) as tn from k.kind_timed where time is not null""")
c.execute("create temp table dl as select rcept_no, rcept_dt, stock_code, corp_name, report_nm, tnorm(report_nm) as tn from d.dart_list where rcept_dt >= '20231101'")
# 1) 번호 규칙
c.execute("""create temp table r1 as
select kt.acptno, dl.rcept_no, kt.t, 'kind_number' as how
from kt join dl on dl.rcept_no in (substr(kt.acptno,1,8)||'8'||substr(kt.acptno,10),
                                   substr(kt.acptno,1,8)||'9'||substr(kt.acptno,10),
                                   substr(kt.acptno,1,8)||'6'||substr(kt.acptno,10))
where dl.rcept_dt = strftime(kt.t, '%Y%m%d') and position(substr(kt.tn,1,6) in dl.tn) > 0""")
amb = c.execute("select count(*) from (select acptno from r1 group by 1 having count(*)>1)").fetchone()[0]
c.execute("delete from r1 where acptno in (select acptno from r1 group by 1 having count(*)>1)")
# 2) 종목·날짜·제목 (남은 것만, 후보 1건일 때만)
c.execute("""create temp table cand as
select kt.acptno, dl.rcept_no, kt.t
from kt join kmap using(kind_code)
join dl on dl.stock_code = kmap.stock_code and dl.rcept_dt = strftime(kt.t, '%Y%m%d')
where kt.acptno not in (select acptno from r1)
  and dl.rcept_no not in (select rcept_no from r1)
  and position(substr(kt.tn,1,6) in dl.tn) > 0""")
c.execute("""create temp table r2 as select acptno, any_value(rcept_no) rcept_no, any_value(t) t, 'stock_date_title' how
             from cand group by acptno having count(*) = 1""")
# 같은 DART 공시에 KIND 두 건이 붙으면 둘 다 버린다
c.execute("create temp table rr as select * from r1 union all select * from r2")
dup = c.execute("select count(*) from (select rcept_no from rr group by 1 having count(*)>1)").fetchone()[0]
c.execute("delete from rr where rcept_no in (select rcept_no from rr group by 1 having count(*)>1)")
tot = c.execute("select count(*) from kt").fetchone()[0]
stats = dict(kind_rows=tot, number_rule=c.execute("select count(*) from rr where how='kind_number'").fetchone()[0],
             stock_date_title=c.execute("select count(*) from rr where how='stock_date_title'").fetchone()[0],
             dropped_ambiguous_number=amb, dropped_duplicate_dart=dup)
stats['unmatched'] = tot - stats['number_rule'] - stats['stock_date_title']
print(stats)
c.execute(f"""copy (select rcept_no, cast(t as date) as list_date, t as market_disclosed_at, strftime(t,'%H:%M') as disclosed_hm,
                  acptno as kind_acptno, how as match_rule from rr order by t) to '{OUT}' (format parquet)""")
print(c.sql("select how, min(t), max(t) from rr group by 1").fetchall())
print('남은 것 유형:', c.sql("select regexp_replace(title,'\\(.*','') x, count(*) from kt where acptno not in (select acptno from rr) group by 1 order by 2 desc limit 8").fetchall())

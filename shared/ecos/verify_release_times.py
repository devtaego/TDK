"""Read-only reconciliation of priority timestamps, source bytes and stored rows."""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import duckdb
from priority_release_times import ROOT,HERE,LO,HI,SERVICE_LO
from collect_indicators import digest,period_bounds
from air_paths import duckdb_path


def verify():
    data=json.loads((ROOT/'priority-release-times.json').read_text(encoding='utf-8'))
    rows=data['rows'];checked={}
    assert len(rows)==180 and len({(r['release_key'],r['document_id']) for r in rows})==180
    for r in rows:
        assert digest({k:v for k,v in r.items() if k!='record_hash'})==r['record_hash']
        for evidence in [r['date_evidence']]+r['evidence']+([r['metadata_reference']] if r['metadata_reference'] else []):
            path=evidence['raw_ref']
            if path not in checked:checked[path]=hashlib.sha256(Path(path).read_bytes()).hexdigest()
            assert checked[path]==evidence['raw_sha256']
        if r['release_at_kst']:
            kst=datetime.fromisoformat(r['release_at_kst']);utc=datetime.fromisoformat(r['release_at_utc'])
            assert kst==utc and kst.utcoffset().total_seconds()==32400
            if r['family']=='RATE':
                assert kst.date().isoformat()==r['board_date']
                assert r['time_kind']=='yonhap_first_bulletin_proxy'
                assert r['verification_status']=='verified_yonhap_publication_proxy'
                assert r['evidence'][0]['publisher_date_published']==r['release_at_kst']
                assert r['evidence'][0]['method']=='yonhap_original_publication_metadata'
                assert not r['first_public_posting_proven']
                continue
            _,end=period_bounds(r['period_key'],'Q' if r['family']=='GDP' else 'M')
            # December CPI can be released on the last business day before
            # calendar month-end (e.g. 2022-12-30 and 2023-12-29).
            early_cpi=(r['family']=='CPI' and kst.year==end.year and kst.month==end.month and kst.day>=28)
            assert (-3 if early_cpi else 0)<=(kst.date()-end).days<=60
        if r['family']=='RATE':assert r['release_at_kst'] is None and not r['eligible_for_primary_release_window']
        if r['family']=='TRADE_DETAIL':assert not r['eligible_for_primary_release_window']
    with duckdb.connect(str(duckdb_path("ecos.duckdb", must_exist=True)),read_only=True) as c:
        assert c.execute('select count(*) from priority_release_times').fetchone()[0]==180
        assert c.execute('select count(*) from indicator_observations').fetchone()[0]==3594
        assert c.execute('select count(*) from macro_release_facts').fetchone()[0]==1331
    result={'generated_at':datetime.now(timezone.utc).isoformat(),'status':'passed','records':len(rows),
      'confirmed_official_minute':sum(r['release_at_kst'] is not None and r['family']!='RATE' for r in rows),
      'yonhap_proxy_clocks':sum(r['time_kind']=='yonhap_first_bulletin_proxy' for r in rows),
      'eligible_primary_release_window':sum(r['eligible_for_primary_release_window'] for r in rows),
      'source_files_verified':len(checked),'service_records':sum(r['within_service_window'] for r in rows),
      'timezone_check':'passed','period_alignment_check':'passed','record_hash_check':'passed',
      'core_snapshot_rows':3594,'core_release_values':1331,'coverage':data['report']['coverage'],
      'limitations':['Rate decision clocks are Yonhap publication proxies, not verified BOK press-distribution clocks. Missing bulletin evidence remains NULL. RSS pubDate remains reference metadata only.',
        '202607 initial monthly trade release remains missing; the separately archived 11:00 full report is excluded from first-release windows.',
        'Official header/embargo times do not prove the first moment of public web access.']}
    (ROOT/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':verify()

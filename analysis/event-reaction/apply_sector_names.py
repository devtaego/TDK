"""Attach verified current official labels without recalculating reactions."""
import json
import duckdb
from analyze_daily import HERE,file_hash,save_parquet,write_json
from reaction_paths import reaction_root


def apply():
    out=reaction_root()/'sectors-v3'
    names=json.loads((HERE/'sector_names.json').read_text(encoding='utf-8'))
    evidence=json.loads((HERE/'sector-name-evidence.json').read_text(encoding='utf-8'))
    verified={str(r['code']).strip().zfill(3):str(r['name']).strip() for q in evidence['requests'] for r in q['rows']}
    if names!=verified:raise ValueError('Name mapping does not match official response evidence')
    manifest=json.loads((out/'manifest.json').read_text(encoding='utf-8'))
    profiles=json.loads((out/'profiles.json').read_text(encoding='utf-8'))
    for source in manifest['sources']:
        source.update(name=names[source['code']],name_verified=True)
        manifest['config']['indices'][source['code']]['name']=source['name']
    for p in profiles:p['index_name']=names[p['index_code']]
    manifest.update(name_status='verified_mapping',name_mapping_sha256=file_hash(HERE/'sector_names.json'),
                    name_evidence_sha256=file_hash(HERE/'sector-name-evidence.json'))
    write_json(out/'manifest.json',manifest);write_json(out/'profiles.json',profiles)
    with duckdb.connect() as c:save_parquet(c,out/'profiles.parquet',profiles)
    text=(out/'report.md').read_text(encoding='utf-8')
    text=text.replace('업종명은 검증된 연결표가 제공되기 전까지 코드로 유지한다.',
        '업종명은 키움 공식 ka10101 목록과 연결했으며 현재 명칭을 사용한다. 과거 시점의 분류 이력을 증명하는 것은 아니다.')
    text=text.replace('| 코드 |','| 업종·그룹 (코드) |')
    for source in manifest['sources']:
        code=source['code'];marker=' *' if source['short_history'] else ''
        text=text.replace('| '+code+marker+' |','| '+names[code]+' ('+code+')'+marker+' |')
    (out/'report.md').write_text(text,encoding='utf-8')
    print(json.dumps({'verified_sector_names':len(manifest['sources']),'statistics_unchanged':True},ensure_ascii=False))


if __name__=='__main__':apply()

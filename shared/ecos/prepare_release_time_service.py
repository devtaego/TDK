"""Publish only the one-year subset of the local priority time evidence."""
from datetime import datetime,timezone
import json
import uuid
from priority_release_times import ROOT,RULE,SERVICE_LO,HI
from collect_indicators import canonical,sql_literal


def main():
    archive=json.loads((ROOT/'priority-release-times.json').read_text(encoding='utf-8'))
    rows=[r for r in archive['rows'] if r['within_service_window']]
    batch={'run_id':str(uuid.uuid4()),'rule_version':RULE,'start':str(SERVICE_LO),'end':str(HI),
      'started_at':datetime.now(timezone.utc).isoformat(),'records':rows}
    target=ROOT/'service-batch.json'
    if target.exists():
        prior=json.loads(target.read_text(encoding='utf-8'))
        if prior['records']==rows:batch=prior
    target.write_text(canonical(batch)+'\n',encoding='utf-8')
    (ROOT/'service.sql').write_text('select air.sync_priority_release_times('+sql_literal(canonical(batch))+'::jsonb);\n',encoding='utf-8')
    print(json.dumps({'run_id':batch['run_id'],'records':len(rows),'confirmed_clock':sum(r['release_at_kst'] is not None for r in rows),
      'yonhap_proxy_clocks':sum(r['time_kind']=='yonhap_first_bulletin_proxy' for r in rows),
      'date_only':sum(r['release_at_kst'] is None for r in rows),'eligible_primary':sum(r['eligible_for_primary_release_window'] for r in rows)}))


if __name__=='__main__':main()

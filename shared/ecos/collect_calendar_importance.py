"""Archive Korean calendar importance, independently of empirical reaction stars."""
import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import time
import requests

ORIGIN = 'https://globalmonitor.einfomax.co.kr'

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--start', default='2021-12-06')
    p.add_argument('--end', default='2026-12-06')
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    def save(path, value):
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    session = requests.Session()
    session.headers['Referer'] = ORIGIN + '/infomax_kw_em.html'
    response = session.get(ORIGIN + '/eco/nationmaster', timeout=30)
    response.raise_for_status()
    nations = response.json()
    save(a.output / 'nations.json', nations)
    def walk(x):
        if isinstance(x, dict):
            if x.get('code') == 'kr': yield x
            for v in x.values(): yield from walk(v)
        elif isinstance(x, list):
            for v in x: yield from walk(v)
    korea, = list(walk(nations))
    start, end = date.fromisoformat(a.start), date.fromisoformat(a.end)
    assert start <= end
    month = start.replace(day=1)
    records, batches = {}, []
    raw = a.output / 'raw'
    raw.mkdir(exist_ok=True)
    while month <= end:
        payload = dict(date=month.isoformat(), country=[str(korea['id'])], impact=['1','2','3'], frequencyType='month', paramCountry=None)
        path = raw / f'{month:%Y-%m}.json'
        if path.exists():
            data = json.loads(path.read_text(encoding='utf-8'))
        else:
            for attempt in range(3):
                try:
                    response = session.post(ORIGIN + '/eco/master', json=payload, timeout=45)
                    response.raise_for_status()
                    data = response.json()
                    assert isinstance(data['data'], list)
                    break
                except (requests.RequestException, ValueError, KeyError):
                    if attempt == 2: raise
                    time.sleep(attempt + 1)
            save(path, data)
        batches.append({'request':payload, 'rows':len(data['data'])})
        for r in data['data']:
            assert r['nation_code'] == 'kr'
            stamp = datetime.fromisoformat(r['event_timestamp'].replace('Z','+00:00'))
            day = stamp.astimezone(timezone(timedelta(hours=9))).date()
            if start <= day <= end:
                records[(str(r['rowid']),str(r['id']),r['event_timestamp'])] = r
        print(f'{month:%Y-%m} {len(data["data"])}', flush=True)
        month = date(month.year + (month.month == 12), month.month % 12 + 1, 1)
        time.sleep(.15)
    groups = defaultdict(list)
    for r in records.values(): groups[str(r['id'])].append(r)
    items = []
    for key, rows in sorted(groups.items()):
        stars = sorted({int(r['impact']) for r in rows})
        items.append(dict(event_id=key, names=sorted({r['event_kor'] for r in rows}), stars_observed=stars,
                          count=len(rows), first=min(r['event_timestamp'] for r in rows), last=max(r['event_timestamp'] for r in rows)))
    save(a.output / 'items.json', items)
    save(a.output / 'records.json', list(records.values()))
    save(a.output / 'manifest.json', dict(source=ORIGIN+'/eco/master', source_page=ORIGIN+'/infomax_kw_em.html',
        country=korea, start=a.start,end=a.end, date_basis='Asia/Seoul',collected_at=datetime.now(timezone.utc).isoformat(),
        batches=batches, rows=len(records), distinct_event_ids=len(items), interpretation='vendor calendar importance; not empirical sector impact'))
    print(json.dumps(items,ensure_ascii=False), flush=True)

if __name__ == '__main__': main()

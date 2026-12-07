"""Read-only development evidence for the HK benchmark UI; held-out IDs rejected."""
from pathlib import Path
from parser import load_json


def development_examples(root):
    data=Path(root)/'data/apac/hk_cash_equities_v1'
    dev=set(load_json(data/'splits.json')['dev'])
    gold=load_json(data/'gold.json')
    return [dict(id=c['id'],text=c['text'],category=gold[c['id']]['category'])
            for c in load_json(data/'inputs.json') if c['id'] in dev]


def case_detail(root,cid):
    root=Path(root)
    if cid not in {c['id'] for c in development_examples(root)}:
        raise ValueError('Select a HK development case; held-out cases are not exposed')
    data=root/'data/apac/hk_cash_equities_v1'
    label=load_json(data/'gold.json')[cid]
    original=next(c for c in load_json(data/'inputs.json') if c['id']==cid)
    result=dict(case=original,expected=label['expected'],rationale=label['rationale'],
                category=label['category'],responses=[])
    progress=root/'runs/hk-security-master/progress.json'
    if not progress.exists():
        return result
    plan=load_json(progress)
    name=plan['suite']
    if Path(name).name!=name:
        raise ValueError('Invalid saved suite path')
    suite=progress.parent/name
    lookup=suite/'lookups.json'
    result['lookup']=load_json(lookup).get(cid) if lookup.exists() else None
    for run in plan['runs']:
        if Path(run['name']).name!=run['name']:
            raise ValueError('Invalid saved run path')
        folder=suite/run['name']
        response_file=folder/'responses.json'
        prediction=next((p for p in load_json(response_file) if p['id']==cid),None) if response_file.exists() else None
        report_file=folder/'report.json'
        score=next((r for r in load_json(report_file)['results'] if r['id']==cid),None) if report_file.exists() else None
        # An older provisional report can still mark a newly saved response missing.
        # Do not show that stale score as an assessment of the new response.
        if prediction and score and score.get('error')=='Missing prediction or response content':
            score=None
        result['responses'].append(dict(model=run['model'],condition=run['condition'],prediction=prediction,score=score))
    return result

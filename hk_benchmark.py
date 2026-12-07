"""Paired APAC/HK security-context benchmark. Development inference only."""
from __future__ import annotations
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import statistics
import time

from benchmark_jobs import LOCK, benchmark_running
from build_hk_dataset import DATA, check
from models import ParsedInstruction
from parser import ROOT, OPTIONS, decode_json, digest, evaluate, infer, load_json, request_json, system_prompt, write_json
from secmaster import DATABASE, prepare_case, validate_reference

MODELS = ('qwen3:8b','qwen3.5:9b','llama3.1:8b','gemma3:12b')
CONDITIONS = ('baseline','security_lookup')
RUNS = ROOT/'runs/hk-security-master'
PROGRESS = RUNS/'progress.json'
MANIFEST = DATA/'manifest.json'
BASE = 'http://127.0.0.1:11434'


def now():
    return datetime.now(timezone.utc).isoformat()


def fingerprint():
    paths = ['POLICY.md','schema.json','models.py','parser.py','secmaster.py',
             'build_hk_dataset.py','hk_benchmark.py',
             *[str((DATA/name).relative_to(ROOT)).replace('\\','/') for name in ('inputs.json','gold.json','splits.json')],
             str(DATABASE.relative_to(ROOT)).replace('\\','/')]
    return {p:digest(ROOT/p) for p in paths}


def dataset():
    inputs,gold,splits = (load_json(DATA/name) for name in ('inputs.json','gold.json','splits.json'))
    check(inputs,gold,splits)
    return inputs,gold,splits


def freeze():
    inputs,gold,splits = dataset()
    with closing(sqlite3.connect(DATABASE.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        members = {row[0] for row in db.execute('SELECT security_id FROM securities')}
        metadata = json.loads(db.execute('SELECT value FROM metadata').fetchone()[0])
    for label in gold.values():
        for order in label['expected']['orders']:
            if order['action']=='NEW' and order['instrument'] not in members:
                raise ValueError('Expected instrument outside frozen HK universe')
    hashes = fingerprint()
    if MANIFEST.exists():
        old = load_json(MANIFEST)
        if old['hashes']!=hashes:
            raise ValueError('Frozen HK benchmark changed. Create a new dataset version; do not overwrite the manifest.')
        return old
    manifest = dict(dataset='APAC / Hong Kong cash equities v1', frozen_at=now(), hashes=hashes,
                    counts=check(inputs,gold,splits),reference=metadata,
                    authoring='Internally authored synthetic labels; no independent desk review.',
                    split_caveat='Distinct messages, stratified 14/6 by category. Related policy scenarios and templates may occur across splits; not an independent desk sample.',
                    comparison='Same messages, policy, schema and expected labels. Fixed HK alias context versus exact local lookup candidates. Entire context pipelines are compared, not a pure model change.')
    write_json(MANIFEST,manifest)
    return manifest


def score_run(cases, gold, predictions, lookup_evidence, database):
    report = evaluate(cases,gold,predictions)
    rows = {row['id']:row for row in report['results']}
    prediction_map = {p['id']:p for p in predictions}
    counts = Counter()
    timings = []
    for case in cases:
        cid=case['id']; row=rows[cid]; evidence=lookup_evidence[cid]
        if prediction_map.get(cid,{}).get('truncated'):
            row['request_failure']=True
            row['exact_match']=False
            row['error']='Truncated completion'
        expected=gold[cid]['expected']
        expected_new = [o for o in expected['orders'] if o['action']=='NEW']
        retrieved = {c['security_id'] for c in evidence['candidates']}
        counts['expected_new_legs'] += len(expected_new)
        counts['retrieved_expected_new_legs'] += sum(o['instrument'] in retrieved for o in expected_new)
        if expected_new:
            counts['expected_new_messages'] += 1
            counts['lookup_covered_new_messages'] += all(o['instrument'] in retrieved for o in expected_new)
        counts['no_exact_candidates'] += not evidence['candidates']
        counts['messages_with_spelling_suggestions'] += bool(evidence['suggestions'])
        timings.append(evidence['lookup_latency_ms'])
        row['reference_valid']=None
        row['reference_errors']=[]
        row['postcheck_accepted_actionable']=False
        row['postcheck_false_actionable']=False
        row['postcheck_correct_actionable']=False
        if row['schema_valid'] and not row['request_failure']:
            actual=ParsedInstruction.model_validate(decode_json(prediction_map[cid]['raw'])).model_dump()
            checked=validate_reference(actual,evidence,case['context'],database)
            row['reference_valid']=checked['valid']
            row['reference_errors']=checked['errors']
            counts['reference_checked'] += 1
            counts['reference_rejected'] += not checked['valid']
            row['postcheck_accepted_actionable']=checked['valid'] and actual['status']=='PARSED'
            row['postcheck_false_actionable']=row['postcheck_accepted_actionable'] and row['expected_non_actionable']
            row['postcheck_correct_actionable']=row['postcheck_accepted_actionable'] and row['exact_match']
            counts['instrument_checked_new_legs'] += len(expected_new)
            if len(actual['orders'])==len(expected['orders']) and actual['status']=='PARSED':
                counts['correct_new_instruments'] += sum(
                    a['instrument']==e['instrument'] for a,e in zip(actual['orders'],expected['orders']) if e['action']=='NEW')
        counts['postcheck_accepted_actionable'] += row['postcheck_accepted_actionable']
        counts['postcheck_false_actionable'] += row['postcheck_false_actionable']
        counts['postcheck_correct_actionable'] += row['postcheck_correct_actionable']
    # Run the SAME post-check on both conditions. Raw model scores above remain
    # separate; rejecting an incorrect output never turns it into an exact match.
    for key in ('expected_new_legs','retrieved_expected_new_legs','expected_new_messages',
                'lookup_covered_new_messages','no_exact_candidates','messages_with_spelling_suggestions',
                'reference_checked','reference_rejected','postcheck_accepted_actionable',
                'postcheck_false_actionable','postcheck_correct_actionable','correct_new_instruments','instrument_checked_new_legs'):
        counts.setdefault(key,0)
    report['summary']['request_failure']=sum(r['request_failure'] for r in report['results'])
    for category,summary in report['by_category'].items():
        summary['request_failure']=sum(r['request_failure'] for r in report['results'] if r['category']==category)
    report['security_metrics']=dict(counts, lookup_p50_ms=statistics.median(timings) if timings else None,
        lookup_recall=(counts['retrieved_expected_new_legs']/counts['expected_new_legs']) if counts['expected_new_legs'] else None,
        new_instrument_accuracy=counts['correct_new_instruments']/counts['expected_new_legs'] if counts['expected_new_legs'] else None,
        note='Reference gate is identical for both conditions. Raw false-actionable and exact-match metrics precede the gate. Lookup latency is measured once during preparation, not added to model latency.')
    return report


def paired_comparison(reports):
    comparisons=[]
    for model in MODELS:
        pair={condition:reports.get((model,condition)) for condition in CONDITIONS}
        if not all(pair.values()):
            continue
        before,after=pair['baseline'],pair['security_lookup']
        a={r['id']:r for r in before['results']}; b={r['id']:r for r in after['results']}
        common=sorted(set(a)&set(b))
        wins=sum(not a[c]['exact_match'] and b[c]['exact_match'] for c in common)
        losses=sum(a[c]['exact_match'] and not b[c]['exact_match'] for c in common)
        comparisons.append(dict(model=model,cases=len(common),baseline=before['summary'],
            security_lookup=after['summary'],baseline_security=before['security_metrics'],
            lookup_security=after['security_metrics'],wins=wins,losses=losses,
            unchanged=len(common)-wins-losses,
            exact_match_delta=after['summary']['exact_match']-before['summary']['exact_match'],
            by_category={cat:dict(baseline=before['by_category'][cat],security_lookup=after['by_category'][cat]) for cat in before['by_category']}))
    return comparisons


def status():
    if not PROGRESS.exists():
        return {'active':False,'status':'not_started','runs':[],'comparisons':[]}
    plan=load_json(PROGRESS)
    try:
        lock=load_json(LOCK)
    except (ValueError,OSError):
        lock={}
    plan['active']=benchmark_running() and lock.get('kind')=='hk_security_master' and lock.get('suite')==plan['suite']
    if plan['status']=='running' and not plan['active']:
        plan['status']='interrupted'
    return plan


def refresh_progress(plan, cases, gold, evidence, db_path, suite):
    reports={}
    for run in plan['runs']:
        directory=suite/run['name']
        predictions=load_json(directory/'responses.json') if (directory/'responses.json').exists() else []
        run['saved']=len(predictions)
        run['status']='complete' if len(predictions)==len(cases) else 'running' if predictions else 'queued'
        if predictions:
            report=score_run(cases,gold,predictions,evidence,db_path)
            report['provenance']=dict(model=run['model'],condition=run['condition'],mode='schema',split='dev',
                                      suite=plan['suite'],incomplete=len(predictions)!=len(cases))
            write_json(directory/'report.json',report)
            run['summary']=report['summary']; run['security_metrics']=report['security_metrics']
            if len(predictions)==len(cases):
                reports[(run['model'],run['condition'])]=report
    plan['comparisons']=paired_comparison(reports)
    plan['saved_requests']=sum(r['saved'] for r in plan['runs'])
    plan['updated_at']=now()
    write_json(suite/'progress.json',plan)
    write_json(PROGRESS,plan)


def run(resume=None):
    if benchmark_running():
        raise RuntimeError('Another benchmark owns the local model service')
    manifest=freeze()
    tags=request_json(BASE,'/api/tags',timeout=10)['models']
    installed={m['name']:m for m in tags}
    if set(MODELS)-set(installed):
        raise ValueError('Required models are missing: '+str(sorted(set(MODELS)-set(installed))))
    RUNS.mkdir(parents=True,exist_ok=True)
    if LOCK.exists():
        LOCK.unlink()  # Stale only: live ownership was checked above.
    suite=Path(resume).resolve() if resume else RUNS/datetime.now().strftime('%Y%m%d-%H%M%S')
    if suite.parent!=RUNS.resolve():
        raise ValueError('Resume directory must be a suite directly inside runs/hk-security-master')
    with LOCK.open('x',encoding='utf-8') as handle:
        json.dump(dict(pid=os.getpid(),kind='hk_security_master',suite=suite.name,started_at=now()),handle)
    plan=None
    try:
        inputs,gold,splits=dataset()
        selected=set(splits['dev'])
        cases=[case for case in inputs if case['id'] in selected]
        # Only development messages are prepared for inference or sent to Ollama.
        if resume:
            plan=load_json(suite/'progress.json')
            if load_json(suite/'manifest.json')!=manifest:
                raise ValueError('Resume manifest differs from frozen source')
            for run_info in plan['runs']:
                config=load_json(suite/run_info['name']/'config.json')
                if config['installed_model']['digest']!=installed[run_info['model']]['digest']:
                    raise ValueError('Installed model changed since this suite started')
            evidence=load_json(suite/'lookups.json')
            conditions={c:load_json(suite/(c+'-inputs.json')) for c in CONDITIONS}
        else:
            suite.mkdir()
            shutil.copyfile(DATABASE,suite/'reference.sqlite3')
            write_json(suite/'manifest.json',manifest)
            (suite/'system-prompt.txt').write_text(system_prompt(),encoding='utf-8')
            evidence={}; prepared=[]
            for case in cases:
                started=time.perf_counter()
                changed,lookup=prepare_case(case,suite/'reference.sqlite3')
                lookup['lookup_latency_ms']=(time.perf_counter()-started)*1000
                evidence[case['id']]=lookup
                prepared.append(changed)
            conditions={'baseline':cases,'security_lookup':prepared}
            write_json(suite/'lookups.json',evidence)
            for condition,value in conditions.items():
                write_json(suite/(condition+'-inputs.json'),value)
            plan=dict(suite=suite.name,status='running',started_at=now(),split='dev',mode='schema',
                dataset=manifest['dataset'],cases_per_run=140,total_requests=1120,held_out=60,
                counts=manifest['counts'],reference=manifest['reference'],runs=[],comparisons=[],
                methodology=manifest['comparison'],authoring=manifest['authoring'],
                split_caveat=manifest['split_caveat'],
                latency_note='Requests are interleaved and condition order alternates by case. Model latency includes load time; load duration is retained. Lookup preparation latency is separate.')
            for model in MODELS:
                for condition in CONDITIONS:
                    name=model.replace(':','-')+'-'+condition
                    (suite/name).mkdir()
                    run_info=dict(model=model,condition=condition,name=name,status='queued',saved=0,total=140)
                    plan['runs'].append(run_info)
                    write_json(suite/name/'config.json',dict(model=model,condition=condition,mode='schema',split='dev',
                        installed_model=installed[model],options=OPTIONS,think=False,case_ids=[c['id'] for c in cases],
                        manifest=manifest,system_prompt_sha256=hashlib.sha256(system_prompt().encode()).hexdigest(),
                        user_payload_sha256=hashlib.sha256(json.dumps(conditions[condition],sort_keys=True).encode()).hexdigest()))
        db_path=suite/'reference.sqlite3'
        if digest(db_path)!=manifest['hashes'][str(DATABASE.relative_to(ROOT)).replace('\\','/')]:
            raise ValueError('Frozen suite database differs from manifest')
        # Original model outputs are always scored before applying the shared gate.
        plan['status']='running'
        refresh_progress(plan,cases,gold,evidence,db_path,suite)
        for model_index,model in enumerate(MODELS):
            if fingerprint()!=manifest['hashes']:
                raise ValueError('Benchmark source changed during inference')
            outputs={}
            directories={}
            for condition in CONDITIONS:
                directory=suite/(model.replace(':','-')+'-'+condition)
                directories[condition]=directory
                outputs[condition]=load_json(directory/'responses.json') if (directory/'responses.json').exists() else []
            maps={condition:{c['id']:c for c in conditions[condition]} for condition in CONDITIONS}
            for index,case in enumerate(cases):
                order=CONDITIONS if (index+model_index)%2==0 else tuple(reversed(CONDITIONS))
                for condition in order:
                    if any(p['id']==case['id'] for p in outputs[condition]):
                        continue
                    effective=maps[condition][case['id']]
                    started=time.perf_counter()
                    try:
                        prediction=infer(model,effective,BASE,'schema',120)
                    except (OSError,ValueError,TypeError,KeyError) as exc:
                        prediction=dict(id=case['id'],error=str(exc),latency_ms=(time.perf_counter()-started)*1000,timestamp=now())
                    prediction.update(request_index=index,condition=condition)
                    # Preserve truncation even when the response cannot decode.
                    response=prediction.get('response',{})
                    prediction['truncated']=response.get('done_reason')=='length' or response.get('done') is False
                    outputs[condition].append(prediction)
                    write_json(directories[condition]/'responses.json',outputs[condition])
                    # Save observable status after every attempted request.
                    for info in plan['runs']:
                        if info['model']==model:
                            info.update(saved=len(outputs[info['condition']]),status='running',current_case=case['id'])
                    plan['saved_requests']=sum(r['saved'] for r in plan['runs'])
                    plan['updated_at']=now()
                    write_json(PROGRESS,plan)
                    write_json(suite/'progress.json',plan)
                if (index+1)%10==0 or index+1==len(cases):
                    refresh_progress(plan,cases,gold,evidence,db_path,suite)
                    print(f'{model}: {index+1}/140 cases in both conditions; {plan["saved_requests"]}/1120 requests',flush=True)
            refresh_progress(plan,cases,gold,evidence,db_path,suite)
            request_json(BASE,'/api/generate',{'model':model,'keep_alive':0},timeout=20)
            print('COMPLETED '+model,flush=True)
        plan['status']='complete'
        plan['finished_at']=now()
        refresh_progress(plan,cases,gold,evidence,db_path,suite)
        print('COMPLETE '+str(suite),flush=True)
    except BaseException as exc:
        if plan is not None:
            plan.update(status='interrupted',error=str(exc),updated_at=now())
            write_json(suite/'progress.json',plan)
            write_json(PROGRESS,plan)
        raise
    finally:
        if LOCK.exists() and load_json(LOCK).get('pid')==os.getpid():
            LOCK.unlink()


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--prepare',action='store_true',help='Validate and freeze without model inference')
    ap.add_argument('--resume',type=Path)
    args=ap.parse_args()
    if args.prepare:
        print(json.dumps(freeze(),indent=2))
    else:
        run(args.resume)


if __name__=='__main__':
    main()

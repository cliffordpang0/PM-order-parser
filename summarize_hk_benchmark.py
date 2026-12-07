"""Audit and summarise a completed, actual HK suite; never synthesise predictions."""
from collections import Counter
from pathlib import Path
import argparse
import json
from parser import ROOT, digest, load_json
from hk_benchmark import MODELS, CONDITIONS, fingerprint


def audit(suite):
    suite=Path(suite)
    progress=load_json(suite/'progress.json')
    manifest=load_json(suite/'manifest.json')
    if progress['status']!='complete' or progress['saved_requests']!=1120:
        raise ValueError('Suite is not complete; do not publish a final comparison')
    if fingerprint()!=manifest['hashes']:
        raise ValueError('Source changed after manifest freeze')
    split=load_json(ROOT/'data/apac/hk_cash_equities_v1/splits.json')
    dev=set(split['dev']); held=set(split['test'])
    seen=[]; records=0; failures=0
    for run in progress['runs']:
        config=load_json(suite/run['name']/'config.json')
        outputs=load_json(suite/run['name']/'responses.json')
        report=load_json(suite/run['name']/'report.json')
        ids=[p['id'] for p in outputs]
        if len(ids)!=140 or len(set(ids))!=140 or set(ids)!=dev or set(ids)&held:
            raise ValueError('Incorrect request IDs or held-out inference')
        if set(config['case_ids'])!=dev or config['mode']!='schema' or config['manifest']!=manifest:
            raise ValueError('Run configuration drift')
        actual=load_json(suite/(run['condition']+'-inputs.json'))
        import hashlib
        if hashlib.sha256(json.dumps(actual,sort_keys=True).encode()).hexdigest()!=config['user_payload_sha256']:
            raise ValueError('Actual request fixture changed')
        if report['summary']['cases']!=140 or report['provenance']['incomplete']:
            raise ValueError('Incomplete report')
        seen.append((run['model'],run['condition'])); records+=len(outputs)
        failures+=report['summary']['request_failure']
    if set(seen)!={(m,c) for m in MODELS for c in CONDITIONS} or len(seen)!=8:
        raise ValueError('Missing or duplicate condition')
    if len(progress['comparisons'])!=4:
        raise ValueError('Missing paired comparisons')
    result=dict(status='verified',requests=records,models=4,conditions=2,development_cases=140,
                held_out_cases_sent=0,request_failures=failures,manifest_matches=True,
                suite=progress['suite'])
    (suite/'audit.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    return progress,result


def summary(progress,audit_result):
    lines=['# APAC / Hong Kong security-master development comparison','',
        'Actual local inference: 140 development cases, four models, two context conditions, schema-constrained output.',
        'The 60 held-out cases were not sent to models. Labels are internally authored synthetic examples, not independently reviewed desk data.','',
        '| Model | Supplied aliases exact | Lookup exact | Change | Improved / regressed |',
        '|---|---:|---:|---:|---:|']
    for p in progress['comparisons']:
        lines.append(f"| {p['model']} | {p['baseline']['exact_match']}/140 | {p['security_lookup']['exact_match']}/140 | {p['exact_match_delta']:+d} | {p['wins']} / {p['losses']} |")
    lines+=['','## Interpretation','',
        'Raw exact match measures every order field, status and issue code before the security gate. A rejection is never scored as a correction.',
        'Both conditions receive the same identifier gate afterwards. Lookup coverage and identifier accuracy are separate from interpretation accuracy.',
        'Conditions use identical messages, policy, model settings, schema and labels; the available alias context differs. This compares context pipelines, not a change in the underlying model.','',
        'Model latency includes possible model load and machine contention; lookup preparation timing is separate. Requests were interleaved with alternating condition order.','']
    for p in progress['comparisons']:
        a,b=p['baseline'],p['security_lookup'];x,y=p['baseline_security'],p['lookup_security']
        lines += [f"## {p['model']}",'',
            '| Measure | Supplied aliases | Security lookup |','|---|---:|---:|',
            f"| Valid JSON | {a['json_valid']}/140 | {b['json_valid']}/140 |",
            f"| Pydantic passed | {a['schema_valid']}/140 | {b['schema_valid']}/140 |",
            f"| Correct NEW instruments | {x['correct_new_instruments']}/{x['expected_new_legs']} | {y['correct_new_instruments']}/{y['expected_new_legs']} |",
            f"| Raw false actionable | {a['false_actionable']}/{a['expected_non_actionable']} | {b['false_actionable']}/{b['expected_non_actionable']} |",
            f"| Unnecessary clarification | {a['unnecessary_clarification']}/{a['expected_parseable']} | {b['unnecessary_clarification']}/{b['expected_parseable']} |",
            f"| Shared gate rejected | {x['reference_rejected']}/{x['reference_checked']} | {y['reference_rejected']}/{y['reference_checked']} |",
            f"| False actionable after gate | {x['postcheck_false_actionable']}/{a['expected_non_actionable']} | {y['postcheck_false_actionable']}/{b['expected_non_actionable']} |",
            f"| Request/missing/truncated failures | {a['request_failure']} | {b['request_failure']} |",
            f"| Model latency p50 (ms) | {a['p50_latency_ms']:.1f} | {b['p50_latency_ms']:.1f} |",
            f"| Model latency p95 (ms) | {a['p95_latency_ms']:.1f} | {b['p95_latency_ms']:.1f} |",'',
            f"Lookup recall of expected NEW legs: {y['retrieved_expected_new_legs']}/{y['expected_new_legs']}.",'',
            '| Category | Baseline exact | Lookup exact |','|---|---:|---:|']
        for category,v in p['by_category'].items():
            lines.append(f"| {category} | {v['baseline']['exact_match']}/14 | {v['security_lookup']['exact_match']}/14 |")
        lines.append('')
    lines+=['## Audit','',json.dumps(audit_result),'',f"Local suite: runs/hk-security-master/{progress['suite']}/",'']
    return '\n'.join(lines)


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('suite',type=Path)
    args=ap.parse_args()
    progress,verified=audit(args.suite)
    (args.suite/'comparison.md').write_text(summary(progress,verified),encoding='utf-8')
    print(json.dumps(verified))

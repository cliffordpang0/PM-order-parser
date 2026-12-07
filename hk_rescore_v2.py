"""Versioned offline evaluation of frozen HK development responses."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import statistics
import time

from hk_benchmark import DATA, now
from hk_wire import WIRE, adapt
from hk_wire_experiment import BASELINE, ROOT, RUNS, SOURCE, controls
from models import ParsedInstruction
from parser import decode_json, digest, evaluate, load_json, write_json
from secmaster_v2 import lookup, validate_reference


RESCORES = ROOT / 'runs/hk-rescore-v2'
PARTITION = ('accepted_correct', 'accepted_wrong_terms', 'accepted_false_actionable',
             'reference_rejected', 'valid_non_actionable', 'invalid_or_failed')


def counts(rows, key='outcome'):
    n = len(rows)
    values = Counter(r[key] for r in rows)
    result = {k: values[k] for k in PARTITION}
    accepted = sum(result[k] for k in PARTITION[:3])
    result.update(cases=n, accepted=accepted, nonaccepted=n-accepted,
                  accepted_precision=result['accepted_correct']/accepted if accepted else None,
                  coverage=accepted/n if n else None)
    assert sum(result[k] for k in PARTITION) == n
    return result


def outcome(row, accepted, rejected):
    if not row['schema_valid'] or row['request_failure']:
        return 'invalid_or_failed'
    if rejected:
        return 'reference_rejected'
    if not accepted:
        return 'valid_non_actionable'
    if row['exact_match']:
        return 'accepted_correct'
    return 'accepted_false_actionable' if row['expected_non_actionable'] else 'accepted_wrong_terms'


def latency(values):
    values = sorted(values)
    return dict(n=len(values), p50_ms=statistics.median(values) if values else None,
                p95_ms=values[math.ceil(.95 * len(values))-1] if values else None)


def for_evaluation(p, wire):
    normalized = dict(p)
    if wire:
        # Invalid wire output must never pass via the canonical decoder.
        if 'canonical' in p:
            normalized['raw'] = json.dumps(p['canonical'])
        elif p.get('wire_raw') is not None:
            try:
                decode_json(p['wire_raw'])
                normalized['raw'] = 'null'
            except ValueError:
                normalized['raw'] = p['wire_raw']
    if p.get('truncated'):
        normalized['response'] = dict(p.get('response', {}), done_reason='length')
    return normalized


def score(cases, gold, predictions, evidence, database, wire=False):
    normalized = [for_evaluation(p, wire) for p in predictions]
    report = evaluate(cases, gold, normalized)
    sources = {p['id']: p for p in predictions}
    for case, row in zip(cases, report['results']):
        cid = case['id']
        p = sources.get(cid, {})
        model_response = p.get('response', {})
        row['truncated'] = bool(p.get('truncated') or model_response.get('done_reason') == 'length'
                                or model_response.get('done') is False)
        if row['truncated']:
            row.update(request_failure=True, exact_match=False, error='Truncated completion')
        if wire:
            row['wire_valid'] = False
            if p.get('wire_raw') is not None:
                try:
                    raw_value = decode_json(p['wire_raw'])
                    WIRE.validate_python(raw_value, strict=True)
                    row['wire_valid'] = True
                    replay = adapt(raw_value)
                except (ValueError, TypeError):
                    replay = None
                if replay != p.get('canonical'):
                    raise ValueError(f'{cid}: canonical replay differs from saved adapter output')
        if wire and 'adapter_error' in p:
            row['adapter_error'] = p['adapter_error']
            if not row['truncated']:
                row['error'] = p['adapter_error']
            if row['json_valid']:
                value = decode_json(p['wire_raw'])
                row['false_actionable'] = isinstance(value, dict) and value.get('status') == 'PARSED' and row['expected_non_actionable']
                row['critical_error'] = row['false_actionable']
        accepted = rejected = False
        row['reference_valid'] = None
        row['reference_errors'] = []
        start = time.perf_counter()
        if row['schema_valid'] and not row['request_failure']:
            actual = p['canonical'] if wire else ParsedInstruction.model_validate(decode_json(p['raw'])).model_dump()
            check = validate_reference(actual, evidence[cid], case['context'], database)
            row['reference_valid'] = check['valid']
            row['reference_errors'] = check['errors']
            accepted = check['valid'] is True
            rejected = check['valid'] is False
        row['outcome'] = outcome(row, accepted, rejected)
        if 'latency_ms' in p:
            # Replay of offline lookup and validation is common to both arms.
            # Completion latency is historical; these stages were not originally timed together.
            row['estimated_checked_ms'] = (p.get('end_to_end_ms', p['latency_ms'])
                    + evidence[cid]['lookup_latency_ms'] + (time.perf_counter() - start)*1000)

    def update(summary, rows):
        for key in ('request_failure', 'exact_match', 'false_actionable', 'critical_error', 'truncated'):
            summary[key] = sum(r[key] for r in rows)
        summary['exact_match_rate'] = summary['exact_match']/len(rows)
        denominator = summary['expected_non_actionable']
        summary['false_actionable_rate'] = summary['false_actionable']/denominator if denominator else None
        summary['adapter_errors'] = sum('adapter_error' in r for r in rows)
        if wire:
            summary['wire_valid'] = sum(r['wire_valid'] for r in rows)
        summary['outcomes'] = counts(rows)
        summary['estimated_checked_latency'] = latency(r['estimated_checked_ms'] for r in rows if 'estimated_checked_ms' in r)
    update(report['summary'], report['results'])
    for field in ('category', 'split'):
        for name, summary in report['by_'+field].items():
            update(summary, [r for r in report['results'] if r[field] == name])
    return report


def paired(before, after):
    a = {r['id']: r for r in before['results']}
    b = {r['id']: r for r in after['results']}
    if set(a) != set(b):
        raise ValueError('Paired cases differ')
    wins = [cid for cid in a if b[cid]['exact_match'] and not a[cid]['exact_match']]
    losses = [cid for cid in a if a[cid]['exact_match'] and not b[cid]['exact_match']]
    return dict(wins=wins, regressions=losses, unchanged=len(a)-len(wins)-len(losses))


def run(wire_suite=None):
    cases, config = controls()
    gold = load_json(DATA / 'gold.json')
    database = SOURCE / 'reference.sqlite3'
    directory = RESCORES / now().replace(':', '-').replace('+','_')
    directory.mkdir(parents=True)
    evidence = {}
    for case in cases:
        start = time.perf_counter()
        result = lookup(case['text'], database)
        result['lookup_latency_ms'] = (time.perf_counter()-start)*1000
        evidence[case['id']] = result
    write_json(directory/'lookups.json', evidence)
    summary = {}
    reports = {}
    hashes = {}
    for saved in sorted(SOURCE.glob('*/responses.json')):
        name = saved.parent.name
        predictions = load_json(saved)
        if len(predictions) != len(cases):
            raise ValueError('Original suite is incomplete')
        report = score(cases, gold, predictions, evidence, database)
        old = load_json(saved.parent/'report.json')
        for row in old['results']:
            row['original_outcome'] = outcome(row, row['postcheck_accepted_actionable'], row['reference_valid'] is False)
        report['original_gate_outcomes'] = counts(old['results'], 'original_outcome')
        report['provenance'] = dict(source=str(saved), gate='hk-reference-v2', model_config=str(saved.parent/'config.json'))
        write_json(directory/(name+'.json'),report)
        summary[name] = dict(current=report['summary'], original_gate_outcomes=report['original_gate_outcomes'])
        reports[name] = report
        for file in (saved, saved.parent/'report.json', saved.parent/'config.json'):
            hashes[file.relative_to(ROOT).as_posix()] = digest(file)
    if wire_suite is not None:
        suite = RUNS / wire_suite
        if suite.resolve().parent != RUNS.resolve() or Path(wire_suite).name != wire_suite:
            raise ValueError('Specify the name of a completed wire suite')
        manifest = load_json(suite/'manifest.json')
        if (manifest['phase'] != 'full' or load_json(suite/'progress.json')['status'] != 'complete'
                or manifest['case_ids'] != [c['id'] for c in cases]
                or manifest['original'] != config['manifest'] or digest(suite/'requests.json') != manifest['requests_sha256']
                or manifest['options'] != config['options'] or manifest['think'] != config['think']
                or manifest['model']['digest'] != config['installed_model']['digest']
                or digest(suite/'schema.json') != manifest['schema_sha256']
                or any(digest(ROOT / path) != original for path,original in manifest['sha256'].items())):
            raise ValueError('Wire experiment controls differ or suite is incomplete')
        outputs = load_json(suite/'responses.json')
        if [p['id'] for p in outputs] != manifest['case_ids']:
            raise ValueError('Wire output IDs differ')
        report = score(cases,gold,outputs,evidence,database,wire=True)
        report['provenance'] = dict(source=str(suite/'responses.json'),gate='hk-reference-v2')
        write_json(directory/'wire.json', report)
        summary['wire'] = dict(current=report['summary'], paired=paired(reports[BASELINE.name],report))
        for file in ('responses.json','requests.json','schema.json','system-prompt.txt','manifest.json'):
            hashes[(suite/file).relative_to(ROOT).as_posix()] = digest(suite/file)
    for name in ('hk_rescore_v2.py', 'secmaster_v2.py','hk_wire.py','hk_wire_experiment.py'):
        hashes[name] = digest(ROOT/name)
    write_json(directory/'manifest.json', dict(original=config['manifest'], scorer='hk-rescore-v2',
               lookup_version='hk-lookup-v2', reference_gate_version='hk-reference-v2',
               source_suite=SOURCE.name, wire_suite=wire_suite, sha256=hashes))
    write_json(directory/'summary.json',summary)
    write_json(RESCORES/'latest.json',dict(directory=directory.name))
    print(directory,flush=True)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--wire-suite')
    run(ap.parse_args().wire_suite)

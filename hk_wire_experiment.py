"""Run Qwen3.5 on the frozen supplied-alias HK development messages only."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
import time
from datetime import datetime

from benchmark_jobs import LOCK, benchmark_running
from hk_benchmark import BASE, DATA, fingerprint, now
from hk_wire import WIRE, decode_wire, wire_prompt
from parser import ROOT, digest, load_json, request_json, system_prompt, write_json


SOURCE = ROOT / 'runs/hk-security-master/20261130-000252'
MODEL = 'qwen3.5:9b'
BASELINE = SOURCE / 'qwen3.5-9b-baseline'
RUNS = ROOT / 'runs/hk-wire-v2'
KIND = 'hk_wire_v2'
SMOKE = {'hk_001', 'hk_101', 'hk_121', 'hk_141', 'hk_161'}


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def controls():
    original = load_json(SOURCE / 'manifest.json')
    config = load_json(BASELINE / 'config.json')
    cases = load_json(SOURCE / 'baseline-inputs.json')
    ids = [case['id'] for case in cases]
    splits = load_json(DATA / 'splits.json')
    if (original['hashes'] != fingerprint() or config['manifest'] != original
            or config['case_ids'] != ids or set(ids) != set(splits['dev'])
            or len(ids) != 140 or set(ids) & set(splits['test'])
            or sha(json.dumps(cases, sort_keys=True)) != config['user_payload_sha256']
            or sha(system_prompt()) != config['system_prompt_sha256']
            or digest(SOURCE / 'reference.sqlite3') != original['hashes']['data/secmaster/hk_equities.sqlite3']):
        raise ValueError('Frozen controls differ from the original suite')
    return cases, config


def status():
    if not (RUNS / 'progress.json').exists():
        return {'status': 'not_started', 'active': False}
    plan = load_json(RUNS / 'progress.json')
    owner = load_json(LOCK) if LOCK.exists() else {}
    plan['active'] = (owner.get('kind') == KIND and owner.get('suite') == plan['suite']
                      and benchmark_running())
    if plan['status'] == 'running' and not plan['active']:
        plan['status'] = 'interrupted'
    return plan


@contextmanager
def reserve(suite):
    # Never unlink a competing or unrecognised owner's file.
    with LOCK.open('x', encoding='utf-8') as handle:
        json.dump(dict(pid=os.getpid(), kind=KIND, suite=suite.name, started_at=now()), handle)
    try:
        yield
    finally:
        if LOCK.exists() and load_json(LOCK).get('pid') == os.getpid():
            LOCK.unlink()


def request_payload(case, config, schema, prompt):
    return dict(model=MODEL, stream=False, think=config['think'], options=config['options'],
                messages=[dict(role='system', content=prompt), dict(role='user', content=json.dumps(
                    {'text': case['text'], 'context': case['context']}))], format=schema)


def generate(case, payload, index):
    prediction = dict(id=case['id'], timestamp=now(), request_index=index)
    start = time.perf_counter()
    try:
        response = request_json(BASE, '/api/chat', payload, 120)
        prediction['latency_ms'] = (time.perf_counter() - start) * 1000
        prediction['response'] = response
        prediction['wire_raw'] = response.get('message', {}).get('content')
        prediction['truncated'] = response.get('done_reason') == 'length' or response.get('done') is False
        if prediction['wire_raw'] is None:
            prediction['error'] = 'Missing response content'
        else:
            try:
                prediction['canonical'] = decode_wire(prediction['wire_raw'])
            except (ValueError, TypeError) as exc:
                prediction['adapter_error'] = str(exc)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        prediction['error'] = str(exc)
    prediction['end_to_end_ms'] = (time.perf_counter() - start) * 1000
    prediction.setdefault('latency_ms', prediction['end_to_end_ms'])
    return prediction


def run(smoke=False):
    cases, config = controls()
    schema = WIRE.json_schema()
    prompt = wire_prompt(schema)
    phase = 'smoke' if smoke else 'full'
    if smoke:
        cases = [c for c in cases if c['id'] in SMOKE]
    suite = RUNS / (datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '-' + phase)
    with reserve(suite):
        installed = next((m for m in request_json(BASE, '/api/tags', timeout=15)['models']
                          if m['name'] == MODEL), {})
        if installed.get('digest') != config['installed_model']['digest']:
            raise ValueError('Local model digest differs from the saved comparator')
        suite.mkdir(parents=True)
        write_json(suite / 'schema.json', schema)
        (suite / 'system-prompt.txt').write_text(prompt, encoding='utf-8')
        requests = [request_payload(c, config, schema, prompt) for c in cases]
        write_json(suite / 'requests.json', [dict(id=c['id'], payload=p) for c, p in zip(cases, requests)])
        source_files = [ROOT / 'hk_wire.py', ROOT / 'hk_wire_experiment.py',
                        BASELINE / 'config.json', BASELINE / 'responses.json', SOURCE / 'baseline-inputs.json']
        write_json(suite / 'manifest.json', dict(
            original=config['manifest'], source_suite=SOURCE.name, phase=phase, case_ids=[c['id'] for c in cases],
            model=installed, options=config['options'], think=config['think'], split='dev',
            policy_prompt_delta='Same policy. Schema replaced and branch-field omission explained.',
            sha256={p.relative_to(ROOT).as_posix(): digest(p) for p in source_files},
            system_prompt_sha256=sha(prompt), requests_sha256=digest(suite / 'requests.json'),
            schema_sha256=digest(suite / 'schema.json')))
        plan = dict(suite=suite.name, model=MODEL, phase=phase, saved=0, total=len(cases),
                    started_at=now(), status='running')
        def progress():
            plan['updated_at'] = now()
            write_json(suite / 'progress.json', plan)
            write_json(RUNS / 'progress.json', plan)
        progress()
        outputs = []
        try:
            for index, (case, payload) in enumerate(zip(cases, requests)):
                outputs.append(generate(case, payload, index))
                write_json(suite / 'responses.json', outputs)
                plan.update(current_case=case['id'], saved=len(outputs))
                progress()
                if 'error' in outputs[-1]:
                    print(case['id'], outputs[-1]['error'], flush=True)
                if len(outputs) >= 3 and all('error' in item for item in outputs[-3:]):
                    raise RuntimeError('Three consecutive request failures')
            controls()
            plan['status'] = 'complete'
        except BaseException as exc:
            plan.update(status='interrupted', error=str(exc))
            raise
        finally:
            progress()
    print(suite, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--smoke', action='store_true')
    run(parser.parse_args().smoke)

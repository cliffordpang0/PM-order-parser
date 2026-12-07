"""Loopback-only UI for the PM parser. Run: python app.py"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
from pydantic import ValidationError
from models import ParsedInstruction
from parser import ROOT, OPTIONS, decode_json, digest, evaluate, infer, load_json, request_json, system_prompt, write_json
import hashlib
from benchmark_jobs import benchmark_running, benchmark_progress
from secmaster_v2 import lookup as security_lookup, prepare_case, validate_reference
from hk_wire_experiment import status as wire_status
from hk_rescore_v2 import RESCORES
from hk_benchmark import status as hk_benchmark_status
from hk_workbench import development_examples as hk_examples, case_detail as hk_case_detail
from security_browser import browse as browse_securities, record as security_record

OLLAMA = 'http://127.0.0.1:11434'
INFERENCE_LOCK = threading.Lock()


def development_cases():
    dev = set(load_json(ROOT / 'data/splits.json')['dev'])
    return [c for c in load_json(ROOT / 'data/inputs.json') if c['id'] in dev]


def validate_input(payload):
    if not isinstance(payload, dict):
        raise ValueError('Expected a JSON object')
    text, context = payload.get('text'), payload.get('context')
    if not isinstance(text, str) or not text.strip() or len(text) > 8000:
        raise ValueError('Enter a PM message between 1 and 8,000 characters')
    if not isinstance(context, dict) or set(context) - {'message_id', 'timestamp', 'instrument_aliases', 'active_orders'}:
        raise ValueError('Context must contain only message_id, timestamp, instrument_aliases and active_orders')
    aliases, active = context.get('instrument_aliases'), context.get('active_orders')
    if not isinstance(aliases, dict) or not isinstance(active, list):
        raise ValueError('Context needs instrument_aliases (object) and active_orders (list)')
    for key, value in aliases.items():
        if not key or not isinstance(value, (str, list)) or not value:
            raise ValueError('Aliases must map names to an ID or a nonempty list of IDs')
        if isinstance(value, list) and not all(isinstance(v, str) and v for v in value):
            raise ValueError('Alias candidates must be nonempty strings')
    ids = set()
    for order in active:
        if not isinstance(order, dict) or not all(isinstance(order.get(k), str) and order[k] for k in ('order_id', 'instrument', 'side', 'status')):
            raise ValueError('Each mock order needs order_id, instrument, side and status')
        if order['side'] not in ('BUY', 'SELL', 'SELL_SHORT', 'BUY_TO_COVER'):
            raise ValueError('Invalid mock order side')
        if order['status'] not in ('WORKING', 'FILLED', 'CANCELLED'):
            raise ValueError('Mock order status must be WORKING, FILLED or CANCELLED')
        if order['order_id'] in ids:
            raise ValueError('Duplicate mock order ID')
        ids.add(order['order_id'])
    for field in ('message_id', 'timestamp'):
        if field in context and not isinstance(context[field], str):
            raise ValueError(f'{field} must be a string')
    if payload.get('mode', 'schema') not in ('schema', 'unconstrained'):
        raise ValueError('Unknown output mode')
    if payload.get('workspace', 'workbench') not in ('workbench', 'playground'):
        raise ValueError('Unknown workspace')
    return {'id': 'interactive_' + uuid4().hex[:12], 'text': text, 'context': context}


def matched_case(case, example_id):
    return next((c for c in development_cases() if c['id'] == example_id
                 and c['text'] == case['text'] and c['context'] == case['context']), None)


def format_result(case, prediction, source, model, reference=None, saved_run=None):
    result = {'source': source, 'model': model, 'case_id': reference['id'] if reference else None,
              'raw': prediction.get('raw'), 'latency_ms': prediction.get('latency_ms'),
              'timestamp': prediction.get('timestamp'), 'saved_run': saved_run,
              'json_valid': False, 'schema_valid': False, 'instruction': None,
              'validation_errors': [], 'semantic': None}
    result['request_error'] = prediction.get('error') or ('No response content returned' if prediction.get('raw') is None else None)
    try:
        if prediction.get('error') or prediction.get('raw') is None:
            raise ValueError(prediction.get('error', 'Model returned no response text'))
        decoded = decode_json(prediction['raw'])
        result['json_valid'] = True
        result['instruction'] = ParsedInstruction.model_validate(decoded).model_dump()
        result['schema_valid'] = True
        if prediction.get('response', {}).get('done_reason') == 'length' or prediction.get('response', {}).get('done') is False:
            result['validation_errors'].append('Completion was truncated or unfinished; do not accept this result.')
    except ValidationError as exc:
        result['validation_errors'] = [{'field': '.'.join(map(str, e['loc'])), 'message': e['msg']}
                                       for e in exc.errors(include_url=False, include_input=False)]
    except (ValueError, TypeError) as exc:
        result['validation_errors'] = [str(exc)]
    # Reference answers are loaded only for separate evaluation after inference.
    if reference:
        gold = load_json(ROOT / 'data/gold.json')
        scored_prediction = dict(prediction, id=reference['id'])
        score = evaluate([reference], gold, [scored_prediction])['results'][0]
        result['semantic'] = {'exact_match': score['exact_match'], 'diffs': score['diffs'],
                              'expected': gold[reference['id']]['expected'],
                              'rationale': gold[reference['id']]['rationale']}
    return result


def benchmark_summary():
    summaries = []
    for path in sorted((ROOT / 'runs').glob('*/report.json')):
        if path.parent.name.startswith('interactive-'):
            continue
        report = load_json(path)
        config = load_json(path.parent / 'config.json')
        if config.get('split') != 'dev':
            continue
        saved = load_json(path.parent / 'responses.json')
        summaries.append({'name': path.parent.name, 'model': config['model'], 'mode': config['mode'], 'split': 'dev',
                          'saved': len(saved), 'incomplete': len(saved) < len(config['case_ids']),
                          'summary': report['summary']})
    return summaries


def saved_result(cid):
    reference = next((c for c in development_cases() if c['id'] == cid), None)
    if reference is None:
        raise ValueError('Select a development example')
    # Use the full completed schema run; never silently substitute an answer-key example.
    for path in sorted((ROOT / 'runs').glob('dev-schema-*/responses.json'), reverse=True):
        config = load_json(path.parent / 'config.json')
        if config.get('split') != 'dev':
            continue
        for name, value in config.get('benchmark_manifest', {}).get('hashes', {}).items():
            if digest(ROOT / name) != value:
                raise ValueError('Saved run uses a different benchmark version')
        prediction = next((p for p in load_json(path) if p['id'] == cid), None)
        if prediction:
            return format_result(reference, prediction, 'saved', config['model'], reference, path.parent.name)
    raise ValueError('No saved inference output exists for this example')


class Handler(BaseHTTPRequestHandler):
    server_version = 'PMParserLocal/1.0'

    def send_json(self, status, value):
        self.send_bytes(status, json.dumps(value, ensure_ascii=False).encode(), 'application/json; charset=utf-8')

    def send_bytes(self, status, body, kind):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def local_request(self):
        port = self.server.server_address[1]
        allowed = {f'127.0.0.1:{port}', f'localhost:{port}'}
        host = self.headers.get('Host', '')
        origin = self.headers.get('Origin')
        return host in allowed and (origin is None or origin in {f'http://{h}' for h in allowed})

    def do_GET(self):
        if not self.local_request():
            return self.send_json(403, {'error': 'Local origin required'})
        route = urlsplit(self.path)
        try:
            if route.path == '/api/examples':
                return self.send_json(200, {'cases': development_cases()})
            if route.path == '/api/security-lookup':
                text = parse_qs(route.query).get('text', [''])[0]
                return self.send_json(200, security_lookup(text, ROOT / 'data/secmaster/hk_equities.sqlite3'))
            if route.path == '/api/security-master':
                query=parse_qs(route.query)
                return self.send_json(200,browse_securities(ROOT/'data/secmaster/hk_equities.sqlite3',
                    query.get('q',[''])[0],query.get('currency',[''])[0],query.get('board',[''])[0],
                    int(query.get('offset',['0'])[0]),int(query.get('limit',['50'])[0])))
            if route.path == '/api/security-master/record':
                sid=parse_qs(route.query).get('id',[''])[0]
                return self.send_json(200,security_record(ROOT/'data/secmaster/hk_equities.sqlite3',sid))
            if route.path == '/api/prompt':
                prompt = system_prompt()
                return self.send_json(200, {
                    'system_prompt': prompt,
                    'sha256': hashlib.sha256(prompt.encode()).hexdigest(),
                    'schema': ParsedInstruction.model_json_schema(),
                })
            if route.path == '/api/benchmarks':
                return self.send_json(200, {'runs': benchmark_summary(), 'progress': benchmark_progress()})
            if route.path == '/api/hk-benchmarks':
                result = hk_benchmark_status()
                result['wire_experiment'] = wire_status()
                latest = RESCORES / 'latest.json'
                if latest.exists():
                    name = load_json(latest)['directory']
                    if Path(name).name != name:
                        raise ValueError('Invalid rescore directory')
                    saved = load_json(RESCORES / name / 'summary.json')
                    result['rescored'] = {arm: dict(exact=item['current']['exact_match'],
                        **item['current']['outcomes']) for arm,item in saved.items()}
                    result['rescore_version'] = name
                return self.send_json(200, result)
            if route.path == '/api/hk-cases':
                return self.send_json(200, {'cases':hk_examples(ROOT)})
            if route.path == '/api/hk-case':
                cid=parse_qs(route.query).get('id',[''])[0]
                return self.send_json(200,hk_case_detail(ROOT,cid))
            if route.path == '/api/replay':
                cid = parse_qs(route.query).get('id', [''])[0]
                return self.send_json(200, saved_result(cid))
            if route.path == '/api/health':
                try:
                    models = request_json(OLLAMA, '/api/tags', timeout=3).get('models', [])
                    return self.send_json(200, {'service': 'pm-order-parser', 'online': True, 'models': [m['name'] for m in models],
                                               'busy': INFERENCE_LOCK.locked() or benchmark_running(),
                                               'benchmark_running': benchmark_running()})
                except (OSError, ValueError):
                    return self.send_json(200, {'service': 'pm-order-parser', 'online': False, 'models': [], 'busy': False})
            files = {'/': ('index.html', 'text/html; charset=utf-8'),
                     '/app.js': ('app.js', 'application/javascript; charset=utf-8'),
                     '/playground.js': ('playground.js', 'application/javascript; charset=utf-8'),
                     '/security-master.js': ('security-master.js', 'application/javascript; charset=utf-8'),
                     '/style.css': ('style.css', 'text/css; charset=utf-8')}
            if route.path in files:
                name, kind = files[route.path]
                return self.send_bytes(200, (ROOT / 'ui' / name).read_bytes(), kind)
            return self.send_json(404, {'error': 'Not found'})
        except (ValueError, KeyError, OSError) as exc:
            return self.send_json(400, {'error': str(exc)})

    def do_POST(self):
        if not self.local_request():
            return self.send_json(403, {'error': 'Local origin required'})
        if self.path not in ('/api/parse', '/api/prepare'):
            return self.send_json(404, {'error': 'Not found'})
        if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
            return self.send_json(415, {'error': 'Use application/json'})
        if self.path == '/api/parse' and benchmark_running():
            return self.send_json(409, {'error': 'Development benchmarks are using the model. Saved responses remain available; try live extraction when the suite finishes.'})
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 65536:
                return self.send_json(413, {'error': 'Request must be at most 64 KB'})
            payload = decode_json(self.rfile.read(size))
            case = validate_input(payload)
            lookup_result = None
            if payload.get('security_lookup') not in (None, 'supplied', 'hk'):
                raise ValueError('Unknown security lookup mode')
            if payload.get('security_lookup') == 'hk':
                case, lookup_result = prepare_case(case, ROOT / 'data/secmaster/hk_equities.sqlite3')
            if self.path == '/api/prepare':
                return self.send_json(200, {'case': case, 'security_lookup': lookup_result})
            model = payload.get('model')
            installed = request_json(OLLAMA, '/api/tags', timeout=3).get('models', [])
            if model not in {m['name'] for m in installed}:
                raise ValueError('Select an installed Ollama model')
        except (ValueError, TypeError, OSError) as exc:
            return self.send_json(400, {'error': str(exc)})
        if not INFERENCE_LOCK.acquire(blocking=False):
            return self.send_json(409, {'error': 'Another extraction is running. Wait for it to finish.'})
        try:
            out = ROOT / 'runs' / ('interactive-' + datetime.now().strftime('%Y%m%d-%H%M%S-') + uuid4().hex[:6])
            out.mkdir(parents=True)
            write_json(out / 'input.json', case)
            if lookup_result is not None:
                write_json(out / 'security-lookup.json', lookup_result)
            write_json(out / 'config.json', {'model': model, 'mode': payload.get('mode', 'schema'),
                       'installed_model': next(m for m in installed if m['name'] == model),
                       'options': OPTIONS, 'think': False,
                       'prompt_sha256': hashlib.sha256(system_prompt().encode()).hexdigest(),
                       'source': 'interactive', 'timestamp': datetime.now(timezone.utc).isoformat(),
                       'workspace': payload.get('workspace', 'workbench'),
                       'hashes': {p: digest(ROOT / p) for p in ('POLICY.md', 'models.py', 'parser.py')}})
            started = time.perf_counter()
            try:
                prediction = infer(model, case, OLLAMA, payload.get('mode', 'schema'), 120)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                prediction = {'id': case['id'], 'error': str(exc),
                              'latency_ms': (time.perf_counter() - started) * 1000,
                              'timestamp': datetime.now(timezone.utc).isoformat()}
            write_json(out / 'responses.json', [prediction])
            reference = None if lookup_result is not None or payload.get('workspace') == 'playground' else matched_case(case, payload.get('example_id'))
            result = format_result(case, prediction, 'live', model, reference, out.name)
            result['workspace'] = payload.get('workspace', 'workbench')
            result['effective_payload'] = {'text': case['text'], 'context': case['context']}
            if lookup_result is not None:
                result['security_lookup'] = lookup_result
                result['effective_payload'] = {'text': case['text'], 'context': case['context']}
                if result['schema_valid']:
                    check = validate_reference(result['instruction'], lookup_result, case['context'],
                                               ROOT / 'data/secmaster/hk_equities.sqlite3')
                    result['reference_validation'] = check
                    result['validation_errors'].extend(check['errors'])
            write_json(out / 'result.json', result)
            return self.send_json(200, result)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return self.send_json(500, {'error': str(exc)})
        finally:
            INFERENCE_LOCK.release()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--port', type=int, default=8765)
    args = ap.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    print(f'PM Parser: http://127.0.0.1:{args.port} (Ctrl+C to stop)', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()

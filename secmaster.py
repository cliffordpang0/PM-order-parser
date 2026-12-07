"""Inspectable HK cash-equity reference lookup. No model-generated SQL."""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timezone
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parent
DIRECTORY = ROOT / 'data' / 'secmaster'
DATABASE = DIRECTORY / 'hk_equities.sqlite3'
SOURCE_URL = 'https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx'
NS = {'s': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
SUBCATEGORIES = {'Equity Securities (Main Board)', 'Equity Securities (GEM)'}
# Explicit, reviewable English aliases. These identify specific counters.
CURATED = {
    '00700': ['Tencent', 'Tencent Holdings'],
    '09988': ['Alibaba', 'Alibaba Group'],
    '00005': ['HSBC', 'Hongkong Shanghai Banking'],
    '03690': ['Meituan'], '01810': ['Xiaomi'],
    '00941': ['China Mobile'], '00939': ['China Construction Bank'],
    '01398': ['ICBC', 'Industrial and Commercial Bank of China'],
    '01299': ['AIA', 'AIA Group'], '00388': ['HKEX', 'Hong Kong Exchanges'],
}


def normalize(value):
    value = unicodedata.normalize('NFKC', value).casefold()
    return ' '.join(re.findall(r'[^\W_]+', value, re.UNICODE))


def read_hkex(path):
    """Read the documented source columns, failing closed on schema changes."""
    with zipfile.ZipFile(path) as archive:
        strings = [''.join(el.itertext()) for el in
                   ET.fromstring(archive.read('xl/sharedStrings.xml')).findall('s:si', NS)]
        sheet = ET.fromstring(archive.read('xl/worksheets/sheet1.xml'))
    rows = []
    for row in sheet.findall('s:sheetData/s:row', NS):
        values = {}
        for cell in row:
            column = re.sub(r'\d', '', cell.attrib['r'])
            value = cell.findtext('s:v', '', NS)
            if cell.attrib.get('t') == 's':
                value = strings[int(value)]
            elif cell.attrib.get('t') == 'inlineStr':
                value = ''.join(cell.find('s:is', NS).itertext())
            values[column] = value.strip()
        rows.append(values)
    expected = {'A': 'Stock Code', 'B': 'Name of Securities', 'C': 'Category',
                'D': 'Sub-Category', 'E': 'Board Lot', 'F': 'ISIN', 'Q': 'Trading Currency'}
    if not any(all(row.get(k) == v for k, v in expected.items()) for row in rows):
        raise ValueError('HKEX column layout changed; import was not applied')
    source_label = next((row['A'] for row in rows if row.get('A', '').startswith('Updated as at ')), None)
    if not source_label:
        raise ValueError('Missing source snapshot date')
    records = []
    for row in rows:
        if row.get('C') != 'Equity' or row.get('D') not in SUBCATEGORIES:
            continue
        code = row['A']
        currency = {'RMB': 'CNY'}.get(row['Q'], row['Q'])
        if not re.fullmatch(r'\d{5}', code) or not row['B'] or currency not in {'HKD', 'CNY', 'USD'}:
            raise ValueError('Unexpected equity identifier or currency')
        lot = int(row['E'].replace(',', ''))
        if lot <= 0:
            raise ValueError('Invalid board lot')
        records.append(dict(security_id=code.lstrip('0').zfill(4) + '.HK', ticker=code,
                            name=row['B'], exchange='XHKG', asset_class='EQUITY',
                            currency=currency, isin=row['F'] or None, board_lot=lot,
                            subcategory=row['D']))
    if not records or len({r['security_id'] for r in records}) != len(records):
        raise ValueError('Empty or duplicate equity universe')
    return source_label, records


def build_database(records, metadata, target=DATABASE):
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix('.building')
    with closing(sqlite3.connect(temp)) as db, db:
        db.executescript('DROP TABLE IF EXISTS securities; DROP TABLE IF EXISTS aliases; DROP TABLE IF EXISTS metadata;'
                        'CREATE TABLE securities (security_id TEXT PRIMARY KEY, record TEXT NOT NULL);'
                        'CREATE TABLE aliases (normalized TEXT, security_id TEXT, label TEXT, kind TEXT,'
                        'PRIMARY KEY(normalized, security_id, kind));'
                        'CREATE INDEX alias_search ON aliases(normalized);'
                        'CREATE TABLE metadata (value TEXT NOT NULL);')
        for record in records:
            sid, ticker = record['security_id'], record['ticker']
            db.execute('INSERT INTO securities VALUES (?, ?)', (sid, json.dumps(record)))
            aliases = [(record['name'], 'official_name'), (sid, 'identifier'),
                       (ticker + ' HK', 'ticker'), (str(int(ticker)) + ' HK', 'ticker'),
                       (ticker + '.HK', 'ticker'), ('HKEX ' + ticker, 'ticker'),
                       ('HKEX ' + str(int(ticker)), 'ticker')]
            aliases += [(a, 'curated_alias') for a in CURATED.get(ticker, [])]
            for label, kind in aliases:
                db.execute('INSERT OR IGNORE INTO aliases VALUES (?, ?, ?, ?)',
                           (normalize(label), sid, label, kind))
        metadata = dict(metadata, records=len(records),
                        scope='HKEX Main Board and GEM equity securities; other categories excluded',
                        matching_version='hk-lookup-v1')
        db.execute('INSERT INTO metadata VALUES (?)', (json.dumps(metadata),))
    temp.replace(target)
    return metadata


def connect(path=DATABASE):
    path = Path(path)
    if not path.exists():
        raise ValueError('HK security database is missing. Run: python secmaster.py refresh')
    return sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)


def lookup(text, path=DATABASE):
    """Exact token-boundary matches plus advisory spelling candidates."""
    if not isinstance(text, str) or not text.strip() or len(text) > 8000:
        raise ValueError('Lookup needs 1 to 8,000 characters')
    normal = normalize(text)
    padded = ' ' + normal + ' '
    with closing(connect(path)) as db:
        meta = json.loads(db.execute('SELECT value FROM metadata').fetchone()[0])
        aliases = db.execute('SELECT normalized, security_id, label, kind FROM aliases ORDER BY normalized, security_id, kind').fetchall()
        matches = []
        for key, sid, label, kind in aliases:
            if ' ' + key + ' ' in padded:
                # HKEX as an exchange prefix alone must not select HKEX shares.
                if key == 'hkex' and re.search(r'\bhkex\s+\d', normal):
                    continue
                for found in re.finditer(r'(?<!\w)' + re.escape(key) + r'(?!\w)', normal):
                    matches.append(dict(security_id=sid, matched_text=label, reason=kind,
                                        score=1.0, _span=found.span(), _key=key))
        # A longer explicit name/counter wins over an alias embedded inside it:
        # TENCENT-R must not also match the shorter TENCENT counter name.
        matches = [m for m in matches if not any(
            other['_span'][0] <= m['_span'][0] and other['_span'][1] >= m['_span'][1]
            and other['_span'] != m['_span'] for other in matches)]
        exact_keys = {m['_key'] for m in matches}
        for match in matches:
            match.pop('_span')
            match.pop('_key')
        # A bare stock code is accepted only when it is the entire search query;
        # numbers embedded in PM messages may be quantities or prices.
        if re.fullmatch(r'\d{1,5}', text.strip()):
            sid = str(int(text.strip())).zfill(4) + '.HK'
            if db.execute('SELECT 1 FROM securities WHERE security_id=?', (sid,)).fetchone():
                matches.append(dict(security_id=sid, matched_text=text.strip(), reason='ticker_query', score=1.0))
        ids = sorted({m['security_id'] for m in matches})
        overflow = len(ids) > 20
        candidates = []
        for sid in ids[:20]:
            record = json.loads(db.execute('SELECT record FROM securities WHERE security_id=?', (sid,)).fetchone()[0])
            candidates.append(dict(record, matches=[m for m in matches if m['security_id'] == sid],
                                   disposition='exact_candidate'))
        # Suggestions are never added to the model's accepted alias context.
        stop = {'buy', 'sell', 'shares', 'share', 'limit', 'market', 'cancel', 'amend', 'another',
                'remaining', 'total', 'working', 'please', 'today', 'vwap', 'twap', 'cover', 'short'}
        words = normal.split()
        spans = sorted({' '.join(words[i:i+n]) for i in range(len(words)) for n in (1, 2, 3)
                        if i+n <= len(words) and all(len(w) >= 3 and w.isalpha() and w not in stop for w in words[i:i+n])})
        spans = [span for span in spans if span not in exact_keys]
        suggestions = {}
        for key, sid, label, kind in aliases:
            if sid in ids or kind not in {'official_name', 'curated_alias'} or len(key) < 4:
                continue
            for span in spans:
                if min(len(span), len(key)) / max(len(span), len(key)) < .75:
                    continue
                ratio = SequenceMatcher(None, span, key, autojunk=False).ratio()
                if ratio >= .84 and (sid not in suggestions or ratio > suggestions[sid]['score']):
                    suggestions[sid] = dict(security_id=sid, matched_text=span,
                                            suggested_name=label, reason='spelling_suggestion', score=round(ratio, 4))
        advisory = []
        for sid, match in sorted(suggestions.items(), key=lambda x: (-x[1]['score'], x[0]))[:5]:
            record = json.loads(db.execute('SELECT record FROM securities WHERE security_id=?', (sid,)).fetchone()[0])
            advisory.append(dict(record, matches=[match], disposition='review_only'))
    accepted = {}
    for m in matches:
        if m['security_id'] in {c['security_id'] for c in candidates}:
            accepted.setdefault(m['matched_text'].casefold(), set()).add(m['security_id'])
    alias_context = {key: sorted(values)[0] if len(values) == 1 else sorted(values)
                     for key, values in sorted(accepted.items())}
    return dict(metadata=meta, query=text, candidates=candidates, suggestions=advisory,
                instrument_aliases=alias_context, overflow=overflow,
                note='Exact candidates are supplied to the model. Spelling suggestions require human clarification. '
                     'No match does not establish that a security does not exist. Snapshot membership is not trading eligibility.')


def prepare_case(case, path=DATABASE):
    result = lookup(case['text'], path)
    if result['overflow']:
        raise ValueError('More than 20 exact candidates. Narrow the message before interpretation.')
    return dict(case, context=dict(case['context'], instrument_aliases=result['instrument_aliases'])), result


def validate_reference(instruction, lookup_result, context, path=DATABASE):
    errors = []
    allowed = {c['security_id'] for c in lookup_result['candidates']}
    alias_values = lookup_result['instrument_aliases'].values()
    ambiguous = {sid for value in alias_values if isinstance(value, list) for sid in value}
    explicit = {value for value in alias_values if isinstance(value, str)}
    active = {o['order_id']: o for o in context['active_orders'] if o['status'] == 'WORKING'}
    with closing(connect(path)) as db:
        for i, order in enumerate(instruction['orders']):
            if order['action'] == 'NEW':
                sid = order['instrument']
                if sid not in allowed:
                    errors.append(f'Leg {i+1}: instrument was not an exact lookup candidate; clarification required.')
                elif sid in ambiguous and sid not in explicit:
                    errors.append(f'Leg {i+1}: lookup name has multiple candidates without a unique identifier; clarification required.')
            else:
                target = active.get(order['order_id'])
                sid = target['instrument'] if target else None
                if not target:
                    errors.append(f'Leg {i+1}: target order is not active in supplied context.')
            if not sid or not db.execute('SELECT 1 FROM securities WHERE security_id=?', (sid,)).fetchone():
                errors.append(f'Leg {i+1}: security is outside this HK equity snapshot.')
    return {'valid': not errors, 'errors': errors,
            'scope': 'Identifier membership and exact-candidate checks only; intent and trading eligibility are not established.'}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest='command', required=True)
    refresh = sub.add_parser('refresh')
    refresh.add_argument('--file', type=Path, help='Import an already downloaded HKEX XLSX instead of downloading')
    search = sub.add_parser('lookup')
    search.add_argument('text')
    args = ap.parse_args()
    if args.command == 'lookup':
        print(json.dumps(lookup(args.text), indent=2, ensure_ascii=False))
        return
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    source = args.file or DIRECTORY / 'ListOfSecurities.xlsx'
    if not args.file:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(SOURCE_URL, timeout=45) as response:
            content = response.read(20_000_001)
        if len(content) > 20_000_000:
            raise ValueError('Source exceeds download limit')
        # Validate before replacing the previous local snapshot.
        source = DIRECTORY / 'download.xlsx'
        source.write_bytes(content)
    label, records = read_hkex(source)
    metadata = build_database(records, dict(source_url=SOURCE_URL, source_label=label,
                              retrieved_at=datetime.now(timezone.utc).isoformat(),
                              source_sha256=hashlib.sha256(source.read_bytes()).hexdigest()))
    (DIRECTORY / 'snapshot.json').write_text(json.dumps(dict(metadata=metadata, securities=records), indent=2), encoding='utf-8')
    print(json.dumps(metadata, indent=2))


if __name__ == '__main__':
    main()

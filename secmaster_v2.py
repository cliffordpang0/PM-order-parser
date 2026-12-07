"""HK lookup and reference gate v2. The v1 implementation is a frozen comparator."""
from contextlib import closing
from difflib import SequenceMatcher
import json
import re

from secmaster import DATABASE, connect, normalize, validate_reference as membership_check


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
                for found in re.finditer(r'(?<!\w)' + re.escape(key) + r'(?!\w)', normal):
                    # Only the occurrence followed by a stock code is an exchange prefix.
                    if key == 'hkex' and re.match(r'\s+\d', normal[found.end():]):
                        continue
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
    return dict(metadata=meta, lookup_version='hk-lookup-v2', query=text, candidates=candidates, suggestions=advisory,
                instrument_aliases=alias_context, overflow=overflow,
                note='Exact candidates are supplied to the model. Spelling suggestions require human clarification. '
                     'No match does not establish that a security does not exist. Snapshot membership is not trading eligibility.')


def prepare_case(case, path=DATABASE):
    result = lookup(case['text'], path)
    if result['overflow']:
        raise ValueError('More than 20 exact candidates. Narrow the message before interpretation.')
    return dict(case, context=dict(case['context'], instrument_aliases=result['instrument_aliases'])), result


SIDE_PATTERNS = (
    ('BUY_TO_COVER', r'\b(?:buy to cover|cover)\b'),
    ('SELL_SHORT', r'\b(?:sell short|short sell|short)\b'),
    ('BUY', r'\b(?:buy|lift|take|pick up)\b'),
    ('SELL', r'\b(?:sell|hit|offer|dump)\b'),
)
CLAUSE_BREAK = re.compile(
    r';|\b(?:and(?:\s+then)?|then)\s+(?=(?:cancel|pull|amend|change|buy|sell|cover|short)\b)', re.I)
GENERIC_TARGET = set('cancel pull the rest of my our this that it its remaining working open active order orders please now buy sell lift hit short cover to share shares for'.split())
AMEND_WORDS = set(('amend change set make switch add another leave increase reduce remove clear total size quantity '
                   'remaining additional lots lot at by on with price limit maximum max participation cap benchmark '
                   'algorithm algo time in force restriction restrictions close market day ioc fok twap vwap pov '
                   'hkd jpy usd sgd aud nzd twd krw inr cny idr myr php thb vnd pkr bdt lkr worth and from '
                   'percent of no longer').split())


def contains_phrase(text, phrase):
    return re.search(r'(?<!\w)' + re.escape(phrase) + r'(?!\w)', text) is not None


def target_matches(clause, order, evidence, context):
    text = normalize(clause)
    all_orders = context['active_orders']
    working = [item for item in all_orders if item['status'] == 'WORKING']
    explicit_ids = {item['order_id'] for item in all_orders
                    if contains_phrase(clause.casefold(), item['order_id'].casefold())}
    # Recognise unknown ID-shaped references, including a conflicting second ID.
    without_ids = clause.casefold()
    for identifier in sorted(explicit_ids, key=len, reverse=True):
        without_ids = re.sub(r'(?<!\w)' + re.escape(identifier.casefold()) + r'(?!\w)', ' ', without_ids)
    unknown_id = re.search(r'(?<!\w)[a-z]+[-_]?\d+(?!\w)|\b(?:order|id)\s+#?\d+\b', without_ids)
    if explicit_ids:
        working = [item for item in working if item['order_id'] in explicit_ids]
    if len(explicit_ids) > 1 or unknown_id:
        return False

    # Restrict lookup evidence to names actually present in this target clause.
    allowed_by_name = []
    for alias, ids in evidence['instrument_aliases'].items():
        alias_key = normalize(alias)
        alias_text = re.sub(r'\bhkex(?=\s+\d)', ' ', text) if alias_key == 'hkex' else text
        if contains_phrase(alias_text, alias_key):
            allowed_by_name.append(set(ids) if isinstance(ids, list) else {ids})
    for ids in allowed_by_name:
        working = [item for item in working if item['instrument'] in ids]

    side_text = text
    for side, pattern in SIDE_PATTERNS:
        if re.search(pattern, side_text):
            working = [item for item in working if item.get('side') == side]
            side_text = re.sub(pattern, ' ', side_text)

    # Leave an unrecognised target description for review, even when only
    # one order is working. The vocabulary is deliberately conservative.
    words = text
    for name in sorted(evidence['instrument_aliases'], key=len, reverse=True):
        words = re.sub(r'(?<!\w)' + re.escape(normalize(name)) + r'(?!\w)', ' ', words)
    for identifier in explicit_ids:
        words = re.sub(r'(?<!\w)' + re.escape(normalize(identifier)) + r'(?!\w)', ' ', words)
    allowed = GENERIC_TARGET
    if order['action'] == 'AMEND':
        allowed = allowed | AMEND_WORDS
        words = re.sub(r'\b\d+(?:k|m|mm)?\b', ' ', words)
    if set(words.split()) - allowed:
        return False
    return len(working) == 1 and working[0]['order_id'] == order['order_id']


def validate_reference(instruction, lookup_result, context, path=DATABASE):
    if not instruction['orders']:
        return {'valid': None, 'applicable': False, 'version':'hk-reference-v2', 'errors': [], 'scope': 'No order to check.'}
    checked = membership_check(instruction, lookup_result, context, path)
    orders = instruction['orders']
    if any(o['action'] in ('AMEND', 'CANCEL') for o in orders):
        clauses = [part.strip() for part in CLAUSE_BREAK.split(lookup_result['query']) if part.strip()]
        if len(clauses) != len(orders):
            checked['errors'].append('Target descriptions could not be uniquely assigned to order legs.')
        else:
            for index, (order, clause) in enumerate(zip(orders, clauses), 1):
                if order['action'] in ('AMEND', 'CANCEL') and not target_matches(
                        clause, order, lookup_result, context):
                    checked['errors'].append(f'Leg {index}: target does not uniquely match the supplied working orders and explicit restrictions.')
    checked.update(valid=not checked['errors'], applicable=True, version='hk-reference-v2',
                   scope='Checks HK identifiers and identifiable working-order targets. Trade terms and intent require separate assessment.')
    return checked


if __name__ == '__main__':
    import argparse
    cli = argparse.ArgumentParser(description='Search the HK equity snapshot using occurrence-scoped matching.')
    cli.add_argument('text')
    print(json.dumps(lookup(cli.parse_args().text), indent=2, ensure_ascii=False))



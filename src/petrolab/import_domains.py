"""Source-bound, explicit domain qualification; labels and methods never vote."""
from collections import Counter, defaultdict
from hashlib import sha256
import json

from .import_preview import ImportCommandError

DOMAINS = ('unknown', 'mineral', 'whole-rock', 'other')


def _invalid(message, code='INVALID_ANALYSIS_DOMAIN_REVIEW'):
    raise ImportCommandError(code, message)


def _token(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _text(value, maximum):
    return isinstance(value, str) and 1 <= len(value.strip()) <= maximum


def qualify_plan(inspection, recipe, records, blocks):
    sections = {s['block_id']: s for s in recipe['sections']}
    decisions = recipe['global_decisions']
    reviews = decisions.get('analysis_domain_reviews', {})
    if reviews and recipe.get('schema_version') != 2:
        _invalid('Explicit domain reviews require recipe version 2.')
    if len(sections) != len(recipe['sections']):
        _invalid('Domain preflight requires unique block identifiers.')
    if not isinstance(reviews, dict) or set(reviews) - set(sections):
        _invalid('Domain review must identify existing source blocks.')
    by_block = defaultdict(list)
    for record in records:
        by_block[record['block_id']].append(record)
    issues, totals = [], Counter()
    for block in blocks:
        bid = block['block_id']
        if not block['enabled']:
            continue
        rows = by_block[bid]
        ids = [r['preview_id'] for r in rows]
        annotations = [a for a in decisions.get('semantic_annotations', []) if a['block_id'] == bid]
        fingerprint = _token([1, inspection.fingerprint, sections[bid], annotations,
                              [(r['preview_id'], r['identity'], r.get('sample_association', {}).get('sample_id'),
                                r.get('analytical_method')) for r in rows]])
        block['domain_scope_fingerprint'] = fingerprint
        resolved = {}
        if bid in reviews:
            review = reviews[bid]
            if not isinstance(review, dict) or set(review) != {'scope_fingerprint', 'rows'} or not isinstance(review['rows'], dict):
                _invalid('Invalid Analysis domain decisions.')
            if review['scope_fingerprint'] != fingerprint:
                issues.append({'code': 'STALE_ANALYSIS_DOMAIN_REVIEW', 'severity': 'error', 'blocking': True,
                               'sheet_name': sections[bid]['sheet_name'], 'block_id': bid,
                               'message': 'Состав блока изменился. Заново подтвердите домен для всех строк блока.'})
            else:
                resolved = review['rows']
                if set(resolved) - set(ids):
                    _invalid('Reviewed rows are not in the current block.')
                for decision in resolved.values():
                    if (not isinstance(decision, dict) or set(decision) != {'domain', 'author', 'basis'}
                            or decision['domain'] not in DOMAINS[1:] or not _text(decision['author'], 120) or not _text(decision['basis'], 2000)):
                        _invalid('A confirmed Analysis domain needs a valid domain, author and basis.')
        counts = Counter()
        for row in rows:
            decision = resolved.get(row['preview_id'])
            row['analysis_domain'] = decision['domain'] if decision else 'unknown'
            if decision:
                row['analysis_domain_review'] = dict(decision)
            counts[row['analysis_domain']] += 1
        block['analysis_domain_counts'] = {d: counts[d] for d in DOMAINS}
        totals.update(counts)
    return issues, {d: totals[d] for d in DOMAINS}


def apply_block_decision(recipe, plan, decision):
    bid = decision.get('block_id')
    block = next((b for b in plan['block_summaries'] if b['block_id'] == bid and b['enabled']), None)
    if not block or decision.get('scope_fingerprint') != block['domain_scope_fingerprint']:
        _invalid('Проверьте текущий состав блока.', 'STALE_ANALYSIS_DOMAIN_REVIEW')
    domain = decision.get('domain')
    if domain not in DOMAINS or not _text(decision.get('author'), 120) or not _text(decision.get('basis'), 2000):
        _invalid('Укажите домен, автора и основание решения.')
    ids = decision.get('preview_ids')
    valid = {r['preview_id'] for r in plan['planned_records'] if r['block_id'] == bid}
    if (not isinstance(ids, list) or (not ids and (valid or domain != 'unknown'))
            or not all(isinstance(i, str) for i in ids) or len(set(ids)) != len(ids) or set(ids) - valid):
        _invalid('Выберите неповторяющиеся строки из предпросмотра этого блока.')
    reviews = recipe['global_decisions'].setdefault('analysis_domain_reviews', {})
    scope = block['domain_scope_fingerprint']
    old = reviews.get(bid)
    if old and old['scope_fingerprint'] != scope and set(ids) != valid:
        _invalid('После изменения блока подтвердите весь его состав.', 'STALE_ANALYSIS_DOMAIN_REVIEW')
    rows = dict(old['rows']) if old and old['scope_fingerprint'] == scope else {}
    for preview_id in ids:
        if domain == 'unknown':
            rows.pop(preview_id, None)
        else:
            rows[preview_id] = {'domain': domain, 'author': decision['author'].strip(), 'basis': decision['basis'].strip()}
    if rows:
        reviews[bid] = {'scope_fingerprint': scope, 'rows': rows}
    else:
        reviews.pop(bid, None)
        if not reviews:
            del recipe['global_decisions']['analysis_domain_reviews']

"""Offline recognition coverage audit of explicitly supplied, licensed staged packs.

Read-only: no reference installation, no project database, no network, no accept
operation. The published phase label is a comparison label, not infallible truth.
All chemical inputs keep the source's measured/derived/unknown/censored basis.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import asdict
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import time
import zipfile

from .analyte_dictionary import DICTIONARY_VERSION, COMPONENTS, ELEMENTS
from .mineral_label_aliases import (LABEL_VERSION, EXACT_ALIASES, TARGETS,
                                    FAMILY_ALIASES, FAMILY_TARGETS, reported_label)
from .mineral_recognition import elemental_sulfide_requested
from .mineral_recognition_extended import (recognize_mineral_extended,
    EXTENDED_RULESET_VERSION, EXTENDED_REFERENCE_VERSION, EXTENDED_CATALOG_HASH)
from .mineral_verification import INPUT_GATE_VERSION, verify_record
from .reference_library import _manifest, _record, _parse, _exportable, MAX_LINE

AUDIT_VERSION = '1.0.0'
MAX_PACKS = 128
MAX_MEMBERS = 4096
MAX_FILE_BYTES = 256 * 1024**2
MAX_TOTAL_BYTES = 512 * 1024**2
MAX_GROUPS = 10000
MAX_AGGREGATE_KEYS = 250000
MAX_EXAMPLES = 100
IRON = frozenset({'Fe', 'FeO', 'FeOt', 'Fe2O3', 'Fe2O3t'})
SUMMARY_FIELDS = frozenset({'Total', 'Mg#', 'Cr#'})


def _stable_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def _phase_hash():
    return _sha(_stable_json({'aliases': EXACT_ALIASES, 'targets': TARGETS,
                             'family_aliases': FAMILY_ALIASES,
                             'family_targets': {k: sorted(v) for k, v in FAMILY_TARGETS.items()}}).encode())


def _safe_name(name):
    if not isinstance(name, str) or not name or '\\' in name or ':' in name or '\x00' in name:
        raise ValueError('unsafe package member name')
    p = PurePosixPath(name)
    if p.is_absolute() or '..' in p.parts or p.as_posix() != name:
        raise ValueError('unsafe package member path')
    return name


def _join(prefix, name):
    return f'{prefix}/{name}' if prefix else name


class _Input:
    """A bounded reader for a pack, directory-of-packs, or non-extracted ZIP."""
    def __init__(self, path):
        path = Path(path).expanduser()
        if path.is_symlink():
            raise ValueError('symbolic link input is not supported')
        self.path = path.resolve(strict=True)
        self.zf = None
        self.names = None
        self.bytes_read = 0
        self.archive_sha256 = None
        if self.path.is_file():
            if self.path.stat().st_size > MAX_TOTAL_BYTES or not zipfile.is_zipfile(self.path):
                raise ValueError('input file must be a bounded ZIP bundle')
            with self.path.open('rb') as f:
                self.archive_sha256 = self._stream_hash(f, MAX_TOTAL_BYTES, charge=False)
            self.zf = zipfile.ZipFile(self.path)
            try:
                infos = self.zf.infolist()
                if len(infos) > MAX_MEMBERS or sum(i.file_size for i in infos) > MAX_TOTAL_BYTES:
                    raise ValueError('ZIP member or uncompressed-byte limit exceeded')
                self.names = {}
                seen_names = set()
                for i in infos:
                    name = _safe_name(i.filename.rstrip('/'))
                    if name in seen_names or stat.S_ISLNK(i.external_attr >> 16) or i.flag_bits & 1:
                        raise ValueError('duplicate, symbolic-link or encrypted ZIP member')
                    seen_names.add(name)
                    if not i.is_dir():
                        if i.file_size > MAX_FILE_BYTES:
                            raise ValueError('ZIP member exceeds file limit')
                        self.names[name] = i
            except BaseException:
                self.zf.close()
                raise
        elif not self.path.is_dir():
            raise ValueError('input must be a pack directory or ZIP bundle')

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.zf:
            self.zf.close()

    def _local(self, name):
        target = self.path
        for segment in PurePosixPath(_safe_name(name)).parts:
            target = target / segment
            if target.is_symlink():
                raise ValueError('symbolic link inside package')
        return target

    def exists(self, name):
        _safe_name(name)
        return name in self.names if self.zf else self._local(name).is_file()

    @contextmanager
    def open(self, name):
        _safe_name(name)
        if self.zf:
            if name not in self.names:
                raise ValueError(f'package member missing: {name}')
            with self.zf.open(self.names[name]) as f:
                yield f
        else:
            target = self._local(name)
            if not target.is_file() or target.stat().st_size > MAX_FILE_BYTES:
                raise ValueError(f'missing or oversized package member: {name}')
            with target.open('rb') as f:
                yield f

    def charge(self, length):
        self.bytes_read += length
        if self.bytes_read > MAX_TOTAL_BYTES:
            raise ValueError('total audit read-byte limit exceeded')

    def _stream_hash(self, f, limit, *, charge=True):
        h = hashlib.sha256()
        count = 0
        while block := f.read(1024**2):
            count += len(block)
            if charge:
                self.charge(len(block))
            if count > limit:
                raise ValueError('audit file-byte limit exceeded')
            h.update(block)
        return h.hexdigest()

    def hash(self, name):
        with self.open(name) as f:
            return self._stream_hash(f, MAX_FILE_BYTES)

    def read_small(self, name):
        with self.open(name) as f:
            b = f.read(MAX_LINE + 1)
        self.charge(len(b))
        if len(b) > MAX_LINE:
            raise ValueError('manifest/checksum list exceeds limit')
        return b

    def prefixes(self):
        if self.zf:
            prefixes = {str(PurePosixPath(n).parent) for n in self.names if n.endswith('/manifest.json')}
            if 'manifest.json' in self.names:
                prefixes.add('')
            if 'datasets/' in prefixes or any(p and not (len(PurePosixPath(p).parts) == 1 or
                      (len(PurePosixPath(p).parts) == 2 and PurePosixPath(p).parts[0] == 'datasets')) for p in prefixes):
                raise ValueError('unsupported pack layout')
        elif self.exists('manifest.json'):
            prefixes = {''}
        else:
            base = self._local('datasets') if self._local('datasets').is_dir() else self.path
            prefixes = set()
            for i, child in enumerate(base.iterdir()):
                if i >= MAX_MEMBERS:
                    raise ValueError('directory entry limit exceeded')
                if child.is_symlink():
                    raise ValueError('symbolic link inside pack collection')
                if child.is_dir():
                    rel = child.relative_to(self.path).as_posix()
                    if self.exists(_join(rel, 'manifest.json')) or self.exists(_join(rel, 'analyses.ndjson')):
                        prefixes.add(rel)
        if not 1 <= len(prefixes) <= MAX_PACKS:
            raise ValueError('pack count outside audit bounds')
        for p in prefixes:
            if not self.exists(_join(p, 'manifest.json')) or not self.exists(_join(p, 'analyses.ndjson')):
                raise ValueError('incomplete staged pack')
        return sorted(prefixes)

    def checksum_index(self):
        if not self.exists('CHECKSUMS.sha256'):
            return None, None
        raw = self.read_small('CHECKSUMS.sha256')
        entries = {}
        for line in raw.decode('utf-8').splitlines():
            match = re.fullmatch(r'([a-f0-9]{64})  (.+)', line)
            if not match:
                raise ValueError('invalid bundle checksum index')
            name = _safe_name(match[2])
            if name in entries:
                raise ValueError('duplicate checksum index member')
            entries[name] = match[1]
        return entries, _sha(raw)


def _check_index(index, name, actual):
    if index is not None and index.get(name) != actual:
        raise ValueError(f'checksum index mismatch: {name}')


def _label(record):
    _, _, original = reported_label(record['phase_original'])
    _, _, staged = reported_label(record.get('phase'))
    source_status = (record.get('phase_status') or '').strip().casefold()
    if source_status and source_status not in {'reported', 'source_reported', 'resolved', 'confirmed', 'verified', 'canonical'}:
        return 'source_phase_status_unresolved', frozenset(), original, staged
    if original and staged and not original.intersection(staged):
        return 'label_mapping_disagreement', frozenset(), original, staged
    if original:
        return 'publication_label_exact', original, original, staged
    if staged:
        return 'staged_label_fallback', staged, original, staged
    return 'unmapped_publication_label', frozenset(), original, staged


def _evaluate(target, confidence, candidates, compatible, basis):
    if not compatible:
        relation = basis if basis in {'label_mapping_disagreement', 'source_phase_status_unresolved'} else 'label_unmapped'
        rank = 'label_unmapped'
    else:
        relation = ('agree' if target in compatible else 'disagree') if target else 'unresolved'
        rank = next((f'rank_{i}' for i, c in enumerate(candidates, 1) if c['target'] in compatible),
                    'not_in_top5' if candidates else 'no_candidates')
    return relation, rank


def _field_status(m):
    if m['value_kind'] != 'measured':
        return m['value_kind']
    if m['qualifier'] is not None:
        return m['qualifier']
    return 'numeric' if m['value'] is not None else 'missing'


def _group():
    return {'counts': Counter(), 'labels': Counter(), 'issues': Counter(),
            'direct_confusion': Counter(), 'strict_confusion': Counter(),
            'direct_candidate_rank': Counter(), 'strict_candidate_rank': Counter(),
            'strict_statuses': Counter(), 'basis': Counter(), 'field_status': Counter(),
            'iron_status': Counter(), 'source_phase_vocabulary': Counter(),
            'source_phase_status': Counter(), 'source_value_kind': Counter(),
            'source_qualifier': Counter(), 'source_measurement_units': Counter()}


def _update(group, counts, label_basis, basis, statuses, irons, vocab, source_status, kinds, qualifiers, units, direct, strict, issues):
    group['counts'].update(counts)
    group['labels'][label_basis] += 1
    group['issues'].update(issues)
    group['basis'][basis] += 1
    group['field_status'].update(statuses)
    group['iron_status'].update(irons)
    group['source_phase_vocabulary'][vocab] += 1
    group['source_phase_status'][source_status] += 1
    group['source_value_kind'].update(kinds)
    group['source_qualifier'].update(qualifiers)
    group['source_measurement_units'].update(units)
    for name, result in (('direct', direct), ('strict', strict)):
        if result is None:
            continue
        if name == 'strict':
            group['strict_statuses'][result['status']] += 1
            if result['status'] == 'insufficient_input':
                continue  # strict confusion/rank denominator is strictly evaluable rows
        group[f'{name}_confusion'][(result['target'] or '<unresolved>', result['confidence'],
                                    result['relation'], label_basis)] += 1
        group[f'{name}_candidate_rank'][(result['rank'], label_basis)] += 1


def _serialize_group(g):
    out = {}
    for key, counts in g.items():
        if key in {'direct_confusion', 'strict_confusion'}:
            out[key] = [{'prediction': p, 'confidence': c, 'label_relation': r, 'label_basis': b, 'count': n}
                        for (p, c, r, b), n in sorted(counts.items())]
        elif key.endswith('_candidate_rank'):
            out[key] = [{'compatible_rank': r, 'label_basis': b, 'count': n}
                        for (r, b), n in sorted(counts.items())]
        elif key in {'field_status', 'iron_status'}:
            out[key] = [{'field': f, 'unit': u, 'status': s, 'count': n}
                        for (f, u, s), n in sorted(counts.items())]
        else:
            out[key] = dict(sorted(counts.items()))
    return out


def _result(target, confidence, candidates, compatible, label_basis, **extra):
    relation, rank = _evaluate(target, confidence, candidates, compatible, label_basis)
    return {'target': target, 'confidence': confidence, 'relation': relation, 'rank': rank,
            'candidates': candidates, **extra}


def _record_review(record):
    # Full observation inventory first; only measured mineral observations are
    # eligible for the recognition benchmark. Summary totals/indices are not
    # chemical components and never used as measurements or chemistry closure.
    counts = Counter(source_records=1, source_measurements=len(record['measurements']))
    label_basis, compatible, original, staged = _label(record)
    chemistry = [m for m in record['measurements'] if m['unit'] == 'wt.%' and m['field'] not in SUMMARY_FIELDS]
    all_statuses = Counter((m['field'], m['unit'], _field_status(m)) for m in record['measurements'])
    iron_statuses = Counter((m['field'], m['unit'], _field_status(m)) for m in chemistry if m['field'] in IRON)
    measured = [m for m in chemistry if _field_status(m) == 'numeric']
    values = {m['field']: m['value'] for m in measured}
    component_fields = {m['field'] for m in chemistry}
    counts['quantified_measured_wt_components'] += len(measured)
    if elemental_sulfide_requested(component_fields, values):
        basis = 'elemental_sulfide_requested'
    elif not chemistry:
        basis = 'no_component_wt_percent'
    elif component_fields.intersection(COMPONENTS):
        basis = 'oxide_with_elemental_components' if component_fields.intersection(ELEMENTS) else 'oxide_wt'
    else:
        basis = 'other_elemental_wt'

    direct = strict = None
    issues = []
    source_kind = record['observation_kind']
    if record['domain'] != 'mineral':
        counts['excluded_non_mineral_domain'] += 1
    elif source_kind != 'measured':
        counts[f'excluded_observation_kind_{source_kind}'] += 1
    else:
        counts['eligible_measured_mineral_records'] += 1
        if not chemistry:
            counts['excluded_no_component_wt_percent'] += 1
        elif len({(m['method'], m['measurement_set']) for m in chemistry}) > 1:
            counts['excluded_multiple_wt_measurement_sets'] += 1
        else:
            counts['recognition_attemptable_wt_records'] += 1
            fields = [m['field'] for m in chemistry]
            if len(fields) != len(set(fields)):
                counts['direct_excluded_duplicate_component'] += 1
            elif not any(v > 0 for v in values.values()):
                counts['direct_excluded_no_positive_quantified_measured_component'] += 1
            elif any(v < 0 for v in values.values()):
                counts['direct_excluded_negative_component'] += 1
            else:
                counts['direct_attempted'] += 1
                pred = recognize_mineral_extended(values)
                direct = _result(pred.target or None, pred.confidence, [asdict(c) for c in pred.candidates], compatible, label_basis)
            # Keep raw source tokens (including qualifiers or markers) and
            # explicitly non-measured fields. Never convert/reconstruct values.
            evidence = [{k: m.get(k) for k in ('field', 'unit', 'raw_token', 'source_header', 'source_cell',
                                              'reported_fe_form', 'qualifier', 'detection_limit', 'value_kind',
                                              'method', 'measurement_set')} | {'value_status': _field_status(m)} for m in chemistry]
            review = verify_record({'preview_id': record['source_record_id'], 'analysis_domain': record['domain'],
                                    'reported_mineral': record['phase_original'], 'measurements': evidence}, accepted=None)
            if review['accepted'] is not None:
                raise AssertionError('read-only audit received an accepted interpretation')
            counts['strict_attempted'] += 1
            issues = review['issues']
            if review['status'] == 'insufficient_input':
                counts['strict_insufficient'] += 1
            else:
                counts['strict_evaluable'] += 1
            strict = _result(review['prediction'], review['confidence'], review['candidates'], compatible, label_basis,
                             status=review['status'], issues=issues)
    if direct is not None:
        counts['direct_prediction' if direct['target'] else 'direct_unresolved'] += 1
        counts[f"direct_{direct['confidence']}_{direct['relation']}"] += 1
    if strict is not None and strict['status'] != 'insufficient_input':
        counts['strict_prediction' if strict['target'] else 'strict_unresolved'] += 1
        counts[f"strict_{strict['confidence']}_{strict['relation']}"] += 1
    if strict is None:
        counts['strict_not_attempted'] += 1
    if direct is None:
        counts['direct_not_attempted'] += 1
    if any(m['value_kind'] == 'source_derived' and m['field'] in IRON for m in chemistry):
        counts['source_derived_iron_rows'] += 1
    if any(m['value_kind'] == 'unknown' and m['field'] in IRON for m in chemistry):
        counts['unknown_iron_rows'] += 1
    if any(m['qualifier'] == 'below_detection_limit' for m in chemistry):
        counts['rows_with_censored_wt_component'] += 1
    if any(m['value_kind'] == 'source_derived' for m in chemistry):
        counts['rows_with_source_derived_wt_component'] += 1
    if any(m['value_kind'] == 'unknown' for m in chemistry):
        counts['rows_with_unknown_kind_wt_component'] += 1
    return counts, label_basis, basis, all_statuses, iron_statuses, original, staged, compatible, direct, strict, issues


def audit_reference_recognition(path, *, max_records=100000, examples_per_group=2):
    """Return deterministic aggregate coverage and bounded diagnostic examples.

    The archive checksum is over exact archive bytes; directory input uses an
    inventory SHA-256 of verified manifest/data/raw member hashes. Re-check each
    declared raw file, but do not parse raw source files or alter input contents.
    """
    if type(max_records) is not int or not 1 <= max_records <= 1000000:
        raise ValueError('max_records must be between 1 and 1000000')
    if type(examples_per_group) is not int or not 0 <= examples_per_group <= 10:
        raise ValueError('examples_per_group must be between 0 and 10')
    started = time.perf_counter()
    overall = _group()
    strata = defaultdict(_group)
    phases = defaultdict(_group)
    cohorts = defaultdict(_group)
    packs = []
    examples = []
    example_counts = Counter()
    mismatch_counts = Counter()
    seen_selectors = set()
    record_count = 0
    aggregate_keys = 0
    with _Input(path) as source:
        index, index_sha = source.checksum_index()
        for prefix in source.prefixes():
            manifest_name = _join(prefix, 'manifest.json')
            records_name = _join(prefix, 'analyses.ndjson')
            raw_manifest = source.read_small(manifest_name)
            manifest = _manifest(_parse(raw_manifest))
            if not _exportable(manifest):
                raise ValueError(f'pack must have recognized open licence declaration: {manifest["dataset_id"]}')
            selector = (manifest['dataset_id'], manifest['version'])
            if selector in seen_selectors:
                raise ValueError('duplicate dataset/version; no double counting')
            seen_selectors.add(selector)
            manifest_sha = _sha(raw_manifest)
            _check_index(index, manifest_name, manifest_sha)
            raw_sha = None
            if manifest.get('raw_filename'):
                raw_name = _join(prefix, 'raw/' + manifest['raw_filename'])
                raw_sha = source.hash(raw_name)
                if raw_sha != manifest['raw_sha256']:
                    raise ValueError(f'raw source SHA-256 mismatch: {selector[0]}')
                _check_index(index, raw_name, raw_sha)
            pack = _group()
            ids = set()
            digest = hashlib.sha256()
            bytes_read = 0
            with source.open(records_name) as stream:
                while line := stream.readline(MAX_LINE + 1):
                    if len(line) > MAX_LINE or not line.strip():
                        raise ValueError('oversized or empty NDJSON line')
                    source.charge(len(line)); bytes_read += len(line)
                    if bytes_read > MAX_FILE_BYTES:
                        raise ValueError('NDJSON data-byte limit exceeded')
                    record_count += 1
                    if record_count > max_records:
                        raise ValueError('audit record limit exceeded; no partial report')
                    digest.update(line)
                    obj = _parse(line)
                    record = _record(obj)
                    ident = record['source_record_id']
                    if ident in ids:
                        raise ValueError(f'duplicate source record in dataset {selector[0]}')
                    ids.add(ident)
                    counts, label_basis, basis, fields, irons, original, staged, compatible, direct, strict, issues = _record_review(record)
                    if 'domain' not in obj:
                        counts['defaulted_schema_domain'] += 1
                    if 'observation_kind' not in obj:
                        counts['defaulted_schema_observation_kind'] += 1
                    domain, observation, method = record['domain'], record['observation_kind'], record.get('method') or '<unspecified>'
                    phase, original_label = record.get('phase') or '<unmapped>', record['phase_original']
                    vocab = record.get('phase_vocabulary') or manifest.get('phase_vocabulary') or '<unspecified>'
                    source_status = record.get('phase_status') or '<unspecified>'
                    if any(len(label) > 1024 for label in (method, phase, original_label, vocab, source_status)):
                        raise ValueError('audit grouping label exceeds limit')
                    kinds = Counter(m['value_kind'] for m in record['measurements'])
                    qualifiers = Counter(m['qualifier'] or '<unqualified>' for m in record['measurements'])
                    units = Counter(m['unit'] for m in record['measurements'])
                    stratum = (domain, observation, method)
                    phase_key = (*stratum, phase, original_label)
                    destinations = [overall, pack, strata[stratum], phases[phase_key]]
                    if len(phases) + len(strata) > MAX_GROUPS:
                        raise ValueError('audit grouping limit exceeded; no partial report')
                    if counts['source_derived_iron_rows']:
                        destinations.append(cohorts['source_derived_iron'])
                    if counts['unknown_iron_rows']:
                        destinations.append(cohorts['unknown_iron'])
                    if observation == 'unknown':
                        destinations.append(cohorts['unknown_observation_kind'])
                    if basis == 'elemental_sulfide_requested':
                        destinations.append(cohorts['elemental_sulfide_requested'])
                    for group in destinations:
                        old_keys = sum(len(counter) for counter in group.values())
                        _update(group, counts, label_basis, basis, fields, irons, vocab, source_status, kinds, qualifiers, units, direct, strict, issues)
                        aggregate_keys += sum(len(counter) for counter in group.values()) - old_keys
                        if aggregate_keys > MAX_AGGREGATE_KEYS:
                            raise ValueError('audit aggregate-state limit exceeded; no partial report')
                    for track, result in (('direct', direct), ('strict', strict)):
                        if result is None or result['relation'] != 'disagree':
                            continue
                        key = (track, phase, original_label, result['target'], result['confidence'], label_basis)
                        mismatch_counts[key] += 1
                        if len(mismatch_counts) > MAX_GROUPS:
                            raise ValueError('audit disagreement-group limit exceeded')
                        if len(examples) >= MAX_EXAMPLES or example_counts[key] >= examples_per_group:
                            continue
                        example_counts[key] += 1
                        examples.append({'track': track, 'dataset_id': selector[0], 'dataset_version': selector[1],
                                         'publication_label': original_label, 'staged_phase': phase,
                                         'source_record_id': ident, 'source_locator': record['source_locator'],
                                         'method': method, 'label_basis': label_basis,
                                         'publication_targets': sorted(original), 'staged_targets': sorted(staged),
                                         'compatible_targets': sorted(compatible),
                                         'prediction': result['target'], 'confidence': result['confidence'],
                                         'compatible_rank': result['rank'], 'candidates': result['candidates'][:5],
                                         'interpretation': 'chemical suggestion disagrees with a published label; not a claim that the author is wrong'})
            actual = digest.hexdigest()
            if actual != manifest['data_sha256']:
                raise ValueError(f'NDJSON SHA-256 mismatch: {selector[0]}')
            _check_index(index, records_name, actual)
            if not ids:
                raise ValueError(f'empty dataset: {selector[0]}')
            packs.append({'dataset_id': selector[0], 'version': selector[1], 'title': manifest['title'],
                          'doi': manifest.get('doi'), 'license': manifest['license'], 'license_url': manifest['license_url'],
                          'manifest_sha256': manifest_sha, 'data_sha256': actual, 'declared_raw_sha256': raw_sha,
                          'phase_vocabulary': manifest.get('phase_vocabulary'), 'source_url': manifest['source_url'],
                          'statistics': _serialize_group(pack)})
        archive_sha = source.archive_sha256
        read_bytes = source.bytes_read
    inventory = [{'dataset_id': p['dataset_id'], 'version': p['version'], 'manifest_sha256': p['manifest_sha256'],
                  'data_sha256': p['data_sha256'], 'declared_raw_sha256': p['declared_raw_sha256']} for p in packs]
    return {'audit_version': AUDIT_VERSION, 'recognition_ruleset_version': EXTENDED_RULESET_VERSION,
            'input_gate_version': INPUT_GATE_VERSION, 'reference_version': EXTENDED_REFERENCE_VERSION,
            'catalog_sha256': EXTENDED_CATALOG_HASH, 'phase_label_dictionary_version': LABEL_VERSION,
            'phase_label_dictionary_sha256': _phase_hash(), 'analyte_dictionary_version': DICTIONARY_VERSION,
            'source_archive_sha256': archive_sha, 'source_checksum_index_sha256': index_sha,
            'verified_inventory_sha256': _sha(_stable_json(sorted(inventory, key=lambda x: (x['dataset_id'], x['version']))).encode()),
            'pack_count': len(packs), 'source_record_count': record_count, 'accepted_assignment_count': 0,
            'audit_read_bytes': read_bytes, 'aggregate_counter_keys': aggregate_keys, 'elapsed_seconds': round(time.perf_counter() - started, 3),
            'policy': {'label': 'publication label is comparison evidence, not perfect mineral identity; staged label fallback separate',
                       'direct': 'only quantified measured wt.% components; exploratory chemical scorer, not strict verification',
                       'strict': 'production verifier; qualified/unknown/derived wt.% fields not provided as numeric measured inputs; strict confusion and rank include evaluable rows only',
                       'scope': 'only measured mineral observations; aggregate, source-derived, unknown, whole-rock and out-of-basis records counted but not scored',
                       'licence': 'recognized open licence declaration and verified pack checksums, not independent legal opinion',
                       'cohorts': 'cohorts overlap; do not sum them', 'acceptance': 'never accepts, writes or normalizes a source',
                       'examples': f'at most {examples_per_group} per disagreement group, {MAX_EXAMPLES} overall',
                       'limits': {'max_records': max_records, 'max_packs': MAX_PACKS, 'max_groups': MAX_GROUPS,
                                  'max_aggregate_keys': MAX_AGGREGATE_KEYS, 'max_read_bytes': MAX_TOTAL_BYTES},
                       'checksum_coverage': 'exact archive hash and manifest/data/declared raw file checksum; unrelated bundle documentation is not parsed'},
            'overall': _serialize_group(overall), 'packs': packs,
            'strata': [dict(domain=k[0], observation_kind=k[1], method=k[2], **_serialize_group(g)) for k, g in sorted(strata.items())],
            'phases': [dict(domain=k[0], observation_kind=k[1], method=k[2], phase=k[3], publication_label=k[4], **_serialize_group(g))
                       for k, g in sorted(phases.items())],
            'cohorts': {k: _serialize_group(g) for k, g in sorted(cohorts.items())},
            'disagreement_counts': [{'track': t, 'phase': p, 'publication_label': l, 'prediction': v,
                                     'confidence': c, 'label_basis': b, 'count': n}
                                    for (t,p,l,v,c,b),n in sorted(mismatch_counts.items(), key=lambda item: (-item[1],item[0]))],
            'bounded_disagreement_examples': examples}

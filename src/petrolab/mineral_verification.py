"""Import-facing checks around the existing versioned PetroLab suggestion rules."""
from dataclasses import asdict
import hashlib
import json
import math
from decimal import Decimal, InvalidOperation

from .mineral_label_aliases import LABEL_VERSION, reported_label
from .mineral_recognition_extended import recognize_mineral_extended, EXTENDED_RULESET_VERSION, EXTENDED_CATALOG_HASH
from .mineral_recognition import elemental_sulfide_requested, ELEMENTAL_SULFIDE_FIELDS, sulfide_mass_supported
from .analyte_dictionary import recognize_analyte

INPUT_GATE_VERSION = 'import-basis-specific-core-5'
REQUIRED_CORE = {'SiO2', 'Al2O3', 'MgO', 'CaO', 'Na2O', 'K2O'}


def _reported_text(reported):
    """Normalize either semantic evidence objects or legacy string labels."""
    if isinstance(reported, dict):
        value = reported.get("value")
    elif isinstance(reported, str):
        value = reported
    else:
        value = None
    return value.strip() if isinstance(value, str) and value.strip() else None


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def verify_record(record, accepted=None):
    evidence = record.get('measurements') or []
    wt_fields = {m['field'] for m in evidence if isinstance(m, dict) and isinstance(m.get('field'), str) and m.get('unit') == 'wt.%'}
    preflight = {}
    for m in evidence:
        if isinstance(m, dict) and isinstance(m.get('field'), str) and m.get('unit') == 'wt.%' and m.get('value_status') == 'numeric':
            try:
                preflight[m['field']] = float(str(m.get('raw_token')).replace(',', '.'))
            except (TypeError, ValueError):
                pass  # actual parsing/validation below still reports the error
    elemental = elemental_sulfide_requested(wt_fields, preflight)
    basis = 'elemental_sulfide' if elemental else 'oxide_major_elements'
    inputs = {}
    seen = set()
    unquantified = set()
    problems = []
    if elemental and wt_fields - ELEMENTAL_SULFIDE_FIELDS:
        problems.append('mixed_sulfide_basis')
    domain = record.get('analysis_domain') or 'unknown'
    if domain not in {'mineral', 'unknown'}:
        problems.append('non_mineral_domain')
    for measurement in evidence:
        field = measurement.get('field') if isinstance(measurement, dict) else None
        if not isinstance(field, str) or not field.strip():
            problems.append('missing_component_field')
            continue
        if measurement.get('unit') != 'wt.%':
            continue
        if field in seen:
            problems.append('duplicate_component')
        seen.add(field)
        form = measurement.get('reported_fe_form')
        if elemental:
            raw_header = measurement.get('source_header')
            recognized = recognize_analyte(raw_header)['canonical_field'] if raw_header else None
            if recognized is not None and recognized != field:
                problems.append('conflicting_elemental_source_basis')
            if field == 'Fe' and (form not in {None, 'Fe', 'unresolved'} or
                                  (form == 'unresolved' and recognized != 'Fe')):
                problems.append('unresolved_iron_form')
        elif form == 'unresolved':
            problems.append('unresolved_iron_form')
        status = measurement.get('value_status')
        if status != 'numeric':
            if elemental and status in {'missing', 'below_detection_limit', 'not_determined'}:
                unquantified.add(field)
            else:
                problems.append('missing_or_censored_input')
            continue
        try:
            token = str(measurement.get('raw_token')).replace(',', '.')
            exact_value = Decimal(token)
            value = float(token)
        except (TypeError, ValueError, InvalidOperation):
            problems.append('invalid_numeric_input')
            continue
        if not math.isfinite(value) or value < 0 or (value == 0 and not exact_value.is_zero()):
            problems.append('invalid_numeric_input')
            continue
        inputs[field] = value
    if elemental:
        if not sulfide_mass_supported(inputs):
            problems.append('incomplete_elemental_sulfide_input')
    elif not REQUIRED_CORE.issubset(inputs) or not ({'FeO', 'FeOt', 'Fe2O3', 'Fe2O3t'} & inputs.keys()):
        problems.append('incomplete_major_element_input')
    iron_fields = {'FeO', 'FeOt', 'Fe2O3', 'Fe2O3t'} & inputs.keys()
    if len(iron_fields) > 1 and iron_fields & {'FeOt', 'Fe2O3t'}:
        problems.append('overlapping_iron_basis')
    input_hash = fingerprint([evidence, record.get('reported_mineral'), record.get('mineral_assignment'),
                              EXTENDED_RULESET_VERSION, EXTENDED_CATALOG_HASH, INPUT_GATE_VERSION, LABEL_VERSION, domain, basis])
    reported = record.get('reported_mineral')
    reported_text = _reported_text(reported)
    reported_target, reported_family, compatible_targets = reported_label(reported_text)
    result = {'preview_id': record['preview_id'], 'reported_mineral': reported_text,
              'reported_chemical_target': reported_target, 'reported_mineral_family': reported_family,
              'reported_compatible_targets': sorted(compatible_targets), 'label_version': LABEL_VERSION,
              'analysis_domain': domain, 'chemical_basis': basis,
              'unquantified_fields': sorted(unquantified) if elemental else [],
              'unquantified_optional_fields': sorted(unquantified - {'S'})
                  if elemental and 'incomplete_elemental_sulfide_input' not in problems else [],
              'prediction': None, 'confidence': 'unresolved', 'candidates': [],
              'input_fingerprint': input_hash, 'ruleset_version': EXTENDED_RULESET_VERSION,
              'input_gate_version': INPUT_GATE_VERSION, 'accepted': None,
              'issues': sorted(set(problems)), 'status': 'insufficient_input'}
    if not problems:
        prediction = recognize_mineral_extended(inputs)
        result.update(prediction=prediction.target or None, confidence=prediction.confidence,
                      candidates=[asdict(candidate) for candidate in prediction.candidates],
                      reasons=list(prediction.reasons), reference_version=prediction.reference_version,
                      catalog_hash=prediction.catalog_hash)
        if not prediction.target or prediction.confidence != 'high':
            result['status'] = 'low_confidence'
        elif not reported_text:
            result['status'] = 'missing_reported'
        elif prediction.target in compatible_targets:
            result['status'] = 'consistent'
        elif compatible_targets:
            result['status'] = 'conflict'
        else:
            result['status'] = 'unrecognized_reported'
    if accepted:
        if not problems and result['prediction'] and accepted.get('target') == result['prediction'] and accepted.get('input_fingerprint') == input_hash and accepted.get('ruleset_version') == EXTENDED_RULESET_VERSION:
            result['accepted'] = accepted
            result['status'] = 'verified'
        else:
            result['issues'].append('accepted_assignment_stale')
    return result


def add_verification(records, recipe):
    accepted = recipe['global_decisions'].get('mineral_acceptances', {})
    for record in records:
        record['mineral_verification'] = verify_record(record, accepted.get(record['preview_id']))


def acceptance_scopes(plan, recipe):
    grouped = {}
    for record in plan['planned_records']:
        verification = record.get('mineral_verification')
        if verification and verification['status'] == 'consistent' and verification['confidence'] == 'high':
            grouped.setdefault(verification['prediction'], []).append(record['preview_id'])
    return [{'scope_id': fingerprint([recipe['semantic_fingerprint'], target, ids]),
             'target': target, 'preview_ids': ids, 'count': len(ids)} for target, ids in grouped.items()]

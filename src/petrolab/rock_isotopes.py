"""Read-only comparison of *reported* isotope measurements; no decay or epsilon calculations."""
from collections import defaultdict
from contextlib import closing
from math import isfinite
from pathlib import Path
import json
import sqlite3

from .analyte_dictionary import recognize_analyte
from .desktop_workflow import _measurement_numeric_value
from .import_preview import ImportCommandError
from .plot_data import _axis_key, _selection
from .rocks import registry_schema_present
from .statistics_service import _fingerprint

_FIELDS = ('field', 'unit', 'measurement_set', 'method')
_CONTEXT = ('basis', 'age_ma', 'reference')
_METHOD = 'rocks.isotopes.compare_reported/1'
_BASES = ('measured_ratio', 'reported_initial_ratio', 'reported_epsilon')


def _label(v, maximum=2000):
    return isinstance(v, str) and 0 < len(v.strip()) <= maximum


_MISSING_REVIEW_LABELS = {
    'unknown', 'unreported', 'not reported', 'not specified', 'missing', 'none', 'null', 'n/a', 'n.a.',
    'неизвестно', 'не указан', 'не указана', 'не указано', 'нет данных', 'неизвестен', 'неизвестна',
    '?', '-', '–', '—',
}


def _specific_label(v, maximum):
    return _label(v, maximum) and v.strip().casefold() not in _MISSING_REVIEW_LABELS


def _isotope_unit(field):
    if not isinstance(field, str) or not field:
        return None
    item = recognize_analyte(field)
    if item['canonical_field'] != field or item['unit'] not in ('epsilon','ratio'):
        return None
    if item['unit'] == 'epsilon' and field.startswith('ε'):
        return 'epsilon'
    if item['unit'] == 'ratio' and '/' in field and field[0].isdigit():
        return 'ratio'
    return None


def _context(obj):
    basis,age,reference = (obj.get(k) for k in _CONTEXT)
    if basis not in _BASES:
        raise ValueError('isotope_basis')
    if basis == 'measured_ratio':
        if age is not None or reference is not None:
            raise ValueError('measured_ratio_takes_no_model_age_or_reference')
    elif (type(age) not in (int,float) or age<0 or (type(age) is float and not isfinite(age))
          or (type(age) is int and age.bit_length()>1023) or not _specific_label(reference,500)):
        raise ValueError('reported_age_and_reference_required')
    return basis,age,reference


def _axis(obj):
    if not isinstance(obj,dict) or set(obj) != {*_FIELDS,*_CONTEXT}:
        raise ValueError('isotope_axis')
    field,unit,_,_ = _axis_key({k:obj[k] for k in _FIELDS})
    basis,_,_ = _context(obj)
    if _isotope_unit(field) != unit or unit != ('epsilon' if basis=='reported_epsilon' else 'ratio'):
        raise ValueError('isotope_axis_field_unit_basis_mismatch')
    if basis=='measured_ratio' and '(' in field:
        # A decorated ratio cannot silently serve as a directly measured number.
        raise ValueError('decorated_ratio_not_a_measured_axis')
    if field.startswith('ε') and field.endswith('(0)') and obj['age_ma']!=0:
        raise ValueError('zero_age_epsilon_field_conflicts_with_requested_age')
    return dict(obj)


def _confirmations(value):
    if not isinstance(value,list) or len(value)>20000:
        raise ValueError('confirmations')
    result={}
    for item in value:
        if not isinstance(item,dict) or set(item)!={'measurement_id','cell_fingerprint','material_id','author','evidence',*_CONTEXT}:
            raise ValueError('confirmation')
        _context(item)
        if not all(_label(item[k],240) for k in ('measurement_id','cell_fingerprint','material_id','author')):
            raise ValueError('confirmation')
        if not _specific_label(item['material_id'],240):
            raise ValueError('specific_material_id_required')
        e=item['evidence']
        if (not isinstance(e,dict) or set(e)!={'kind','id','expected_text'} or e['kind'] not in ('metadata','sample_note')
                or not _label(e['id'],120) or not _label(e['expected_text'],10000)):
            raise ValueError('isotope_evidence')
        mid=item['measurement_id']
        if mid in result:
            raise ValueError('duplicate_measurement_confirmation')
        result[mid]=item
    return result


def _cell_reason(row):
    if row['source_cell'] is None or row['source_cell_provenance_id'] is None:
        return 'exact_source_cell_missing'
    if row['unit'] != _isotope_unit(row['field']):
        return 'incompatible_isotope_unit'
    if row['qualifier'] or row['value_status'] not in (None,'numeric'):
        return row['qualifier'] or row['value_status']
    if '%' in (row['raw_token'] or ''):
        return 'not_a_ratio_or_epsilon_token'
    number = _measurement_numeric_value(row)
    if number is None:
        return 'non_numeric_or_not_representable'
    if row['unit'] == 'ratio' and number <= 0:
        return 'nonpositive_isotope_ratio'
    return None


def _proof(db,row,review):
    if review['cell_fingerprint'] != row['cell_fingerprint']:
        return 'cell_or_domain_revision_changed'
    e=review['evidence']
    if e['kind']=='metadata':
        hit=db.execute('SELECT raw_token FROM analysis_source_metadata WHERE analysis_source_metadata_id=? AND analysis_id=?',
                       (e['id'],row['analysis_id'])).fetchone()
    else:
        hit=db.execute('SELECT body FROM sample_note WHERE note_id=? AND sample_id=?',(e['id'],row['sample_id'])).fetchone()
    if not hit or hit[0]!=e['expected_text']:
        return 'source_or_sample_evidence_missing_or_changed'
    return None


def _match(rows,axis,confirm):
    cells=[r for r in rows if all(r[k]==axis[k] for k in _FIELDS)]
    if not cells:
        return None,'axis_not_in_analysis',[]
    matched=[]; reasons=[]
    for r in cells:
        review=confirm.get(r['measurement_id'])
        if r['reason']:
            reasons.append(r['reason'])
        elif not review:
            reasons.append('basis_age_reference_and_material_unconfirmed')
        elif r.get('review_issue'):
            reasons.append(r['review_issue'])
        elif not all(review[k]==axis[k] for k in _CONTEXT):
            reasons.append('different_basis_age_or_reference')
        elif not _label(axis['method'],240) or axis['method'].strip().casefold() in {'unknown','unreported','неизвестно','не указан'}:
            reasons.append('measurement_method_not_reported')
        else:
            matched.append(r)
    if len(matched)==1:
        return matched[0],None,[r['measurement_id'] for r in cells]
    return None,('multiple_confirmed_measurements' if matched else ','.join(dict.fromkeys(reasons))),[r['measurement_id'] for r in cells]


def _incompatible(x,y):
    if (x['basis']=='measured_ratio') != (y['basis']=='measured_ratio') or x['age_ma']!=y['age_ma']:
        return 'different_time_basis_or_reference_age'
    if x['field'].split('(')[0]==y['field'].split('(')[0] and x['reference']!=y['reference']:
        return 'different_reference_for_same_isotope_series'
    return None


def preview(path,p):
    ids=p.get('analysis_ids')
    if not isinstance(ids,list) or not 1<=len(ids)<=2000:
        raise ValueError('explicit_analysis_ids_required_max_2000')
    _,encoded=_selection(ids)
    evidence_options=p.get('include_evidence_options',False)
    if type(evidence_options) is not bool:
        raise ValueError('include_evidence_options')
    note_options=p.get('include_sample_notes',False)
    if type(note_options) is not bool or (note_options and len(ids)!=1):
        raise ValueError('include_sample_notes_requires_one_analysis')
    axes=p.get('axes')
    if axes is not None:
        if not isinstance(axes,dict) or set(axes)!={'x','y'}:
            raise ValueError('isotope_axes')
        axes={k:_axis(axes[k]) for k in ('x','y')}
        if axes['x']==axes['y']:
            raise ValueError('distinct_isotope_axes_required')
    review=_confirmations(p.get('confirmations',[]))
    try:
        db=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)
    except sqlite3.Error as exc:
        raise ImportCommandError('PROJECT_FILE_UNAVAILABLE','Файл проекта недоступен.') from exc
    with closing(db):
        db.row_factory=sqlite3.Row
        db.execute('BEGIN')
        if not registry_schema_present(db):
            raise ImportCommandError('PROJECT_SCHEMA_UNSUPPORTED','Сначала откройте проект в версии с модулем пород.')
        active={r['analysis_id']:dict(r) for r in db.execute("""
            SELECT a.analysis_id,a.sample_id,a.domain,a.domain_revision,a.source_id,f.source_fingerprint_sha256,
                   a.source_name,a.sheet_name,a.block_id,a.import_batch_id
            FROM rock_active_analysis a JOIN source_file f ON f.source_id=a.source_id
            WHERE analysis_id IN (SELECT value FROM json_each(?))""",(encoded,))}
        result={'protocol':_METHOD,'analysis_ids':ids,'axes':axes,'cells':[],'pairs':[],'excluded':[],
                'warnings':['source_reported_values_only_no_recalculation','reviewer_attestation_not_independent_age_or_reference_validation']}
        groups=defaultdict(list)
        for src in db.execute("""
            SELECT m.analysis_id,m.measurement_id,m.canonical_field AS field,m.unit,m.method,m.measurement_set,
                   m.raw_token,m.qualifier,m.detection_limit,m.value_status,m.source_column_name AS source_header,
                   m.source_cell,sp.provenance_id AS source_cell_provenance_id
            FROM measurement m JOIN rock_active_analysis a ON a.analysis_id=m.analysis_id
            LEFT JOIN source_cell_provenance sp ON sp.analysis_id=m.analysis_id AND sp.import_batch_id=a.import_batch_id
               AND sp.sheet_name=a.sheet_name AND sp.source_cell=m.source_cell AND sp.source_header IS m.source_column_name
               AND sp.source_row_number=m.source_row_number AND sp.source_column_index=m.physical_source_column_index
               AND sp.raw_token IS m.raw_token AND sp.qualifier IS m.qualifier
            WHERE m.analysis_id IN (SELECT value FROM json_each(?)) AND a.domain='whole-rock' AND a.sample_id IS NOT NULL
            ORDER BY m.analysis_id,m.measurement_id""",(encoded,)):
            if not _isotope_unit(src['field']):
                continue
            row={**active[src['analysis_id']],**dict(src)}
            row['cell_fingerprint']=_fingerprint([_METHOD,row])
            row['reason']=_cell_reason(row)
            row['value']=None if row['reason'] else _measurement_numeric_value(row)
            mid=row['measurement_id']
            if mid in review:
                row['review_issue']=_proof(db,row,review[mid])
                row['review']=review[mid]
            groups[row['analysis_id']].append(row)
            result['cells'].append(row)
        if note_options:
            # One user-selected Analysis, current linked Sample verified in this same read-only snapshot.
            # Do not let a caller provide an arbitrary Sample ID or enumerate notes for missing/mineral rows.
            result['sample_notes'] = [dict(r) for r in db.execute(
                'SELECT note_id,sample_id,author,body,created_at FROM sample_note WHERE sample_id=? ORDER BY created_at DESC,note_id',
                (active[ids[0]]['sample_id'],))] if groups.get(ids[0]) else []
        if evidence_options:
            # One source-bound ID/text choice per metadata field, not repeated for each axis.
            # Only rows with isotope cells; other source files / unrelated samples are never enumerated.
            result['metadata_evidence_options']=[dict(r) for r in db.execute('''
                SELECT m.analysis_source_metadata_id AS id,m.analysis_id,a.sample_id,a.source_id,a.sheet_name,
                       m.canonical_field AS field,m.source_header,m.source_cell,m.raw_token AS expected_text
                FROM analysis_source_metadata m JOIN rock_active_analysis a
                ON a.analysis_id=m.analysis_id AND a.import_batch_id=m.import_batch_id
                WHERE m.analysis_id IN (SELECT value FROM json_each(?))
                AND m.raw_token IS NOT NULL AND trim(m.raw_token)<>''
                ORDER BY m.analysis_id,m.source_row_number,m.source_column_index,m.analysis_source_metadata_id''',
                (json.dumps(list(groups)),))]
        leftover=set(review)-{r['measurement_id'] for r in result['cells']}
        if leftover:
            raise ImportCommandError('ISOTOPE_SELECTION_CHANGED','Подтверждённая ячейка вне актуального набора валовых анализов.',
                                     {'measurement_ids':sorted(leftover)})
        for aid in ids:
            a=active.get(aid)
            entry={'analysis_id':aid,'sample_id':a['sample_id'] if a else None}
            reason=('inactive_or_missing_analysis' if not a else 'unlinked_sample' if not a['sample_id'] else
                    'analysis_not_confirmed_whole_rock' if a['domain']!='whole-rock' else
                    'no_supported_isotope_series' if not groups[aid] else None)
            if reason:
                result['excluded'].append({**entry,'reason':reason})
                continue
            if axes is None:
                continue
            xd,xreason,xids=_match(groups[aid],axes['x'],review)
            yd,yreason,yids=_match(groups[aid],axes['y'],review)
            reason=_incompatible(axes['x'],axes['y'])
            if xreason or yreason or reason:
                result['excluded'].append({**entry,'reason':reason or 'axis_not_confirmed',
                                          'axis_issues':{'x':xreason,'y':yreason},'measurement_ids':{'x':xids,'y':yids}})
                continue
            if xd['measurement_id']==yd['measurement_id'] or xd['review']['material_id']!=yd['review']['material_id']:
                result['excluded'].append({**entry,'reason':'same_measurement_or_different_material',
                                          'measurement_ids':{'x':xids,'y':yids}})
                continue
            result['pairs'].append({**entry,'material_id':xd['review']['material_id'],'x':xd['value'],'y':yd['value'],
                                    'x_measurement_id':xd['measurement_id'],'y_measurement_id':yd['measurement_id']})
        result['status']='catalog' if axes is None else 'aligned' if result['pairs'] else 'no_aligned_subset'
        result['summary']={'selected_analyses':len(ids),'aligned_analyses':len(result['pairs']),
                           'aligned_samples':len({r['sample_id'] for r in result['pairs']})}
        result['fingerprint']=_fingerprint(result)
        return result

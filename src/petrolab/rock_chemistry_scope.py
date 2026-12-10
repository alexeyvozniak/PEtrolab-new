"""Exact, uncombined active whole-rock cohorts for downstream chemical views."""
import json

from . import rocks
from .import_preview import ImportCommandError
from .plot_data import _selection


def _fail(code, text):
    raise ImportCommandError(code, text)


def _exact_whole_rocks(db, params):
    """Explicit analysis sets need no lithological assignment. No candidate search."""
    if set(params)-{'analysis_ids','source_ids','domain'} or params.get('domain','whole-rock')!='whole-rock':
        raise ValueError('explicit_whole_rock_cohort_filters')
    ids=params.get('analysis_ids')
    if ids is None:
        raise ValueError('analysis_ids')
    _selection(ids)
    rows=[]
    rejected=[]
    for item in db.execute("""
        SELECT chosen.value AS requested_id,a.analysis_id,a.sample_id,s.sample_name,
          a.source_id,a.source_name,f.source_fingerprint_sha256,a.import_batch_id,
          a.sheet_name,a.block_id,a.source_row_number,x.source_column_number,x.source_orientation,
          x.identity_json,a.domain,a.domain_revision
        FROM json_each(?) chosen
        LEFT JOIN rock_active_analysis a ON a.analysis_id=chosen.value
        LEFT JOIN analysis x ON x.analysis_id=a.analysis_id
        LEFT JOIN source_file f ON f.source_id=a.source_id
        LEFT JOIN sample s ON s.sample_id=a.sample_id
        ORDER BY CAST(chosen.key AS INTEGER)""", (json.dumps(ids),)):
        row=dict(item)
        requested=row.pop('requested_id')
        reasons=[]
        if not row['analysis_id']:
            reasons.append('analysis_missing_or_import_retracted')
        else:
            if row['domain']!='whole-rock':
                reasons.append('domain_not_confirmed_whole_rock')
            if not row['sample_id']:
                reasons.append('physical_sample_unlinked')
        if reasons:
            rejected.append({'analysis_id':requested,'reasons':reasons})
        else:
            row['identity']=json.loads(row.pop('identity_json'))
            rows.append(row)
    if rejected:
        raise ImportCommandError('ROCK_COHORT_SCOPE_CHANGED',
                                 'Не все выбранные анализы доступны, привязаны к пробе и подтверждены как валовые.',
                                 {'rejected':rejected})
    return {'selection_scope':'explicit_analysis_ids_without_lithology_filter','domain':'whole-rock'},rows


def confirmed_cohort(db,p,*,allow_untyped_ids=False):
    """Use the caller's single SQLite snapshot. Return (scope metadata, rows)."""
    if allow_untyped_ids and 'rock_type_id' not in p:
        return _exact_whole_rocks(db,p)
    rid=rocks._text(p.get('rock_type_id'),'rock_type_id',120)
    purpose,scheme=rocks._slot(p)
    if p.get('domain','whole-rock') != 'whole-rock':
        raise ValueError('whole-rock required')
    current=db.execute('SELECT archived,scheme_id FROM rock_type_current WHERE rock_type_id=?',(rid,)).fetchone()
    if not current or current['scheme_id'] != scheme:
        _fail('ROCK_TYPE_UNAVAILABLE','Тип породы не найден в выбранной схеме.')
    if current['archived']:
        _fail('ROCK_TYPE_ARCHIVED','Для новой выборки укажите действующий тип породы.')
    args={'rid':rid,'purpose':purpose,'scheme':scheme,'domain':'whole-rock'}
    scope=rocks._APPROVED_COHORT_SCOPE
    # Reuse the registry's active, accepted, physically linked domain predicate.
    members=[dict(r) for r in db.execute("""WITH cohort AS (
        SELECT a.analysis_id,a.sample_id,a.source_id,a.source_name,a.import_batch_id,a.sheet_name,a.block_id,
               a.source_row_number,a.domain_revision,c.rock_type_id,c.revision AS assignment_revision,c.scheme_version,c.type_revision
        """ + scope + """
        ) SELECT c.*, f.source_fingerprint_sha256, a.source_column_number,a.source_orientation, a.identity_json,s.sample_name,
                 rt.name_ru AS accepted_type_name
          FROM cohort c JOIN source_file f ON f.source_id=c.source_id JOIN analysis a ON a.analysis_id=c.analysis_id
          JOIN sample s ON s.sample_id=c.sample_id
          JOIN rock_type_revision rt ON rt.rock_type_id=c.rock_type_id AND rt.revision=c.type_revision
          ORDER BY c.sample_id,c.analysis_id""",args)]
    for member in members:
        member['identity']=json.loads(member.pop('identity_json'))
    selected=p.get('analysis_ids')
    if 'analysis_ids' in p:
        if selected is None: raise ValueError('analysis_ids')
        _selection(selected)
        ids=set(selected)
        if ids-{r['analysis_id'] for r in members}:
            _fail('ROCK_COHORT_SCOPE_CHANGED','Не все выбранные анализы принадлежат подтверждённой выборке.')
        members=[r for r in members if r['analysis_id'] in ids]
    versions=sorted({(r['scheme_version'],r['type_revision']) for r in members})
    variant=p.get('variant')
    if variant is not None:
        if (not isinstance(variant,dict) or set(variant)!={'scheme_version','type_revision'} or
                not isinstance(variant['scheme_version'],str) or type(variant['type_revision']) is not int):
            raise ValueError('variant')
        members=[r for r in members if (r['scheme_version'],r['type_revision'])==(variant['scheme_version'],variant['type_revision'])]
        if selected is not None and len(selected)!=len(members):
            _fail('ROCK_COHORT_SCOPE_CHANGED','Выбранные анализы относятся к разным ревизиям трактовки.')
    elif len(versions)>1:
        return {'status':'choose_variant','variants':[{'scheme_version':v,'type_revision':t} for v,t in versions]}, []
    variant = variant or ({'scheme_version':versions[0][0],'type_revision':versions[0][1]} if versions else None)
    return {'rock_type_id':rid,'scheme_id':scheme,'purpose':purpose,'domain':'whole-rock',
            'variant':variant,'selection_scope':'explicit_analysis_ids' if selected is not None else 'all_confirmed_in_type'}, members

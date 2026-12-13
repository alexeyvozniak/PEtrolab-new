"""Read-only, two-cohort matrix of as-reported whole-rock measurements."""
from collections import Counter, defaultdict
from hashlib import sha256
import json

from . import rocks
from .analyte_dictionary import COMPONENTS, ELEMENTS
from .import_preview import ImportCommandError
from .plot_data import _AXIS_FIELDS, _axis_key, _selection
from .rock_chemistry_scope import confirmed_cohort
from .sample_trend import _axis_observation

COHORT_KEYS = {'rock_type_id', 'scheme_id', 'purpose', 'analysis_ids', 'variant', 'source_ids', 'domain'}
TOTALS_VOLATILES = {'Total', 'LOI', 'H2O', 'H2O+', 'H2O-', 'CO2'}
UNKNOWN_METHOD = {'unknown','unreported','неизвестно','не указан',''}


def _domain(key):
    field,unit,_,_=key
    if field in COMPONENTS and unit in {'wt.%','mass%'}:
        return 'reported_totals_volatiles' if field in TOTALS_VOLATILES else 'oxide_mass_percent'
    if field in ELEMENTS and unit in {'ppm','ppb'}:
        return 'trace_element_concentration'
    return None


def _digest(obj):
    return sha256(json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _descriptor(key):
    return dict(zip(_AXIS_FIELDS,key))


def _build(db,p):
    choices=p.get('cohorts')
    if not isinstance(choices,list) or len(choices)!=2 or not all(isinstance(s,dict) and set(s)<=COHORT_KEYS for s in choices):
        raise ValueError('two_explicit_cohorts_required')
    limit=p.get('limit',80); offsets=p.get('offsets',[0,0])
    if (type(limit) is not int or not 1<=limit<=300 or not isinstance(offsets,list) or
            len(offsets)!=2 or any(type(n) is not int or n<0 for n in offsets)):
        raise ValueError('comparison_pagination')
    sides=[]; members=[]; counts=[]
    for i,choice in enumerate(choices):
        scope,rows=confirmed_cohort(db,choice,allow_untyped_ids=True)
        if scope.get('status')=='choose_variant':
            return {**scope,'cohort_index':i}
        sources=choice.get('source_ids')
        available={r['source_id']:r['source_name'] for r in rows}
        if 'source_ids' in choice:
            if sources is None: raise ValueError('source_ids')
            _selection(sources)
            known = {r[0] for r in db.execute('SELECT source_id FROM source_file WHERE source_id IN (SELECT value FROM json_each(?))',
                                                (json.dumps(sources),))}
            if known!=set(sources): raise ValueError('source_ids')
            rows=[r for r in rows if r['source_id'] in known]
            if 'analysis_ids' in choice and {r['analysis_id'] for r in rows}!=set(choice['analysis_ids']):
                raise ImportCommandError('ROCK_COHORT_SCOPE_CHANGED','Фильтр источников исключает явно выбранные анализы.')
        ids=[r['analysis_id'] for r in rows]
        grouped=db.execute("""SELECT m.canonical_field AS field,m.unit,m.measurement_set,m.method,
                    COUNT(DISTINCT m.analysis_id) AS n FROM measurement m
                    WHERE m.analysis_id IN (SELECT value FROM json_each(?))
                    GROUP BY m.canonical_field,m.unit,m.measurement_set,m.method""",(json.dumps(ids),))
        counts.append({tuple(r[k] for k in _AXIS_FIELDS):r['n'] for r in grouped})
        sides.append({**scope,'source_ids':sources,'available_sources':[{'source_id':k,'source_name':v} for k,v in sorted(available.items())],
                      'analysis_count':len(rows),'sample_count':len({r['sample_id'] for r in rows}),'offset':offsets[i],'limit':limit})
        members.append(rows)
    options=sorted({k for c in counts for k in c if _domain(k)},key=lambda k:(k[0],k[1],str(k[2]),str(k[3])))
    available=[{'feature':_descriptor(k),'domain':_domain(k),'analysis_counts':[c.get(k,0) for c in counts]} for k in options]
    def overlap(field):return len({r[field] for r in members[0]} & {r[field] for r in members[1]})
    out={'status':'choose_features', 'cohorts':sides,'available_features':available,
         'overlap':{'analysis_count':overlap('analysis_id'),'sample_count':overlap('sample_id')},
         'comparison_basis':'one_row_per_analysis_as_reported_no_averaging_or_conversion'}
    if 'features' not in p:return out
    features=p['features']
    if not isinstance(features,list) or not 1<=len(features)<=40: raise ValueError('features')
    keys=[_axis_key(f) for f in features]
    if len(set(keys))!=len(keys) or any(not _domain(k) for k in keys):
        raise ValueError('explicit_chemical_descriptors_required')
    pages=[rows[n:n+limit] for rows,n in zip(members,offsets)]
    ids=sorted({r['analysis_id'] for page in pages for r in page})
    by_row=defaultdict(lambda:defaultdict(list))
    for measurement in db.execute("""SELECT m.analysis_id,m.canonical_field,m.unit,m.method,m.measurement_set,m.measurement_id,
                    m.raw_token,m.qualifier,m.detection_limit,m.value_status,m.reported_fe_form,m.fe_handling,
                    m.source_cell,m.source_column_name AS source_header FROM measurement m
               WHERE m.analysis_id IN (SELECT value FROM json_each(?))
               AND m.canonical_field IN (SELECT value FROM json_each(?))
               ORDER BY m.analysis_id,m.measurement_id""",(json.dumps(ids),json.dumps(sorted({k[0] for k in keys})))):
        by_row[measurement['analysis_id']][measurement['canonical_field']].append(dict(measurement))
    for side,page in zip(sides,pages):
        matrix=[]; numeric=Counter()
        for row in page:
            cells=[]
            for j,k in enumerate(keys):
                candidates=by_row[row['analysis_id']][k[0]]
                observed=_axis_observation(candidates,k)
                if observed['value'] is not None and (not k[3] or k[3].strip().casefold() in UNKNOWN_METHOD):
                    observed.update(value=None,reason='method_unconfirmed')
                ids=set(observed['measurement_ids'])
                evidence=[m for m in candidates if m['measurement_id'] in ids]
                alternatives=([m for m in candidates if m['measurement_id'] not in ids] if not evidence else [])
                # The data table shows the measured number; rendering it as a valid
                # concentration is a separate decision and must never silently clip it.
                range_warning = ('outside_0_100_mass_percent' if k[0] in COMPONENTS and k[0] not in {'Total','LOI'}
                                 and k[1] in {'wt.%','mass%'} and observed['value'] is not None
                                 and not 0 <= observed['value'] <= 100 else None)
                if _domain(k) == 'trace_element_concentration' and observed['value'] is not None and observed['value'] < 0:
                    range_warning = 'negative_trace_concentration'
                cells.append({**observed,'evidence':evidence,'other_reported_contexts':alternatives,
                              'concentration_chart_exclusion':observed['reason'] or range_warning})
                if observed['value'] is not None:numeric[j]+=1
            matrix.append({**row,'cells':cells})
        side['rows']=matrix
        side['page_numeric_counts']=[numeric[j] for j in range(len(keys))]
        side['has_more']=side['offset']+len(page)<side['analysis_count']
    out.update(status='reviewed',features=features)
    out['review_sha256']=_digest(out)
    return out


def compare(path,p):
    with rocks._db(path) as db:
        db.execute('BEGIN')
        return _build(db,p)


def selection(path,p):
    """Prepare exact IDs only. Never write files or silently widen a selection."""
    with rocks._db(path) as db:
        db.execute('BEGIN')
        result=_build(db,p)
        if result['status']!='reviewed' or p.get('review_sha256')!=result['review_sha256']:
            raise ImportCommandError('CHEMISTRY_REVIEW_STALE','Повторите предпросмотр двух выборок.')
        ids=p.get('selected_analysis_ids')
        if ids is None: raise ValueError('selected_analysis_ids')
        _selection(ids)
        visible={r['analysis_id'] for c in result['cohorts'] for r in c['rows']}
        if set(ids)-visible: raise ValueError('selected_analysis_ids_outside_reviewed_pages')
        return {'analysis_ids':ids,'selection_count':len(ids),'review_sha256':result['review_sha256'],
                'handoff':{'command':'analysis.selection.export_xlsx','payload':{'project_database_path':str(path),'analysis_ids':ids},'requires':['output_path']},
                'export_scope':'all_original_measurements_and_metadata_for_exact_analyses_not_only_displayed_columns'}

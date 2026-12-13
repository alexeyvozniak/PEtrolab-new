"""Preview and freeze a curated whole-rock cohort as a standard group and plot."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from uuid import uuid4

from . import rocks
from .desktop_workflow import _measurement_numeric_value
from .import_preview import ImportCommandError
from .plot_data import _AXIS_FIELDS, _axis_key, save_plot_specification
from .work_groups import create_work_group
from .rock_chemistry_scope import confirmed_cohort

Y_FIELDS = ('MgO', 'CaO', 'TiO2')
MASS_UNITS = {'wt.%', 'mass%'}
UNKNOWN_METHOD = {'unknown', 'unreported', 'неизвестно', 'не указан', ''}


def _dump(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def _fail(code, text):
    raise ImportCommandError(code, text)


def _eligible_key(key, fields):
    field, unit, _, method = key
    return field in fields and unit in MASS_UNITS and isinstance(method, str) and method.strip().casefold() not in UNKNOWN_METHOD


def _evidence(records):
    if not records:
        return {'measurements': [], 'value': None, 'reason': 'exact_field_missing'}
    reason = 'duplicate_measurements' if len(records) != 1 else None
    value = None if reason else _measurement_numeric_value(records[0])
    if value is not None and not 0 <= value <= 100:
        return {'measurements':records, 'value':None, 'reported_value':value,
                'reason':'outside_0_100_mass_percent'}
    if not reason and value is None:
        reason = records[0]['qualifier'] or records[0]['value_status'] or 'not_numeric'
        if reason == 'numeric':
            reason = 'invalid_numeric'
    return {'measurements': records, 'value': value, 'reason': reason}


def _review(db,p):
    scope, members=confirmed_cohort(db,p)
    if scope.get('status')=='choose_variant':
        return scope
    ids=[r['analysis_id'] for r in members]
    data=defaultdict(lambda: defaultdict(list))
    for row in db.execute("""SELECT m.analysis_id,m.canonical_field AS field,m.unit,m.measurement_set,m.method,m.measurement_id,
                    m.raw_token,m.qualifier,m.value_status,m.source_cell,m.detection_limit
        FROM measurement m JOIN json_each(?) ids ON m.analysis_id=ids.value
        WHERE m.canonical_field IN ('SiO2','MgO','CaO','TiO2') ORDER BY m.measurement_id""",(json.dumps(ids),)):
        data[row['analysis_id']][tuple(row[k] for k in _AXIS_FIELDS)].append(
            {k:row[k] for k in ('measurement_id','raw_token','qualifier','value_status','source_cell','detection_limit')})
    pairs=Counter()
    for by_key in data.values():
        for x in by_key:
            if not _eligible_key(x,('SiO2',)): continue
            for y in by_key:
                if y[1:]==x[1:] and _eligible_key(y,Y_FIELDS):
                    pairs[x,y]+=1
    # Deterministic descriptors, without ever defaulting across methods or sources.
    out={'status':'choose_axes' if pairs else 'no_compatible_pair',**scope,'cohort_analysis_count':len(ids),
         'cohort_sample_count':len({r['sample_id'] for r in members}),
         'candidate_pairs':[{'axes':[dict(zip(_AXIS_FIELDS,k)) for k in pair],'matching_row_count':n}
                            for pair,n in sorted(pairs.items(),key=lambda i:_dump(i[0]))]}
    axes=p.get('axes')
    if axes is None: return out
    if not isinstance(axes,list) or len(axes)!=2: raise ValueError('axes')
    x,y=map(_axis_key,axes)
    if not (_eligible_key(x,('SiO2',)) and _eligible_key(y,Y_FIELDS) and x[1:]==y[1:]):
        _fail('HARKER_INCOMPATIBLE_AXES','Нужны SiO₂ и второй оксид в одинаковых массовых единицах, тем же методом в одном наборе.')
    included=[]; excluded=[]
    for row in members:
        matches=data[row['analysis_id']]
        evidence=[_evidence(matches.get(k,[])) for k in (x,y)]
        item={**row,'axis_evidence':evidence}
        (included if all(e['reason'] is None for e in evidence) else excluded).append(item)
    state={'version':1,'kind':'whole-rock-harker',**scope,
           'axes':[dict(a) for a in axes],'included':included,'excluded':excluded}
    return {**out,'status':'ready' if included else 'no_plottable_analyses',
            'plotted_analysis_count':len(included),'plotted_sample_count':len({r['sample_id'] for r in included}),
            'receipt':state,'review_sha256':sha256(_dump(state).encode()).hexdigest()}


def preview(path,p):
    with rocks._db(path) as db:
        db.execute('BEGIN')
        return _review(db,p)


def save(path,p):
    with rocks._db(path) as db,db:
        db.execute('BEGIN IMMEDIATE')
        result=_review(db,p)
        if result.get('status')!='ready':
            _fail('HARKER_NOT_READY','Нет проверенных пар для построения.')
        if p.get('review_sha256')!=result['review_sha256']:
            _fail('ROCK_COHORT_SCOPE_CHANGED','Выборка или значения изменились после предпросмотра.')
        name=rocks._text(p.get('name'),'name',120)
        author=rocks._text(p.get('author'),'author',120)
        receipt=result['receipt']
        ids=[r['analysis_id'] for r in receipt['included']]
        group=create_work_group(path,name,ids,author,'Подтверждённые валовые анализы. Один анализ = одна точка.',transaction=db)
        plot=save_plot_specification(path,name,ids,[{'id':str(uuid4()),'kind':'binary','axes':receipt['axes']}],
                                     {},[],[],transaction=db)
        db.execute('INSERT INTO rock_cohort_origin VALUES (?,?,?,?)',
                   (group['id'],plot['id'],result['review_sha256'],_dump(receipt)))
        return {'group':group,'plot':plot,'review_sha256':result['review_sha256'],
                'plotted_sample_count':result['plotted_sample_count'],'plotted_analysis_count':len(ids)}


def open_origin(path,p):
    gid=rocks._text(p.get('work_group_id'),'work_group_id',120)
    with rocks._db(path) as db:
        row=db.execute('SELECT * FROM rock_cohort_origin WHERE work_group_id=?',(gid,)).fetchone()
        if not row: _fail('ROCK_COHORT_ORIGIN_MISSING','Для этой группы нет сохранённой выборки пород.')
        receipt=json.loads(row['receipt_json'])
        if sha256(_dump(receipt).encode()).hexdigest()!=row['review_sha256']:
            _fail('ROCK_COHORT_ORIGIN_INVALID','Контрольная сумма сохранённой выборки не совпала.')
        return {'work_group_id':gid,'plot_specification_id':row['plot_specification_id'],
                'review_sha256':row['review_sha256'],'receipt':receipt}

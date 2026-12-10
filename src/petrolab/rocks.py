"""Project-local rock nomenclature; observations, assignments and analysis domains never overwrite each other."""
from contextlib import closing
import json

from .import_preview import ImportCommandError

DOMAINS = ('unknown', 'whole-rock', 'mineral', 'other')


def _text(value, label, maximum=2000):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum:
        raise ValueError(label)
    return value.strip()


def _choice(value, choices, label):
    if value not in choices:
        raise ValueError(label)
    return value


def _check(actual, expected):
    if type(expected) is not int or expected < 0:
        raise ValueError('expected_revision')
    if actual != expected:
        raise ImportCommandError('ROCK_REVISION_CONFLICT', 'Запись уже изменилась. Сравните с последней версией.',
                                 {'expected_revision': expected, 'current_revision': actual})


def _now():
    from .import_apply import _now as timestamp
    return timestamp()


def _db(path):
    from .import_apply import open_project
    return closing(open_project(path, existing_only=True))


def _domain_write(db, analysis_id, domain, author, basis, revision, timestamp):
    _choice(domain, DOMAINS, 'domain')
    db.execute('INSERT INTO analysis_domain_revision VALUES (?,?,?,?,?,?)',
               (analysis_id, revision, domain, _text(author,'author',120), _text(basis,'basis'), timestamp or _now()))
    return revision


def record_import_domain(connection, *, analysis_id, domain, author, basis, timestamp=None):
    """For a NEW Analysis, as part of the caller's existing import transaction, never commit here."""
    if domain == 'unknown':
        return 0
    return _domain_write(connection, analysis_id, domain, author, basis, 1, timestamp)


def save_domain(path, params):
    aid = _text(params.get('analysis_id'), 'analysis_id', 120)
    with _db(path) as db, db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT domain_revision FROM rock_active_analysis WHERE analysis_id=?', (aid,)).fetchone()
        if row is None:
            raise ImportCommandError('ANALYSIS_UNAVAILABLE', 'Анализ не найден или импорт отозван.')
        _check(row[0], params.get('expected_revision'))
        revision = _domain_write(db, aid, params.get('domain'), params.get('author'), params.get('basis'), row[0]+1, None)
        return {'analysis_id': aid, 'revision': revision, 'domain': params['domain']}


def _slot(params):
    return (_choice(params.get('purpose','observed'), ('observed','protolith'), 'purpose'),
            _text(params.get('scheme_id','project'), 'scheme_id', 120))


def _require_sample(db, sample_id):
    row = db.execute('SELECT sample_id,sample_name FROM sample WHERE sample_id=?',(sample_id,)).fetchone()
    if row is None:
        raise ImportCommandError('SAMPLE_UNAVAILABLE', 'Физический образец не найден.')
    return row


def _type_row(row):
    item = dict(row)
    item['archived'] = bool(item['archived'])
    item['synonyms'] = json.loads(item.pop('synonyms_json'))
    return item


def save_type(path, p):
    from .import_apply import _id
    rid = _text(p.get('rock_type_id',_id()),'rock_type_id',120)
    scheme = _text(p.get('scheme_id','project'),'scheme_id',120)
    version = _text(p.get('scheme_version'),'scheme_version',120)
    name = _text(p.get('name_ru'),'name_ru',240)
    aliases = p.get('synonyms',[])
    if not isinstance(aliases,list) or len(aliases)>100:
        raise ValueError('synonyms')
    aliases = list(dict.fromkeys(_text(item,'synonyms',240) for item in aliases))
    archive = p.get('archived',False)
    if type(archive) is not bool:
        raise ValueError('archived')
    parent = p.get('parent_id')
    if parent is not None:
        parent = _text(parent,'parent_id',120)
    with _db(path) as db, db:
        db.execute('BEGIN IMMEDIATE')
        old = db.execute('SELECT * FROM rock_type_current WHERE rock_type_id=?',(rid,)).fetchone()
        _check(old['revision'] if old else 0, p.get('expected_revision'))
        if old and old['scheme_id'] != scheme:
            raise ValueError('scheme_id')
        if parent:
            pro = db.execute('SELECT * FROM rock_type_current WHERE rock_type_id=? AND scheme_id=?',(parent,scheme)).fetchone()
            if not pro or pro['archived']:
                raise ValueError('parent_id')
            cycle = db.execute("""
                WITH RECURSIVE ancestor(id) AS (SELECT ? UNION SELECT t.parent_id FROM ancestor n
                JOIN rock_type_current t ON t.rock_type_id=n.id WHERE t.parent_id IS NOT NULL)
                SELECT 1 FROM ancestor WHERE id=?""", (parent,rid)).fetchone()
            if cycle:
                raise ValueError('parent_id')
        if old is None:
            db.execute('INSERT INTO rock_type VALUES (?,?)',(rid,scheme))
        revision = p['expected_revision']+1
        db.execute('INSERT INTO rock_type_revision VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   (rid,revision,scheme,version,name,_text(p['name_en'],'name_en',240) if p.get('name_en') else None,
                    parent,_text(p['source'],'source') if p.get('source') else None,json.dumps(aliases,ensure_ascii=False),
                    archive,_text(p.get('author'),'author',120),_text(p.get('basis'),'basis'),_now()))
        return _type_row(db.execute('SELECT * FROM rock_type_current WHERE rock_type_id=?',(rid,)).fetchone())


_EVIDENCE_SQL = {
    'analysis': 'SELECT 1 FROM rock_active_analysis WHERE analysis_id=? AND sample_id=?',
    'measurement': 'SELECT 1 FROM measurement JOIN rock_active_analysis USING(analysis_id) WHERE measurement_id=? AND sample_id=?',
    'raw_name': 'SELECT 1 FROM rock_raw_name WHERE analysis_source_metadata_id=? AND sample_id=?',
    'source': 'SELECT 1 FROM rock_active_analysis WHERE source_id=? AND sample_id=?',
    'thin_section': 'SELECT 1 FROM thin_section WHERE thin_section_id=? AND sample_id=?',
    'photo': 'SELECT 1 FROM media_asset WHERE media_asset_id=? AND sample_id=?',
    'note': 'SELECT 1 FROM sample_note WHERE note_id=? AND sample_id=?',
}


def _evidence(db, sid, items):
    if not isinstance(items,list) or len(items)>100:
        raise ValueError('evidence')
    result=[]
    for item in items:
        if not isinstance(item,dict) or set(item) != {'kind','id'}:
            raise ValueError('evidence')
        kind = _choice(item['kind'],tuple(_EVIDENCE_SQL),'evidence.kind')
        eid = _text(item['id'],'evidence.id',120)
        if not db.execute(_EVIDENCE_SQL[kind],(eid,sid)).fetchone():
            raise ImportCommandError('ROCK_EVIDENCE_UNAVAILABLE','Основание недоступно или не связано с этим образцом.')
        if item not in result:
            result.append(item)
    return json.dumps(result,ensure_ascii=False)


def save_assignment(path,p):
    sid = _text(p.get('sample_id'),'sample_id',120)
    purpose,scheme = _slot(p)
    version = _text(p.get('scheme_version'),'scheme_version',120)
    status = _choice(p.get('status'),('accepted','hypothesis','retracted'),'status')
    rid = p.get('rock_type_id')
    if rid is not None:
        rid = _text(rid,'rock_type_id',120)
    confidence = _text(p.get('confidence'),'confidence',120)
    key = (sid,purpose,scheme)
    where = 'sample_id=? AND purpose=? AND scheme_id=?'
    with _db(path) as db, db:
        db.execute('BEGIN IMMEDIATE')
        _require_sample(db,sid)
        revision = db.execute(f'SELECT COALESCE(MAX(revision),0) FROM rock_assignment_revision WHERE {where}',key).fetchone()[0]
        _check(revision,p.get('expected_revision'))
        type_revision = None
        if rid:
            t = db.execute('SELECT * FROM rock_type_current WHERE rock_type_id=?',(rid,)).fetchone()
            if not t or t['archived'] or (t['scheme_id'],t['scheme_version'])!=(scheme,version):
                raise ImportCommandError('ROCK_TYPE_UNAVAILABLE','Тип породы отсутствует в выбранной версии схемы или архивирован.')
            type_revision=t['revision']
            # Optional pin prevents accepting a type whose naming changed since preview.
            if 'expected_type_revision' in p:
                _check(type_revision,p['expected_type_revision'])
        replaces=p.get('replaces_revision')
        if replaces is not None and (type(replaces) is not int or replaces<1):
            raise ValueError('replaces_revision')
        current = list(db.execute(f'SELECT status,revision FROM rock_assignment_current WHERE {where}', key))
        accepted=next((r['revision'] for r in current if r['status']=='accepted'),None)
        if status=='accepted' and accepted is not None:
            if replaces not in (None,accepted):
                raise ValueError('replaces_revision')
            replaces=accepted
        if status=='retracted' and (not replaces or rid is not None):
            raise ValueError('replaces_revision')
        if replaces and not any(r['revision']==replaces and (status!='hypothesis' or r['status']=='hypothesis') for r in current):
            raise ValueError('replaces_revision')
        db.execute('INSERT INTO rock_assignment_revision VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   (*key,revision+1,version,rid,type_revision,status,confidence,_text(p.get('author'),'author',120),
                    _text(p.get('basis'),'basis'),_evidence(db,sid,p.get('evidence',[])),replaces,_now()))
        return {'sample_id':sid,'purpose':purpose,'scheme_id':scheme,'revision':revision+1,'rock_type_id':rid,
                'status':status,'replaces_revision':replaces,'type_revision':type_revision}


def _rows(cursor):
    return [dict(row) for row in cursor]


def _projection(row):
    obj = dict(row)
    for source,target in (('sample_association_json','association'),('analytical_method_json','method'),('evidence_json','evidence'),('identity_json','identity')):
        if source in obj:
            raw = obj.pop(source)
            obj[target] = json.loads(raw) if raw is not None else None
    return obj


def get_sample(path,p):
    sid = _text(p.get('sample_id'),'sample_id',120)
    with _db(path) as db:
        db.execute('BEGIN')
        sample = dict(_require_sample(db,sid))
        hist = [_projection(r) for r in db.execute("""
            SELECT a.*, t.name_ru,t.name_en, CASE WHEN a.status='retracted' THEN 'retracted'
               WHEN c.revision IS NULL THEN 'superseded' ELSE a.status END AS effective_status
            FROM rock_assignment_revision a
            LEFT JOIN rock_type_revision t ON t.rock_type_id=a.rock_type_id AND t.revision=a.type_revision
            LEFT JOIN rock_assignment_current c USING(sample_id,purpose,scheme_id,revision)
            WHERE a.sample_id=? ORDER BY a.purpose,a.scheme_id,a.revision DESC""",(sid,))]
        return {**sample,'history':hist,'assignments':[r for r in hist if r['effective_status'] in ('accepted','hypothesis')],
                'analyses':[_projection(r) for r in db.execute(
                    '''SELECT a.*,x.identity_json FROM rock_active_analysis a JOIN analysis x USING(analysis_id)
                       WHERE a.sample_id=? ORDER BY a.source_name,a.sheet_name,a.source_row_number,a.analysis_id''',(sid,))],
                'raw_names':[_projection(r) for r in db.execute(
                    'SELECT * FROM rock_raw_name WHERE sample_id=? ORDER BY source_name,sheet_name,source_row_number,source_column_index,analysis_id',(sid,))]}


def _page(p):
    limit,offset=p.get('limit',50),p.get('offset',0)
    if type(limit) is not int or not 1<=limit<=200 or type(offset) is not int or not 0<=offset<=2147483647:
        raise ValueError('page')
    return limit,offset


def list_unlinked(path,p):
    limit,offset = _page(p)
    with _db(path) as db:
        db.execute('BEGIN')
        total=db.execute('SELECT COUNT(*) FROM rock_active_analysis WHERE sample_id IS NULL').fetchone()[0]
        rows=[_projection(r) for r in db.execute("""
            SELECT * FROM rock_active_analysis WHERE sample_id IS NULL
            ORDER BY source_name,sheet_name,source_row_number,analysis_id LIMIT ? OFFSET ?""",(limit,offset))]
        for row in rows:
            row['raw_names']=[_projection(r) for r in db.execute(
                'SELECT * FROM rock_raw_name WHERE analysis_id=? ORDER BY source_column_index,source_row_number',(row['analysis_id'],))]
        return {'total':total,'analyses':rows,'limit':limit,'offset':offset}


def list_rocks(path,p):
    purpose,scheme = _slot(p)
    limit,offset=_page(p)
    query=p.get('query','')
    if not isinstance(query,str) or len(query)>240:
        raise ValueError('query')
    q=query.strip().casefold()
    locality=p.get('locality','')
    if not isinstance(locality,str) or len(locality)>240:
        raise ValueError('locality')
    rid=p.get('rock_type_id')
    if rid is not None:
        rid=_text(rid,'rock_type_id',120)
    und=p.get('undefined_only',False)
    if type(und) is not bool:
        raise ValueError('undefined_only')
    with _db(path) as db:
        db.create_function('cf',1,lambda s:(s or '').casefold(),deterministic=True)
        db.execute('BEGIN')
        types=[_type_row(r) for r in db.execute("""
            SELECT t.*, (SELECT COUNT(*) FROM rock_assignment_current a WHERE a.rock_type_id=t.rock_type_id
               AND a.scheme_id=t.scheme_id AND a.purpose=? AND a.status='accepted') AS sample_count
            FROM rock_type_current t WHERE scheme_id=? ORDER BY cf(name_ru),rock_type_id""",(purpose,scheme))]
        cte="""
            WITH count_analyses AS (SELECT sample_id,COUNT(*) AS analysis_count,
               SUM(domain='whole-rock') AS whole_rock_count,SUM(domain='mineral') AS mineral_count,
               SUM(domain='unknown') AS unknown_count,SUM(domain='other') AS other_count
               FROM rock_active_analysis GROUP BY sample_id),
            raw AS (SELECT sample_id,COUNT(DISTINCT CASE WHEN trim(raw_token)<>'' THEN raw_token END) AS names,
               MAX(instr(cf(raw_token),:q)>0) AS raw_match FROM rock_raw_name GROUP BY sample_id),
            scope AS (SELECT * FROM rock_assignment_current WHERE purpose=:purpose AND scheme_id=:scheme),
            registry AS (SELECT s.*, COALESCE(ctx.locality,'') AS locality, a.rock_type_id,a.revision AS accepted_revision,a.type_revision,t.name_ru,
               (SELECT COALESCE(MAX(h.revision),0) FROM rock_assignment_revision h WHERE h.sample_id=s.sample_id
                AND h.purpose=:purpose AND h.scheme_id=:scheme) AS scope_revision,
               CASE WHEN a.rock_type_id IS NOT NULL THEN 'accepted'
                    WHEN a.revision IS NOT NULL THEN 'accepted_undetermined'
                    WHEN EXISTS(SELECT 1 FROM scope h WHERE h.sample_id=s.sample_id AND h.status='hypothesis') THEN 'hypothesis_only'
                    WHEN raw.names>1 THEN 'conflicting_sources' WHEN raw.names=1 THEN 'source_only' ELSE 'no_source' END AS definition_state,
               COALESCE(raw.names,0) AS raw_name_count,COALESCE(x.analysis_count,0) AS analysis_count,
               COALESCE(x.whole_rock_count,0) AS whole_rock_count,COALESCE(x.mineral_count,0) AS mineral_count,
               COALESCE(x.unknown_count,0) AS unknown_count,COALESCE(x.other_count,0) AS other_count
               FROM sample s LEFT JOIN sample_context ctx ON ctx.sample_id=s.sample_id LEFT JOIN scope a ON a.sample_id=s.sample_id AND a.status='accepted'
               LEFT JOIN rock_type_revision t ON t.rock_type_id=a.rock_type_id AND t.revision=a.type_revision
               LEFT JOIN rock_type_current tc ON tc.rock_type_id=a.rock_type_id
               LEFT JOIN count_analyses x ON x.sample_id=s.sample_id LEFT JOIN raw ON raw.sample_id=s.sample_id
               WHERE (:rid IS NULL OR a.rock_type_id=:rid) AND (:und=0 OR a.rock_type_id IS NULL)
                 AND (:locality='' OR instr(cf(ctx.locality),:locality)>0)
                 AND (:q='' OR instr(cf(s.sample_name),:q)>0 OR instr(cf(t.name_ru),:q)>0 OR instr(cf(tc.name_ru),:q)>0
                     OR instr(cf(tc.name_en),:q)>0 OR raw.raw_match OR EXISTS (
                          SELECT 1 FROM json_each(tc.synonyms_json) j WHERE instr(cf(j.value),:q)>0)))"""
        args={'purpose':purpose,'scheme':scheme,'q':q,'locality':locality.strip().casefold(),'rid':rid,'und':und,'limit':limit,'offset':offset}
        total=db.execute(cte+' SELECT COUNT(*) FROM registry',args).fetchone()[0]
        rows=_rows(db.execute(cte+' SELECT * FROM registry ORDER BY cf(sample_name),sample_id LIMIT :limit OFFSET :offset',args))
        found_types=[t for t in types if not q or any(q in word.casefold() for word in [t['name_ru'],t['name_en'] or '',*t['synonyms']])]
        unlinked=db.execute('SELECT COUNT(*) FROM rock_active_analysis WHERE sample_id IS NULL').fetchone()[0]
        return {'scheme_id':scheme,'purpose':purpose,'types':found_types,'samples':rows,'total':total,
                'unlinked_analysis_count':unlinked,'limit':limit,'offset':offset}


def list_sources(path,p):
    """Literal provenance results; physical sample linkage may be missing."""
    limit,offset=_page(p)
    q=p.get('query','')
    if not isinstance(q,str) or len(q)>240:
        raise ValueError('query')
    sid=p.get('sample_id')
    if sid is not None:
        sid=_text(sid,'sample_id',120)
    with _db(path) as db:
        db.execute('BEGIN')
        db.create_function('cf',1,lambda s:(s or '').casefold(),deterministic=True)
        filters=" WHERE (:sid IS NULL OR sample_id=:sid) AND (:q='' OR instr(cf(raw_token),:q)>0)"
        args={'sid':sid,'q':q.strip().casefold(),'limit':limit,'offset':offset}
        total=db.execute('SELECT COUNT(*) FROM rock_raw_name'+filters,args).fetchone()[0]
        rows=[_projection(r) for r in db.execute('SELECT * FROM rock_raw_name'+filters+
            ' ORDER BY source_name,sheet_name,source_row_number,source_column_index,analysis_id LIMIT :limit OFFSET :offset',args)]
        return {'raw_names':rows,'total':total,'limit':limit,'offset':offset}


_APPROVED_COHORT_SCOPE = """
        FROM rock_active_analysis a JOIN rock_assignment_current c ON c.sample_id=a.sample_id
        WHERE c.status='accepted' AND c.purpose=:purpose AND c.scheme_id=:scheme AND c.rock_type_id=:rid AND a.domain=:domain
        """


def list_analyses(path,p):
    """Exact (uncombined) analyses, tied to the accepted type revision and explicit domain.
    Requests without a type and domain intentionally fail rather than returning all analyses.
    """
    purpose,scheme=_slot(p)
    rid=_text(p.get('rock_type_id'),'rock_type_id',120)
    domain=_choice(p.get('domain'),DOMAINS,'domain')
    limit,offset=_page(p)
    args={'purpose':purpose,'scheme':scheme,'rid':rid,'domain':domain,'limit':limit,'offset':offset}
    with _db(path) as db:
        db.execute('BEGIN')
        count=db.execute('SELECT COUNT(*),COUNT(DISTINCT a.sample_id) '+_APPROVED_COHORT_SCOPE,args).fetchone()
        rows=[_projection(r) for r in db.execute("""
            SELECT a.*, c.rock_type_id,c.type_revision,c.revision AS assignment_revision,c.scheme_id,c.scheme_version,c.purpose
            """+_APPROVED_COHORT_SCOPE+' ORDER BY a.sample_id,a.source_name,a.sheet_name,a.source_row_number,a.analysis_id LIMIT :limit OFFSET :offset',args)]
        return {'analyses':rows,'total':count[0],'sample_count':count[1],'domain':domain,'limit':limit,'offset':offset}


def registry_schema_present(db):
    """Fail closed on partial table/view upgrades, including a missing append-only/uniqueness guard."""
    import sqlite3
    table_columns = {
        'rock_type': 'rock_type_id scheme_id',
        'rock_type_revision': 'rock_type_id revision scheme_id scheme_version name_ru name_en parent_id source synonyms_json archived author basis created_at',
        'rock_assignment_revision': 'sample_id purpose scheme_id revision scheme_version rock_type_id type_revision status confidence author basis evidence_json replaces_revision created_at',
        'analysis_domain_revision': 'analysis_id revision domain author basis created_at',
    }
    view_columns = {
        'rock_type_current': table_columns['rock_type_revision'],
        'rock_assignment_current': table_columns['rock_assignment_revision'],
        'analysis_domain_current': table_columns['analysis_domain_revision'],
        'rock_active_analysis': 'sample_id analysis_id import_batch_id source_id sheet_name block_id source_row_number association_status sample_association_json analytical_method_json domain domain_revision source_name',
        'rock_raw_name': 'sample_id analysis_id import_batch_id source_id source_name sheet_name block_id sample_association_json analysis_source_metadata_id source_header source_cell source_row_number source_column_index raw_token',
    }
    triggers = {'rock_accept_guard':'rock_assignment_revision'}
    for t in ('rock_type_revision','rock_assignment_revision','analysis_domain_revision'):
        for op in ('update','delete'):
            triggers[t+'_no_'+op] = t
    needed = {**{t:('table',t) for t in table_columns},**{v:('view',v) for v in view_columns},
              **{name:('trigger',tab) for name,tab in triggers.items()}}
    objects = {row[0]:(row[1],row[2]) for row in db.execute(
        'SELECT name,type,tbl_name FROM sqlite_master WHERE name IN ('+','.join('?'*len(needed))+')',tuple(needed))}
    if objects != needed:
        return False
    try:
        # Preparing explicit field lists resolves invalid views as well as missing columns.
        # Avoid quoted column names: SQLite would interpret an unknown "field" as a literal.
        for table,cols in {**table_columns,**view_columns}.items():
            db.execute(f'SELECT {",".join(cols.split())} FROM {table} LIMIT 0')
    except sqlite3.DatabaseError:
        return False
    return True

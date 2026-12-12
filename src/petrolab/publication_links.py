"""Reviewed supplementary publication sources for immutable analyses."""

from contextlib import closing
from hashlib import sha256
import json
import re

from .desktop_workflow import analysis_identities
from .import_apply import _id, _now, open_project
from .import_preview import ImportCommandError
from .plot_data import _selection
from .project_navigation import _DOI_PREFIX, _publication_link


def _description(data):
    keys = ('authors', 'year', 'title', 'journal', 'doi', 'url')
    if not isinstance(data, dict) or data.keys() - set(keys) or any(
            not isinstance(value, str) or len(value) > 2000 for value in data.values()):
        raise ValueError('publication')
    item = {key: data.get(key, '').strip() for key in keys}
    item['doi'] = re.sub(_DOI_PREFIX, '', item['doi'], flags=re.I).casefold()
    if item['doi'] and not _publication_link('DOI', item['doi']):
        raise ImportCommandError('INVALID_DOI', 'Проверьте DOI публикации.')
    if item['url'] and (not _publication_link('Publication URL', item['url']) or '\\' in item['url']):
        raise ImportCommandError('INVALID_URL', 'Укажите ссылку HTTP или HTTPS без учётных данных.')
    if item['year'] and not re.fullmatch('[0-9]{4}', item['year']):
        raise ImportCommandError('INVALID_YEAR', 'Укажите год четырьмя цифрами.')
    if not any(item[key] for key in ('authors', 'title', 'doi', 'url', 'journal')):
        raise ImportCommandError('EMPTY_PUBLICATION', 'Укажите библиографическое описание, DOI или ссылку.')
    return item


def catalog(database_path, query=''):
    if not isinstance(query, str):
        raise ValueError('query')
    term = re.sub(_DOI_PREFIX, '', query.strip(), flags=re.I).casefold()
    with closing(open_project(database_path)) as db:
        records = db.execute('SELECT * FROM publication_source ORDER BY created_at DESC')
        return [dict(source_id=row['source_id'], **description) for row in records
                if term in ' '.join((description := json.loads(row['description_json'])).values()).casefold()]


def _members(db, ids, source_id):
    _, encoded = _selection(ids)
    if not encoded:
        raise ValueError('analysis_ids')
    rows = db.execute("""SELECT a.analysis_id, a.identity_json, a.sheet_name, a.block_id, b.recipe_revision_id,
                 s.display_name, s.source_id, coalesce(p.sample_name, json_extract(e.sample_association_json,
                 '$.reported.value'), '') AS sample, coalesce(l.linked,0) linked, coalesce(l.revision,0) revision
            FROM json_each(?) j JOIN analysis a ON a.analysis_id=j.value
            JOIN import_batch b ON a.import_batch_id=b.import_batch_id
            JOIN source_file s ON s.source_id=a.source_id
            LEFT JOIN import_batch_retraction x ON x.import_batch_id=b.import_batch_id
            LEFT JOIN analysis_import_semantics e ON e.analysis_id=a.analysis_id
            LEFT JOIN sample p ON p.sample_id=json_extract(e.sample_association_json,'$.sample_id')
            LEFT JOIN analysis_publication l ON l.analysis_id=a.analysis_id AND l.source_id=?
            WHERE b.status='applied' AND x.import_batch_id IS NULL ORDER BY j.key""", (encoded, source_id)).fetchall()
    if len(rows) != len(ids):
        raise ImportCommandError('PUBLICATION_SELECTION_CHANGED', 'Часть анализов недоступна. Проверьте набор заново.')
    return [{'analysis_id': row['analysis_id'], 'identity': fields.get('Analysis') or fields.get('Point') or row['analysis_id'],
             'sample': row['sample'] or fields.get('Sample'), 'source_name': row['display_name'],
             'primary_source_id': row['source_id'], 'linked': bool(row['linked']), 'revision': row['revision']}
            for row, fields in analysis_identities(db, rows)]


def _write(db, source_id, members, linked, actor, undo_of=None):
    if not isinstance(actor, str) or not 1 <= len(actor.strip()) <= 120:
        raise ValueError('actor')
    ids = [row['analysis_id'] for row in members]
    action = 'link_publication' if linked else 'unlink_publication'
    entry = {'id': _id(), 'project_id': db.execute('SELECT project_id FROM project_identity').fetchone()[0],
             'actor': actor.strip(), 'created_at': _now(), 'category': 'domain', 'state': 'applied',
             'action': action, 'parameters': {'source_id': source_id, 'analysis_ids': ids, 'undo_of': undo_of},
             'scope': [{'entity_type': 'analysis', 'entity_id': row['analysis_id'],
                        'expected_revision': row['revision'], 'result_revision': row['revision'] + 1} for row in members],
             'reversible': not undo_of, 'inverse_action': None if undo_of else {
                 'action': 'unlink_publication' if linked else 'link_publication',
                 'parameters': {'source_id': source_id, 'analysis_ids': ids}}}
    db.execute('INSERT INTO operation_journal (id,entry_json) VALUES (?,?)', (entry['id'], json.dumps(entry)))
    db.executemany("""INSERT INTO analysis_publication (analysis_id,source_id,linked,revision,operation_id)
        VALUES (?,?,?,1,?) ON CONFLICT(analysis_id,source_id) DO UPDATE SET linked=excluded.linked,
        revision=revision+1, operation_id=excluded.operation_id""", [(aid, source_id, linked, entry['id']) for aid in ids])
    return entry


def review_links(database_path, params, *, commit=False):
    source_id = params.get('source_id')
    linked = params.get('linked')
    if type(linked) is not bool or (not linked and not source_id):
        raise ValueError('linked')
    with closing(open_project(database_path)) as db, db:
        db.execute('BEGIN IMMEDIATE' if commit else 'BEGIN')
        conflict = None
        if source_id:
            row = db.execute('SELECT * FROM publication_source WHERE source_id=?', (source_id,)).fetchone()
            if not row:
                raise ImportCommandError('PUBLICATION_NOT_FOUND', 'Выберите публикацию заново.')
            description = json.loads(row['description_json'])
        else:
            description = _description(params.get('description'))
            row = db.execute('SELECT * FROM publication_source WHERE doi=?', (description['doi'],)).fetchone()
            if row:
                source_id = row['source_id']
                saved = json.loads(row['description_json'])
                if any(value and value != saved[key] for key, value in description.items()):
                    conflict = description
                description = saved
        members = _members(db, params.get('analysis_ids'), source_id)
        changed = [m for m in members if m['linked'] != linked]
        report = {'source_id': source_id, 'description': description, 'conflict': conflict,
                  'members': members, 'linked': linked, 'change_count': len(changed)}
        fingerprint = sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
        if not commit:
            return {**report, 'fingerprint': fingerprint}
        if conflict or not changed or fingerprint != params.get('fingerprint'):
            raise ImportCommandError('PUBLICATION_REVIEW_REQUIRED', 'Проверьте публикацию и набор анализов заново.')
        if not source_id:
            source_id = _id()
            db.execute('INSERT INTO publication_source VALUES (?,?,?,?)',
                       (source_id, description['doi'] or None, json.dumps(description, ensure_ascii=False), _now()))
        return _write(db, source_id, changed, linked, params.get('actor'))


def undo_publication(database_path, operation_id, actor):
    with closing(open_project(database_path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        entry = json.loads(db.execute('SELECT entry_json FROM operation_journal WHERE id=?', (operation_id,)).fetchone()[0])
        params = entry['parameters']
        members = _members(db, params['analysis_ids'], params['source_id'])
        if entry['state'] != 'applied' or not entry['reversible'] or any(
                row['revision'] != scope['result_revision'] for row, scope in zip(members, entry['scope'], strict=True)):
            raise ImportCommandError('PUBLICATION_UNDO_CONFLICT', 'Связи изменились. Отмена недоступна.')
        entry['state'] = 'undone'
        db.execute('UPDATE operation_journal SET entry_json=? WHERE id=?', (json.dumps(entry), operation_id))
        return _write(db, params['source_id'], members, entry['action'] == 'unlink_publication', actor, operation_id)

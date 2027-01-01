"""ADR-0014 review sessions, fingerprint-bound drafts and atomic import commit."""
from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
from typing import Any
from uuid import uuid4
from contextlib import closing
from tempfile import NamedTemporaryFile

from .clean_table import classify_clean_table
from .desktop_workflow import (suggest_import_recipe, bulk_unit_scopes_for_inspection, bulk_ignore_scopes_for_inspection,
                               apply_bulk_unit_scope, apply_bulk_ignore_scope)
from .formula_service import check_import_formula_acceptance, persist_import_formulae, review_import_formula
from .import_apply import (apply_import_batch, open_project, workspace_commit_exists, open_import_recipe_revision,
                           _require_duplicate_review, _require_non_empty_plan)
from .import_preview import (ImportCommandError, inspect_source, create_import_plan, validate_recipe,
                             preview_inspection_window, semantic_fingerprint, clipboard_measurement_fingerprint)
from .manual_mapping import revise_import_mappings, revise_import_sections, review_duplicate_candidates
from .semantic_import import apply_semantic_decision, block_sample_heading, SEMANTIC_ACTIONS
from .analyte_dictionary import CANONICAL, confirmed_alias


DRAFT_VERSION = 1
# Bound the transient cache by both entries and physical cells, not just files.
MAX_INSPECTION_CACHE_ENTRIES = 4
MAX_INSPECTION_CACHE_CELLS = 250_000
MAX_INSPECTION_CACHE_CHARS = 8_000_000
# Review plans hold substantially more data than the parsed source.
MAX_REVIEW_CACHE_ENTRIES = 2
MAX_REVIEW_CACHE_RECORDS = 10_000
MAX_REVIEW_CACHE_MEASUREMENTS = 150_000


def now():
    return datetime.now(UTC).isoformat().replace('+00:00', 'Z')


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def empty_plan():
    return {'planned_records': [], 'warnings': [], 'issues': [], 'summary': {
        'planned_analysis_count': 0, 'planned_measurement_count': 0,
        'enabled_block_count': 0, 'duplicate_candidate_groups': 0}}


class ImportWorkspaceStore:
    def __init__(self):
        self.sessions: dict[str, dict[str, Any]] = {}
        self._inspection_cache = OrderedDict()
        self._review_plan_cache = OrderedDict()

    def _source(self, session, source_id):
        source = next((s for s in session['sources'] if s['source_id'] == source_id), None)
        if source is None:
            raise ImportCommandError('WORKSPACE_SOURCE_NOT_FOUND', 'Источник не найден в этой очереди.')
        return source

    def _check(self, source, *, inspected=None):
        path = Path(source['staged_path'])
        expected = source['sha256']
        key = (str(path.resolve()), expected)
        cached = self._inspection_cache.get(key)

        def verify():
            try:
                with path.open('rb') as stream:
                    observed = hashlib.file_digest(stream, 'sha256').hexdigest()
            except OSError as error:
                raise ImportCommandError('SOURCE_UNREADABLE', 'Не удалось прочитать исходный файл.', {'path': str(path)}) from error
            if observed != expected:
                self._inspection_cache.pop(key, None)
                raise ImportCommandError('SOURCE_FINGERPRINT_MISMATCH', 'Файл изменился после добавления. Добавьте его заново.', {'source_id': source['source_id']})

        # The staged bytes are checked even on a warm hit. File size/mtime
        # cannot substitute for the source fingerprint.
        if cached is not None:
            verify()
            self._inspection_cache.move_to_end(key)
            return cached[0]
        inspection = inspected if inspected is not None else inspect_source(path)
        if inspection.fingerprint != expected:
            raise ImportCommandError('SOURCE_FINGERPRINT_MISMATCH', 'Файл изменился после добавления. Добавьте его заново.', {'source_id': source['source_id']})
        # Detect a source change during parsing before caching the snapshot.
        verify()
        cells = sum(max(1, len(row)) for sheet in inspection.sheets for row in sheet.rows)
        chars = sum(len(value) for sheet in inspection.sheets for row in sheet.rows for value in row if value is not None)
        if cells <= MAX_INSPECTION_CACHE_CELLS and chars <= MAX_INSPECTION_CACHE_CHARS:
            while self._inspection_cache and (
                len(self._inspection_cache) >= MAX_INSPECTION_CACHE_ENTRIES
                or sum(item[1] for item in self._inspection_cache.values()) + cells > MAX_INSPECTION_CACHE_CELLS
                or sum(item[2] for item in self._inspection_cache.values()) + chars > MAX_INSPECTION_CACHE_CHARS
            ):
                self._inspection_cache.popitem(last=False)
            self._inspection_cache[key] = (inspection, cells, chars)
        return inspection

    def _add(self, session, descriptors):
        if not isinstance(descriptors, list) or not descriptors:
            raise ValueError('sources')
        for descriptor in descriptors:
            path = descriptor.get('staged_path') if isinstance(descriptor, dict) else None
            if not isinstance(path, str) or not path:
                raise ValueError('staged_path')
            if any(Path(s['staged_path']).resolve() == Path(path).resolve() for s in session['sources']):
                raise ImportCommandError('WORKSPACE_SOURCE_EXISTS', 'Этот файл уже есть в очереди.')
            inspection = inspect_source(path)
            clean_plans = []
            classification = classify_clean_table(inspection, on_clean_plan=lambda recipe, plan: clean_plans.append((digest(recipe), plan)))
            suggestion = ({'recipe': classification['recipe'], 'warnings': []}
                          if classification['mode'] == 'clean_table_fast' else suggest_import_recipe(path))
            aliases = session.get('project_aliases', {})
            if aliases:
                from .import_recognition import mapping_for_header
                suggestion['recipe']['global_decisions']['project_aliases'] = deepcopy(aliases)
                for section in suggestion['recipe']['sections']:
                    for index, field in enumerate(section['mappings']):
                        if field.get('review_decision') != 'unresolved' or not field.get('source_header'):
                            continue
                        axis = field.get('source_axis', 'column')
                        revised, _ = mapping_for_header(field.get('source_column_index', field.get('source_row_index')), field['source_header'], source_axis=axis, project_aliases=aliases, context_unit=(section.get('unit_context') or {}).get('unit'))
                        section['mappings'][index] = revised
                suggestion['recipe']['semantic_fingerprint'] = semantic_fingerprint(suggestion['recipe'])
            source = {
                'source_id': str(uuid4()), 'original_display_path': descriptor.get('original_display_path') or path,
                'staged_path': path, 'sha256': inspection.fingerprint,
                'size_bytes': Path(path).stat().st_size,
                'modified_at': datetime.fromtimestamp(Path(path).stat().st_mtime, UTC).isoformat(),
                'source_kind': inspection.source_format, 'adapter_version': 'tabular-review-v1',
                'inspection_status': 'inspected', 'included': True, 'exclusion_reason': None,
                'recipe': suggestion['recipe'], 'classification': classification,
                'inspection': inspection.projection(), 'decisions': [],
                'active_block_id': suggestion['recipe']['sections'][0]['block_id'],
            }
            # Verify the bytes again before seeding either bounded cache.
            # Aliases may have changed the recipe since classification.
            self._check(source, inspected=inspection)
            if clean_plans and clean_plans[0][0] == digest(source['recipe']):
                self._remember_review_plan(source, inspection, clean_plans[0][1])
            session['sources'].append(source)
            session['active_source_id'] = source['source_id']

    def _draft_path(self, database_path):
        return Path(str(Path(database_path).resolve()) + '.import-draft.json')

    def _save_draft(self, session):
        if not session['database_path']:
            return
        destination = self._draft_path(session['database_path'])
        draft = {**session, 'schema_version': DRAFT_VERSION, 'sources': [
            {key: value for key, value in source.items() if key not in {'inspection', 'classification'}}
            for source in session['sources']
        ]}
        temporary = None
        try:
            with NamedTemporaryFile(mode='w', encoding='utf-8', dir=destination.parent, delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(draft, stream, ensure_ascii=False, separators=(',', ':'))
            temporary.replace(destination)
        except OSError as error:
            raise ImportCommandError('WORKSPACE_DRAFT_WRITE_FAILED', 'Не удалось сохранить черновик импорта.') from error
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _remove_draft(self, session):
        if session['database_path']:
            self._draft_path(session['database_path']).unlink(missing_ok=True)

    def _restore(self, database_path):
        destination = self._draft_path(database_path)
        if not destination.is_file():
            return {'workspace': None}
        try:
            session = json.loads(destination.read_text(encoding='utf-8'))
            if session.pop('schema_version') != DRAFT_VERSION or session['database_path'] != database_path:
                raise ValueError('draft schema or project path')
            with closing(open_project(database_path)) as connection:
                if workspace_commit_exists(connection, session['workspace_id']):
                    return {'workspace': None}
            for source in session['sources']:
                inspection = self._check(source)
                validate_recipe(inspection, source['recipe'])
                source['inspection'] = inspection.projection()
                source['classification'] = classify_clean_table(inspection)
            restored = self._project(session)
        except ImportCommandError as error:
            raise ImportCommandError('WORKSPACE_DRAFT_INCOMPATIBLE',
                                     'Черновик не восстановлен. Проверьте исходные файлы или начните новый импорт.',
                                     {'cause': error.code}) from error
        except (AttributeError, KeyError, OSError, StopIteration, TypeError, ValueError) as error:
            raise ImportCommandError('WORKSPACE_DRAFT_INCOMPATIBLE',
                                     'Черновик повреждён или создан несовместимой версией. Начните новый импорт.') from error
        self.sessions[session['workspace_id']] = session
        return {'workspace': restored}

    def command(self, operation, params):
        known_active_plan = None
        if operation == 'restore':
            database_path = params.get('project_database_path')
            if not isinstance(database_path, str) or not database_path:
                raise ValueError('project_database_path')
            return self._restore(str(Path(database_path).resolve()))
        if operation == 'create':
            timestamp = now()
            session = {'workspace_id': str(uuid4()), 'draft_revision': 0,
                       'created_at': timestamp, 'updated_at': timestamp, 'sources': [], 'active_source_id': None}
            database_path = params.get('project_database_path')
            session['database_path'] = str(Path(database_path).resolve()) if database_path else None
            session['project_aliases'] = {}
            if session['database_path']:
                with closing(open_project(session['database_path'])) as connection:
                    session['project_aliases'] = {row['normalized_header']: json.loads(row['alias_json']) for row in connection.execute('SELECT * FROM project_analyte_alias')}
            self._add(session, params.get('sources'))
        else:
            stored = self.sessions.get(params.get('workspace_id'))
            if stored is None:
                raise ImportCommandError('WORKSPACE_NOT_FOUND', 'Очередь недоступна. Создайте новый импорт.')
            session = deepcopy(stored)
            if operation not in {'get', 'preview_window'}:
                expected = params.get('expected_revision')
                if type(expected) is not int or expected != session['draft_revision']:
                    raise ImportCommandError('STALE_WORKSPACE_REVISION', 'Очередь уже изменилась. Обновите состояние перед повтором.',
                                             {'expected_revision': expected, 'current_revision': session['draft_revision']})
            if operation == 'discard':
                self._remove_draft(session)
                del self.sessions[session['workspace_id']]
                self._clear_review_plans(session)
                return {'workspace_id': session['workspace_id'], 'status': 'discarded',
                        'staged_paths': [s['staged_path'] for s in session['sources']]}
            if operation == 'commit':
                return self._commit(session)
            if operation in {'list_recipes', 'preview_recipe'}:
                source = self._source(session, params.get('source_id'))
                if operation == 'list_recipes':
                    with closing(open_project(session['database_path'])) as db:
                        return [dict(row) for row in db.execute("""
                            SELECT r.recipe_revision_id, r.created_at, s.display_name,
                                   row_number() OVER (PARTITION BY r.source_id ORDER BY r.rowid) AS revision
                            FROM import_recipe_revision r JOIN source_file s USING (source_id)
                            ORDER BY r.created_at DESC, r.rowid DESC""")]
                return self._preview_recipe(session, source, params)
            if operation == 'preview_sample_groups':
                source = self._source(session, params.get('source_id'))
                preview, _ = self._sample_groups(session, source, params)
                return preview
            if operation == 'preview_formula':
                source = self._source(session, params.get('source_id'))
                if 'preview_ids' in params:
                    preview, _ = self._formula_batch(source, params, session['draft_revision'])
                    return preview
                record = self._formula_record(source, params.get('preview_id'))
                return review_import_formula(record, params.get('method_id'))
            if operation == 'preview_window':
                source = self._source(session, params.get('source_id'))
                inspection = self._check(source)
                if params.get('semantic_extension'):
                    return apply_semantic_decision(source['staged_path'], source['recipe'], params['semantic_extension'], preview=True)
                result = preview_inspection_window(
                    inspection, params['sheet_name'], params.get('start_row', 1),
                    params.get('row_count', 30), params.get('start_column', 0), params.get('column_count', 24),
                )
                return {**deepcopy(result), 'source_path': source['staged_path']}
            if operation == 'add_sources':
                self._add(session, params.get('sources'))
            elif operation in {'apply_decision', 'apply_bulk_decision'}:
                source = self._source(session, params.get('source_id'))
                decision = params.get('decision')
                if not isinstance(decision, dict):
                    raise ValueError('decision')
                kind = decision.get('kind')
                if kind != 'activate':
                    self._check(source)
                if operation == 'apply_bulk_decision':
                    prefix = f"{session['draft_revision']}:{source['source_id']}:"
                    scope_id = decision.get('bulk_scope_id', '')
                    if not scope_id.startswith(prefix):
                        raise ImportCommandError('STALE_BULK_SCOPE', 'Группа решений устарела. Выберите текущую группу.')
                    scope_id = scope_id[len(prefix):]
                    if kind == 'unit':
                        revised = apply_bulk_unit_scope(source['staged_path'], source['recipe'], scope_id, decision['unit'])
                    elif kind == 'ignore':
                        revised = apply_bulk_ignore_scope(source['staged_path'], source['recipe'], scope_id)
                    else:
                        raise ValueError('decision.kind')
                    source['recipe'] = revised['recipe']
                elif kind == 'reuse_recipe':
                    preview = self._preview_recipe(session, source, decision)
                    if not preview['recipe'] or decision.get('confirmation_fingerprint') != preview['confirmation_fingerprint']:
                        raise ImportCommandError('RECIPE_REVIEW_REQUIRED', 'Проверьте совместимость рецепта заново.')
                    source['recipe'] = preview['recipe']
                    source['active_block_id'] = source['recipe']['sections'][0]['block_id']
                    session.pop('duplicate_review', None)
                elif kind == 'activate':
                    block_id = decision.get('block_id') or source['active_block_id']
                    if not any(s['block_id'] == block_id for s in source['recipe']['sections']):
                        raise ValueError('block_id')
                    session['active_source_id'] = source['source_id']
                    source['active_block_id'] = block_id
                    candidate = params.get('known_active_plan')
                    if isinstance(candidate, dict) and candidate.get('source_id') == source['source_id']:
                        known_active_plan = candidate
                elif kind in {'mappings', 'sections'}:
                    fn = revise_import_mappings if kind == 'mappings' else revise_import_sections
                    source['recipe'] = fn(source['staged_path'], source['recipe'], decision['decisions'])['recipe']
                    if kind == 'sections':
                        for item in decision['decisions']:
                            if item.get('enabled') is False:
                                section = next(s for s in source['recipe']['sections'] if s['block_id'] == item['block_id'])
                                section['exclusion_reason'] = item.get('exclusion_reason') or 'Исключено пользователем'
                        source['recipe']['semantic_fingerprint'] = semantic_fingerprint(source['recipe'])
                elif kind == 'clipboard_measurement_review':
                    if source['source_kind'] != 'clipboard_tsv' or decision.get('confirmed') is not True:
                        raise ValueError('clipboard_measurement_review')
                    self._check(source)
                    fingerprint = clipboard_measurement_fingerprint(source['recipe'])
                    if decision.get('confirmation_fingerprint') != fingerprint:
                        raise ImportCommandError('CLIPBOARD_MEASUREMENT_REVIEW_REQUIRED', 'Поля изменились. Проверьте копию повторно.')
                    source['recipe']['global_decisions']['clipboard_measurement_review'] = {
                        'confirmed': True, 'confirmation_fingerprint': fingerprint, 'decided_at': now()}
                    source['recipe']['semantic_fingerprint'] = semantic_fingerprint(source['recipe'])
                elif kind == 'analysis_domain':
                    from .import_domains import apply_block_decision
                    plan = self._review_plan(source, self._check(source))
                    apply_block_decision(source['recipe'], plan, decision)
                    source['recipe']['semantic_fingerprint'] = semantic_fingerprint(source['recipe'])
                elif kind == 'verify_minerals':
                    review = self._review(source)
                    if any(i.get('blocking') for i in review['issues']):
                        raise ImportCommandError('STRUCTURE_REVIEW_REQUIRED', 'Сначала завершите обязательные решения по структуре.')
                    source['recipe']['global_decisions']['mineral_verification_enabled'] = True
                    source['recipe']['semantic_fingerprint'] = semantic_fingerprint(source['recipe'])
                elif kind == 'accept_formula':
                    record = self._formula_record(source, decision.get('preview_id'))
                    acceptance = {key: decision.get(key) for key in ('method_id', 'confirmation_fingerprint')}
                    reviewed = check_import_formula_acceptance(record, acceptance)
                    source.setdefault('formula_acceptances', {})[record['preview_id']] = self._formula_acceptance(record, reviewed)
                elif kind == 'accept_formula_batch':
                    preview, accepted = self._formula_batch(source, decision, session['draft_revision'])
                    if not accepted or decision.get('confirmation_fingerprint') != preview['confirmation_fingerprint']:
                        raise ImportCommandError('FORMULA_REVIEW_STALE', 'Повторите проверку выделенных анализов.')
                    source.setdefault('formula_acceptances', {}).update(accepted)
                elif kind == 'clear_formula':
                    preview_id = decision.get('preview_id')
                    if not isinstance(preview_id, str) or preview_id not in source.get('formula_acceptances', {}):
                        raise ValueError('preview_id')
                    del source['formula_acceptances'][preview_id]
                elif kind == 'accept_mineral':
                    from .mineral_verification import acceptance_scopes
                    review = self._review(source)
                    if any(i.get('blocking') for i in review['issues']):
                        raise ImportCommandError('STRUCTURE_REVIEW_REQUIRED', 'Структура изменилась. Сначала устраните обязательные вопросы.')
                    if decision.get('scope_id'):
                        scope = next((s for s in acceptance_scopes(review['plan'], source['recipe']) if s['scope_id'] == decision['scope_id']), None)
                        if scope is None:
                            raise ImportCommandError('STALE_BULK_SCOPE', 'Группа минералов устарела.')
                        ids = scope['preview_ids']
                    else:
                        ids = [decision.get('preview_id')]
                    records = [r for r in review['plan']['planned_records'] if r['preview_id'] in ids]
                    if len(records) != len(ids):
                        raise ValueError('preview_id')
                    accepted = source['recipe']['global_decisions'].setdefault('mineral_acceptances', {})
                    for record in records:
                        verification = record.get('mineral_verification')
                        if not verification or not verification['prediction'] or verification['confidence'] not in {'high', 'medium'}:
                            raise ImportCommandError('MINERAL_UNRESOLVED', 'Нет однозначного предложения для принятия.')
                        if decision.get('input_fingerprint') and decision['input_fingerprint'] != verification['input_fingerprint']:
                            raise ImportCommandError('STALE_MINERAL_INPUT', 'Состав изменился после проверки.')
                        accepted[record['preview_id']] = {'target': verification['prediction'], 'origin': 'user_accepted',
                            'decided_at': now(), 'input_fingerprint': verification['input_fingerprint'], 'ruleset_version': verification['ruleset_version']}
                    source['recipe']['semantic_fingerprint'] = semantic_fingerprint(source['recipe'])
                elif kind == 'semantic':
                    source['recipe'] = apply_semantic_decision(source['staged_path'], source['recipe'], decision)
                    if decision.get('role') == 'component' and decision.get('remember_alias') is True:
                        section = next(s for s in source['recipe']['sections'] if s['block_id'] == decision['block_id'])
                        bounds = decision['range']
                        field = next(f for f in section['mappings'] if (f.get('source_column_index') == bounds['start_column'] if section.get('orientation') != 'columns_are_analyses' else f.get('source_row_index') == bounds['start_row'] - 1))
                        key, alias = confirmed_alias(field['source_header'], field['canonical_field'])
                        self._remember_alias(session, source, key, alias)
                elif kind == 'alias':
                    if decision.get('confirmed') is not True:
                        raise ValueError('confirmed')
                    key, alias = confirmed_alias(decision['raw_header'], decision['canonical_field'])
                    self._remember_alias(session, source, key, alias)
                elif kind == 'duplicates':
                    source['recipe'] = review_duplicate_candidates(source['staged_path'], source['recipe'], 'keep_all')['recipe']
                elif kind == 'workspace_duplicates':
                    comparison = self._project(session)['duplicate_comparison']
                    if not comparison or decision.get('fingerprint') != comparison['fingerprint']:
                        raise ImportCommandError('STALE_DUPLICATE_REVIEW', 'Состав совпадений изменился. Проверьте его снова.')
                    session['duplicate_review'] = {'fingerprint': comparison['fingerprint'], 'decided_at': now()}
                elif kind == 'sample_assignment':
                    self._assign_sample(session, source, decision)
                elif kind == 'sample_groups':
                    preview, groups = self._sample_groups(session, source, decision)
                    if preview['confirmation_fingerprint'] != decision.get('confirmation_fingerprint'):
                        raise ImportCommandError('STALE_SAMPLE_ASSIGNMENT', 'Группы изменились. Проверьте выделение снова.')
                    if not groups or preview['conflicts']:
                        raise ImportCommandError('SAMPLE_GROUPS_UNAVAILABLE', 'Устраните совпадения имён и проверьте группы снова.')
                    assignments = source['recipe']['global_decisions'].setdefault('sample_assignments', {})
                    for name, entries in groups.items():
                        assignment = {'sample_id': str(uuid4()), 'sample_name': name, 'mode': 'new', 'decided_at': now()}
                        for preview_id, evidence in entries:
                            assignments[preview_id] = {**assignment, 'grouping_evidence': evidence}
                    source['recipe']['semantic_fingerprint'] = semantic_fingerprint(source['recipe'])
                elif kind == 'source_inclusion':
                    if type(decision.get('included')) is not bool:
                        raise ValueError('included')
                    reason = decision.get('reason')
                    if not decision['included'] and (not isinstance(reason, str) or not reason.strip()):
                        raise ValueError('reason')
                    source['included'] = decision['included']
                    source['exclusion_reason'] = None if decision['included'] else reason.strip()
                else:
                    raise ValueError('decision.kind')
                if kind != 'activate':
                    source['decisions'].append({'decision': deepcopy(decision), 'decided_at': now()})
            elif operation == 'replan':
                self._clear_review_plans(session)
            elif operation != 'get':
                raise ImportCommandError('WORKSPACE_COMMAND_UNAVAILABLE', 'Эта операция очереди пока недоступна.')
            if operation != 'get':
                session['draft_revision'] += 1
                session['updated_at'] = now()
        result = self._project(session, known_active_plan=known_active_plan)
        if operation != 'get':
            self._save_draft(session)
            self.sessions[session['workspace_id']] = session
        return result

    def _preview_recipe(self, session, source, params):
        self._check(source)
        if source.get('formula_acceptances') or any(source['recipe']['global_decisions'].get(field)
                for field in ('sample_assignments', 'mineral_acceptances', 'semantic_annotations', 'project_aliases')):
            raise ImportCommandError('RECIPE_DECISIONS_EXIST', 'В черновике уже есть привязки или принятые решения. Сохраните их перед заменой рецепта.')
        revision = params.get('recipe_revision_id')
        if not isinstance(revision, str) or not session['database_path']:
            raise ValueError('recipe_revision_id')
        preview = open_import_recipe_revision(session['database_path'], revision, source['staged_path'])
        return {**preview, 'confirmation_fingerprint': digest([session['draft_revision'], source['source_id'],
                source['sha256'], preview])}

    def _pending_samples(self, session):
        return {
            assignment['sample_id']: assignment['sample_name']
            for source in session['sources']
            for assignment in source['recipe']['global_decisions'].get('sample_assignments', {}).values()
            if assignment['mode'] == 'new'
        }

    def _sample_groups(self, session, source, params):
        if not session['database_path'] or not source['included']:
            raise ImportCommandError('SAMPLE_GROUPS_UNAVAILABLE', 'Выберите проект и включите файл в импорт.')
        selected = params.get('preview_ids')
        field = params.get('field_index')
        group_by = params.get('group_by', 'field')
        if (not isinstance(selected, list) or not 1 <= len(selected) <= 2000
                or not all(isinstance(item, str) for item in selected) or len(set(selected)) != len(selected)
                or group_by not in ('field', 'heading')
                or (group_by == 'field' and (type(field) is not int or field < 0))):
            raise ValueError('preview_ids or field_index')
        block = next((section for section in source['recipe']['sections']
                      if section['block_id'] == params.get('block_id') and section.get('enabled', True)), None)
        if block is None:
            raise ImportCommandError('STALE_SAMPLE_ASSIGNMENT', 'Блок изменился. Выберите анализы снова.')
        transposed = block.get('orientation') == 'columns_are_analyses'
        field_key = 'source_row_index' if transposed else 'source_column_index'
        if group_by == 'field' and not any(mapping.get(field_key) == field for mapping in block['mappings']):
            raise ImportCommandError('STALE_SAMPLE_ASSIGNMENT', 'Выбранное поле больше недоступно.')
        inspection = self._check(source)
        plan = self._review_plan(source, inspection)
        selection = set(selected)
        records = [record for record in plan['planned_records']
                   if record['block_id'] == block['block_id'] and record['preview_id'] in selection]
        if {record['preview_id'] for record in records} != selection:
            raise ImportCommandError('STALE_SAMPLE_ASSIGNMENT', 'Выделение изменилось. Выберите анализы снова.')
        sheet = next(sheet for sheet in inspection.sheets if sheet.name == block['sheet_name'])
        heading = block_sample_heading(sheet, block, source['recipe'], inspection.fingerprint) if group_by == 'heading' else None
        groups = {}
        missing = 0
        already_assigned = 0
        reported = 0
        for record in records:
            if record['sample_association']['sample_id'] is not None:
                already_assigned += 1
                continue
            if group_by == 'heading':
                if record['sample_association']['reported']:
                    reported += 1
                    continue
                if not heading:
                    missing += 1
                    continue
                row, column = heading['row'] - 1, heading['column']
                raw_value, name = heading['raw_token'], heading['value'].strip()
            else:
                row, column = (field, record['source_column_number'] - 1) if transposed else (record['row_number'] - 1, field)
                values = sheet.rows[row]
                raw_value = values[column] if column < len(values) else None
                if not raw_value or not raw_value.strip():
                    missing += 1
                    continue
                name = raw_value.strip()
            if len(name) > 200:
                raise ImportCommandError('SAMPLE_NAME_TOO_LONG', 'Значение поля длиннее 200 символов. Выберите другое поле.')
            evidence = {'source_sha256': inspection.fingerprint, 'sheet_name': sheet.name,
                        'block_id': block['block_id'], 'row_number': row + 1,
                        'source_column_index': column, 'raw_value': raw_value}
            if group_by == 'heading':
                evidence['group_by'] = group_by
            groups.setdefault(name, []).append((record['preview_id'], evidence))
        existing_names = set(self._pending_samples(session).values())
        with closing(open_project(session['database_path'])) as connection:
            existing_names.update(row['sample_name'] for row in connection.execute('SELECT sample_name FROM sample'))
        conflicts = [name for name in groups if name in existing_names]
        preview = {'groups': [{'name': name, 'count': len(entries)} for name, entries in groups.items()],
                   'conflicts': conflicts, 'missing': missing, 'already_assigned': already_assigned}
        if group_by == 'heading':
            preview.update(heading=heading, reported=reported)
        preview['confirmation_fingerprint'] = digest({
            'workspace_id': session['workspace_id'], 'revision': session['draft_revision'],
            'source_id': source['source_id'], 'block_id': block['block_id'], 'field': field, 'group_by': group_by,
            'groups': groups, 'preview': preview,
        })
        return preview, groups

    def _assign_sample(self, session, source, decision):
        database_path = session['database_path']
        if not database_path:
            raise ImportCommandError('PROJECT_REQUIRED', 'Выберите проект перед назначением образца.')
        candidates = {record['preview_id'] for record in self._review(source)['plan']['planned_records']}
        selected = decision.get('preview_ids')
        if not isinstance(selected, list) or not selected or not all(isinstance(item, str) for item in selected):
            raise ValueError('preview_ids')
        if not set(selected) <= candidates:
            raise ImportCommandError('STALE_SAMPLE_ASSIGNMENT', 'Выделение изменилось. Выберите анализы снова.')
        mode = decision.get('mode')
        assignments = source['recipe']['global_decisions'].setdefault('sample_assignments', {})
        if mode == 'clear':
            for preview_id in selected:
                assignments.pop(preview_id, None)
        else:
            pending = self._pending_samples(session)
            with closing(open_project(database_path)) as connection:
                if mode == 'existing':
                    sample_id = decision.get('sample_id')
                    if not isinstance(sample_id, str) or not sample_id:
                        raise ValueError('sample_id')
                    sample = connection.execute('SELECT * FROM sample WHERE sample_id = ?', (sample_id,)).fetchone()
                    if sample is not None:
                        name = sample['sample_name']
                    elif sample_id in pending:
                        name, mode = pending[sample_id], 'new'
                    else:
                        raise ImportCommandError('SAMPLE_NOT_FOUND', 'Выбранный физический образец не найден.')
                elif mode == 'new':
                    name = decision.get('sample_name')
                    if not isinstance(name, str) or not name.strip():
                        raise ValueError('sample_name')
                    name = name.strip()
                    if name in pending.values() or connection.execute('SELECT 1 FROM sample WHERE sample_name = ?', (name,)).fetchone():
                        raise ImportCommandError('SAMPLE_NAME_EXISTS', 'Выберите существующий образец по ID или задайте другое имя для нового.')
                    sample_id = str(uuid4())
                else:
                    raise ValueError('sample_assignment.mode')
            assignment = {'sample_id': sample_id, 'sample_name': name, 'mode': mode, 'decided_at': now()}
            for preview_id in selected:
                assignments[preview_id] = assignment
        source['recipe']['semantic_fingerprint'] = semantic_fingerprint(source['recipe'])

    def _formula_record(self, source, preview_id):
        plan = create_import_plan(self._check(source), source['recipe'])
        if source['source_kind'] == 'clipboard_tsv' and any(issue['code'].startswith('CLIPBOARD_') for issue in plan['issues']):
            raise ImportCommandError('CLIPBOARD_MEASUREMENT_REVIEW_REQUIRED', 'Сначала проверьте происхождение измерений.')
        record = next((row for row in plan['planned_records'] if row['preview_id'] == preview_id), None)
        if record is None or not source['included']:
            raise ImportCommandError('FORMULA_INPUT_UNAVAILABLE', 'Выбранный анализ больше недоступен в импорте.')
        return record

    @staticmethod
    def _formula_acceptance(record, reviewed):
        method = reviewed['method_definition']
        return {'method_id': method['method_id'], 'method_name': method['name'], 'method_version': method['version'],
                'confirmation_fingerprint': reviewed['confirmation_fingerprint'],
                'label': ' · '.join(value for value in record['identity'] if value)}

    def _formula_batch(self, source, request, revision):
        ids = request.get('preview_ids')
        if (not isinstance(ids, list) or not 1 <= len(ids) <= 2000
                or not all(isinstance(item, str) and item for item in ids) or len(set(ids)) != len(ids)):
            raise ImportCommandError('FORMULA_BATCH_SELECTION', 'Выберите от 1 до 2000 разных анализов.')
        plan = create_import_plan(self._check(source), source['recipe'])
        if source['source_kind'] == 'clipboard_tsv' and any(issue['code'].startswith('CLIPBOARD_') for issue in plan['issues']):
            raise ImportCommandError('CLIPBOARD_MEASUREMENT_REVIEW_REQUIRED', 'Сначала проверьте происхождение измерений.')
        records = {row['preview_id']: row for row in plan['planned_records']}
        if not source['included'] or not set(ids) <= records.keys():
            raise ImportCommandError('FORMULA_INPUT_UNAVAILABLE', 'Выделение изменилось. Выберите анализы снова.')
        accepted, rows = {}, []
        for preview_id in ids:
            record = records[preview_id]
            location = {'preview_id': preview_id, 'label': ' · '.join(value for value in record['identity'] if value),
                        'sheet_name': record['sheet_name'], 'row_number': record['row_number'],
                        'source_column_number': record.get('source_column_number')}
            try:
                reviewed = review_import_formula(record, request.get('method_id'))
            except ImportCommandError as error:
                if error.code == 'FORMULA_METHOD_UNAVAILABLE':
                    raise
                rows.append({**location, 'error': error.message, 'error_code': error.code, **error.details})
            else:
                accepted[preview_id] = self._formula_acceptance(record, reviewed)
                series = {key: reviewed['preview'][key] for key in ('apfu', 'element_ratio') if key in reviewed['preview']}
                rows.append({**location, **series, 'warnings': reviewed['preview']['warnings']})
        fingerprint = digest({'source': source['source_id'], 'sha256': source['sha256'], 'revision': revision, 'method_id': request.get('method_id'),
                              'rows': rows, 'accepted': accepted})
        return {'rows': rows, 'eligible_count': len(accepted), 'confirmation_fingerprint': fingerprint,
                'replacement_count': len(accepted.keys() & source.get('formula_acceptances', {}).keys())}, accepted

    def _commit(self, session):
        database_path = session['database_path']
        if not database_path:
            raise ImportCommandError('PROJECT_REQUIRED', 'Выберите проект перед сохранением импорта.')
        readiness = self._project(session, readiness_only=True)
        if not readiness['ready_to_commit']:
            raise ImportCommandError('WORKSPACE_NOT_READY', 'Проверьте обязательные вопросы очереди.',
                                     {'blocking_reason_codes': readiness['blocking_reason_codes']})
        included = [source for source in session['sources'] if source['included']]
        commit_id = str(uuid4())

        def finalize_source(connection, index, plan, result):
            acceptances = included[index].get('formula_acceptances', {})
            result['formula_run_ids'] = persist_import_formulae(connection, result['import_batch_id'], plan, acceptances) if acceptances else []

        results = apply_import_batch(database_path, [
            (source['staged_path'], source['recipe'], source['sha256'], source['original_display_path']) for source in included
        ], workspace_commit={'commit_id': commit_id, 'workspace_id': session['workspace_id'],
                             'draft_revision': session['draft_revision'],
                             'duplicate_review': session.get('duplicate_review')}, finalize_source=finalize_source)
        del self.sessions[session['workspace_id']]
        self._clear_review_plans(session)
        try:
            self._remove_draft(session)
        except OSError:
            pass
        return {'workspace_commit_id': commit_id, 'sources': results,
                'analysis_count': sum(item['analysis_count'] for item in results),
                'measurement_count': sum(item['measurement_count'] for item in results),
                'staged_paths': [source['staged_path'] for source in session['sources']]}

    def _remember_alias(self, session, source, key, alias):
        if not session.get('database_path'):
            raise ImportCommandError('PROJECT_REQUIRED', 'Выберите проект для сохранения обозначения.')
        with closing(open_project(session['database_path'])) as connection, connection:
            old = connection.execute('SELECT alias_json FROM project_analyte_alias WHERE normalized_header = ?', (key,)).fetchone()
            if old and json.loads(old['alias_json'])['canonical_field'] != alias['canonical_field']:
                raise ImportCommandError('ALIAS_CONFLICT', 'Это обозначение уже связано с другим компонентом в проекте.')
            connection.execute('INSERT OR IGNORE INTO project_analyte_alias VALUES (?, ?, ?)', (key, json.dumps(alias, ensure_ascii=False), now()))
        session['project_aliases'][key] = alias
        source['recipe']['global_decisions'].setdefault('project_aliases', {})[key] = alias
        source['recipe']['semantic_fingerprint'] = semantic_fingerprint(source['recipe'])

    def _clear_review_plans(self, session):
        source_ids = {source['source_id'] for source in session['sources']}
        for key in list(self._review_plan_cache):
            if key[0] in source_ids:
                del self._review_plan_cache[key]

    def _review_plan(self, source, inspection, *, use_cache=True):
        recipe = source['recipe']
        decisions = recipe['global_decisions']
        # Scientific ruleset changes and mutable explicit assignments must
        # never inherit a cached interpretation. The final commit also
        # independently validates and rebuilds the authoritative plan.
        if (not use_cache or decisions.get('mineral_verification_enabled')
                or decisions.get('semantic_annotations') or decisions.get('sample_assignments')
                or source.get('formula_acceptances')):
            return create_import_plan(inspection, recipe)
        key = (source['source_id'], inspection.fingerprint, digest(recipe))
        cached = self._review_plan_cache.get(key)
        if cached is not None:
            self._review_plan_cache.move_to_end(key)
            # Readiness is written by _review; the shared plan is read-only.
            return dict(cached[0])
        plan = create_import_plan(inspection, recipe)
        self._remember_review_plan(source, inspection, plan)
        return plan

    def _remember_review_plan(self, source, inspection, plan):
        key = (source['source_id'], inspection.fingerprint, digest(source['recipe']))
        records = len(plan['planned_records'])
        measurements = plan['summary']['planned_measurement_count']
        if records <= MAX_REVIEW_CACHE_RECORDS and measurements <= MAX_REVIEW_CACHE_MEASUREMENTS:
            # At most one recipe revision per source; bounded across the queue.
            for previous in list(self._review_plan_cache):
                if previous[0] == source['source_id']:
                    del self._review_plan_cache[previous]
            while self._review_plan_cache and (
                len(self._review_plan_cache) >= MAX_REVIEW_CACHE_ENTRIES
                or sum(item[1] for item in self._review_plan_cache.values()) + records > MAX_REVIEW_CACHE_RECORDS
                or sum(item[2] for item in self._review_plan_cache.values()) + measurements > MAX_REVIEW_CACHE_MEASUREMENTS
            ):
                self._review_plan_cache.popitem(last=False)
            self._review_plan_cache[key] = (dict(plan), records, measurements)

    def _review(self, source, *, use_cache=True):
        plan, issues, units, ignores = empty_plan(), [], [], []
        try:
            inspection = self._check(source)
            plan = self._review_plan(source, inspection, use_cache=use_cache)
            issues = list(plan.get('issues', [])) + list(plan['warnings'])
            # Clean Table rejection used its own tentative header, not the user's
            # current block header. Reusing those blank-header warnings creates
            # false questions for instrument preambles and already skipped sheets.
            enabled_sheets = {s['sheet_name'] for s in source['recipe']['sections'] if s.get('enabled', True)}
            issues.extend(item for item in source['inspection'].get('warnings', [])
                          if item['code'] in {'MERGED_HEADERS', 'HIDDEN_ROWS', 'FORMULA_WITHOUT_CACHED_VALUE', 'EMBEDDED_DRAWINGS_NOT_PREVIEWED'}
                          and item.get('sheet_name') in enabled_sheets)
            for section in source['recipe']['sections']:
                if not section.get('enabled', True):
                    continue
                for field in section['mappings']:
                    if field.get('target_role') == 'ignore' and field.get('review_decision') == 'unresolved':
                        issues.append({'code': 'UNIT_REQUIRES_REVIEW' if field.get('suggested_target') == 'measurement' else 'UNMAPPED_FIELD_REQUIRES_REVIEW',
                                       'severity': 'error', 'blocking': True, 'sheet_name': section['sheet_name'],
                                       'block_id': section['block_id'], 'row_number': section['header_row'], **field})
            for check, args in [(_require_non_empty_plan, (plan,)), (_require_duplicate_review, (plan, source['recipe']))]:
                try:
                    check(*args)
                except ImportCommandError as error:
                    issues.append({'code': error.code, 'message': error.message, 'severity': 'error', 'blocking': True})
            units = bulk_unit_scopes_for_inspection(inspection, source['recipe'])['scopes']
            ignores = bulk_ignore_scopes_for_inspection(inspection, source['recipe'])['scopes']
        except ImportCommandError as error:
            issues.append({'code': error.code, 'message': error.message, 'severity': 'error', 'blocking': True})
        formula_acceptances = []
        if source.get('formula_acceptances'):
            records = {row['preview_id']: row for row in plan['planned_records']}
            for preview_id, acceptance in source['formula_acceptances'].items():
                stale = False
                try:
                    check_import_formula_acceptance(records.get(preview_id), acceptance)
                except ImportCommandError as error:
                    stale = True
                    if not any(issue['code'] == error.code for issue in issues):
                        issues.append({'code': error.code, 'message': error.message, 'severity': 'error', 'blocking': True})
                formula_acceptances.append({'preview_id': preview_id, **acceptance, 'stale': stale})
        if not source['included']:
            issues = []
        ready = source['included'] and not any(i.get('blocking') for i in issues)
        plan['ready_to_commit'] = ready
        return {'inspection': source['inspection'], 'recipe': source['recipe'], 'plan': plan,
                'classification': source['classification'], 'issues': issues,
                'bulk_unit_scopes': units, 'bulk_ignore_scopes': ignores, 'ready': ready,
                'decisions': source['decisions'], 'source_id': source['source_id'], 'formula_acceptances': formula_acceptances}

    def _compare_sources(self, state, reviews):
        included = [source for source in state['sources'] if source['included']]
        if len(included) < 2:
            return None
        by_identity = {}
        for source in included:
            synthetic_blocks = {block['block_id'] for block in source['recipe']['sections']
                                if block.get('analysis_identity_policy') in {'source_row', 'source_column'}}
            for record in reviews[source['source_id']]['plan']['planned_records']:
                identity = tuple(record['identity'])
                if not any(identity) or record['block_id'] in synthetic_blocks:
                    continue
                entry = dict(record, source_id=source['source_id'], source_sha256=source['sha256'],
                             source_name=Path(source['original_display_path']).name,
                             preview_id=f"{source['source_id']}:{record['preview_id']}")
                by_identity.setdefault(identity, []).append(entry)
        groups = [group for group in by_identity.values() if len({entry['source_id'] for entry in group}) > 1]
        if not groups:
            return None
        fingerprint = digest(groups)
        reviewed = (state.get('duplicate_review') or {}).get('fingerprint') == fingerprint
        return {'groups': groups, 'fingerprint': fingerprint, 'reviewed': reviewed}

    def _project(self, state, *, readiness_only=False, known_active_plan=None):
        """Build the same readiness gates without UI-only work during commit."""
        sources, issues, plans, reviews, scopes = [], [], [], {}, []
        for source in state['sources']:
            review = self._review(source, use_cache=not readiness_only)
            for scope in review['bulk_unit_scopes'] + review['bulk_ignore_scopes']:
                scope['bulk_scope_id'] = f"{state['draft_revision']}:{source['source_id']}:{scope['bulk_scope_id']}"
                targets = []
                for target in scope['targets']:
                    section = next(s for s in source['recipe']['sections'] if s['block_id'] == target['block_id'])
                    targets.append({'source_id': source['source_id'], 'sheet_key': f"{source['source_id']}:{section['sheet_name']}",
                                    'source_axis': target['source_axis'], 'source_index': target['source_index']})
                scopes.append({'bulk_scope_id': scope['bulk_scope_id'], 'decision_kind': scope['decision_kind'], 'targets': targets,
                               'signature': {'normalized_source_header': '|'.join(scope['fields']), 'source_unit': None,
                                             'target_role': None, 'canonical_field': None,
                                             'orientation': 'analyses_in_columns' if scope.get('orientation') == 'columns_are_analyses' else 'analyses_in_rows',
                                             'adapter_version': source['adapter_version']},
                               'scope_summary': f"{scope['field_count']} полей в одном источнике",
                               'source_fingerprints': {source['source_id']: source['sha256']}, 'draft_revision': state['draft_revision']})
            reviews[source['source_id']] = review
            recipe = source['recipe']
            for item in review['issues']:
                section = next((s for s in recipe['sections'] if s['block_id'] == item.get('block_id')), None)
                row = item.get('row_number') or (item.get('source_row_index', -1) + 1) or (section['header_row'] if section else None)
                column = item.get('source_column_index', 0)
                issues.append({
                    'issue_id': digest([source['source_id'], item['code'], item.get('sheet_name'), item.get('block_id'), row, column, item.get('source_header')]),
                    'code': item['code'], 'severity': item.get('severity', 'warning'), 'blocking': bool(item.get('blocking')),
                    'source_id': source['source_id'], 'sheet_key': f"{source['source_id']}:{item['sheet_name']}" if item.get('sheet_name') else None,
                    'physical_range': {'start_row': row, 'end_row': row, 'start_column': column, 'end_column': column} if row else None,
                    'logical_block_id': item.get('block_id'), 'message_params': {k: v for k, v in item.items() if isinstance(v, (str, int, float, bool)) or v is None},
                    'allowed_decisions': (['analysis_domain', 'sections', 'source_inclusion'] if item['code'] == 'STALE_ANALYSIS_DOMAIN_REVIEW'
                                          else ['clipboard_measurement_review', 'source_inclusion'] if item['code'] == 'CLIPBOARD_MEASUREMENT_REVIEW_REQUIRED'
                                          else ['mappings', 'sections', 'source_inclusion']), 'current_decision': None, 'bulk_scope_id': None,
                })
            source_issues = [i for i in issues if i['source_id'] == source['source_id']]
            sheets = []
            for sheet in source['inspection']['sheets']:
                sections = [s for s in recipe['sections'] if s['sheet_name'] == sheet['name']]
                included = source['included'] and any(s.get('enabled', True) for s in sections)
                first = sections[0] if sections else None
                sheet_key = f"{source['source_id']}:{sheet['name']}"
                sheet_issues = [i['issue_id'] for i in source_issues if i['sheet_key'] == sheet_key]
                sheets.append({'sheet_key': sheet_key, 'physical_sheet_name': sheet['name'], 'included': included,
                    'exclusion_reason': None if included else source['exclusion_reason'] or (first.get('exclusion_reason') if first else None) or 'Пустой или служебный лист',
                    'classification': 'ignored_empty' if not sections else 'review_required' if sheet_issues else 'clean',
                    'header_row': first['header_row'] if first else None,
                    'orientation': ('analyses_in_columns' if first.get('orientation') == 'columns_are_analyses' else 'analyses_in_rows') if first else None,
                    'blocks': [{'block_id': s['block_id'], 'start_row': s['header_row'], 'end_row': s['data_end_row'], 'start_column': 0, 'end_column': None} for s in sections],
                    'field_mappings': [{'source_axis': f.get('source_axis', 'column'), 'source_index': f.get('source_column_index', f.get('source_row_index', 0)),
                        'source_header': f.get('source_header') or '', 'target_role': f['target_role'], 'canonical_field': f.get('canonical_field'),
                        'unit': f.get('unit'), 'measurement_semantics': f['measurement_semantics'],
                        'decision_state': 'confirmed' if f.get('review_decision') in {'assigned', 'explicit_ignore'} else 'suggested'} for s in sections for f in s['mappings']],
                    'mineral_default': None, 'method_default': None, 'unresolved_issue_ids': sheet_issues,
                    'recipe_fragment_fingerprint': digest(sections) if sections else None})
            sources.append({k: source[k] for k in ('source_id', 'original_display_path', 'staged_path', 'sha256', 'size_bytes', 'modified_at', 'source_kind', 'adapter_version', 'inspection_status', 'included', 'exclusion_reason')} | {'sheets': sheets})
            summary = review['plan']['summary']
            plans.append({'source_id': source['source_id'], 'status': 'ready' if review['ready'] else 'invalid',
                          'recipe_fingerprint': semantic_fingerprint(recipe),
                          'plan_fingerprint': None if readiness_only else digest(review['plan']),
                          'planned_analysis_count': summary['planned_analysis_count'] if source['included'] else 0,
                          'planned_measurement_count': summary['planned_measurement_count'] if source['included'] else 0})
        active = self._source(state, state['active_source_id'])
        section = next(s for s in active['recipe']['sections'] if s['block_id'] == active['active_block_id'])
        blockers = [i for i in issues if i['blocking']]
        reasons = sorted({i['code'] for i in blockers})
        comparison = self._compare_sources(state, reviews)
        if comparison and not comparison['reviewed']:
            reasons.append('WORKSPACE_DUPLICATE_REVIEW_REQUIRED')
        if not any(s['included'] for s in sources):
            reasons.append('NO_INCLUDED_SOURCES')
        session = {k: state[k] for k in ('workspace_id', 'draft_revision', 'created_at', 'updated_at', 'active_source_id')}
        session.update({'schema_version': 1, 'active_sheet_key': f"{active['source_id']}:{section['sheet_name']}",
                        'active_block_id': active['active_block_id'], 'sources': sources, 'issues': issues, 'bulk_scopes': scopes, 'plans': plans,
                        'readiness': {'ready_to_commit': not reasons, 'blocking_issue_count': len(blockers),
                                      'warning_count': len(issues) - len(blockers), 'included_source_count': sum(s['included'] for s in sources),
                                      'included_sheet_count': sum(s['included'] for src in sources for s in src['sheets']),
                                      'skipped_sheet_count': sum(not s['included'] for src in sources for s in src['sheets']),
                                      'planned_analysis_count': sum(p['planned_analysis_count'] for p in plans),
                                      'planned_measurement_count': sum(p['planned_measurement_count'] for p in plans),
                                      'blocking_reason_codes': reasons}})
        if readiness_only:
            return session['readiness']
        review = reviews[active['source_id']]
        current_plan = next(item for item in plans if item['source_id'] == active['source_id'])
        reference = {'source_id': active['source_id'], 'plan_fingerprint': current_plan['plan_fingerprint']}
        # Navigation never changes scientific decisions. Reuse a client plan
        # only after recomputing authoritative readiness and matching its hash.
        if known_active_plan == reference and current_plan['status'] == 'ready':
            active_review = deepcopy({key: value for key, value in review.items() if key != 'plan'})
            active_review['plan_reference'] = reference
        else:
            active_review = deepcopy(review)
        active_review['semantic_actions'] = SEMANTIC_ACTIONS
        active_review['canonical_analytes'] = CANONICAL
        if state['database_path']:
            with closing(open_project(state['database_path'])) as connection:
                active_review['project_samples'] = [dict(row) for row in connection.execute(
                    'SELECT sample_id, sample_name FROM sample ORDER BY sample_name, sample_id')]
            active_review['project_samples'].extend(
                {'sample_id': sample_id, 'sample_name': name, 'pending': True}
                for sample_id, name in self._pending_samples(state).items()
            )
        if active['recipe']['global_decisions'].get('mineral_verification_enabled'):
            from .mineral_verification import acceptance_scopes
            active_review['mineral_acceptance_scopes'] = acceptance_scopes(review['plan'], active['recipe'])
        return {'session': session, 'active': active_review, 'duplicate_comparison': comparison}

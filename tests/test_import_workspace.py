from copy import deepcopy
from pathlib import Path
import json
import os
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing
from unittest.mock import patch

from petrolab import import_preview
from petrolab.import_preview import ImportCommandError
from petrolab.import_apply import retract_latest_import
from petrolab.desktop_workflow import list_project_analyses
from petrolab.import_workspace import ImportWorkspaceStore
from petrolab.formula_service import list_formula_runs, open_formula_run
from petrolab.olivine_formula import OLIVINE
from petrolab.ndjson_service import handle_request
from petrolab.semantic_import import block_sample_heading
from real_world_fixtures import write_xlsx
from test_import_preview import FIXTURE


class ImportWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = Path(self.temp.name) / 'first.csv'
        self.other = Path(self.temp.name) / 'second.csv'
        self.source.write_text('Analysis,Fe (wt.%),F (wt.%)\nA1,10,<DL\nA2,11,n.d.\n', encoding='utf-8')
        self.other.write_text('Analysis,SiO2 [wt.%]\nB1,40\nB2,41\n', encoding='utf-8')
        self.store = ImportWorkspaceStore()
        self.current = self.store.command('create', {'sources': [{'staged_path': str(self.source)}]})

    def call(self, operation, **params):
        session = self.current['session']
        self.current = self.store.command(operation, {'workspace_id': session['workspace_id'],
            'expected_revision': session['draft_revision'], 'source_id': session['active_source_id'], **params})
        return self.current

    def test_review_and_preview_reuse_one_verified_inspection(self):
        session = self.current['session']
        params = {'workspace_id': session['workspace_id'],
                  'source_id': session['active_source_id']}
        original = self.source.read_bytes()
        self.store._inspection_cache.clear()
        with patch.object(import_preview, '_read_delimited', wraps=import_preview._read_delimited) as reader:
            reviewed = self.store.command('get', params)
            self.assertEqual(reader.call_count, 1)
            self.assertEqual(reviewed, self.current)
            reader.reset_mock()
            preview = self.store.command('preview_window', {**params, 'sheet_name': 'first',
                                                          'start_row': 2, 'row_count': 1})
            self.assertEqual(reader.call_count, 0)
            self.assertEqual(preview['rows'][0]['values'], ['A1', '10', '<DL'])
            self.assertEqual(self.store.command('get', params), reviewed)
            self.assertEqual(reader.call_count, 0)
        self.assertEqual(self.source.read_bytes(), original)
        timestamps = self.source.stat()
        self.source.write_bytes(original.replace(b'A1,10', b'A1,99'))
        os.utime(self.source, ns=(timestamps.st_atime_ns, timestamps.st_mtime_ns))
        self.assertEqual(self.source.stat().st_size, timestamps.st_size)
        with self.assertRaises(ImportCommandError) as caught:
            self.store.command('preview_window', {**params, 'sheet_name': 'first'})
        self.assertEqual(caught.exception.code, 'SOURCE_FINGERPRINT_MISMATCH')

    def test_inspection_cache_is_bounded_and_evicted_files_reparse(self):
        from petrolab import import_workspace
        session = self.current['session']
        first = session['active_source_id']
        with patch.object(import_workspace, 'MAX_INSPECTION_CACHE_ENTRIES', 1):
            self.call('add_sources', sources=[{'staged_path': str(self.other)}])
            self.assertEqual(len(self.store._inspection_cache), 1)
            with patch.object(import_preview, '_read_delimited', wraps=import_preview._read_delimited) as reader:
                result = self.store.command('preview_window', {'workspace_id': session['workspace_id'],
                    'source_id': first, 'sheet_name': 'first', 'start_row': 2, 'row_count': 1})
                self.assertEqual(reader.call_count, 1)
                self.assertEqual(result['rows'][0]['values'], ['A1', '10', '<DL'])
                self.assertEqual(len(self.store._inspection_cache), 1)

    def test_two_sources_keep_mapping_identity_issue_and_raw_coordinates(self):
        first = self.current['session']['active_source_id']
        original = self.source.read_bytes()
        self.call('add_sources', sources=[{'staged_path': str(self.other)}])
        second_recipe = deepcopy(self.current['active']['recipe'])
        self.call('apply_decision', source_id=first, decision={'kind': 'activate'})
        block = self.current['active']['recipe']['sections'][0]['block_id']
        self.call('apply_decision', decision={'kind': 'mappings', 'decisions': [
            {'block_id': block, 'source_axis': 'column', 'source_index': 0, 'target': 'Ignore'}]})
        self.assertTrue(any(i['code'] == 'ANALYSIS_IDENTITY_REQUIRED' for i in self.current['session']['issues']))
        self.call('apply_decision', source_id=self.current['session']['sources'][1]['source_id'], decision={'kind': 'activate'})
        self.assertEqual(self.current['active']['recipe'], second_recipe)
        self.call('apply_decision', source_id=first, decision={'kind': 'activate'})
        self.assertEqual(self.current['active']['recipe']['sections'][0]['mappings'][0]['target_role'], 'ignore')
        self.call('apply_decision', decision={'kind': 'mappings', 'decisions': [
            {'block_id': block, 'source_axis': 'column', 'source_index': 0, 'target': 'Analysis'}]})
        self.assertFalse(any(i['code'] == 'ANALYSIS_IDENTITY_REQUIRED' for i in self.current['session']['issues']))
        session = self.current['session']
        preview = self.store.command('preview_window', {'workspace_id': session['workspace_id'], 'source_id': first,
             'sheet_name': 'first', 'start_row': 2, 'row_count': 1})
        self.assertEqual(preview['rows'][0]['values'][2], '<DL')
        self.assertEqual(original, self.source.read_bytes())

    def test_batch_failure_on_second_source_rolls_back_rows_and_managed_files(self):
        database = self.source.parent / 'project.sqlite'
        self.source.write_text('Analysis,SiO2 [wt.%]\nA1,39\n', encoding='utf-8')
        self.current = self.store.command('create', {'project_database_path': str(database),
            'sources': [{'staged_path': str(path)} for path in (self.source, self.other)]})
        self.assertTrue(self.current['session']['readiness']['ready_to_commit'])
        first_source = self.current['session']['sources'][0]['source_id']
        self.call('apply_decision', source_id=first_source, decision={'kind': 'activate'})
        preview_id = self.current['active']['plan']['planned_records'][0]['preview_id']
        self.call('apply_decision', decision={'kind': 'sample_assignment', 'mode': 'new',
            'sample_name': 'K-17', 'preview_ids': [preview_id]})
        pending_sample = self.current['active']['project_samples'][0]
        self.assertTrue(pending_sample['pending'])
        second_source = self.current['session']['sources'][1]['source_id']
        self.call('apply_decision', source_id=second_source, decision={'kind': 'activate'})
        preview_id = self.current['active']['plan']['planned_records'][0]['preview_id']
        self.call('apply_decision', decision={'kind': 'sample_assignment', 'mode': 'existing',
            'sample_id': pending_sample['sample_id'], 'preview_ids': [preview_id]})
        workspace_id = self.current['session']['workspace_id']
        with closing(sqlite3.connect(database)) as connection:
            connection.execute("""
                CREATE TRIGGER reject_second BEFORE INSERT ON source_file
                WHEN NEW.display_name = 'second.csv'
                BEGIN SELECT RAISE(ABORT, 'second source failed'); END
            """)
        with patch('petrolab.ndjson_service.WORKSPACES', self.store):
            failed = handle_request({'protocol_version': '1.0', 'request_id': str(uuid.uuid4()),
                'command': 'import.workspace.commit', 'payload': {'workspace_id': workspace_id,
                'expected_revision': self.current['session']['draft_revision']}})
        self.assertEqual(failed['error']['code'], 'WORKSPACE_COMMIT_FAILED')
        self.assertIn('Черновик сохранён', failed['error']['message'])
        self.assertIn(workspace_id, self.store.sessions)
        with closing(sqlite3.connect(database)) as connection:
            for table in ('source_file', 'analysis', 'measurement', 'import_batch', 'sample'):
                self.assertEqual(connection.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0], 0)
            connection.execute('DROP TRIGGER reject_second')
        self.assertEqual(list((database.parent / 'sources').iterdir()), [])

        saved = self.call('commit')
        self.assertEqual(saved['analysis_count'], 3)
        self.assertNotIn(workspace_id, self.store.sessions)
        with closing(sqlite3.connect(database)) as connection:
            plans = connection.execute('SELECT plan_json FROM import_batch').fetchall()
            self.assertEqual(len(plans), 2)
            self.assertEqual(connection.execute('SELECT sample_id FROM sample').fetchall(), [(pending_sample['sample_id'],)])
            for (plan,) in plans:
                self.assertEqual(json.loads(plan)['workspace_commit']['commit_id'], saved['workspace_commit_id'])
        self.assertEqual(len(list((database.parent / 'sources').iterdir())), 2)
        self.assertEqual(list_project_analyses(database)['latest_import']['analysis_count'], 3)
        self.assertEqual(retract_latest_import(database)['analysis_count'], 3)
        self.assertEqual(list_project_analyses(database)['total'], 0)
        with closing(sqlite3.connect(database)) as connection:
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM analysis').fetchone()[0], 3)

    def test_activate_references_only_identical_ready_plan_and_revalidates_source(self):
        self.source.write_text('Analysis,SiO2 [wt.%]\nA1,40\nA2,41\n', encoding='utf-8')
        self.current = self.store.command('create', {'sources': [{'staged_path': str(self.source)}]})
        session = self.current['session']
        plan = self.current['active']['plan']
        reference = {'source_id': session['active_source_id'], 'plan_fingerprint': session['plans'][0]['plan_fingerprint']}
        self.call('apply_decision', decision={'kind': 'activate'}, known_active_plan=reference)
        self.assertEqual(self.current['active']['plan_reference'], reference)
        self.assertNotIn('plan', self.current['active'])
        full = self.store.command('get', {'workspace_id': session['workspace_id']})
        self.assertEqual(full['active']['plan'], plan)
        self.assertEqual(full['session'], self.current['session'])
        self.current = full
        self.source.write_text('Analysis,SiO2 [wt.%]\nA1,99\nA2,41\n', encoding='utf-8')
        self.call('apply_decision', decision={'kind': 'activate'}, known_active_plan=reference)
        self.assertNotIn('plan_reference', self.current['active'])
        self.assertFalse(self.current['session']['readiness']['ready_to_commit'])
        self.assertIn('SOURCE_FINGERPRINT_MISMATCH', self.current['session']['readiness']['blocking_reason_codes'])

    def test_clean_add_reuses_classified_plan_and_inspection(self):
        from petrolab import clean_table, import_workspace
        self.source.write_text('Analysis,SiO2 [wt.%]\nA1,40\nA2,41\n', encoding='utf-8')
        store = ImportWorkspaceStore()
        with patch.object(clean_table, 'create_import_plan', wraps=clean_table.create_import_plan) as classify, \
                patch.object(import_workspace, 'create_import_plan', wraps=import_workspace.create_import_plan) as review, \
                patch.object(import_workspace, 'inspect_source', wraps=import_workspace.inspect_source) as inspect:
            result = store.command('create', {'sources': [{'staged_path': str(self.source)}]})
            self.assertEqual(result['active']['classification']['mode'], 'clean_table_fast')
            self.assertEqual(classify.call_count, 1)
            self.assertEqual(review.call_count, 0)
            self.assertEqual(inspect.call_count, 1)
            self.assertEqual(result['active']['plan']['summary']['planned_analysis_count'], 2)
            self.assertTrue(result['session']['readiness']['ready_to_commit'])

    def test_review_plan_cache_reuses_only_unchanged_recipe(self):
        from petrolab import import_workspace
        self.source.write_text('Analysis,SiO2 [wt.%]\nA1,40\nA2,41\n', encoding='utf-8')
        self.current = self.store.command('create', {'sources': [{'staged_path': str(self.source)}]})
        session = self.current['session']
        params = {'workspace_id': session['workspace_id'], 'source_id': session['active_source_id']}
        with patch.object(import_workspace, 'create_import_plan', wraps=import_workspace.create_import_plan) as build:
            same = self.store.command('get', params)
            self.assertEqual(build.call_count, 0)
            self.assertEqual(same, self.current)
            # The returned client projection must not mutate the retained plan.
            same['active']['plan']['planned_records'][0]['measurements'][0]['raw_token'] = 'tampered'
            self.assertEqual(self.store.command('get', params)['active']['plan']['planned_records'][0]['measurements'][0]['raw_token'], '40')
            self.call('replan')
            self.assertGreater(build.call_count, 0)
            build.reset_mock()
            block = self.current['active']['recipe']['sections'][0]['block_id']
            self.call('apply_decision', decision={'kind': 'mappings', 'decisions': [
                {'block_id': block, 'source_axis': 'column', 'source_index': 0, 'target': 'Ignore'}]})
            self.assertGreater(build.call_count, 0)
            self.assertFalse(self.current['session']['readiness']['ready_to_commit'])

    def test_commit_readiness_matches_full_projection_and_checks_changed_source(self):
        database = self.source.parent / 'readiness.sqlite'
        self.source.write_text('Analysis,SiO2 [wt.%]\nA1,40\n', encoding='utf-8')
        self.current = self.store.command('create', {'project_database_path': str(database),
            'sources': [{'staged_path': str(self.source)}]})
        session = self.store.sessions[self.current['session']['workspace_id']]
        self.assertEqual(self.store._project(deepcopy(session), readiness_only=True),
                         self.current['session']['readiness'])
        self.source.write_text('Analysis,SiO2 [wt.%]\nA1,99\n', encoding='utf-8')
        full = self.store._project(deepcopy(session))['session']['readiness']
        self.assertEqual(self.store._project(deepcopy(session), readiness_only=True), full)
        self.assertFalse(full['ready_to_commit'])
        self.assertIn('SOURCE_FINGERPRINT_MISMATCH', full['blocking_reason_codes'])
        with self.assertRaises(ImportCommandError) as caught:
            self.call('commit')
        self.assertEqual(caught.exception.code, 'WORKSPACE_NOT_READY')
        with closing(sqlite3.connect(database)) as connection:
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM analysis').fetchone()[0], 0)

    def test_batched_provenance_failure_rolls_back_earlier_flushes(self):
        from petrolab import import_apply
        database = self.source.parent / 'batched.sqlite'
        self.source.write_text('Analysis,SiO2 [wt.%],FeO [wt.%]\nA1,40,10\nA2,41,11\nA3,42,12\n',
                               encoding='utf-8')
        original = self.source.read_bytes()
        self.current = self.store.command('create', {'project_database_path': str(database),
            'sources': [{'staged_path': str(self.source)}]})
        self.assertTrue(self.current['session']['readiness']['ready_to_commit'])
        workspace_id = self.current['session']['workspace_id']
        with closing(sqlite3.connect(database)) as connection:
            connection.execute("""
                CREATE TRIGGER reject_late_cell BEFORE INSERT ON source_cell_provenance
                WHEN NEW.raw_token = '42'
                BEGIN SELECT RAISE(ABORT, 'late cell failed'); END
            """)
        # Force several executemany flushes inside the same transaction.
        with patch.object(import_apply, 'IMPORT_WRITE_BATCH_ROWS', 1):
            with self.assertRaisesRegex(sqlite3.IntegrityError, 'late cell failed'):
                self.call('commit')
            self.assertIn(workspace_id, self.store.sessions)
            with closing(sqlite3.connect(database)) as connection:
                for table in ('source_file', 'import_batch', 'analysis', 'measurement',
                              'analysis_import_semantics', 'analysis_source_metadata',
                              'source_row_provenance', 'source_cell_provenance'):
                    self.assertEqual(connection.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0], 0, table)
                connection.execute('DROP TRIGGER reject_late_cell')
            self.assertEqual(list((database.parent / 'sources').iterdir()), [])
            result = self.call('commit')
        self.assertEqual(result['analysis_count'], 3)
        self.assertEqual(result['measurement_count'], 6)
        with closing(sqlite3.connect(database)) as connection:
            self.assertEqual(connection.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            self.assertIsNone(connection.execute('PRAGMA foreign_key_check').fetchone())
            for table in ('measurement', 'source_row_provenance', 'source_cell_provenance'):
                self.assertEqual(connection.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0], 6)
            self.assertEqual(connection.execute(
                "SELECT raw_token FROM source_cell_provenance ORDER BY source_row_number, source_column_index"
            ).fetchall(), [('40',), ('10',), ('41',), ('11',), ('42',), ('12',)])
        self.assertEqual(self.source.read_bytes(), original)

    def test_stale_revision_is_structured_and_does_not_overwrite(self):
        previous = deepcopy(self.current['session'])
        self.call('replan')
        with self.assertRaises(ImportCommandError) as caught:
            self.store.command('discard', {'workspace_id': previous['workspace_id'], 'expected_revision': previous['draft_revision']})
        self.assertEqual(caught.exception.code, 'STALE_WORKSPACE_REVISION')
        self.assertIn(previous['workspace_id'], self.store.sessions)

    def test_formula_acceptance_restores_and_commits_with_exact_measurements(self):
        database = self.source.parent / 'project.sqlite'
        self.source.write_text('Analysis,SiO2 [wt.%],MgO [wt.%],FeO [wt.%],CaO [wt.%]\nA1,40,50,10,<DL\nA2,41,49,10,0\n', encoding='utf-8')
        original = self.source.read_bytes()
        self.current = self.store.command('create', {'project_database_path': str(database),
            'sources': [{'staged_path': str(self.source)}]})
        session = self.current['session']
        preview_id = self.current['active']['plan']['planned_records'][0]['preview_id']
        preview = self.store.command('preview_formula', {'workspace_id': session['workspace_id'],
            'expected_revision': session['draft_revision'], 'source_id': session['active_source_id'],
            'preview_id': preview_id, 'method_id': OLIVINE['method_id']})
        decision = {'kind': 'accept_formula', 'preview_id': preview_id, 'method_id': OLIVINE['method_id'],
                    'confirmation_fingerprint': preview['confirmation_fingerprint']}
        with self.assertRaises(ImportCommandError) as caught:
            self.call('apply_decision', decision={**decision, 'confirmation_fingerprint': 'obsolete'})
        self.assertEqual(caught.exception.code, 'FORMULA_REVIEW_STALE')
        self.call('apply_decision', decision=decision)
        self.assertEqual(list_formula_runs(database), [])

        self.store = ImportWorkspaceStore()
        self.current = self.store.command('restore', {'project_database_path': str(database)})['workspace']
        self.assertFalse(self.current['active']['formula_acceptances'][0]['stale'])
        with patch.dict(OLIVINE, version='changed'):
            self.call('replan')
            self.assertTrue(self.current['active']['formula_acceptances'][0]['stale'])
            with self.assertRaises(ImportCommandError) as blocked:
                self.call('commit')
            self.assertEqual(blocked.exception.code, 'WORKSPACE_NOT_READY')

        with closing(sqlite3.connect(database)) as connection:
            connection.execute("CREATE TRIGGER reject_formula BEFORE INSERT ON calculation_run BEGIN SELECT RAISE(ABORT, 'formula failed'); END")
            with self.assertRaisesRegex(sqlite3.IntegrityError, 'formula failed'):
                self.call('commit')
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM measurement').fetchone()[0], 0)
            connection.execute('DROP TRIGGER reject_formula')
        self.assertEqual(list((database.parent / 'sources').iterdir()), [])

        committed = self.call('commit')
        run_id, = committed['sources'][0]['formula_run_ids']
        run = open_formula_run(database, run_id)
        self.assertEqual(run['status'], 'current')
        self.assertEqual(run['result_manifest']['apfu'], preview['preview']['apfu'])
        self.assertEqual({row['canonical_field']: row['raw_token'] for row in run['measurements']},
                         {'SiO2': '40', 'MgO': '50', 'FeO': '10'})
        with closing(sqlite3.connect(database)) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM measurement WHERE raw_token = '<DL'").fetchone()[0], 1)
        self.assertEqual(self.source.read_bytes(), original)

    def test_formula_batch_confirms_only_reviewed_eligible_rows(self):
        database = self.source.parent / 'project.sqlite'
        self.source.write_text('Analysis,SiO2 [wt.%],MgO [wt.%],FeO [wt.%]\nA1,40,50,10\nA2,40,<DL,10\nA3,39,48,12\nA4,39,48,12\n', encoding='utf-8')
        original = self.source.read_bytes()
        self.current = self.store.command('create', {'project_database_path': str(database),
            'sources': [{'staged_path': str(self.source)}]})
        ids = [row['preview_id'] for row in self.current['active']['plan']['planned_records']]
        request = {'preview_ids': ids[:3], 'method_id': OLIVINE['method_id']}

        def preview():
            session = self.current['session']
            return self.store.command('preview_formula', {'workspace_id': session['workspace_id'],
                'expected_revision': session['draft_revision'], 'source_id': session['active_source_id'], **request})

        ready = preview()
        self.assertEqual(ready['eligible_count'], 2)
        self.assertEqual(ready['rows'][1]['missing_components'], ['MgO'])
        self.assertEqual(ready['rows'][1]['unusable_components'][0]['raw_token'], '<DL')
        decision = {'kind': 'accept_formula_batch', **request, 'confirmation_fingerprint': ready['confirmation_fingerprint']}
        with self.assertRaises(ImportCommandError) as changed:
            self.call('apply_decision', decision={**decision, 'preview_ids': [ids[0], ids[2], ids[3]]})
        self.assertEqual(changed.exception.code, 'FORMULA_REVIEW_STALE')
        self.call('replan')
        with self.assertRaises(ImportCommandError) as stale:
            self.call('apply_decision', decision=decision)
        self.assertEqual(stale.exception.code, 'FORMULA_REVIEW_STALE')
        self.assertEqual(self.current['active']['formula_acceptances'], [])
        self.call('apply_decision', decision={**decision, 'confirmation_fingerprint': preview()['confirmation_fingerprint']})
        self.assertEqual([row['label'] for row in self.current['active']['formula_acceptances']], ['A1', 'A3'])
        self.assertEqual(list_formula_runs(database), [])
        self.assertEqual(self.call('commit')['analysis_count'], 4)
        self.assertEqual({run['analysis_label'] for run in list_formula_runs(database)}, {'A1', 'A3'})
        self.assertEqual(self.source.read_bytes(), original)

    def test_probe_header_warnings_are_not_reused_for_current_mapping(self):
        state = self.store.sessions[self.current['session']['workspace_id']]
        state['sources'][0]['classification']['reasons'] = [{'code': 'CLEAN_TABLE_BLANK_HEADER', 'sheet_name': 'first', 'source_column_index': 1}]
        self.call('get')
        self.assertNotIn('CLEAN_TABLE_BLANK_HEADER', [item['code'] for item in self.current['session']['issues']])

    def test_source_change_blocks_review_and_rejects_decision(self):
        self.source.write_text('changed', encoding='utf-8')
        self.call('get')
        self.assertIn('SOURCE_FINGERPRINT_MISMATCH', self.current['session']['readiness']['blocking_reason_codes'])
        with self.assertRaises(ImportCommandError):
            self.call('apply_decision', decision={'kind': 'source_inclusion', 'included': False, 'reason': 'changed'})

    def test_preview_window_reads_one_verified_source_and_rejects_changed_source(self):
        session = self.current['session']
        params = {'workspace_id': session['workspace_id'], 'source_id': session['active_source_id'],
                  'sheet_name': 'first', 'start_row': 2, 'row_count': 1}
        self.store._inspection_cache.clear()
        with patch.object(import_preview, '_read_delimited', wraps=import_preview._read_delimited) as reader:
            preview = self.store.command('preview_window', params)
        self.assertEqual(reader.call_count, 1)
        self.assertEqual(preview['rows'][0]['values'][-1], '<DL')
        self.source.write_text('Analysis,Fe (wt.%),F (wt.%)\nA1,11,0\n', encoding='utf-8')
        with self.assertRaises(ImportCommandError) as error:
            self.store.command('preview_window', params)
        self.assertEqual(error.exception.code, 'SOURCE_FINGERPRINT_MISMATCH')

    def test_excluded_source_remains_visible_without_contributing_records(self):
        self.call('add_sources', sources=[{'staged_path': str(self.other)}])
        self.call('apply_decision', decision={'kind': 'source_inclusion', 'included': False, 'reason': 'Контрольный файл'})
        source = self.current['session']['sources'][1]
        self.assertFalse(source['included'])
        self.assertEqual(source['exclusion_reason'], 'Контрольный файл')
        self.assertEqual(self.current['session']['plans'][1]['planned_analysis_count'], 0)

    def test_restore_rebuilds_review_from_the_same_sources_with_saved_decisions(self):
        database = self.source.parent / 'project.sqlite'
        self.current = self.store.command('create', {'project_database_path': str(database),
            'sources': [{'staged_path': str(path)} for path in (self.source, self.other)]})
        self.call('apply_decision', decision={'kind': 'source_inclusion', 'included': False, 'reason': 'Контрольный файл'})
        draft_path = Path(str(database) + '.import-draft.json')
        draft = json.loads(draft_path.read_text(encoding='utf-8'))
        self.assertNotIn('inspection', draft['sources'][0])
        self.assertNotIn('plan', draft['sources'][0])
        self.store = ImportWorkspaceStore()
        restored = self.store.command('restore', {'project_database_path': str(database)})['workspace']
        self.assertEqual(restored['session'], self.current['session'])
        self.assertEqual(restored['active']['plan'], self.current['active']['plan'])
        self.call('discard')
        self.assertFalse(draft_path.exists())
        self.assertEqual(self.store.command('restore', {'project_database_path': str(database)}), {'workspace': None})
        self.assertTrue(self.source.exists())
        self.assertTrue(self.other.exists())

    def test_restore_rejects_changed_source_and_unknown_draft_version(self):
        database = self.source.parent / 'project.sqlite'
        params = {'project_database_path': str(database)}
        self.store.command('create', {**params, 'sources': [{'staged_path': str(self.source)}]})
        draft_path = Path(str(database) + '.import-draft.json')
        original_draft = draft_path.read_bytes()
        self.source.write_text('Analysis,SiO2 [wt.%]\nA1,100\n', encoding='utf-8')
        restored = ImportWorkspaceStore()
        with self.assertRaises(ImportCommandError) as caught:
            restored.command('restore', params)
        self.assertEqual(caught.exception.code, 'WORKSPACE_DRAFT_INCOMPATIBLE')
        self.assertEqual(caught.exception.details['cause'], 'SOURCE_FINGERPRINT_MISMATCH')
        self.assertEqual(draft_path.read_bytes(), original_draft)
        draft = json.loads(original_draft)
        draft['schema_version'] = 999
        draft_path.write_text(json.dumps(draft), encoding='utf-8')
        with self.assertRaises(ImportCommandError) as caught:
            restored.command('restore', params)
        self.assertEqual(caught.exception.code, 'WORKSPACE_DRAFT_INCOMPATIBLE')
        self.assertEqual(restored.sessions, {})

    def test_interrupted_cleanup_does_not_restore_an_already_committed_import(self):
        database = self.other.parent / 'project.sqlite'
        params = {'project_database_path': str(database)}
        self.current = self.store.command('create', {**params, 'sources': [{'staged_path': str(self.other)}]})
        draft_path = Path(str(database) + '.import-draft.json')
        old_draft = draft_path.read_bytes()
        self.call('commit')
        self.assertFalse(draft_path.exists())
        draft_path.write_bytes(old_draft)
        self.assertEqual(ImportWorkspaceStore().command('restore', params), {'workspace': None})
        self.assertEqual(list_project_analyses(database)['total'], 2)

    def test_matching_analysis_ids_across_sources_require_review_before_commit(self):
        database = self.source.parent / 'project.sqlite'
        self.source.write_text('Analysis,SiO2 [wt.%]\nB1,39\n', encoding='utf-8')
        self.current = self.store.command('create', {'project_database_path': str(database),
            'sources': [{'staged_path': str(path)} for path in (self.source, self.other)]})
        comparison = self.current['duplicate_comparison']
        self.assertEqual(len(comparison['groups']), 1)
        self.assertEqual([row['source_name'] for row in comparison['groups'][0]], ['first.csv', 'second.csv'])
        with self.assertRaises(ImportCommandError) as caught:
            self.call('commit')
        self.assertEqual(caught.exception.code, 'WORKSPACE_NOT_READY')
        self.assertEqual(list_project_analyses(database)['total'], 0)
        with self.assertRaises(ImportCommandError) as caught:
            self.call('apply_decision', decision={'kind': 'workspace_duplicates', 'fingerprint': 'stale'})
        self.assertEqual(caught.exception.code, 'STALE_DUPLICATE_REVIEW')
        self.call('apply_decision', decision={'kind': 'workspace_duplicates', 'fingerprint': comparison['fingerprint']})
        self.assertTrue(self.current['session']['readiness']['ready_to_commit'])
        self.call('commit')
        self.assertEqual(list_project_analyses(database)['total'], 3)

    def test_sample_assignment_preserves_reported_labels_and_links_by_id(self):
        database = self.source.parent / 'project.sqlite'
        self.source.write_text('Analysis,Sample,SiO2 [wt.%]\nA1,K-17,39\nA2,K-17,40\nA3,K-17,41\n', encoding='utf-8')
        original = self.source.read_bytes()
        self.current = self.store.command('create', {'project_database_path': str(database),
            'sources': [{'staged_path': str(self.source)}]})
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("INSERT INTO sample VALUES ('known-id', 'K-17', '2026-09-01T00:00:00Z')")
        records = self.current['active']['plan']['planned_records']
        self.assertTrue(all(row['sample_association']['sample_id'] is None for row in records))
        selected = [row['preview_id'] for row in records]
        with self.assertRaises(ImportCommandError) as caught:
            self.call('apply_decision', decision={'kind': 'sample_assignment', 'mode': 'new',
                'sample_name': 'K-17', 'preview_ids': [selected[0]]})
        self.assertEqual(caught.exception.code, 'SAMPLE_NAME_EXISTS')
        self.call('apply_decision', decision={'kind': 'sample_assignment', 'mode': 'existing',
            'sample_id': 'known-id', 'preview_ids': [selected[0]]})
        self.call('apply_decision', decision={'kind': 'sample_assignment', 'mode': 'new',
            'sample_name': 'K-17 B', 'preview_ids': [selected[1]]})
        self.call('commit')
        associations = [analysis['sample_association'] for analysis in list_project_analyses(database)['analyses']]
        self.assertEqual([item['reported']['value'] for item in associations], ['K-17', 'K-17', 'K-17'])
        self.assertEqual(associations[0]['sample_id'], 'known-id')
        self.assertEqual(associations[1]['assignment']['sample_name'], 'K-17 B')
        self.assertNotEqual(associations[1]['sample_id'], 'known-id')
        self.assertIsNone(associations[2]['sample_id'])
        self.assertEqual(self.source.read_bytes(), original)

    def test_preview_and_confirm_sample_groups_without_reusing_an_existing_name(self):
        database = self.source.parent / 'project.sqlite'
        original = b'Analysis,Sample,SiO2 [wt.%]\nA1,K-17,39\nA2,K-18,40\nA3, K-18 ,41\nA4,,42\nA5,K-19,43\n'
        self.source.write_bytes(original)
        self.current = self.store.command('create', {'project_database_path': str(database),
            'sources': [{'staged_path': str(self.source)}]})
        state = self.current['session']
        records = self.current['active']['plan']['planned_records']
        scope = {'block_id': records[0]['block_id'], 'field_index': 1,
                 'preview_ids': [record['preview_id'] for record in records]}

        def preview():
            return self.store.command('preview_sample_groups', {
                'workspace_id': state['workspace_id'], 'source_id': state['active_source_id'],
                'expected_revision': self.current['session']['draft_revision'], **scope})

        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("INSERT INTO sample VALUES ('known-id', 'K-17', '2026-09-01T00:00:00Z')")
        blocked = preview()
        self.assertEqual(blocked['conflicts'], ['K-17'])
        self.assertEqual(blocked['groups'], [{'name': 'K-17', 'count': 1}, {'name': 'K-18', 'count': 2},
                                             {'name': 'K-19', 'count': 1}])
        self.assertEqual(blocked['missing'], 1)
        with self.assertRaises(ImportCommandError) as caught:
            self.call('apply_decision', decision={'kind': 'sample_groups', **scope,
                'confirmation_fingerprint': blocked['confirmation_fingerprint']})
        self.assertEqual(caught.exception.code, 'SAMPLE_GROUPS_UNAVAILABLE')
        self.call('apply_decision', decision={'kind': 'sample_assignment', 'mode': 'existing',
            'sample_id': 'known-id', 'preview_ids': scope['preview_ids'][:1]})
        with self.assertRaises(ImportCommandError) as caught:
            self.call('apply_decision', decision={'kind': 'sample_groups', **scope,
                'confirmation_fingerprint': blocked['confirmation_fingerprint']})
        self.assertEqual(caught.exception.code, 'STALE_SAMPLE_ASSIGNMENT')
        review = preview()
        self.assertEqual(review['already_assigned'], 1)
        self.assertEqual(review['conflicts'], [])
        self.call('apply_decision', decision={'kind': 'sample_groups', **scope,
            'confirmation_fingerprint': review['confirmation_fingerprint']})
        self.store = ImportWorkspaceStore()
        self.current = self.store.command('restore', {'project_database_path': str(database)})['workspace']
        self.call('commit')
        associations = [analysis['sample_association'] for analysis in list_project_analyses(database)['analyses']]
        self.assertEqual(associations[0]['sample_id'], 'known-id')
        self.assertEqual(associations[1]['sample_id'], associations[2]['sample_id'])
        self.assertIsNone(associations[3]['sample_id'])
        self.assertNotEqual(associations[1]['sample_id'], associations[4]['sample_id'])
        evidence = associations[2]['assignment']['grouping_evidence']
        self.assertEqual((evidence['row_number'], evidence['source_column_index']), (4, 1))
        self.assertEqual(evidence['raw_value'], ' K-18 ')
        self.assertEqual(self.source.read_bytes(), original)

    def test_confirmed_block_heading_keeps_reported_samples_and_rejects_ambiguous_preambles(self):
        for heading_rows, name in (([['Образец: North']], 'North'),
                                   ([['Sample: North'], ['Sample', 'South']], None)):
            with self.subTest(sample=name):
                source = write_xlsx(self.source.parent / 'headed.xlsx', {'Data': [
                    *heading_rows, ['Analysis', 'Sample', 'SiO2 (wt.%)'],
                    ['A1', None, 38], ['A2', 'Reported', 39], ['A3', None, 40],
                ]})
                original = source.read_bytes()
                database = self.source.parent / f'{name}.sqlite'
                self.current = self.store.command('create', {'project_database_path': str(database),
                    'sources': [{'staged_path': str(source)}]})
                state = self.current['session']
                records = self.current['active']['plan']['planned_records']
                scope = {'block_id': state['active_block_id'], 'group_by': 'heading',
                         'preview_ids': [record['preview_id'] for record in records]}
                review = self.store.command('preview_sample_groups', {
                    'workspace_id': state['workspace_id'], 'source_id': state['active_source_id'],
                    'expected_revision': state['draft_revision'], **scope})
                self.assertEqual(review['reported'], 1)
                self.assertTrue(all(record['sample_association']['sample_id'] is None for record in records))
                decision = {'kind': 'sample_groups', **scope, 'confirmation_fingerprint': review['confirmation_fingerprint']}
                if name is None:
                    self.assertIsNone(review['heading'])
                    self.assertEqual(review['missing'], 2)
                    with self.assertRaises(ImportCommandError) as caught:
                        self.call('apply_decision', decision=decision)
                    self.assertEqual(caught.exception.code, 'SAMPLE_GROUPS_UNAVAILABLE')
                    continue
                self.assertEqual(review['groups'], [{'name': name, 'count': 2}])
                self.call('apply_decision', decision=decision)
                self.call('commit')
                associations = [r['sample_association'] for r in list_project_analyses(database)['analyses']]
                self.assertEqual(associations[0]['sample_id'], associations[2]['sample_id'])
                self.assertEqual(associations[1]['reported']['value'], 'Reported')
                self.assertIsNone(associations[1]['sample_id'])
                self.assertEqual(associations[0]['assignment']['grouping_evidence']['raw_value'], 'Образец: North')
                self.assertEqual(source.read_bytes(), original)

    def test_block_heading_does_not_inherit_the_previous_table_label(self):
        source = write_xlsx(self.source.parent / 'two-blocks.xlsx', {'Data': [
            ['Sample: North'], ['Analysis', 'SiO2 (wt.%)'], ['A1', 39],
            ['Analysis', 'SiO2 (wt.%)'], ['A2', 42],
        ]})
        inspection = import_preview.inspect_source(source)
        first = {'sheet_name': 'Data', 'header_row': 2, 'data_end_row': 3}
        second = {'sheet_name': 'Data', 'header_row': 4, 'data_end_row': 5}
        recipe = {'sections': [first, second]}
        self.assertEqual(block_sample_heading(inspection.sheets[0], first, recipe, inspection.fingerprint)['value'], 'North')
        self.assertIsNone(block_sample_heading(inspection.sheets[0], second, recipe, inspection.fingerprint))

    def test_whitespace_only_excel_rows_do_not_block_workspace_import(self):
        source = write_xlsx(self.source.parent / 'whitespace.xlsx', {'Mica': [
            ['Sample', 'Point', 'SiO2', 'F', 'Cl'],
            [None, None, None, None, '\u00a0'],
            ['S-1', 'A', 40, ' <DL ', ' '],
            [' ', None, None, '\t ', None],
            ['S-1', 'B', 41, 0, None],
            [None, None, None, None, ' '],
        ]})
        original = source.read_bytes()
        database = self.source.parent / 'whitespace.sqlite'
        self.current = self.store.command('create', {'project_database_path': str(database),
            'sources': [{'staged_path': str(source)}]})
        section = self.current['active']['recipe']['sections'][0]
        self.assertEqual((section['data_start_row'], section['data_end_row']), (3, 5))
        # A previous or manual recipe may still include the whitespace at both ends.
        self.call('apply_decision', decision={'kind': 'sections', 'decisions': [
            {'block_id': section['block_id'], 'data_start_row': 2, 'data_end_row': 6}]})
        scope, = self.current['active']['bulk_unit_scopes']
        self.call('apply_bulk_decision', decision={'kind': 'unit', 'unit': 'wt.%',
            'bulk_scope_id': scope['bulk_scope_id']})
        self.assertTrue(self.current['session']['readiness']['ready_to_commit'])
        self.assertEqual([row['row_number'] for row in self.current['active']['plan']['planned_records']], [3, 5])
        session = self.current['session']
        with patch('petrolab.ndjson_service.WORKSPACES', self.store):
            saved = handle_request({'protocol_version': '1.0', 'request_id': str(uuid.uuid4()),
                'command': 'import.workspace.commit', 'payload': {'workspace_id': session['workspace_id'],
                'expected_revision': session['draft_revision']}})
        self.assertNotIn('error', saved)
        first, second = list_project_analyses(database)['analyses']
        first_f = first['measurements']['F']
        self.assertEqual((first_f['raw_token'], first_f['value_status'], first_f['source_cell']),
                         (' <DL ', 'below_detection_limit', 'D3'))
        self.assertEqual(first['measurements']['Cl']['raw_token'], ' ')
        second_f = second['measurements']['F']
        self.assertEqual((second_f['raw_token'], second_f['value_status'], second_f['source_cell']),
                         ('0', 'numeric', 'D5'))
        self.assertEqual(source.read_bytes(), original)
        copied, = (database.parent / 'sources').glob('*.xlsx')
        self.assertEqual(copied.read_bytes(), original)

    def test_isolated_sample_codes_partition_two_tables_without_importing_the_heading(self):
        source = write_xlsx(self.source.parent / 'two-samples.xlsx', {'Data': [
            ['19KL23'], ['Analysis', 'SiO2 (wt.%)', 'MgO (wt.%)'], ['A1', 40, 50], ['A2', 41, 49],
            [None], ['19KL24'], ['Analysis', 'SiO2 (wt.%)', 'MgO (wt.%)'], ['B1', 42, 48], ['B2', 43, 47],
        ]})
        original = source.read_bytes()
        database = self.source.parent / 'headed.sqlite'
        self.current = self.store.command('create', {'project_database_path': str(database),
            'sources': [{'staged_path': str(source)}]})
        records = self.current['active']['plan']['planned_records']
        self.assertEqual([row['row_number'] for row in records], [3, 4, 8, 9])
        for selected, code in ((records[:2], '19KL23'), (records[2:], '19KL24')):
            state = self.current['session']
            scope = {'block_id': selected[0]['block_id'], 'group_by': 'heading',
                     'preview_ids': [row['preview_id'] for row in selected]}
            preview = self.store.command('preview_sample_groups', {
                'workspace_id': state['workspace_id'], 'source_id': state['active_source_id'],
                'expected_revision': state['draft_revision'], **scope})
            self.assertEqual(preview['groups'], [{'name': code, 'count': 2}])
            self.assertEqual(preview['heading']['confidence'], 'isolated_sample_code')
            self.call('apply_decision', decision={'kind': 'sample_groups', **scope,
                'confirmation_fingerprint': preview['confirmation_fingerprint']})
        self.call('commit')
        rows = list_project_analyses(database)['analyses']
        self.assertEqual([row['sample_association']['assignment']['sample_name'] for row in rows],
                         ['19KL23', '19KL23', '19KL24', '19KL24'])
        self.assertEqual(source.read_bytes(), original)

    def test_transposed_range_requires_its_own_units_after_manual_narrowing(self):
        source = write_xlsx(self.source.parent / 'units.xlsx', {'Data': [
            ['Field', 'A', 'Field', 'B'],
            ['SiO2 [wt.%]', 50, 'SiO2 [wt.%]', 51],
            ['MgO [wt.%]', 10, 'MgO [wt.%]', 11],
            ['Sr [ppm]', 12, 'Sr [ppb]', 13],
        ]})
        original = source.read_bytes()
        for column, header, wrong_header, value, unit in [(2, 1, 3, '12', 'ppm'), (4, 3, 1, '13', 'ppb')]:
            with self.subTest(column=column):
                database = self.source.parent / f'column-{column}.sqlite'
                self.current = self.store.command('create', {'project_database_path': str(database),
                    'sources': [{'staged_path': str(source)}]})
                block = self.current['active']['recipe']['sections'][0]['block_id']
                bounds = {'block_id': block, 'data_start_column': column, 'data_end_column': column}
                if column == 4:
                    bounds.update(data_start_row=4, data_end_row=4)
                self.call('apply_decision', decision={'kind': 'sections', 'decisions': [
                    {**bounds, 'header_column': wrong_header}]})
                session = self.current['session']
                self.assertIn('TRANSPOSED_FIELDS_DIFFER', session['readiness']['blocking_reason_codes'])
                self.assertEqual(self.current['active']['plan']['planned_records'], [])
                with self.assertRaises(ImportCommandError) as caught:
                    self.call('commit')
                self.assertEqual(caught.exception.code, 'WORKSPACE_NOT_READY')
                self.assertEqual(list_project_analyses(database)['total'], 0)
                self.call('apply_decision', decision={'kind': 'sections', 'decisions': [
                    {**bounds, 'header_column': header}]})
                self.assertTrue(self.current['session']['readiness']['ready_to_commit'])
                self.call('commit')
                analysis, = list_project_analyses(database)['analyses']
                if column == 4:
                    self.assertEqual(set(analysis['measurements']), {'Sr'})
                sr = analysis['measurements']['Sr']
                self.assertEqual((sr['raw_token'], sr['unit'], sr['source_cell']),
                                 (value, unit, 'B4' if column == 2 else 'D4'))
                self.assertEqual(source.read_bytes(), original)

    def test_manual_transpose_with_blank_corners_drops_row_identity_and_checks_units(self):
        source = write_xlsx(self.source.parent / 'blank-corners.xlsx', {'Data': [
            [None, 'A', None, 'B'],
            ['SiO2 [wt.%]', 50, 'SiO2 [wt.%]', 51],
            ['MgO [wt.%]', 10, 'MgO [wt.%]', 11],
            ['Sr [ppm]', 12, 'Sr [ppb]', 13],
        ]})
        original = source.read_bytes()
        database = self.source.parent / 'blank-corners.sqlite'
        self.current = self.store.command('create', {'project_database_path': str(database),
            'sources': [{'staged_path': str(source)}]})
        section = self.current['active']['recipe']['sections'][0]
        self.assertEqual(section['analysis_identity_policy'], 'source_row')
        bounds = dict(block_id=section['block_id'], orientation='columns_are_analyses',
                      header_row=1, data_start_row=2, data_end_row=4,
                      data_start_column=4, data_end_column=4)
        self.call('apply_decision', decision={'kind': 'sections', 'decisions': [
            {**bounds, 'header_column': 1}]})
        self.assertNotIn('analysis_identity_policy', self.current['active']['recipe']['sections'][0])
        self.assertIn('TRANSPOSED_FIELDS_DIFFER', self.current['session']['readiness']['blocking_reason_codes'])
        self.call('apply_decision', decision={'kind': 'sections', 'decisions': [
            {**bounds, 'header_column': 3}]})
        self.call('commit')
        analysis, = list_project_analyses(database)['analyses']
        sr = analysis['measurements']['Sr']
        self.assertEqual((sr['raw_token'], sr['unit'], sr['source_cell']), ('13', 'ppb', 'D4'))
        self.assertEqual(source.read_bytes(), original)

    def test_transposed_sample_groups_use_physical_row_and_analysis_column(self):
        source = write_xlsx(self.source.parent / 'transposed.xlsx', {'Data': [
            ['All results in weight%'], ['Field', 'A-1', 'A-2'],
            ['SiO2', 50.1, 51.2], ['MgO', 10.2, 9.8], ['FeO', 7.0, 7.4], ['Sample', 'North', 'South'],
        ]})
        original = source.read_bytes()
        database = self.source.parent / 'project.sqlite'
        self.current = self.store.command('create', {'project_database_path': str(database),
            'sources': [{'staged_path': str(source)}]})
        state = self.current['session']
        records = self.current['active']['plan']['planned_records']
        self.assertEqual([record['source_column_number'] for record in records], [2, 3])
        scope = {'block_id': records[0]['block_id'], 'field_index': 5,
                 'preview_ids': [record['preview_id'] for record in records]}
        review = self.store.command('preview_sample_groups', {
            'workspace_id': state['workspace_id'], 'source_id': state['active_source_id'],
            'expected_revision': state['draft_revision'], **scope})
        self.assertEqual(review['groups'], [{'name': 'North', 'count': 1}, {'name': 'South', 'count': 1}])
        self.call('apply_decision', decision={'kind': 'sample_groups', **scope,
            'confirmation_fingerprint': review['confirmation_fingerprint']})
        self.call('commit')
        analyses = list_project_analyses(database)['analyses']
        evidence = [analysis['sample_association']['assignment']['grouping_evidence'] for analysis in analyses]
        self.assertEqual([(item['row_number'], item['source_column_index'], item['raw_value']) for item in evidence],
                         [(6, 1, 'North'), (6, 2, 'South')])
        self.assertEqual(source.read_bytes(), original)

    def test_failed_add_does_not_lose_queue_or_revision(self):
        before = deepcopy(self.current)
        with self.assertRaises(ImportCommandError):
            self.call('add_sources', sources=[{'staged_path': str(self.other)}, {'staged_path': 'missing.xlsx'}])
        self.call('get')
        self.assertEqual(self.current, before)

    def test_point_links_write_reversible_journal_with_exact_sample_scope(self):
        database = self.source.parent / 'project.sqlite'
        text = 'Analysis,Sample,SiO2 [wt.%]\nP1,K-17,39\nP2,K-17,40\nP3,K-17,41\n'
        self.source.write_text(text, encoding='utf-8')
        self.current = self.store.command('create', {'project_database_path': str(database),
            'sources': [{'staged_path': str(self.source)}]})
        records = self.current['active']['plan']['planned_records']
        self.call('apply_decision', decision={'kind': 'sample_assignment', 'mode': 'new',
            'sample_name': 'K-17', 'preview_ids': [record['preview_id'] for record in records[:2]]})
        self.call('commit')

        def call(command, **payload):
            return handle_request({'protocol_version': '1.0', 'request_id': str(uuid.uuid4()), 'command': command,
                'payload': {'project_database_path': str(database), **payload}})

        analyses = list_project_analyses(database)['analyses']
        samples = call('project.samples.list')['result']
        self.assertEqual(samples[0]['analysis_count'], 2)
        sample_id = samples[0]['sample_id']
        ids = [analysis['analysis_id'] for analysis in analyses]
        fields = {'sample_id': sample_id, 'point_name': 'KIV-01', 'link_type': 'same_point', 'actor': 'Иванов'}
        denied = call('analytical_point.create', **fields, analysis_ids=ids[1:])
        self.assertEqual(denied['error']['code'], 'POINT_SAMPLE_MISMATCH')
        point = call('analytical_point.create', **fields, analysis_ids=ids[:2])['result']
        point_id = point['analytical_point_id']
        self.assertEqual(point['journal']['parameters']['analysis_ids'], ids[:2])
        self.assertEqual(point['journal']['inverse_action']['action'], 'unlink_analytical_point')
        self.assertEqual(len(call('analytical_point.analyses', point_id=point_id)['result']), 2)
        change = {'point_id': point_id, 'analysis_id': ids[0], 'actor': 'Иванов'}
        removed = call('analytical_point.link.set', **change)['result']
        self.assertEqual(removed['inverse_action']['parameters']['link_type'], 'same_point')
        undo_fields = {'operation_id': removed['id'], 'actor': 'Иванов'}
        self.assertEqual(call('analytical_point.link.undo', operation_id=point['journal']['id'],
                              actor='Иванов')['error']['code'], 'POINT_LINK_UNDO_CONFLICT')
        self.assertEqual(len(call('analytical_point.analyses', point_id=point_id)['result']), 1)
        inverse = call('operation_journal.undo', **undo_fields)['result']
        self.assertEqual(inverse['parameters']['reverses_operation_id'], removed['id'])
        self.assertFalse(inverse['reversible'])
        self.assertEqual(call('analytical_point.link.undo', **undo_fields)['error']['code'], 'POINT_LINK_UNDO_UNAVAILABLE')
        self.assertEqual(len(call('analytical_point.analyses', point_id=point_id)['result']), 2)
        removed = call('analytical_point.link.set', **change)['result']
        restored = call('analytical_point.link.set', **change, link_type='same_point')['result']
        self.assertEqual(restored['parameters']['analysis_ids'], [ids[0]])
        self.assertEqual(call('analytical_point.link.undo', operation_id=removed['id'],
                              actor='Иванов')['error']['code'], 'POINT_LINK_UNDO_CONFLICT')
        self.assertEqual(len(call('analytical_point.analyses', point_id=point_id)['result']), 2)
        for analysis_id in ids[:2]:
            call('analytical_point.link.set', **{**change, 'analysis_id': analysis_id})
        batch = {'point_id': point_id, 'actor': 'Иванов', 'link_type': 'same_point'}
        rejected = call('analytical_point.link.set', **batch, analysis_ids=ids)
        self.assertEqual(rejected['error']['code'], 'POINT_SAMPLE_MISMATCH')
        self.assertEqual(call('analytical_point.analyses', point_id=point_id)['result'], [])
        journal = call('analytical_point.link.set', **batch, analysis_ids=ids[:2])['result']
        self.assertEqual(journal['parameters']['analysis_ids'], ids[:2])
        self.assertEqual(journal['inverse_action']['parameters']['analysis_ids'], ids[:2])
        self.assertEqual({row['analysis_id'] for row in call('analytical_point.analyses', point_id=point_id)['result']}, set(ids[:2]))
        cancelled = call('analytical_point.link.undo', operation_id=journal['id'], actor='Иванов')['result']
        self.assertEqual(cancelled['action'], 'unlink_analytical_point')
        self.assertEqual(cancelled['parameters']['analysis_ids'], ids[:2])
        self.assertEqual(call('analytical_point.analyses', point_id=point_id)['result'], [])
        self.assertEqual(list_project_analyses(database)['analyses'], analyses)
        self.assertEqual(self.source.read_text(encoding='utf-8'), text)

    def test_single_clean_source_ready_and_discard_only_session(self):
        result = self.store.command('create', {'sources': [{'staged_path': str(self.other)}]})
        session = result['session']
        self.assertTrue(session['readiness']['ready_to_commit'])
        self.assertEqual(result['active']['classification']['mode'], 'clean_table_fast')
        self.store.command('discard', {'workspace_id': session['workspace_id'], 'expected_revision': 0})
        self.assertTrue(self.other.exists())

    def test_bulk_scope_is_revision_bound(self):
        self.current = self.store.command('create', {'sources': [{'staged_path': str(FIXTURE)}]})
        scopes = self.current['active']['bulk_unit_scopes']
        self.assertTrue(scopes)
        self.call('replan')
        with self.assertRaises(ImportCommandError) as caught:
            self.call('apply_bulk_decision', decision={'kind': 'unit', 'unit': 'wt.%', 'bulk_scope_id': scopes[0]['bulk_scope_id']})
        self.assertEqual(caught.exception.code, 'STALE_BULK_SCOPE')

    def test_ndjson_commands_and_session_schema(self):
        response = handle_request({'protocol_version': '1.0', 'request_id': str(uuid.uuid4()),
            'command': 'import.workspace.create', 'payload': {'sources': [{'staged_path': str(self.other)}]}})
        self.assertNotIn('error', response)
        from scripts.validate_contracts import _validate
        schema = json.loads((Path(__file__).resolve().parents[1] / 'schemas/import-workspace-session.schema.json').read_text())
        _validate(response['result']['session'], schema, schema, {})

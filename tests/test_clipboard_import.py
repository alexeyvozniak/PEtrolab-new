"""Copied visible text is not an Excel measurement file."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import unittest
from uuid import uuid4

from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_preview import ImportCommandError, inspect_source, semantic_fingerprint
from petrolab.import_apply import apply_import_plan, open_project
from petrolab.ndjson_service import handle_request


class ClipboardImportTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / 'Clipboard snapshot.cliptsv'
        self.database = self.root / 'project.sqlite'
        # Exact Excel-like record framing: decimal comma, escaped quotes,
        # embedded CRLF/tab inside a quoted cell, interior and trailing empty fields.
        self.raw = ('Analysis\tSiO2 (wt.%)\tF (wt.%)\tComment\r\n'
                    'A1\t40,25\t<0,1\t"quote ""test""\tsecond\r\nline"\r\n'
                    'A2\t0\t\t\r\n').encode('utf-8')
        self.source.write_bytes(self.raw)

    def call(self, operation, **payload):
        return handle_request({'protocol_version': '1.0', 'request_id': str(uuid4()), 'command': operation,
            'payload': {'project_database_path': str(self.database), **payload}})

    def open(self):
        return self.call('import.workspace.create', sources=[{'staged_path': str(self.source),
            'original_display_path': 'Скопированные значения Excel'}])['result']

    @staticmethod
    def args(workspace):
        session = workspace['session']
        return dict(workspace_id=session['workspace_id'], source_id=session['active_source_id'],
                    expected_revision=session['draft_revision'])

    @staticmethod
    def fingerprint(workspace):
        issue = next(i for i in workspace['active']['issues'] if i['code'] == 'CLIPBOARD_MEASUREMENT_REVIEW_REQUIRED')
        return issue['confirmation_fingerprint']

    def acknowledge(self, workspace):
        return self.call('import.workspace.apply_decision', **self.args(workspace),
            decision={'kind': 'clipboard_measurement_review', 'confirmed': True,
                      'confirmation_fingerprint': self.fingerprint(workspace)})['result']

    def test_explicit_review_required_and_exact_payload_survives_managed_copy(self):
        snapshot = inspect_source(self.source)
        self.assertEqual(snapshot.source_format, 'clipboard_tsv')
        self.assertEqual(snapshot.fingerprint, hashlib.sha256(self.raw).hexdigest())
        self.assertEqual(snapshot.sheets[0].rows[1], ('A1', '40,25', '<0,1', 'quote "test"\tsecond\r\nline'))
        self.assertEqual(snapshot.sheets[0].rows[2], ('A2', '0', None, None))
        workspace = self.open()
        self.assertEqual(workspace['session']['sources'][0]['source_kind'], 'clipboard_tsv')
        self.assertIn('CLIPBOARD_MEASUREMENT_REVIEW_REQUIRED', workspace['session']['readiness']['blocking_reason_codes'])
        self.assertEqual(self.call('import.workspace.commit', **self.args(workspace))['error']['code'], 'WORKSPACE_NOT_READY')
        preview = workspace['active']['plan']['planned_records'][0]['preview_id']
        for selector in ({'preview_id': preview}, {'preview_ids': [preview]}):
            blocked = self.call('import.workspace.preview_formula', **self.args(workspace),
                                method_id='formula.olivine.4o', **selector)
            self.assertEqual(blocked['error']['code'], 'CLIPBOARD_MEASUREMENT_REVIEW_REQUIRED')
        # Direct importer cannot bypass the review by skipping the workspace.
        with self.assertRaises(ImportCommandError) as caught:
            apply_import_plan(self.database, self.source, workspace['active']['recipe'])
        self.assertEqual(caught.exception.code, 'CLIPBOARD_MEASUREMENT_REVIEW_REQUIRED')
        workspace = self.acknowledge(workspace)
        self.assertTrue(workspace['session']['readiness']['ready_to_commit'])
        import json
        from scripts.validate_contracts import _validate
        schemas = Path(__file__).resolve().parents[1] / 'schemas'
        for filename, value in (('import-workspace-session.schema.json', workspace['session']),
                                ('import-recipe-v2.schema.json', workspace['active']['recipe'])):
            schema = json.loads((schemas / filename).read_text(encoding='utf-8'))
            _validate(value, schema, schema, {})
        applied = self.call('import.workspace.commit', **self.args(workspace))['result']
        self.assertEqual(applied['analysis_count'], 2)
        rows = self.call('project.analyses.list')['result']['analyses']
        self.assertEqual(rows[0]['measurements']['SiO2']['raw_token'], '40,25')
        self.assertEqual(rows[0]['measurements']['SiO2']['numeric_value'], 40.25)
        self.assertEqual(rows[0]['measurements']['F']['raw_token'], '<0,1')
        self.assertEqual(rows[0]['measurements']['F']['numeric_value'], None)
        self.assertEqual(rows[1]['measurements']['SiO2']['numeric_value'], 0)
        self.assertEqual(rows[1]['measurements']['F']['value_status'], 'missing')
        with closing(open_project(self.database)) as con:
            row = con.execute('SELECT managed_relative_path, display_name, linked_path FROM source_file').fetchone()
            self.assertTrue(row['display_name'].endswith('.cliptsv'))
            self.assertIsNone(row['linked_path'])
            self.assertEqual((self.database.parent / row['managed_relative_path']).read_bytes(), self.raw)
            recipe = con.execute('SELECT recipe_json FROM import_recipe_revision').fetchone()[0]
            self.assertIn('clipboard_measurement_review', recipe)
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_review_is_bound_to_mapping_and_literal_formula_block_cannot_be_waived(self):
        workspace = self.open()
        old = self.fingerprint(workspace)
        workspace = self.acknowledge(workspace)
        block = workspace['active']['recipe']['sections'][0]['block_id']
        changed = self.call('import.workspace.apply_decision', **self.args(workspace),
            decision={'kind': 'mappings', 'decisions': [{'block_id': block, 'source_axis': 'column',
                'source_index': 1, 'target': 'Measurement', 'canonical_field': 'SiO2', 'unit': 'ppm'}]})['result']
        self.assertNotEqual(self.fingerprint(changed), old)
        stale = self.call('import.workspace.apply_decision', **self.args(changed),
            decision={'kind': 'clipboard_measurement_review', 'confirmed': True, 'confirmation_fingerprint': old})
        self.assertEqual(stale['error']['code'], 'CLIPBOARD_MEASUREMENT_REVIEW_REQUIRED')
        self.assertFalse(changed['session']['readiness']['ready_to_commit'])
        self.call('import.workspace.discard', **self.args(changed))
        self.source.write_text('Analysis\tSiO2 (wt.%)\tF (wt.%)\nA1\t=1+2\t4\nA2\t40\t1\n', encoding='utf-8')
        workspace = self.acknowledge(self.open())
        self.assertIn('CLIPBOARD_LITERAL_FORMULA', workspace['session']['readiness']['blocking_reason_codes'])
        self.assertEqual(self.call('import.workspace.commit', **self.args(workspace))['error']['code'], 'WORKSPACE_NOT_READY')

    def test_append_clipboard_to_existing_queue_and_restore_confirmed_draft(self):
        from unittest.mock import patch
        from petrolab.import_workspace import ImportWorkspaceStore
        normal = self.root / 'normal.csv'
        original = b'Analysis,SiO2 [wt.%]\nFILE-1,36\n'
        normal.write_bytes(original)
        with patch('petrolab.ndjson_service.WORKSPACES', ImportWorkspaceStore()):
            workspace = self.call('import.workspace.create', sources=[{'staged_path': str(normal)}])['result']
            workspace = self.call('import.workspace.add_sources', **self.args(workspace),
                                  sources=[{'staged_path': str(self.source)}])['result']
            self.assertEqual([x['source_kind'] for x in workspace['session']['sources']], ['csv', 'clipboard_tsv'])
            self.assertFalse(workspace['session']['readiness']['ready_to_commit'])
            self.assertEqual(self.call('import.workspace.commit', **self.args(workspace))['error']['code'], 'WORKSPACE_NOT_READY')
            workspace = self.acknowledge(workspace)
            self.assertTrue(workspace['session']['readiness']['ready_to_commit'])
            provenance = workspace['active']['recipe']['global_decisions']['clipboard_measurement_review']
        with patch('petrolab.ndjson_service.WORKSPACES', ImportWorkspaceStore()):
            restored = self.call('import.workspace.restore')['result']['workspace']
            self.assertEqual(restored['active']['recipe']['global_decisions']['clipboard_measurement_review'], provenance)
            self.assertTrue(restored['session']['readiness']['ready_to_commit'])
            saved = self.call('import.workspace.commit', **self.args(restored))['result']
            self.assertEqual(saved['analysis_count'], 3)
            self.assertEqual(self.call('project.analyses.list')['result']['total'], 3)
        self.assertEqual(normal.read_bytes(), original)
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_reject_ragged_or_csv_text_and_linked_mode(self):
        for text in ('A\tB\n1', 'A,B\n1,2', 'A\tB\n1\t"unclosed'):
            self.source.write_text(text, encoding='utf-8')
            with self.assertRaises(ImportCommandError) as caught:
                inspect_source(self.source)
            self.assertEqual(caught.exception.code, 'CLIPBOARD_SOURCE_INVALID')
        self.source.write_bytes(self.raw)
        recipe = self.open()['active']['recipe']
        recipe['ownership_mode'] = 'linked_external'
        recipe['semantic_fingerprint'] = semantic_fingerprint(recipe)
        with self.assertRaises(ImportCommandError) as caught:
            apply_import_plan(self.database, self.source, recipe)
        self.assertEqual(caught.exception.code, 'RECIPE_SCHEMA_INCOMPATIBLE')

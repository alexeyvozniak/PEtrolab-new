"""AT-02/03: repeated field names are not unique physical cell keys."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from petrolab.desktop_workflow import list_project_analyses
from petrolab.import_workspace import ImportWorkspaceStore
from real_world_fixtures import write_xlsx


class ExcelRepeatedHeadersTests(unittest.TestCase):
    def test_workspace_commit_keeps_each_repeated_header_and_token(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'project.sqlite'
            source = write_xlsx(Path(directory) / 'repeats.xlsx', {'Data': [
                ['Analysis', 'Zr (ppm)', 'Zr (ppm)', 'Hf (ppm)'],
                ['A-1', 42, 43, 2],
                ['A-2', 0, '<0.05', None],
            ]})
            before = source.read_bytes()
            store = ImportWorkspaceStore()
            session = store.command('create', {
                'project_database_path': str(database), 'sources': [{'staged_path': str(source)}],
            })['session']
            self.assertTrue(session['readiness']['ready_to_commit'])
            saved = store.command('commit', {
                'workspace_id': session['workspace_id'], 'expected_revision': session['draft_revision'],
            })
            self.assertEqual((saved['analysis_count'], saved['measurement_count']), (2, 6))
            first, second = list_project_analyses(database)['analyses']
            self.assertEqual([(m['source_cell'], m['raw_token'], m['source_header'])
                              for m in first['measurement_list']], [
                ('B2', '42', 'Zr (ppm)'), ('C2', '43', 'Zr (ppm)'), ('D2', '2', 'Hf (ppm)')])
            zero, below, blank = second['measurement_list']
            self.assertEqual((zero['numeric_value'], zero['source_cell']), (0, 'B3'))
            self.assertEqual((below['value_status'], below['detection_limit'], below['source_cell']),
                             ('below_detection_limit', 0.05, 'C3'))
            self.assertIsNone(blank['raw_token'])
            with closing(sqlite3.connect(database)) as conn:
                self.assertEqual(conn.execute(
                    'SELECT source_cell, source_header, raw_token FROM source_cell_provenance '
                    'WHERE source_row_number = 3 ORDER BY source_column_index').fetchall(),
                    [('B3', 'Zr (ppm)', '0'), ('C3', 'Zr (ppm)', '<0.05'), ('D3', 'Hf (ppm)', None)])
                self.assertEqual(conn.execute(
                    'SELECT COUNT(*), COUNT(source_column_name) FROM source_row_provenance').fetchone(),
                    (6, 2))
                self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])
            self.assertEqual(before, source.read_bytes())

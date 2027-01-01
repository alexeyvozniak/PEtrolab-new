from __future__ import annotations

import hashlib
from pathlib import Path
import struct
import tempfile
import unittest
import uuid

from petrolab.ndjson_service import handle_request


def _biff_record(code, data=b''):
    return struct.pack('<HH', code, len(data)) + data


def _biff8_bof(kind):
    return _biff_record(0x0809, struct.pack('<HHHHII', 0x0600, kind, 0x0DBB, 0x07CC, 0x41, 0x06))


def _label(row, column, value):
    return _biff_record(0x0204, struct.pack('<HHHHB', row, column, 0, len(value), 0) + value.encode('ascii'))


def _number(row, column, value):
    return _biff_record(0x0203, struct.pack('<HHHd', row, column, 0, value))


def _formula(row, column, value):
    # Synthetic BIFF8 FORMULA with a ptgInt token and a numeric cached result.
    return _biff_record(0x0006, struct.pack('<HHHdHIH', row, column, 0, float(value), 0, 0, 3)
                        + struct.pack('<BH', 0x1e, value))


def _sheet(rows):
    return _biff8_bof(0x0010) + b''.join(rows) + _biff_record(0x000a)


def _workbook(sheets):
    def bounds(name, offset):
        data = name.encode('ascii')
        return _biff_record(0x0085, struct.pack('<IBBBB', offset, 0, 0, len(data), 0) + data)
    header = _biff8_bof(5)
    eof = _biff_record(0x000a)
    offset = len(header) + len(eof) + sum(len(bounds(n, 0)) for n, _ in sheets)
    directories = []
    for name, sheet in sheets:
        directories.append(bounds(name, offset))
        offset += len(sheet)
    return header + b''.join(directories) + eof + b''.join(sheet for _, sheet in sheets)


class LegacyFormulaGuardTests(unittest.TestCase):
    def test_numeric_formula_cache_is_not_a_measured_concentration(self):
        # Both worksheets have the same cell address. Only the second stores a formula.
        headers = [_label(0, 0, 'Analysis'), _label(0, 1, 'SiO2 (wt.%)')]
        value = _workbook([
            ('Literals', _sheet(headers + [_label(1, 0, 'A'), _number(1, 1, 40)])),
            ('Formulas', _sheet(headers + [_label(1, 0, 'B'), _formula(1, 1, 42)])),
        ])
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'probe.xls'
            database = Path(folder) / 'project.sqlite'
            source.write_bytes(value)
            before = hashlib.sha256(value).digest()

            def call(command, **payload):
                return handle_request({'protocol_version': '1.0', 'request_id': str(uuid.uuid4()),
                    'command': command, 'payload': {'project_database_path': str(database), **payload}})

            workspace = call('import.workspace.create', sources=[{'staged_path': str(source)}])['result']
            problems = [i for i in workspace['active']['issues'] if i['code'] == 'FORMULA_IN_MEASURED_FIELD']
            self.assertEqual([(i['sheet_name'], i['source_cell']) for i in problems], [('Formulas', 'B2')])
            ctx = {'workspace_id': workspace['session']['workspace_id'],
                   'source_id': workspace['session']['active_source_id'],
                   'expected_revision': workspace['session']['draft_revision']}
            self.assertEqual(call('import.workspace.commit', **ctx)['error']['code'], 'WORKSPACE_NOT_READY')
            self.assertEqual(call('project.analyses.list')['result']['total'], 0)
            recipe = workspace['active']['recipe']
            section = next(s for s in recipe['sections'] if s['sheet_name'] == 'Formulas')
            # Excluding the non-analytical sheet is the user's explicit decision.
            revised = call('import.workspace.apply_decision', **ctx,
                decision={'kind': 'sections', 'decisions': [{'block_id': section['block_id'], 'enabled': False}]})['result']
            ctx['expected_revision'] = revised['session']['draft_revision']
            self.assertEqual(call('import.workspace.commit', **ctx)['result']['analysis_count'], 1)
            rows = call('project.analyses.list')['result']['analyses']
            self.assertEqual(rows[0]['measurement_list'][0]['numeric_value'], 40)
            self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), before)

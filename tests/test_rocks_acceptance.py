"""Independent, synthetic-only integration fixtures for the Rocks module."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch
from uuid import uuid4

from petrolab.import_apply import MIGRATIONS, open_project
from petrolab.import_preview import ImportCommandError
from petrolab.import_workspace import ImportWorkspaceStore
from petrolab.ndjson_service import handle_request

FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures' / 'rocks-acceptance'
SCIENCE = ('analysis', 'measurement', 'analysis_source_metadata', 'analysis_import_semantics', 'sample')
ROCKS = ('rock_type', 'rock_type_revision', 'rock_assignment_revision', 'analysis_domain_revision')


def rows(database, sql, args=()):
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
        return db.execute(sql, args).fetchall()


def snapshot(database, names):
    return {name: rows(database, f'SELECT * FROM {name} ORDER BY rowid') for name in names}


def request(database, command, **payload):
    return handle_request({'protocol_version': '1.0', 'request_id': str(uuid4()), 'command': command,
                          'payload': {'project_database_path': str(database), **payload}})


class RocksAcceptanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / 'project.sqlite'
        self.sources = self.root / 'input'
        self.sources.mkdir()
        self.old = self.root / 'migrations'
        self.old.mkdir()
        for file in MIGRATIONS.glob('*.sql'):
            if int(file.name.split('_')[0]) <= 25:
                shutil.copyfile(file, self.old / file.name)
        self.ids = {}
        # Build a real pre-upgrade project using public importer operations and
        # explicit researcher decisions. The shared label is deliberately NOT a key.
        with patch('petrolab.import_apply.MIGRATIONS', self.old):
            for name, sample, predicate in [
                ('kola-xrf.csv', 'QA Kola', 'all'), ('kola-eds.csv', 'QA Kola', 'all'),
                ('tuff-xrf.csv', 'QA Tuff', 'first')]:
                path = self.sources / name
                shutil.copyfile(FIXTURES / name, path)
                store = ImportWorkspaceStore()
                state = store.command('create', {'project_database_path': str(self.db),
                    'sources': [{'staged_path': str(path)}]})

                def command(operation, **params):
                    session = state['session']
                    return store.command(operation, {'workspace_id': session['workspace_id'],
                        'expected_revision': session['draft_revision'], 'source_id': session['active_source_id'], **params})
                planned = state['active']['plan']['planned_records']
                self.assertTrue(all(r['sample_association']['sample_id'] is None for r in planned))
                choice = ({'mode': 'existing', 'sample_id': self.ids[sample]} if sample in self.ids
                          else {'mode': 'new', 'sample_name': sample})
                state = command('apply_decision', decision={'kind': 'sample_assignment', **choice,
                    'preview_ids': [r['preview_id'] for r in (planned if predicate == 'all' else planned[:1])]})
                command('commit')
                [(self.ids[sample],)] = rows(self.db, 'SELECT sample_id FROM sample WHERE sample_name=?', (sample,))
        self.aid = {json.loads(identity)[0]: pk for pk, identity in rows(self.db, 'SELECT analysis_id,identity_json FROM analysis')}

    def ok(self, command, **params):
        result = request(self.db, command, **params)
        self.assertIn('result', result, result)
        return result['result']

    def test_scientific_evidence_and_unlinked_same_label(self):
        self.assertEqual(len(self.aid), 5)
        semantics = {pk: json.loads(sem) for pk, sem in rows(self.db,
                    'SELECT analysis_id,sample_association_json FROM analysis_import_semantics')}
        self.assertEqual({s['reported']['value'] for s in semantics.values()}, {'QA-17'})
        self.assertNotEqual(self.ids['QA Kola'], self.ids['QA Tuff'])
        for key in ('QA-X1', 'QA-X2', 'QA-E1'):
            self.assertEqual(semantics[self.aid[key]]['sample_id'], self.ids['QA Kola'])
        self.assertEqual(semantics[self.aid['QA-T1']]['sample_id'], self.ids['QA Tuff'])
        self.assertIsNone(semantics[self.aid['QA-T2']]['sample_id'])
        expected = {'QA-X1': ('0', None, None), 'QA-X2': ('<0.2', 'below_detection_limit', .2),
                    'QA-E1': ('26', None, None), 'QA-T1': (None, 'missing', None),
                    'QA-T2': ('<DL', 'below_detection_limit', None)}
        for key, values in expected.items():
            [(token, q, dl)] = rows(self.db, "SELECT raw_token,qualifier,detection_limit FROM measurement "
                                               "WHERE analysis_id=? AND canonical_field='MgO'", (self.aid[key],))
            self.assertEqual((token or None, q, dl), values)
        labels = {key: rows(self.db, "SELECT raw_token,source_cell FROM analysis_source_metadata "
                            "WHERE analysis_id=? AND canonical_field='Rock'", (pk,)) for key, pk in self.aid.items()}
        self.assertEqual(labels['QA-X1'], [('айликит', 'C2')])
        self.assertEqual(labels['QA-X2'], [('флогопитовый карбонатит', 'C3')])
        self.assertEqual(labels['QA-T1'], [('изменённый туф', 'C2')])
        for path in self.sources.glob('*.csv'):
            self.assertEqual(sha256(path.read_bytes()).digest(), sha256((FIXTURES / path.name).read_bytes()).digest())

    def _open_old_rocks_pilot(self):
        for old, new in (('0026_rock_registry.sql', '0027_rock_registry.sql'),
                         ('0027_rock_cohort_origin.sql', '0028_rock_cohort_origin.sql')):
            shutil.copyfile(MIGRATIONS / new, self.old / old)
        with patch('petrolab.import_apply.MIGRATIONS', self.old):
            result = self.ok('project.rocks.analysis_domain.save', analysis_id=self.aid['QA-X1'],
                             domain='whole-rock', author='QA', basis='XRF', expected_revision=0)
            self.assertTrue(result)

    def test_known_rocks_pilot_and_unmodified_backup_upgrade_to_combined_schema(self):
        self._open_old_rocks_pilot()
        before = snapshot(self.db, SCIENCE + ROCKS + ('rock_cohort_origin',))
        history = rows(self.db, 'SELECT * FROM schema_migration ORDER BY version')
        earlier = set(self.root.glob('project.sqlite.before-v26-*.bak'))
        with closing(open_project(self.db, existing_only=True)):
            pass
        self.assertEqual(snapshot(self.db, before), before)
        self.assertEqual(rows(self.db, 'SELECT project_schema_version FROM project_meta'), [(28,)])
        self.assertEqual(rows(self.db, 'SELECT * FROM publication_source'), [])
        self.assertEqual(rows(self.db, 'SELECT * FROM analysis_publication'), [])
        self.assertEqual(rows(self.db, 'SELECT applied_at FROM schema_migration WHERE version >= 27'),
                         [(timestamp,) for _, timestamp in history[-2:]])
        [backup] = set(self.root.glob('project.sqlite.before-v26-*.bak')) - earlier
        self.assertEqual(snapshot(backup, before), before)
        self.assertEqual(rows(backup, 'SELECT * FROM schema_migration ORDER BY version'), history)
        final_bytes = self.db.read_bytes()
        with closing(open_project(self.db, existing_only=True)):
            pass
        self.assertEqual(self.db.read_bytes(), final_bytes)

    def test_partial_rocks_pilot_fails_closed(self):
        self._open_old_rocks_pilot()
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("DROP TRIGGER rock_cohort_no_update")
        before = self.db.read_bytes()
        with self.assertRaises(ImportCommandError) as err:
            open_project(self.db, existing_only=True)
        self.assertEqual(err.exception.code, 'PROJECT_SCHEMA_UNSUPPORTED')
        self.assertEqual(self.db.read_bytes(), before)

    def test_failed_upgrade_is_atomic_and_its_backup_is_usable(self):
        before = snapshot(self.db, SCIENCE + ('schema_migration','project_meta'))
        (self.old / '0026_injected_failure.sql').write_text(
            'CREATE TABLE qa_fault_probe(x INTEGER);\nSELECT * FROM qa_deliberately_absent;\n', encoding='utf-8')
        with patch('petrolab.import_apply.MIGRATIONS', self.old), self.assertRaises(ImportCommandError) as err:
            open_project(self.db)
        self.assertEqual(err.exception.code, 'PROJECT_MIGRATION_FAILED')
        [backup] = self.root.glob('project.sqlite.before-v26-*.bak')
        for path in (self.db, backup):
            self.assertEqual(snapshot(path, before), before)
            self.assertEqual(rows(path, "SELECT name FROM sqlite_master WHERE name='qa_fault_probe'"), [])
            self.assertEqual(rows(path, 'PRAGMA integrity_check'), [('ok',)])
            self.assertEqual(rows(path, 'PRAGMA foreign_key_check'), [])

    def roundtrip(self, tables):
        expected = snapshot(self.db, tables)
        archive = self.root / 'qa.petrolab'
        dest = self.root / 'restored'
        manifest = self.ok('project.archive.export', level='project_sources', output_path=str(archive))['manifest']
        self.ok('project.archive.restore', archive_path=str(archive), destination_path=str(dest))
        assets = [entry for entry in manifest['files'] if entry['path'] != 'project.sqlite']
        self.assertCountEqual(
            [sha256((dest / e['path']).read_bytes()).hexdigest() for e in assets],
            [sha256(source.read_bytes()).hexdigest() for source in self.sources.glob('*.csv')])
        self.assertEqual(snapshot(dest / 'project.sqlite', tables), expected)
        self.assertEqual(rows(dest / 'project.sqlite', 'PRAGMA foreign_key_check'), [])
        self.assertEqual(snapshot(self.db, tables), expected)

    def test_archive_roundtrip_of_legacy_inputs(self):
        with patch('petrolab.import_apply.MIGRATIONS', self.old):
            self.roundtrip(SCIENCE)

    def require_rocks(self):
        if not list(MIGRATIONS.glob('0027_rock_registry.sql')):
            self.skipTest('Integration gate requires migration 0027 (legacy-fixture mode).')

    def test_rocks_scientific_workflows_and_restored_history(self):
        self.require_rocks()
        before = snapshot(self.db, SCIENCE)
        with closing(open_project(self.db)):
            pass
        self.assertEqual(snapshot(self.db, SCIENCE), before)
        self.assertTrue(all(not data for data in snapshot(self.db, ROCKS).values()))
        [backup] = self.root.glob('project.sqlite.before-v26-*.bak')
        self.assertEqual(snapshot(backup, SCIENCE), before)
        self.assertEqual(rows(backup, 'SELECT MAX(version) FROM schema_migration'), [(25,)])
        registry = self.ok('project.rocks.list')
        self.assertEqual(registry['unlinked_analysis_count'], 1)
        by_name = {s['sample_name']: s for s in registry['samples']}
        self.assertEqual(by_name['QA Kola']['definition_state'], 'conflicting_sources')
        self.assertEqual(by_name['QA Kola']['unknown_count'], 3)
        self.assertEqual(by_name['QA Tuff']['unknown_count'], 1)
        base = {'author': 'QA synthetic operator', 'basis': 'explicit QA decision'}
        for key, domain in [('QA-X1', 'whole-rock'), ('QA-X2', 'whole-rock'), ('QA-E1', 'mineral')]:
            self.ok('project.rocks.analysis_domain.save', analysis_id=self.aid[key], domain=domain,
                    expected_revision=0, **base)
        card = self.ok('project.rocks.sample', sample_id=self.ids['QA Kola'])
        self.assertEqual({a['analysis_id'] for a in card['analyses'] if a['domain']=='whole-rock'},
                         {self.aid['QA-X1'], self.aid['QA-X2']})
        self.assertEqual({a['analysis_id'] for a in card['analyses'] if a['domain']=='mineral'}, {self.aid['QA-E1']})
        self.assertEqual(len(card['raw_names']), 3)
        self.assertEqual(card['assignments'], [])
        s = dict(scheme_id='project', scheme_version='QA-only', **base)
        for rid, ru in [('qa-meta','метасоматит'), ('qa-tuff','туф')]:
            self.ok('project.rocks.type.save', rock_type_id=rid, name_ru=ru, expected_revision=0, **s)
        assignment = dict(sample_id=self.ids['QA Tuff'], confidence='synthetic', **s)
        for purpose, status, rid in [('observed','accepted','qa-meta'), ('protolith','hypothesis','qa-tuff')]:
            self.ok('project.rocks.assignment.save', purpose=purpose, status=status, rock_type_id=rid,
                    expected_revision=0, expected_type_revision=1, **assignment)
        saved = snapshot(self.db, ROCKS)
        for params, code in [
            (dict(expected_revision=0), 'ROCK_REVISION_CONFLICT'),
            (dict(expected_revision=1, evidence=[{'kind':'analysis','id':self.aid['QA-X1']}]), 'ROCK_EVIDENCE_UNAVAILABLE')]:
            response = request(self.db, 'project.rocks.assignment.save', purpose='observed', status='accepted',
                               rock_type_id='qa-meta', **params, **assignment)
            self.assertEqual(response.get('error', {}).get('code'), code, response)
            self.assertEqual(snapshot(self.db, ROCKS), saved)
        self.ok('project.rocks.type.save', rock_type_id='qa-meta', name_ru='уточнённый тип QA',
                expected_revision=1, **s)
        card = self.ok('project.rocks.sample', sample_id=self.ids['QA Tuff'])
        history = {(a['purpose'], a['status'], a['name_ru'], a['type_revision']) for a in card['assignments']}
        self.assertEqual(history, {('observed','accepted','метасоматит',1), ('protolith','hypothesis','туф',1)})
        self.assertEqual(snapshot(self.db, SCIENCE), before)
        self.roundtrip(SCIENCE + ROCKS)

    def test_two_writers_cannot_accept_stale_domain(self):
        self.require_rocks()
        with closing(open_project(self.db)):
            pass
        expected = snapshot(self.db, SCIENCE)
        aid = self.aid['QA-X1']
        barrier = Barrier(2)

        def propose(domain):
            barrier.wait(timeout=10)
            return request(self.db, 'project.rocks.analysis_domain.save', analysis_id=aid, domain=domain,
                           expected_revision=0, author='QA ' + domain, basis='two explicit concurrent decisions')

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(propose, ['whole-rock', 'unknown']))
        winners = [r['result'] for r in responses if 'result' in r]
        self.assertEqual(len(winners), 1, responses)
        self.assertEqual([r['error']['code'] for r in responses if 'error' in r], ['ROCK_REVISION_CONFLICT'])
        self.assertEqual(rows(self.db, 'SELECT analysis_id,revision,domain FROM analysis_domain_revision'),
                         [(aid, 1, winners[0]['domain'])])
        self.assertEqual(snapshot(self.db, SCIENCE), expected)

    def test_incomplete_v26_invariant_guards_block_open_export_and_restore(self):
        self.require_rocks()
        from petrolab.project_archive import export_project_archive
        with closing(open_project(self.db)):
            pass
        for trigger in ('rock_accept_guard', 'analysis_domain_revision_no_update'):
            with self.subTest(trigger=trigger):
                # Isolated fixtures simulate a project saved by an incomplete
                # prior build, not a damaged user's database.
                partial = self.root / (trigger + '.sqlite')
                with closing(sqlite3.connect(self.db)) as original, closing(sqlite3.connect(partial)) as copy:
                    original.backup(copy)
                    copy.execute(f'DROP TRIGGER {trigger}')
                before = partial.read_bytes()
                old_archive = self.root / (trigger + '-previous-build.petrolab')
                # Simulate the project's older archive creator (v26 was recorded
                # without this invariant). All manifest/hash checks still run.
                with patch('petrolab.project_archive.open_project', sqlite3.connect):
                    export_project_archive(partial, str(old_archive), 'project')
                restored = self.root / (trigger + '-restore')
                exported = self.root / (trigger + '-new.petrolab')
                for cmd, params in [
                    ('project.rocks.list', {}),
                    ('project.archive.export', {'level': 'project', 'output_path': str(exported)}),
                    ('project.archive.restore', {'archive_path': str(old_archive), 'destination_path': str(restored)})]:
                    response = request(partial, cmd, **params)
                    self.assertEqual(response.get('error', {}).get('code'), 'PROJECT_SCHEMA_UNSUPPORTED', (cmd, trigger))
                self.assertEqual(partial.read_bytes(), before)
                self.assertFalse(restored.exists())
                self.assertFalse(exported.exists())

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from petrolab.clean_table import classify_clean_table
from petrolab.import_preview import inspect_source
from petrolab.import_apply import apply_import_plan
from petrolab.ndjson_service import handle_request


class PublicationLinkTests(unittest.TestCase):
    def test_exact_members_conflict_search_undo_and_unchanged_sources(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            db = root / 'project.sqlite'
            files = {'first.csv': 'Analysis,SiO2 [wt.%],DOI\nA,40,10.1234/Example\nX,44,10.1234/other\n',
                     'second.csv': 'Analysis,SiO2 [wt.%]\nA,41\nB,42\nC,43\n'}
            for name, data in files.items():
                path = root / name
                path.write_text(data, encoding='utf8')
                apply_import_plan(db, path, classify_clean_table(inspect_source(path))['recipe'])

            def call(command, **params):
                return handle_request(dict(protocol_version='1.0', request_id=str(uuid4()), command=command,
                                           payload=dict(project_database_path=str(db), **params)))

            def search(**kwargs):
                return call('analysis.query', **kwargs)['result']['analyses']

            baseline = call('project.analyses.list')['result']
            ids = [r['analysis_id'] for r in search(source='second.csv')]
            self.assertEqual(len(ids), 3)
            chosen = [ids[0], ids[2]]
            description = dict(title='Апатиты', authors='Иванов', year='2021', doi='https://doi.org/10.1234/EXAMPLE')
            args = dict(analysis_ids=chosen, linked=True, description=description, actor='QA')
            review = 'publication.links.review'
            apply = 'publication.links.apply'
            for bad in [dict(url='file:///local'), dict(doi='bad'), dict(year='2022')]:
                self.assertIn('error', call(review, **{**args, 'description': bad}))
            checked = call(review, **args)['result']
            self.assertEqual([m['analysis_id'] for m in checked['members']], chosen)
            self.assertEqual(checked['change_count'], 2)
            args['fingerprint'] = checked['fingerprint']
            self.assertIn('error', call(apply, **{**args, 'analysis_ids': ids}))
            self.assertEqual(call('publication.sources')['result'], [])
            entry = call(apply, **args)['result']
            self.assertIn('error', call(apply, **args))
            publication, = call('publication.sources', query='doi:10.1234/Example')['result']
            self.assertEqual(publication['doi'], '10.1234/example')
            self.assertEqual(len(search(query='https://doi.org/10.1234/example')), 3)
            sid = publication['source_id']
            self.assertEqual({row['analysis_id'] for row in search(source_id=sid)}, set(chosen))
            self.assertEqual(len(search(publication_year='2021', source='Иванов')), 2)
            conflict = call(review, **{**args, 'description': {**description, 'title': 'Барит'}})['result']
            self.assertEqual(conflict['conflict']['title'], 'Барит')
            self.assertEqual(conflict['description']['title'], 'Апатиты')
            remove = dict(source_id=sid, linked=False, analysis_ids=chosen[:1], actor='QA')
            undo_id = call(apply, **remove, fingerprint=call(review, **remove)['result']['fingerprint'])['result']['id']
            self.assertEqual(len(search(source_id=sid)), 1)
            self.assertIn('error', call('operation_journal.undo', operation_id=entry['id'], actor='QA'))
            self.assertIn('result', call('operation_journal.undo', operation_id=undo_id, actor='QA'))
            self.assertEqual(len(search(source_id=sid)), 2)
            self.assertEqual(call('project.analyses.list')['result'], baseline)
            for name, data in files.items():
                self.assertEqual((root / name).read_text(encoding='utf8'), data)

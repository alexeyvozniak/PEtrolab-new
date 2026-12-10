from contextlib import closing
from copy import deepcopy
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from petrolab.import_preview import ImportCommandError, create_import_plan, inspect_source, semantic_fingerprint
from petrolab.import_workspace import ImportWorkspaceStore
from real_world_fixtures import transposed_weight_percent, write_xlsx


class ImportDomainTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / 'project.sqlite'
        self.path = write_xlsx(self.root/'chem.xlsx', {
            'XRF': [['Analysis', 'Sample', 'Rock', 'Method', 'SiO2 [wt.%]'],
                    ['A1', 'K-17', 'old name', 'XRF', '0'],
                    ['A2', 'K-17', 'new name', 'ICP-MS', '<0.02'],
                    ['A3', 'K-17', 'new name', 'XRF', 'n.d.'],
                    ['A4', 'K-17', 'granite', 'XRF', 48]],
            'mineral': [['Analysis', 'Sample', 'Rock', 'Mineral', 'Method', 'SiO2 [wt.%]'],
                        ['EP1', 'K-17', 'whole-rock', 'mica', 'EPMA', 50]]})
        self.store = ImportWorkspaceStore()
        self.current = self.store.command('create', {'project_database_path':str(self.db),
                                    'sources':[{'staged_path':str(self.path)}]})

    @property
    def plan(self):
        return self.current['active']['plan']

    def _cmd(self, op, **args):
        s = self.current['session']
        self.current = self.store.command(op, {'workspace_id': s['workspace_id'],
            'expected_revision':s['draft_revision'], 'source_id':s['active_source_id'], **args})
        return self.current

    def _decision(self, domain, indexes):
        records = [r for r in self.plan['planned_records'] if r['sheet_name'] == 'XRF']
        bid = records[0]['block_id']
        block = next(b for b in self.plan['block_summaries'] if b['block_id'] == bid)
        return {'kind':'analysis_domain', 'block_id':bid, 'scope_fingerprint':block['domain_scope_fingerprint'],
            'domain':domain, 'author':'Analyst', 'basis':'Lab protocol: marked aliquots',
            'preview_ids':[records[i]['preview_id'] for i in indexes]}

    def test_exact_mixed_block_rows_persist_without_inference_or_rock_assignment(self):
        self.assertEqual(self.plan['summary']['analysis_domain_counts']['unknown'], 5)
        self.assertEqual(self.plan['planned_records'][0]['reported_rock']['raw_token'], 'old name')
        self.assertEqual(self.plan['planned_records'][0]['reported_rock']['column'], 2)
        for domain, indexes in [('whole-rock',[0,1]), ('mineral',[2]), ('other',[3])]:
            self._cmd('apply_decision', decision=self._decision(domain,indexes))
        self.assertEqual(self.plan['summary']['analysis_domain_counts'],
                         {'unknown':1, 'mineral':1, 'whole-rock':2, 'other':1})
        original = self.path.read_bytes()
        self._cmd('commit')
        self.assertEqual(self.path.read_bytes(),original)
        with closing(sqlite3.connect(self.db)) as db:
            rows = db.execute("""SELECT a.analysis_id, a.sheet_name, a.source_row_number,
              COALESCE(d.domain,'unknown'), m.raw_token, m.source_cell, sm.raw_token, sm.source_cell
              FROM analysis a LEFT JOIN analysis_domain_revision d USING(analysis_id)
              JOIN measurement m USING(analysis_id) JOIN analysis_source_metadata sm USING(analysis_id)
              WHERE sm.canonical_field='Rock' ORDER BY a.sheet_name,a.source_row_number""").fetchall()
            self.assertEqual(len({r[0] for r in rows}),5)
            self.assertEqual([r[1:] for r in rows], [
                ('XRF',2,'whole-rock','0','E2','old name','C2'),
                ('XRF',3,'whole-rock','<0.02','E3','new name','C3'),
                ('XRF',4,'mineral','n.d.','E4','new name','C4'),
                ('XRF',5,'other','48','E5','granite','C5'),
                ('mineral',2,'unknown','50','F2','whole-rock','C2')])
            self.assertEqual(db.execute('SELECT DISTINCT revision, author, basis FROM analysis_domain_revision').fetchall(),
                             [(1,'Analyst','Lab protocol: marked aliquots')])
            self.assertEqual(db.execute('SELECT count(*) FROM rock_assignment_revision').fetchone()[0],0)

    def test_reject_foreign_duplicate_or_stale_ids_and_invalid_input(self):
        good=self._decision('whole-rock',[0])
        foreign=next(r for r in self.plan['planned_records'] if r['sheet_name']=='mineral')['preview_id']
        for field,value in [('preview_ids',[]),('preview_ids',[foreign]),('preview_ids',good['preview_ids']*2),
                            ('scope_fingerprint','0'*64),('domain','XRF'),('author','  '),('basis','a'*2001)]:
            with self.subTest(field=field), self.assertRaises(ImportCommandError):
                self._cmd('apply_decision', decision={**good,field:value})
        self.assertTrue(all(r['analysis_domain']=='unknown' for r in self.plan['planned_records']))
        self._cmd('apply_decision',decision=good)
        self._cmd('apply_decision',decision=self._decision('unknown',[0]))
        self.assertNotIn('analysis_domain_reviews',self.current['active']['recipe']['global_decisions'])

    def test_mapping_or_source_revision_never_inherits_decisions(self):
        self._cmd('apply_decision',decision=self._decision('whole-rock',[0,1]))
        recipe = self.current['active']['recipe']
        target = self.root/'new.xlsx'
        write_xlsx(target, {'XRF':[['Analysis','Sample','Rock','Method','SiO2 [wt.%]'],
                                  ['A1','K-17','whole-rock','XRF','44']]})
        for what in ('range','unit','method'):
            revised = deepcopy(recipe)
            section = next(s for s in revised['sections'] if s['sheet_name']=='XRF')
            if what=='range':
                section['data_end_row'] -= 1
            elif what=='unit':
                section['mappings'][-1]['unit']='ppm'
            else:
                section['mappings'][3]['canonical_field']='Other label'
            revised["semantic_fingerprint"]=semantic_fingerprint(revised)
            p=create_import_plan(inspect_source(self.path),revised)
            self.assertIn('STALE_ANALYSIS_DOMAIN_REVIEW',[i['code'] for i in p['issues']])
            self.assertFalse(p['ready_to_commit'])
            self.assertTrue(all(r['analysis_domain']=='unknown' for r in p['planned_records']))
        with self.assertRaises(ImportCommandError) as e:
            create_import_plan(inspect_source(target),recipe)
        self.assertEqual(e.exception.code,'SOURCE_FINGERPRINT_MISMATCH')

    def test_failed_confirmed_write_rolls_back_whole_batch(self):
        self._cmd('apply_decision',decision=self._decision('whole-rock',[0]))
        with patch('petrolab.rocks.record_import_domain', side_effect=ValueError('forced')):
            with self.assertRaises(ValueError):
                self._cmd('commit')
        with closing(sqlite3.connect(self.db)) as db:
            for table in ('analysis','analysis_domain_revision','measurement','import_batch','source_file'):
                self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)

    def test_conflicting_raw_rock_columns_keep_every_cell_without_selecting_name(self):
        source=write_xlsx(self.root/'conflict.xlsx', {'conflict':[
            ['Analysis','Rock','Порода','SiO2 [wt.%]'], ['A1','andesite','basalt',48]]})
        self.current=self.store.command('create', {'sources':[{'staged_path':str(source)}]})
        row=self.plan['planned_records'][0]
        self.assertEqual([(v['column'],v['raw_token']) for v in row['reported_rocks']],[(1,'andesite'),(2,'basalt')])
        self.assertIsNone(row['reported_rock'])
        self.assertEqual(row['analysis_domain'],'unknown')

    def test_source_isolation_and_recipe_replay(self):
        from petrolab.import_apply import open_import_recipe_revision
        self._cmd('apply_decision',decision=self._decision('whole-rock',[0]))
        self._cmd('commit')
        with closing(sqlite3.connect(self.db)) as db:
            rid=db.execute('SELECT recipe_revision_id FROM import_recipe_revision').fetchone()[0]
        self.assertEqual(open_import_recipe_revision(self.db,rid,self.path)['status'],'compatible')
        other=self.root/'next.xlsx'
        write_xlsx(other, {'XRF':[['Analysis','Sample','Rock','Method','SiO2 [wt.%]'],
                                 ['A1','K-17','whole-rock','XRF',46]]})
        opened=open_import_recipe_revision(self.db,rid,other)
        self.assertEqual(opened['status'],'incompatible')
        self.assertEqual(opened['issue']['code'],'RECIPE_SOURCE_BOUND_DECISIONS')
        self.assertIn('global_decisions.analysis_domain_reviews',opened['issue']['details']['blocked_fields'])
        self.current=self.store.command('create', {'project_database_path':str(self.db),
                                                  'sources':[{'staged_path':str(other)}]})
        self.assertEqual(self.plan['planned_records'][0]['analysis_domain'],'unknown')
        self._cmd('commit')
        with closing(sqlite3.connect(self.db)) as db:
            rows=db.execute("""SELECT a.source_id, d.domain FROM analysis a LEFT JOIN analysis_domain_revision d
             USING(analysis_id) WHERE sheet_name='XRF' AND source_row_number=2""").fetchall()
            self.assertEqual(len({r[0] for r in rows}),2)
            self.assertEqual({r[1] for r in rows},{None,'whole-rock'})

    def test_transposed_reviews_exact_physical_column(self):
        source=transposed_weight_percent(self.root/'columns.xlsx')
        self.current=self.store.command('create', {'project_database_path':str(self.db),
                                                  'sources':[{'staged_path':str(source)}]})
        rows=self.plan['planned_records']
        block=self.plan['block_summaries'][0]
        self.assertEqual([r['source_column_number'] for r in rows],[2,3])
        self._cmd('apply_decision',decision={'kind':'analysis_domain','block_id':block['block_id'],
                  'scope_fingerprint':block['domain_scope_fingerprint'],'domain':'whole-rock',
                  'author':'Analyst','basis':'Aliquot B only','preview_ids':[rows[0]['preview_id']]})
        self._cmd('commit')
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("""SELECT a.source_column_number,m.source_cell,d.domain FROM analysis a
                JOIN measurement m USING(analysis_id) LEFT JOIN analysis_domain_revision d USING(analysis_id)
                WHERE m.canonical_field='SiO2' ORDER BY a.source_column_number""").fetchall(),
                [(2,'B3','whole-rock'),(3,'C3',None)])

    def test_malformed_migrated_project_is_refused(self):
        from petrolab.import_apply import open_project
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('DROP VIEW rock_raw_name')
        with self.assertRaises(ImportCommandError) as error:
            open_project(self.db,existing_only=True)
        self.assertEqual(error.exception.code,'PROJECT_SCHEMA_UNSUPPORTED')
        self.assertEqual(error.exception.details['incompatible_migration'],26)

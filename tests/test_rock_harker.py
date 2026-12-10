from contextlib import closing
from pathlib import Path
import json
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_apply import MIGRATIONS, apply_import_plan, open_project
from petrolab.import_preview import ImportCommandError, inspect_source, create_import_plan, semantic_fingerprint
from petrolab.ndjson_service import handle_request
from petrolab.plot_data import query_plot_data, open_plot_specification
from petrolab.project_archive import export_project_archive, restore_project_archive
from petrolab.work_groups import list_work_groups


class HarkerTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.db=self.root/'chem.sqlite'
        self.s,self.t=str(uuid4()),str(uuid4())
        with closing(open_project(self.db)) as db,db:
            db.executemany('INSERT INTO sample VALUES (?,?,?)', [(self.s,'K-17','now'),(self.t,'K-17b','now')])
        self.base=dict(author='Observer',basis='Laboratory protocol',scheme_version='A')
        self.type=self.ok('type.save', name_ru='Аиликит',expected_revision=0,**self.base)['rock_type_id']
        for s in (self.s,self.t):
            self.ok('assignment.save',sample_id=s,rock_type_id=self.type,status='accepted',confidence='working',expected_revision=0,**self.base)
        self.ids={}
        self.contents={}
        self.source('a.csv', [('A1',self.s,'whole-rock','XRF','45','0'),('A2',self.s,'whole-rock','XRF','47','7'),
                  ('A3',self.s,'whole-rock','XRF','49','<0.2'),('E1',self.s,'mineral','XRF','50','30'),
                  ('U1',self.s,'unknown','XRF','50','28'),('T1',self.t,'whole-rock','XRF','51',None)])
        self.source('b.csv',[('B1',self.t,'whole-rock','ICP-MS',None,'4')])

    def req(self, command, **params):
        return handle_request(dict(protocol_version='1.0',request_id=str(uuid4()),command='project.rocks.'+command,
                            payload=dict(project_database_path=str(self.db),**params)))

    def ok(self,command,**params):
        response=self.req(command,**params)
        self.assertIn('result',response,response)
        return response['result']

    def source(self,name,records):
        path=self.root/name
        text='Analysis,Method,SiO2 [wt.%],MgO [wt.%]\n'+''.join(
            ','.join((r[0],r[3],r[4] or '',r[5] or ''))+'\n' for r in records)
        path.write_text(text)
        self.contents[path]=path.read_bytes()
        recipe=suggest_import_recipe(path)['recipe']
        plan=create_import_plan(inspect_source(path),recipe)
        assigns={}
        for row,r in zip(plan['planned_records'],records,strict=True):
            assigns[row['preview_id']]={'sample_id':r[1],'sample_name':'K-17' if r[1]==self.s else 'K-17b','mode':'existing','decided_at':'test'}
        recipe['global_decisions']['sample_assignments']=assigns
        recipe['semantic_fingerprint']=semantic_fingerprint(recipe)
        apply_import_plan(self.db,path,recipe)
        with closing(sqlite3.connect(self.db)) as db:
            ids={json.loads(i)[0]:a for a,i in db.execute('SELECT analysis_id,identity_json FROM analysis')}
        for r in records:
            self.ids[r[0]]=ids[r[0]]
            if r[2]!='unknown':
                self.ok('analysis_domain.save',analysis_id=ids[r[0]],domain=r[2],expected_revision=0,**self.base)

    def inputs(self):
        p={'rock_type_id':self.type}
        options=self.ok('harker.preview',**p)
        self.assertEqual(options['status'],'choose_axes')
        axes=next(o['axes'] for o in options['candidate_pairs'] if o['axes'][0]['method']=='XRF')
        return dict(**p, axes=axes)

    def test_exact_cohort_plot_freeze_and_archive(self):
        p=self.inputs()
        preview=self.ok('harker.preview',**p)
        self.assertEqual((preview['plotted_analysis_count'],preview['plotted_sample_count']),(2,1))
        self.assertEqual((preview['cohort_analysis_count'],preview['cohort_sample_count']),(5,2))
        points=preview['receipt']['included']
        self.assertEqual({r['analysis_id'] for r in points},{self.ids['A1'],self.ids['A2']})
        self.assertEqual({tuple(e['value'] for e in r['axis_evidence']) for r in points},{(45,0),(47,7)})
        reasons={r['analysis_id']:[e['reason'] for e in r['axis_evidence']] for r in preview['receipt']['excluded']}
        self.assertEqual(reasons[self.ids['A3']][1],'below_detection_limit')
        self.assertEqual(reasons[self.ids['B1']],['exact_field_missing','exact_field_missing'])
        # No point may combine T1's SiO2 from XRF with B1's MgO from ICP-MS.
        self.assertEqual({r['analysis_id'] for r in preview['receipt']['excluded']},{self.ids[k] for k in ('A3','T1','B1')})
        out=self.ok('harker.save',review_sha256=preview['review_sha256'],name='Харкер',author='A',**p)
        locked=out['group']['analysis_ids']
        self.assertEqual(locked,out['plot']['input']['analysis_ids'])
        rendered=query_plot_data(self.db,'binary',p['axes'],analysis_ids=locked)
        self.assertEqual({pt['analysis_id'] for pt in rendered['points']},set(locked))
        self.assertEqual([x['group']['id'] for x in list_work_groups(self.db)['groups']],[out['group']['id']])
        self.assertEqual(open_plot_specification(self.db,out['plot']['id'])['input']['analysis_ids'],locked)
        # Later revisions do not rewrite the saved group, selection or receipt.
        self.ok('analysis_domain.save',analysis_id=self.ids['A2'],domain='other',expected_revision=1,**self.base)
        origin=self.ok('harker.origin',work_group_id=out['group']['id'])
        self.assertEqual(origin['receipt'],preview['receipt'])
        self.assertEqual(self.ok('harker.preview',**p)['plotted_analysis_count'],1)
        archive=self.root/'chem.petrolab'; dest=self.root/'restored'
        export_project_archive(self.db,str(archive),'project_sources')
        restore_project_archive(str(archive),str(dest))
        self.db=dest/'project.sqlite'
        self.assertEqual(self.ok('harker.origin',work_group_id=out['group']['id']),origin)
        self.assertEqual(open_plot_specification(self.db,out['plot']['id'])['input']['analysis_ids'],locked)
        for file,original in self.contents.items(): self.assertEqual(file.read_bytes(),original)

    def test_stale_mixed_axes_empty_and_foreign_selection_fail_closed(self):
        p=self.inputs()
        digest=self.ok('harker.preview',**p)['review_sha256']
        for overrides in ({'domain':'mineral'},{'analysis_ids':[self.ids['E1']]},{'analysis_ids':[]},
                          {'axes':[p['axes'][0],{**p['axes'][1],'method':'ICP-MS'}]},
                          {'axes':[p['axes'][0],{**p['axes'][1],'unit':'ppm'}]}):
            self.assertIn('error',self.req('harker.preview',**{**p,**overrides}))
        self.ok('analysis_domain.save',analysis_id=self.ids['A2'],domain='other',expected_revision=1,**self.base)
        r=self.req('harker.save',review_sha256=digest,name='not saved',author='A',**p)
        self.assertEqual(r['error']['code'],'ROCK_COHORT_SCOPE_CHANGED')
        self.assertIn('error',self.req('harker.save',name='empty',author='A',review_sha256='0'*64,
                                         **{**p,'analysis_ids':[self.ids['A3']]}))
        self.assertEqual(list_work_groups(self.db)['groups'],[])

    def test_duplicate_axis_is_excluded_and_unreported_method_never_proposed(self):
        path=self.root/'duplicates.csv'
        path.write_text('Analysis,Method,SiO2 [wt.%],MgO [wt.%],MgO (wt.%)\nDuplicate,XRF,47,3,7\n')
        recipe=suggest_import_recipe(path)['recipe']
        row=create_import_plan(inspect_source(path),recipe)['planned_records'][0]
        recipe['global_decisions']['sample_assignments']={row['preview_id']:{'sample_id':self.s,'sample_name':'K-17','mode':'existing','decided_at':'test'}}
        recipe['semantic_fingerprint']=semantic_fingerprint(recipe)
        apply_import_plan(self.db,path,recipe)
        with closing(sqlite3.connect(self.db)) as db:
            aid=db.execute('SELECT analysis_id FROM analysis WHERE preview_id=?',(row['preview_id'],)).fetchone()[0]
        self.ok('analysis_domain.save',analysis_id=aid,domain='whole-rock',expected_revision=0,**self.base)
        p=self.inputs()
        report=self.ok('harker.preview',analysis_ids=[aid],**p)
        self.assertEqual(report['status'],'no_plottable_analyses')
        evidence=report['receipt']['excluded'][0]['axis_evidence'][1]
        self.assertEqual(evidence['reason'],'duplicate_measurements')
        self.assertEqual(sorted(v['source_cell'] for v in evidence['measurements']),['D2','E2'])
        self.source('unknownmethod.csv',[('NoMethod',self.t,'whole-rock','unknown','40','5')])
        report=self.ok('harker.preview',rock_type_id=self.type,analysis_ids=[self.ids['NoMethod']])
        self.assertEqual(report['status'],'no_compatible_pair')
        self.assertEqual(report['candidate_pairs'],[])

    def test_impossible_mass_fractions_stay_in_evidence_never_in_saved_plot(self):
        self.source('bounds.csv',[('Negative',self.s,'whole-rock','XRF','45','-23'),
                                 ('Excess',self.t,'whole-rock','XRF','175','9'),
                                 ('Boundary',self.t,'whole-rock','XRF','100','0')])
        ids=[self.ids[k] for k in ('Negative','Excess','Boundary')]
        params={**self.inputs(),'analysis_ids':ids}
        r=self.ok('harker.preview',**params)
        self.assertEqual(r['plotted_analysis_count'],1)
        self.assertEqual(r['receipt']['included'][0]['analysis_id'],self.ids['Boundary'])
        bad={e['reported_value']:e for row in r['receipt']['excluded'] for e in row['axis_evidence'] if e['reason']}
        self.assertEqual(set(bad),{-23,175})
        for v,e in bad.items():
            self.assertEqual(e['reason'],'outside_0_100_mass_percent')
            self.assertEqual(e['measurements'][0]['raw_token'],str(int(v)))
            self.assertIsNone(e['value'])
        saved=self.ok('harker.save',review_sha256=r['review_sha256'],name='Bounds',author='A',**params)
        self.assertEqual(saved['plot']['input']['analysis_ids'],[self.ids['Boundary']])

    def test_save_rollback_on_name_collision_and_append_only_receipt(self):
        p=self.inputs()
        digest=self.ok('harker.preview',**p)['review_sha256']
        args=dict(name='same',author='A',review_sha256=digest,**p)
        self.ok('harker.save',**args)
        self.assertIn('error',self.req('harker.save',**args))
        with closing(sqlite3.connect(self.db)) as db:
            for t in ('work_group','plot_specification','rock_cohort_origin'):
                self.assertEqual(db.execute('SELECT COUNT(*) FROM '+t).fetchone()[0],1)
            for sql in ('DELETE FROM rock_cohort_origin','UPDATE rock_cohort_origin SET receipt_json=receipt_json'):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(sql)

    def test_genuine_v26_upgrade_and_failure_restore(self):
        old=self.root/'migs';old.mkdir()
        for f in MIGRATIONS.glob('*.sql'):
            if int(f.name[:4])<=26: shutil.copyfile(f,old/f.name)
        dbpath=self.root/'legacy.sqlite'
        with patch('petrolab.import_apply.MIGRATIONS',old), closing(open_project(dbpath)) as db,db:
            db.execute("INSERT INTO sample VALUES ('an-old-id','K','then')")
        shutil.copyfile(MIGRATIONS/'0027_rock_cohort_origin.sql',old/'0027_injected.sql')
        with (old/'0027_injected.sql').open('a') as f:f.write('SELECT * FROM forced_missing_table;')
        with patch('petrolab.import_apply.MIGRATIONS',old),self.assertRaises(ImportCommandError):
            open_project(dbpath)
        with closing(sqlite3.connect(dbpath)) as db:
            self.assertEqual(db.execute('SELECT max(version) FROM schema_migration').fetchone()[0],26)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sqlite_schema WHERE name='rock_cohort_origin'").fetchone()[0],0)
        with closing(open_project(dbpath)) as db:
            self.assertEqual(db.execute('SELECT project_schema_version FROM project_meta').fetchone()[0],27)
            self.assertEqual(tuple(db.execute('SELECT * FROM sample').fetchone()),('an-old-id','K','then'))
            self.assertEqual(db.execute('SELECT count(*) FROM rock_cohort_origin').fetchone()[0],0)
        self.assertTrue(list(self.root.glob('legacy.sqlite.before-v27-*.bak')))

from contextlib import closing
import sqlite3
import unittest
from uuid import uuid4

from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_apply import apply_import_plan
from petrolab.import_preview import inspect_source, create_import_plan, semantic_fingerprint
from petrolab.ndjson_service import handle_request
import test_rock_harker as setup


def descriptor(field,unit,method='XRF',measurement_set=None):
    return {'field':field,'unit':unit,'method':method,'measurement_set':measurement_set}


class ChemicalComparisonTests(unittest.TestCase):
    def setUp(self):
        f=setup.HarkerTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.f=f; self.req=f.req; self.ok=f.ok
        self.type2=self.ok('type.save',name_ru='Туф',expected_revision=0,**f.base)['rock_type_id']
        self.ok('assignment.save',sample_id=f.t,rock_type_id=self.type2,status='accepted',confidence='working',
                expected_revision=1,replaces_revision=1,**f.base)
        self.sides=[{'rock_type_id':f.type},{'rock_type_id':self.type2}]
        self.features=[descriptor('MgO','wt.%'),descriptor('SiO2','wt.%'),descriptor('Zr','ppm','ICP-MS'),
                       descriptor('Zr','ppb','ICP-MS')]
        file=f.root/'trace.csv'
        file.write_text('Analysis,Method,Zr [ppm],Zr [ppb],FeOt [wt.%],Fe2O3t [wt.%],87Sr/86Sr [ratio]\n'
                        'TR1,ICP-MS,0,<0.2,5,7,0.704\nTR2,ICP-MS,n.d.,2000,11,12,0.705\n')
        recipe=suggest_import_recipe(file)['recipe']
        rows=create_import_plan(inspect_source(file),recipe)['planned_records']
        recipe['global_decisions']['sample_assignments']={row['preview_id']:{'sample_id':sid,'sample_name':name,
                'mode':'existing','decided_at':'test'} for row,sid,name in zip(rows,[f.s,f.t],['K-17','K-17b'])}
        recipe['semantic_fingerprint']=semantic_fingerprint(recipe)
        apply_import_plan(f.db,file,recipe)
        with closing(sqlite3.connect(f.db)) as db:
            ids=[db.execute('SELECT analysis_id FROM analysis WHERE preview_id=?',(row['preview_id'],)).fetchone()[0] for row in rows]
            self.trace_source=db.execute('SELECT source_id FROM analysis WHERE analysis_id=?',(ids[0],)).fetchone()[0]
        self.ids=ids
        for aid in ids:self.ok('analysis_domain.save',analysis_id=aid,domain='whole-rock',expected_revision=0,**f.base)

    def test_exact_matrix_contexts_repeats_raw_tokens_and_label(self):
        args={'cohorts':self.sides}
        opts=self.ok('chemistry.compare',**args)
        by_feature={tuple(o['feature'].values()) for o in opts['available_features']}
        self.assertFalse(any('87Sr/86Sr' in k for k in by_feature))
        self.assertEqual(opts['overlap'],{'analysis_count':0,'sample_count':0})
        report=self.ok('chemistry.compare',features=self.features,**args)
        first,second=report['cohorts']
        self.assertEqual((first['analysis_count'],first['sample_count'],second['analysis_count'],second['sample_count']),(4,1,3,1))
        rows={r['analysis_id']:r for c in report['cohorts'] for r in c['rows']}
        cells=rows[self.ids[0]]['cells']
        self.assertEqual((rows[self.ids[0]]['identity'],rows[self.ids[0]]['sample_name']),(['TR1'],'K-17'))
        self.assertEqual(cells[0]['reason'],'missing')
        self.assertEqual(cells[2]['value'],0)
        self.assertEqual(cells[2]['evidence'][0]['source_cell'],'C2')
        self.assertEqual(cells[3]['reason'],'censored')
        self.assertEqual((cells[3]['evidence'][0]['raw_token'],cells[3]['evidence'][0]['detection_limit']),('<0.2',.2))
        self.assertIsNone(rows[self.ids[1]]['cells'][2]['value'])
        self.assertEqual(rows[self.ids[1]]['cells'][3]['value'],2000)
        # Another source's analyses for this same physical Sample do not fill its missing cells.
        self.assertEqual(rows[self.f.ids['T1']]['cells'][2]['reason'],'missing')
        self.assertNotIn(self.f.ids['E1'],rows);self.assertNotIn(self.f.ids['U1'],rows)
        ctx=rows[self.f.ids['B1']]['cells'][0]
        self.assertEqual(ctx['reason'],'unit_method_or_set_mismatch')
        self.assertEqual(ctx['other_reported_contexts'][0]['raw_token'],'4')
        self.assertEqual(ctx['other_reported_contexts'][0]['method'],'ICP-MS')

    def test_source_pagination_and_exact_export_handoff(self):
        args=dict(cohorts=[{**s,'source_ids':[self.trace_source]} for s in self.sides],features=self.features,limit=1)
        result=self.ok('chemistry.compare',**args)
        self.assertEqual([c['analysis_count'] for c in result['cohorts']],[1,1])
        arg=dict(**args,review_sha256=result['review_sha256'],selected_analysis_ids=[self.ids[1]])
        handoff=self.ok('chemistry.selection',**arg)['handoff']
        self.assertEqual(handoff['payload']['analysis_ids'],[self.ids[1]])
        dest=self.f.root/'selection.xlsx'
        exported=handle_request(dict(protocol_version='1.0',request_id=str(uuid4()),command=handoff['command'],
                                      payload={**handoff['payload'],'output_path':str(dest)}))
        self.assertIn('result',exported,exported);self.assertTrue(dest.is_file())
        from openpyxl import load_workbook
        with closing(load_workbook(dest,read_only=True)) as book:
            sheet=book['Analyses'];rows=list(sheet.values)
            self.assertEqual(len(rows),2)
            self.assertEqual(rows[1][rows[0].index('analysis_id')],self.ids[1])
        self.assertIn('error',self.req('chemistry.selection',**{**arg,'selected_analysis_ids':[self.f.ids['A1']]}))
        self.assertEqual(self.req('chemistry.selection',**{**arg,'offsets':[1,1]})['error']['code'],'CHEMISTRY_REVIEW_STALE')

    def test_overlap_empty_source_scope_and_nonchemical_fields(self):
        same=[{'rock_type_id':self.f.type}]*2
        report=self.ok('chemistry.compare',cohorts=same)
        self.assertEqual(report['overlap'],{'analysis_count':4,'sample_count':1})
        for altered in ([{'rock_type_id':self.f.type,'source_ids':[]},self.sides[1]], self.sides[:1]):
            self.assertIn('error',self.req('chemistry.compare',cohorts=altered))
        for feat in [descriptor('εNd(t)','epsilon','TIMS'),descriptor('SiO2','ppm'),descriptor('NoField','ppm')]:
            self.assertIn('error',self.req('chemistry.compare',cohorts=self.sides,features=[feat]))
        with closing(sqlite3.connect(self.f.db)) as db:
            b=db.execute('SELECT source_id FROM analysis WHERE analysis_id=?',(self.f.ids['B1'],)).fetchone()[0]
        result=self.ok('chemistry.compare',cohorts=[{**self.sides[0],'source_ids':[b]},self.sides[1]],features=self.features)
        self.assertEqual(result['cohorts'][0]['analysis_count'],0)
        self.assertEqual(result['cohorts'][0]['rows'],[])

    def test_distinct_iron_forms_no_conversion(self):
        fields=[descriptor(n,'wt.%','ICP-MS') for n in ('FeOt','Fe2O3t','FeO')]
        r=self.ok('chemistry.compare',cohorts=[{**s,'source_ids':[self.trace_source]} for s in self.sides],features=fields)
        cells=r['cohorts'][0]['rows'][0]['cells']
        self.assertEqual([c['value'] for c in cells],[5,7,None])
        self.assertEqual(cells[2]['reason'],'missing')

    def test_comparison_and_handoff_do_not_modify_scientific_project_or_sources(self):
        def contents():
            return {p.name:p.read_bytes() for p in (self.f.db,*self.f.root.glob('*.csv'))}
        before=contents()
        args={'cohorts':self.sides,'features':self.features}
        preview=self.ok('chemistry.compare',**args)
        self.ok('chemistry.selection',review_sha256=preview['review_sha256'],selected_analysis_ids=[self.ids[0]],**args)
        self.assertEqual(contents(),before)
        self.assertEqual(self.ok('chemistry.compare',**args)['review_sha256'],preview['review_sha256'])

    def test_impossible_mass_fraction_remains_visible_and_flags_chart_exclusion(self):
        self.f.source('suspect.csv',[('Extra',self.f.s,'whole-rock','XRF','175','-23')])
        r=self.ok('chemistry.compare',cohorts=[{**self.sides[0],'analysis_ids':[self.f.ids['Extra']]},self.sides[1]],features=self.features)
        cells=r['cohorts'][0]['rows'][0]['cells'][:2]
        self.assertEqual([c['value'] for c in cells],[-23,175])
        self.assertEqual([c['evidence'][0]['raw_token'] for c in cells],['-23','175'])
        self.assertTrue(all(c['concentration_chart_exclusion']=='outside_0_100_mass_percent' for c in cells))

    def test_exact_id_cohorts_without_any_lithology_same_source_and_overlap(self):
        # Retract the accepted name of this specimen only. It remains chemically usable.
        self.ok('assignment.save',sample_id=self.f.s,status='retracted',confidence='working',expected_revision=1,
                replaces_revision=1,**self.f.base)
        direct=[{'analysis_ids':[self.f.ids['A2'],self.f.ids['A1']]},{'analysis_ids':[self.f.ids['T1']]}]
        report=self.ok('chemistry.compare',cohorts=direct,features=self.features)
        a,b=report['cohorts']
        self.assertEqual((a['analysis_count'],a['sample_count'],b['analysis_count'],b['sample_count']),(2,1,1,1))
        self.assertEqual(a['selection_scope'],'explicit_analysis_ids_without_lithology_filter')
        self.assertEqual([r['analysis_id'] for r in a['rows']],direct[0]['analysis_ids'])
        self.assertEqual(a['rows'][0]['source_id'],b['rows'][0]['source_id'])
        self.assertNotEqual(a['rows'][0]['sample_id'],b['rows'][0]['sample_id'])
        self.assertFalse(any('accepted_type_name' in r for r in a['rows']))
        split=self.ok('chemistry.compare',cohorts=[{'analysis_ids':[self.f.ids[k]]} for k in ('A1','A2')])
        self.assertEqual(split['overlap'],{'analysis_count':0,'sample_count':1})
        mixed=self.ok('chemistry.compare',cohorts=[direct[0],self.sides[1]],features=self.features)
        self.assertEqual(mixed['cohorts'][0]['rows'],a['rows'])

    def test_same_rock_type_and_source_two_physical_specimens_need_no_name_split(self):
        self.ok('assignment.save',sample_id=self.f.t,rock_type_id=self.f.type,status='accepted',confidence='working',
                expected_revision=2,replaces_revision=2,**self.f.base)
        a,b=self.ok('chemistry.compare',cohorts=[{'analysis_ids':[self.f.ids[n]]} for n in ('A1','T1')],
                    features=self.features)['cohorts']
        self.assertEqual((a['sample_count'],b['sample_count']),(1,1))
        self.assertEqual(a['rows'][0]['source_id'],b['rows'][0]['source_id'])
        self.assertEqual([x['rows'][0]['sample_id'] for x in (a,b)],[self.f.s,self.f.t])

    def test_exact_ids_need_active_confirmed_physical_analyses_never_excerpt_silently(self):
        file=self.f.root/'unlinked.csv'
        file.write_text('Analysis,Method,SiO2 [wt.%]\nL,XRF,47\n')
        recipe=suggest_import_recipe(file)['recipe']
        apply_import_plan(self.f.db,file,recipe)
        with closing(sqlite3.connect(self.f.db)) as db:
            aid=db.execute("SELECT analysis_id FROM analysis WHERE json_extract(identity_json,'$[0]')='L'").fetchone()[0]
        self.ok('analysis_domain.save',analysis_id=aid,domain='whole-rock',expected_revision=0,**self.f.base)
        missing=str(uuid4())
        selected=[self.f.ids['A1'],self.f.ids['U1'],self.f.ids['E1'],missing,aid]
        args={'cohorts':[{'analysis_ids':selected},self.sides[1]],'features':self.features}
        err=self.req('chemistry.compare',**args)['error']
        self.assertEqual(err['code'],'ROCK_COHORT_SCOPE_CHANGED')
        reasons={r['analysis_id']:r['reasons'] for r in err['details']['rejected']}
        self.assertEqual(reasons,{self.f.ids['U1']:['domain_not_confirmed_whole_rock'],
                               self.f.ids['E1']:['domain_not_confirmed_whole_rock'],
                               missing:['analysis_missing_or_import_retracted'],aid:['physical_sample_unlinked']})
        from petrolab.import_apply import retract_latest_import
        retract_latest_import(self.f.db)
        err=self.req('chemistry.compare',cohorts=[{'analysis_ids':[aid]},self.sides[1]])['error']
        self.assertEqual(err['details']['rejected'][0]['reasons'],['analysis_missing_or_import_retracted'])
        for choice in ({},{'analysis_ids':[]},{'analysis_ids':None},{'analysis_ids':[self.f.ids['A1']]*2},
                       {'analysis_ids':[self.f.ids['A1']],'scheme_id':'unknown'}):
            self.assertIn('error',self.req('chemistry.compare',cohorts=[choice,self.sides[1]]))

    def test_signed_trace_concentrations_flagged_without_clipping_and_zero_allowed(self):
        path=self.f.root/'signed-trace.csv'
        path.write_text('Analysis,Method,Zr [ppm],Zr [ppb],LOI [wt.%]\n'
                        'NEG,ICP-MS,-2,-2000,-0.5\nZERO,ICP-MS,0,0,0\n')
        recipe=suggest_import_recipe(path)['recipe']
        rows=create_import_plan(inspect_source(path),recipe)['planned_records']
        recipe['global_decisions']['sample_assignments']={row['preview_id']:{'sample_id':self.f.s,'sample_name':'K-17',
                'mode':'existing','decided_at':'test'} for row in rows}
        recipe['semantic_fingerprint']=semantic_fingerprint(recipe)
        apply_import_plan(self.f.db,path,recipe)
        with closing(sqlite3.connect(self.f.db)) as db:
            ids=[db.execute('SELECT analysis_id FROM analysis WHERE preview_id=?',(row['preview_id'],)).fetchone()[0] for row in rows]
        for aid in ids:self.ok('analysis_domain.save',analysis_id=aid,domain='whole-rock',expected_revision=0,**self.f.base)
        features=[descriptor('Zr','ppm','ICP-MS'),descriptor('Zr','ppb','ICP-MS'),descriptor('LOI','wt.%','ICP-MS')]
        result=self.ok('chemistry.compare',cohorts=[{'analysis_ids':[i]} for i in ids],features=features)
        negative,zero=[side['rows'][0]['cells'] for side in result['cohorts']]
        self.assertEqual([c['value'] for c in negative],[-2,-2000,-0.5])
        self.assertEqual([c['concentration_chart_exclusion'] for c in negative],
                         ['negative_trace_concentration','negative_trace_concentration',None])
        self.assertEqual([(c['evidence'][0]['raw_token'],c['evidence'][0]['source_cell']) for c in negative],
                         [('-2','C2'),('-2000','D2'),('-0.5','E2')])
        self.assertEqual([(c['value'],c['concentration_chart_exclusion'],c['evidence'][0]['source_cell'])
                          for c in zero],[(0,None,'C3'),(0,None,'D3'),(0,None,'E3')])

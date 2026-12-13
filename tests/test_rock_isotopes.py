from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_apply import apply_import_plan, open_project, retract_latest_import
from petrolab.import_preview import inspect_source, create_import_plan, semantic_fingerprint
from petrolab.ndjson_service import handle_request
from petrolab.rocks import save_domain


class IsotopeComparisonTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.db=self.root/'project.sqlite'
        self.s=str(uuid4())
        self.note=str(uuid4())
        self.evidence_text='Synthetic lab sheet: powder p. Sr initial values and reported epsilon at 375 Ma; Rb-Sr method A; epsilon model B. Row 3 epsilon is at 100 Ma.'
        with closing(open_project(self.db)) as db,db:
            db.execute('INSERT INTO sample VALUES (?,?,?)',(self.s,'A','now'))
            db.execute('INSERT INTO sample_note VALUES (?,?,?,?,?)',(self.note,self.s,'Lab',self.evidence_text,'now'))
        self.src=self.root/'lab.csv'
        self.src.write_text('Analysis,Method,87Sr/86Sr [ratio],87Sr/86Sr(i) [ratio],εNd(t) [epsilon],143Nd/144Nd [ratio]\n'
                            'A1,TIMS,0.72,0.7,-2.5,0.52\nA2,TIMS,0.73,0.71,0,0.53\nA3,TIMS,0,0.72,<0.05,-0.52\n',encoding='utf-8')
        rec=suggest_import_recipe(self.src)['recipe']
        plan=create_import_plan(inspect_source(self.src),rec)
        rec['global_decisions']['sample_assignments']={r['preview_id']:{'sample_id':self.s,'sample_name':'A','mode':'existing',
            'decided_at':'2026-12-10T00:00:00Z'} for r in plan['planned_records']}
        rec['semantic_fingerprint']=semantic_fingerprint(rec)
        self.batch=apply_import_plan(self.db,self.src,rec)
        with closing(open_project(self.db)) as db:
            self.ids=[r[0] for r in db.execute('SELECT analysis_id FROM analysis ORDER BY source_row_number')]
        for aid in self.ids:
            save_domain(self.db,dict(analysis_id=aid,domain='whole-rock',author='Lab',basis='Bulk powder',expected_revision=0))
        self.catalog=self.call()['cells']
        self.cells={(r['analysis_id'],r['field']):r for r in self.catalog}

    def api(self,**kwargs):
        return handle_request(dict(protocol_version='1.0',request_id=str(uuid4()),command='project.rocks.isotopes.preview',
            payload={'project_database_path':str(self.db),'analysis_ids':self.ids,**kwargs}))

    def call(self,**kw):
        ans=self.api(**kw)
        self.assertIn('result',ans)
        return ans['result']

    @staticmethod
    def axis(field,basis,age,ref):
        return dict(field=field,basis=basis,unit='epsilon' if field.startswith('ε') else 'ratio',measurement_set=None,
                    method='TIMS',age_ma=age,reference=ref)

    def proof(self,row,axis,**kw):
        return {'measurement_id':row['measurement_id'],'cell_fingerprint':row['cell_fingerprint'],'author':'Lab',
                'material_id':'powder p','evidence':{'kind':'sample_note','id':self.note,'expected_text':self.evidence_text},
                **{k:axis[k] for k in ('basis','age_ma','reference')},**kw}

    def test_explicit_reported_values_no_age_inference_no_writes(self):
        self.assertEqual(len(self.catalog),12)
        self.assertTrue(all(r['source_cell_provenance_id'] and r['source_fingerprint_sha256'] for r in self.catalog))
        x=self.axis('87Sr/86Sr(i)','reported_initial_ratio',375,'Rb-Sr method A')
        y=self.axis('εNd(t)','reported_epsilon',375,'epsilon model B')
        axes={'x':x,'y':y}
        self.assertEqual(self.call(axes=axes)['status'],'no_aligned_subset')
        refs=[]
        for aid in self.ids:
            refs.extend([self.proof(self.cells[aid,x['field']],x),
                self.proof(self.cells[aid,y['field']],y,age_ma=100 if aid==self.ids[1] else 375)])
        before=self.db.read_bytes(),self.src.read_bytes()
        snap=self.call(axes=axes,confirmations=refs)
        self.assertEqual(snap['summary'],{'selected_analyses':3,'aligned_analyses':1,'aligned_samples':1})
        self.assertEqual([(r['x'],r['y']) for r in snap['pairs']],[(0.7,-2.5)])
        self.assertEqual(snap['excluded'][0]['axis_issues']['y'],'different_basis_age_or_reference')
        self.assertEqual(snap['excluded'][1]['axis_issues']['y'],'below_detection_limit')
        self.assertEqual(snap['fingerprint'],self.call(axes=axes,confirmations=refs)['fingerprint'])
        self.assertEqual((self.db.read_bytes(),self.src.read_bytes()),before)
        zero=self.cells[self.ids[1],y['field']]
        self.assertEqual((zero['raw_token'],zero['value']),('0',0.0))

    def test_measured_initial_epsilon_incompatible_or_stale_proof(self):
        x=self.axis('87Sr/86Sr','measured_ratio',None,None)
        y=self.axis('87Sr/86Sr(i)','reported_initial_ratio',375,'Rb-Sr method A')
        a=self.ids[0]
        refs=[self.proof(self.cells[a,axis['field']],axis) for axis in (x,y)]
        ans=self.call(analysis_ids=[a],axes={'x':x,'y':y},confirmations=refs)
        self.assertEqual(ans['excluded'][0]['reason'],'different_time_basis_or_reference_age')
        self.assertFalse(ans['pairs'])
        self.assertEqual(self.api(axes={'x':self.axis('87Sr/86Sr(i)','measured_ratio',None,None),'y':y})['error']['code'],'INVALID_REQUEST')
        z=self.axis('143Nd/144Nd','measured_ratio',None,None)
        zr=self.proof(self.cells[a,z['field']],z)
        args=dict(analysis_ids=[a],axes={'x':x,'y':z})
        self.assertEqual(len(self.call(**args,confirmations=[refs[0],zr])['pairs']),1)
        self.assertFalse(self.call(**args,confirmations=[refs[0],{**zr,'material_id':'different powder'}])['pairs'])
        stale={**zr,'cell_fingerprint':'stale'}
        self.assertEqual(self.call(**args,confirmations=[refs[0],stale])['excluded'][0]['axis_issues']['y'],'cell_or_domain_revision_changed')
        fake={**zr,'evidence':{**zr['evidence'],'expected_text':'a different note'}}
        self.assertEqual(self.call(**args,confirmations=[refs[0],fake])['excluded'][0]['axis_issues']['y'],'source_or_sample_evidence_missing_or_changed')

    def test_no_pairing_across_sample_label_analysis_or_retracted_sources(self):
        x=self.axis('87Sr/86Sr','measured_ratio',None,None)
        y=self.axis('143Nd/144Nd','measured_ratio',None,None)
        refs=[self.proof(self.cells[self.ids[0],x['field']],x),self.proof(self.cells[self.ids[1],y['field']],y)]
        snap=self.call(axes={'x':x,'y':y},confirmations=refs)
        self.assertEqual(snap['pairs'],[])
        save_domain(self.db,dict(analysis_id=self.ids[0],domain='mineral',author='Lab',basis='Separate',expected_revision=1))
        self.assertEqual(self.api(axes={'x':x,'y':y},confirmations=refs)['error']['code'],'ISOTOPE_SELECTION_CHANGED')
        self.assertEqual(self.call()['excluded'][0]['reason'],'analysis_not_confirmed_whole_rock')
        retract_latest_import(self.db,self.batch['import_batch_id'])
        self.assertEqual(self.call()['cells'],[])
        self.assertTrue(all(e['reason']=='inactive_or_missing_analysis' for e in self.call()['excluded']))

    def test_source_evidence_options_limited_to_exact_requested_analysis(self):
        aid=self.ids[1]
        one=self.call(analysis_ids=[aid],include_evidence_options=True)
        self.assertTrue(one['metadata_evidence_options'])
        self.assertTrue(all(r['analysis_id']==aid and r['id'] and r['source_cell'] for r in one['metadata_evidence_options']))
        self.assertNotIn('metadata_evidence_options', self.call(analysis_ids=[aid]))
        self.assertEqual(self.api(include_evidence_options='maybe')['error']['code'],'INVALID_REQUEST')

    def test_nonpositive_abundance_ratios_never_align_but_signed_epsilon_remains_valid(self):
        aid=self.ids[2]
        x=self.axis('87Sr/86Sr','measured_ratio',None,None)
        y=self.axis('143Nd/144Nd','measured_ratio',None,None)
        xr,yr=(self.cells[aid,axis['field']] for axis in (x,y))
        for cell,raw in ((xr,'0'),(yr,'-0.52')):
            self.assertEqual((cell['reason'],cell['value'],cell['raw_token']),('nonpositive_isotope_ratio',None,raw))
            self.assertTrue(cell['source_cell_provenance_id'])
        result=self.call(analysis_ids=[aid],axes={'x':x,'y':y},
                         confirmations=[self.proof(xr,x),self.proof(yr,y)])
        self.assertEqual((result['status'],result['pairs']),('no_aligned_subset',[]))
        self.assertEqual(result['excluded'][0]['axis_issues'],{'x':'nonpositive_isotope_ratio','y':'nonpositive_isotope_ratio'})
        for sample,value in zip(self.ids[:2],[-2.5,0],strict=True):
            epsilon=self.cells[sample,'εNd(t)']
            self.assertEqual((epsilon['value'],epsilon['reason']),(value,None))

    def test_generic_material_or_reference_cannot_confirm_mapped_isotope_values(self):
        aid=self.ids[0]
        x=self.axis('87Sr/86Sr(i)','reported_initial_ratio',375,'Rb-Sr method A')
        y=self.axis('εNd(t)','reported_epsilon',375,'epsilon model B')
        refs=[self.proof(self.cells[aid,axis['field']],axis) for axis in (x,y)]
        options={'analysis_ids':[aid],'axes':{'x':x,'y':y}}
        self.assertEqual(self.call(**options,confirmations=refs)['status'],'aligned')
        for token in ('  UNKNOWN ', 'unreported','Не Указан','нЕиЗвестно',' N/A ','—'):
            with self.subTest(token=token):
                materials=[{**r,'material_id':token} for r in refs]
                err=self.api(**options,confirmations=materials)['error']
                self.assertEqual((err['code'],err['details']['parameter']),('INVALID_REQUEST','specific_material_id_required'))
                missing_ref=[refs[0],{**refs[1],'reference':token}]
                self.assertEqual(self.api(**options,confirmations=missing_ref)['error']['code'],'INVALID_REQUEST')
                axes={'x':x,'y':{**y,'reference':token}}
                self.assertEqual(self.api(analysis_ids=[aid],axes=axes,confirmations=missing_ref)['error']['code'],'INVALID_REQUEST')
        # A specific source identifier containing a marker word is not a placeholder.
        refs=[{**r,'material_id':'Unknown Formation / powder P17'} for r in refs]
        self.assertEqual(self.call(**options,confirmations=refs)['status'],'aligned')

    def test_note_evidence_requires_one_active_isotope_analysis_and_never_opens_for_writes(self):
        aid=self.ids[0]
        self.assertNotIn('sample_notes',self.call(analysis_ids=[aid]))
        before=self.db.read_bytes()
        notes=self.call(analysis_ids=[aid],include_sample_notes=True)['sample_notes']
        self.assertEqual([(n['sample_id'],n['note_id'],n['body']) for n in notes],[(self.s,self.note,self.evidence_text)])
        self.assertEqual(self.db.read_bytes(),before)
        self.assertEqual(self.api(include_sample_notes=True)['error']['code'],'INVALID_REQUEST')
        save_domain(self.db,dict(analysis_id=aid,domain='mineral',author='Lab',basis='Separate',expected_revision=1))
        self.assertEqual(self.call(analysis_ids=[aid],include_sample_notes=True)['sample_notes'],[])
        self.db=self.root/'vanished.sqlite'
        self.assertEqual(self.api(analysis_ids=[aid],include_sample_notes=True)['error']['code'],'PROJECT_FILE_UNAVAILABLE')
        self.assertFalse(self.db.exists())

    def test_missing_database_does_not_create_new_project(self):
        self.db=self.root/'nonexistent'
        self.assertEqual(self.api()['error']['code'],'PROJECT_FILE_UNAVAILABLE')
        self.assertFalse(self.db.exists())

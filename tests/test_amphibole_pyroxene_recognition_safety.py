"""Independent ideal cation-balance controls, not fitted to publication labels."""
from copy import deepcopy
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4
from petrolab.mineral_recognition_extended import recognize_mineral_extended
from petrolab.mineral_verification import verify_record


def ox(**v):
    return {**dict(SiO2=0, Al2O3=0, MgO=0, CaO=0, Na2O=0, K2O=0, FeO=0), **v}


def record(label, values):
    return dict(preview_id='synthetic', analysis_domain='mineral',reported_mineral={'value':label,'raw_token':label},
        measurements=[dict(field=k,unit='wt.%',source_header=f'{k} (wt.%)',raw_token=str(v),value_status='numeric') for k,v in values.items()])


class AmphibolePyroxeneRecognitionSafety(unittest.TestCase):
    def test_independent_ideal_amphibole_and_pyroxene_chemistry(self):
        # Ideal formulas from stoichiometry, not regression against label data:
        # Ca2Mg5Si8O22(OH)2, Ca2Mg4Al2Si7O22(OH)2, Mg7Si8O22(OH)2,
        # CaMgSi2O6 and MgSiO3. H2O is deliberately absent (not estimated).
        for vals, expected in [(ox(SiO2=59.17,CaO=13.81,MgO=24.81),'calcic amphibole'),
                  (ox(SiO2=51.67,CaO=13.78,MgO=19.81,Al2O3=12.53),'calcic amphibole'),
                  (ox(SiO2=61.56,MgO=36.13),'Mg-Fe amphibole-like'),
                  (ox(SiO2=55.49,CaO=25.90,MgO=18.61),'clinopyroxene'),
                  (ox(SiO2=59.85,MgO=40.15),'orthopyroxene')]:
            with self.subTest(vals=vals):
                result=recognize_mineral_extended(vals)
                self.assertEqual((result.target,result.confidence),(expected,'medium'))

    def test_low_alkali_and_low_ca_amphibole_are_not_forced_pyroxene(self):
        # Distinct synthetic low-alkali calcic and Mg-Fe compositions with
        # elemental cation proportions near amphibole, independently of labels.
        for vals,expected in [(ox(SiO2=53,CaO=12.8,MgO=20,FeO=6.9,Al2O3=2.2,Na2O=.3),'calcic amphibole'),
                  (ox(SiO2=52,CaO=4,MgO=23,FeO=9,Al2O3=3,Na2O=.4),'Mg-Fe amphibole-like')]:
            result=recognize_mineral_extended(vals)
            self.assertEqual((result.target,result.confidence),(expected,'medium'))
            self.assertFalse(any('pyroxene' in c.target for c in result.candidates))

    def test_competing_chemistry_remains_ambiguous_without_hydration(self):
        vals=ox(SiO2=54,CaO=13,MgO=23,FeO=6,Al2O3=3,Na2O=1)
        result=recognize_mineral_extended(vals)
        self.assertEqual(result.confidence,'ambiguous')
        self.assertFalse(result.target)
        self.assertIn('calcic amphibole',{c.target for c in result.candidates})
        self.assertIn('clinopyroxene',{c.target for c in result.candidates})
        reviewed=verify_record(record('amphibole',vals));self.assertIsNone(reviewed['prediction']);self.assertIsNone(reviewed['accepted'])

    def test_source_labels_and_incomplete_components_are_preserved(self):
        vals=ox(SiO2=61.56,MgO=36.13)
        for label in ('amphiboles','Антофиллит','anthophyllite'):
            r=record(label,vals);before=deepcopy(r);v=verify_record(r)
            self.assertEqual(v['prediction'],'Mg-Fe amphibole-like')
            self.assertIn('Mg-Fe amphibole-like',v['reported_compatible_targets'])
            self.assertEqual(v['reported_mineral'],label);self.assertIsNone(v['accepted']);self.assertEqual(r,before)
        r=record('anthophyllite',vals);r['measurements'][2].update(value_status='below_detection_limit',raw_token='<DL')
        before=deepcopy(r);reviewed=verify_record(r);self.assertIsNone(reviewed['prediction']);self.assertEqual(r,before)

    def test_generic_mg_fe_target_does_not_open_an_apfu_method(self):
        from petrolab.reference_formula_phase import reference_phase_evidence
        got, reason=reference_phase_evidence({'phase':'Mg-Fe amphibole-like','phase_original':'Mg-Fe amphibole-like'},
            {'method_id':'formula.amphibole.23oeq','version':'1.0.1'})
        self.assertIsNone(got)
        self.assertEqual(reason,'reference_phase_model_mismatch')

    def test_actual_ndjson_review_rejects_ambiguous_and_retains_source(self):
        fields=('SiO2','Al2O3','MgO','CaO','Na2O','K2O','FeO')
        samples=[('T1','Тремолит',{'SiO2':'59.17','CaO':'13.81','MgO':'24.81'}),
                 ('A1','Антофиллит',{'SiO2':'61.56','MgO':'36.13'}),
                 ('C1','Диопсид',{'SiO2':'55.49','CaO':'25.90','MgO':'18.61'}),
                 ('O1','Энстатит',{'SiO2':'59.85','MgO':'40.15'}),
                 ('U1','amphibole',{'SiO2':'54','CaO':'13','MgO':'23','FeO':'6','Al2O3':'3','Na2O':'1'}),
                 ('B1','amphiboles',{'SiO2':'59.17','CaO':'13.81','MgO':'<DL'})]
        expected=['calcic amphibole','Mg-Fe amphibole-like','clinopyroxene','orthopyroxene',None,None]
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'synthetic-amph.csv';db=Path(temp)/'synthetic.sqlite'
            with source.open('w',encoding='utf-8',newline='') as stream:
                writer=csv.writer(stream);writer.writerow(['Analysis','Mineral']+[f'{f} (wt.%)' for f in fields])
                for identity,label,values in samples:writer.writerow([identity,label]+[values.get(f,'0') for f in fields])
            original=source.read_bytes()
            def start():return subprocess.Popen([sys.executable,str(root/'scripts/petrolab_service.py')],cwd=root,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8')
            process=start()
            def req(op,**payload):
                process.stdin.write(json.dumps({'protocol_version':'1.0','request_id':str(uuid4()),'command':op,
                    'payload':{'project_database_path':str(db),**payload}},ensure_ascii=False)+'\n');process.stdin.flush()
                return json.loads(process.stdout.readline())
            def call(op,**payload):
                r=req(op,**payload);self.assertIn('result',r,r);return r['result']
            def stop():process.stdin.close();process.wait(timeout=10);process.stdout.close();process.stderr.close()
            try:
                current=call('import.workspace.create',sources=[{'staged_path':str(source)}])
                def decide(**decision):
                    nonlocal current
                    ses=current['session'];current=call('import.workspace.apply_decision',workspace_id=ses['workspace_id'],
                         source_id=ses['active_source_id'],expected_revision=ses['draft_revision'],decision=decision)
                block=current['active']['plan']['block_summaries'][0]
                decide(kind='analysis_domain',block_id=block['block_id'],scope_fingerprint=block['domain_scope_fingerprint'],
                       preview_ids=[r['preview_id'] for r in current['active']['plan']['planned_records']],domain='mineral',author='QA',basis='synthetic')
                decide(kind='verify_minerals');rows=current['active']['plan']['planned_records'];reviews=[r['mineral_verification'] for r in rows]
                self.assertEqual([r['prediction'] for r in reviews],expected)
                self.assertTrue(all(r['accepted'] is None for r in reviews));self.assertFalse(current['active']['mineral_acceptance_scopes'])
                ses=current['session'];denied=req('import.workspace.apply_decision',workspace_id=ses['workspace_id'],
                    expected_revision=ses['draft_revision'],source_id=ses['active_source_id'],decision={'kind':'accept_mineral','preview_id':rows[4]['preview_id']})
                self.assertEqual(denied['error']['code'],'MINERAL_UNRESOLVED')
                decide(kind='accept_mineral',preview_id=rows[0]['preview_id'],input_fingerprint=reviews[0]['input_fingerprint'])
                ses=current['session'];call('import.workspace.commit',workspace_id=ses['workspace_id'],expected_revision=ses['draft_revision'])
                before=call('project.mineral_identification.list')['identifications']
                self.assertEqual([r['reported_mineral'] for r in before],[s[1] for s in samples]);self.assertEqual(sum(r['accepted'] is not None for r in before),1)
                stop();process=start();self.assertEqual(call('project.mineral_identification.list')['identifications'],before)
                rows=call('project.analyses.list')['analyses'];self.assertEqual(len(rows),len(samples))
                by_id={s[0]:s for s in samples}
                for r in rows:
                    _,label,vals=by_id[r['identity']['Analysis']]
                    for field in fields:
                        m=r['measurements'][field];self.assertEqual(m['raw_token'],vals.get(field,'0'));self.assertEqual(m['unit'],'wt.%');self.assertIsNotNone(m['source_cell'])
                        if m['raw_token']=='<DL':self.assertIsNone(m['numeric_value'])
                self.assertEqual(source.read_bytes(),original)
            finally:
                if process.poll() is None:stop()


if __name__=='__main__':unittest.main()

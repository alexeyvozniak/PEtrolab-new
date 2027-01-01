"""Independent formula-derived compositions; no publication values copied to fixtures."""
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

MASSES = dict(SiO2=60.0843, CaO=56.0774, MgO=40.3044, Al2O3=101.9613,
              FeO=71.8444, Na2O=61.9789)
FIELDS = ('SiO2','Al2O3','MgO','CaO','Na2O','K2O','FeO')


def ox(**values):
    return {**dict.fromkeys(FIELDS,0), **values}


def ideal(**moles):
    masses = {k:v*MASSES[k] for k,v in moles.items()}
    subtotal = sum(masses.values())
    return ox(**{k:100*v/subtotal for k,v in masses.items()})


def record(label, values):
    return dict(preview_id='symbolic',analysis_domain='mineral',
        reported_mineral={'value':label,'raw_token':label},
        measurements=[dict(field=k,unit='wt.%',source_header=f'{k} (wt.%)',
            raw_token=str(v),value_status='numeric') for k,v in values.items()])


class MeliliteMonticelliteSafety(unittest.TestCase):
    def test_partial_iron_bearing_monticellite_does_not_become_melilite(self):
        # Ca(Mg0.6Fe0.4)SiO4: without Fe the incomplete ratio looks superficially
        # like melilite. Never use a supplied Total=100 as evidence of closure.
        complete=ideal(SiO2=1,CaO=1,MgO=.6,FeO=.4)
        for partial in ({k:v for k,v in complete.items() if k!='FeO'},
                        {**complete,'FeO':0}, {**complete,'FeO':float('nan')}):
            with self.subTest(partial=partial):
                result=recognize_mineral_extended({**partial,'Total':100})
                self.assertEqual(result.confidence,'unresolved')
                self.assertNotIn('melilite-group',{c.target for c in result.candidates})
                self.assertNotIn('monticellite',{c.target for c in result.candidates})
        result=recognize_mineral_extended(complete)
        self.assertEqual((result.target,result.confidence),('monticellite','medium'))

    def test_anhydrous_endmember_and_mass_deficit_boundaries(self):
        # Independent ideal akermanite, gehlenite, ferroakermanite mixture and
        # monticellite. The partial subtotal is deliberate, not recalculated.
        for v in (ideal(SiO2=2,CaO=2,MgO=1), ideal(SiO2=1,CaO=2,Al2O3=1),
                  ideal(SiO2=2,CaO=2,MgO=.8,FeO=.2)):
            with self.subTest(v=v):
                result=recognize_mineral_extended(v)
                self.assertEqual((result.target,result.confidence),('melilite-group','high'))
                marginal={k:n*.95 for k,n in v.items()}
                self.assertEqual(recognize_mineral_extended(marginal).confidence,'medium')
                self.assertNotIn('melilite-group',{c.target for c in
                    recognize_mineral_extended({k:n*.91 for k,n in v.items()}).candidates})
        v=ideal(SiO2=1,CaO=1,MgO=1)
        self.assertEqual(recognize_mineral_extended(v).target,'monticellite')
        self.assertNotIn('monticellite',{c.target for c in
            recognize_mineral_extended({k:n*.9 for k,n in v.items()}).candidates})

    def test_other_calcic_and_low_subtotal_hydrous_carbonate_controls(self):
        # No universal mass gate: known subtotal does not imply H2O or CO2.
        for vals, expected in ((ideal(SiO2=1,CaO=1),'wollastonite-type Ca silicate'),
                               (ideal(SiO2=2,CaO=1,MgO=1),'clinopyroxene'),
                               (ox(CaO=56.03),'Ca-carbonate'),
                               (ox(SiO2=45.94,Al2O3=25.98,CaO=14.29),'Ca-dominant zeolite-like framework')):
            self.assertEqual(recognize_mineral_extended(vals).target,expected)
        garnet=recognize_mineral_extended(ideal(SiO2=3,CaO=3,Al2O3=1))
        self.assertEqual(garnet.confidence,'ambiguous')
        self.assertIn('garnet',{c.target for c in garnet.candidates})

    def test_fe_forms_are_not_double_counted_and_label_does_not_select(self):
        v=ideal(SiO2=2,CaO=2,MgO=.8,FeO=.2)
        equivalent={**{k:n for k,n in v.items() if k!='FeO'},'Fe2O3t':v['FeO']*159.6882/(2*71.8444)}
        for values in (v,equivalent):
            self.assertEqual(recognize_mineral_extended(values).target,'melilite-group')
        conflict={**v,'FeOt':v['FeO']}
        self.assertNotIn('melilite-group',{c.target for c in recognize_mineral_extended(conflict).candidates})
        self.assertIsNone(verify_record(record('Melilite',conflict))['prediction'])
        for label in ('Melilite','мелилит','Monticellite','unknown phase'):
            r=record(label,v);before=deepcopy(r);review=verify_record(r)
            self.assertEqual(review['prediction'],'melilite-group')
            self.assertEqual(review['reported_mineral'],label)
            self.assertIsNone(review['accepted']);self.assertEqual(r,before)
            if label in ('Melilite','мелилит'):
                self.assertIn('melilite-group',review['reported_compatible_targets'])

    def test_service_import_incomplete_and_exact_labels_retained_after_restart(self):
        root=Path(__file__).resolve().parents[1]
        m=ideal(SiO2=1,CaO=1,MgO=.6,FeO=.4)
        a=ideal(SiO2=2,CaO=2,MgO=1)
        rows=[('M1','Monticellite',m),('A1','Melilite',a),
              ('U1','Monticellite',{**m,'FeO':'<DL'}),
              ('U2','Monticellite',{**m,'FeO':0}),
              ('U3','мелилит',{k:v*.91 for k,v in a.items()}),
              ('C1','Calcite',ox(CaO=56.03))]
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'synthetic-melilite.csv';db=Path(temp)/'synthetic.sqlite'
            captured={}
            with path.open('w',encoding='utf-8',newline='') as stream:
                writer=csv.writer(stream);writer.writerow(['Analysis','Mineral']+[f'{f} (wt.%)' for f in FIELDS]+['Total (wt.%)'])
                for identity,label,values in rows:
                    tokens=[str(values[k]) if isinstance(values[k],str) else f'{values[k]:.6f}' for k in FIELDS]
                    captured[identity]=dict(zip(FIELDS,tokens))
                    writer.writerow([identity,label]+tokens+['100'])
            original=path.read_bytes()
            def start():return subprocess.Popen([sys.executable,str(root/'scripts/petrolab_service.py')],
                cwd=root,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8')
            process=start()
            def req(op,**payload):
                process.stdin.write(json.dumps({'protocol_version':'1.0','request_id':str(uuid4()),'command':op,
                    'payload':{'project_database_path':str(db),**payload}},ensure_ascii=False)+'\n');process.stdin.flush()
                return json.loads(process.stdout.readline())
            def call(op,**payload):
                r=req(op,**payload);self.assertIn('result',r,r);return r['result']
            def stop():process.stdin.close();process.wait(timeout=10);process.stdout.close();process.stderr.close()
            try:
                current=call('import.workspace.create',sources=[{'staged_path':str(path)}])
                def decide(**decision):
                    nonlocal current
                    sess=current['session'];current=call('import.workspace.apply_decision',workspace_id=sess['workspace_id'],
                        source_id=sess['active_source_id'],expected_revision=sess['draft_revision'],decision=decision)
                block=current['active']['plan']['block_summaries'][0]
                decide(kind='analysis_domain',block_id=block['block_id'],scope_fingerprint=block['domain_scope_fingerprint'],
                    preview_ids=[r['preview_id'] for r in current['active']['plan']['planned_records']],domain='mineral',author='QA',basis='synthetic ideal formulae')
                decide(kind='verify_minerals')
                planned=current['active']['plan']['planned_records'];reviews=[r['mineral_verification'] for r in planned]
                self.assertEqual([r['prediction'] for r in reviews],
                    ['monticellite','melilite-group',None,None,None,'Ca-carbonate'])
                self.assertTrue(all(r['accepted'] is None for r in reviews))
                self.assertEqual([r['reported_mineral'] for r in reviews],[r[1] for r in rows])
                sess=current['session']
                denied=req('import.workspace.apply_decision',workspace_id=sess['workspace_id'],source_id=sess['active_source_id'],
                    expected_revision=sess['draft_revision'],decision={'kind':'accept_mineral','preview_id':planned[2]['preview_id']})
                self.assertEqual(denied['error']['code'],'MINERAL_UNRESOLVED')
                decide(kind='accept_mineral',preview_id=planned[1]['preview_id'],input_fingerprint=reviews[1]['input_fingerprint'])
                sess=current['session'];call('import.workspace.commit',workspace_id=sess['workspace_id'],expected_revision=sess['draft_revision'])
                before=call('project.mineral_identification.list')['identifications']
                self.assertEqual(sum(r['accepted'] is not None for r in before),1)
                stop();process=start();self.assertEqual(call('project.mineral_identification.list')['identifications'],before)
                for r in call('project.analyses.list')['analyses']:
                    for field,token in captured[r['identity']['Analysis']].items():
                        v=r['measurements'][field];self.assertEqual(v['raw_token'],token)
                        self.assertEqual(v['unit'],'wt.%');self.assertIsNotNone(v['source_cell'])
                        if token=='<DL':self.assertIsNone(v['numeric_value'])
                self.assertEqual(path.read_bytes(),original)
            finally:
                if process.poll() is None:stop()


if __name__=='__main__':unittest.main()

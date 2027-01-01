"""Conservative chemistry evidence for ordinary garnet versus hydrous alternatives."""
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

FIELDS=('SiO2','Al2O3','MgO','CaO','Na2O','K2O','FeO','Fe2O3','MnO')
MASSES=dict(SiO2=60.0843,CaO=56.0774,MgO=40.3044,Al2O3=101.9613,
            FeO=71.8444,Fe2O3=159.6882,Na2O=61.9789,K2O=94.196,
            MnO=70.9374,H2O=18.01528)


def ideal(**moles):
    masses={k:v*MASSES[k] for k,v in moles.items()}
    total=sum(masses.values())
    # Known stoichiometric H2O only enters the synthetic denominator. It is
    # never passed to recognition or estimated on an unknown natural phase.
    return dict.fromkeys(FIELDS,0)|{k:100*v/total for k,v in masses.items() if k!='H2O'}


def record(label, values):
    return dict(preview_id='symbolic',analysis_domain='mineral',
        reported_mineral={'value':label,'raw_token':label},
        measurements=[dict(field=k,unit='wt.%',source_header=f'{k} (wt.%)',
          raw_token=str(v),value_status='numeric') for k,v in values.items()])


class AmphiboleGarnetUncertainty(unittest.TestCase):
    def test_independent_pargasite_and_ferrous_substitution_ambiguous(self):
        # NaCa2Mg4Al3Si6O22(OH)2 and one Fe-for-Mg substitution. Ordinary
        # garnet is nominally alkali-poor; these are genuinely Na-bearing.
        for vals in (ideal(SiO2=6,CaO=2,MgO=4,Al2O3=1.5,Na2O=.5,H2O=1),
                     ideal(SiO2=6,CaO=2,MgO=3.25,FeO=.75,Al2O3=1.5,Na2O=.5,H2O=1)):
            for row in (vals,{k:v for k,v in vals.items() if k!='FeO'}):
                pred=recognize_mineral_extended(row|{'Total':100})
                self.assertEqual(pred.confidence,'ambiguous')
                self.assertFalse(pred.target)
                self.assertIn('calcic amphibole',{c.target for c in pred.candidates})
                garnet=next(c for c in pred.candidates if c.target=='garnet')
                self.assertLess(garnet.score,7)
                self.assertIn('requires review',garnet.reasons[0])

    def test_ordinary_garnet_controls_and_incomplete_matrix(self):
        # Independent garnet endmember stoichiometry; no structural formula
        # recalculation and no assumptions about mixed sites.
        for vals in (ideal(SiO2=3,MgO=3,Al2O3=1),ideal(SiO2=3,FeO=3,Al2O3=1),
                     ideal(SiO2=3,CaO=3,Fe2O3=1),ideal(SiO2=3,MnO=3,Al2O3=1)):
            self.assertEqual((recognize_mineral_extended(vals).target,recognize_mineral_extended(vals).confidence),
                             ('garnet','medium'))
            incomplete={k:v*.89 for k,v in vals.items()}
            self.assertFalse(recognize_mineral_extended(incomplete|{'Total':100}).target)
        grossular=recognize_mineral_extended(ideal(SiO2=3,CaO=3,Al2O3=1))
        self.assertEqual(grossular.confidence,'ambiguous')
        self.assertIn('garnet',{c.target for c in grossular.candidates})

    def test_hydrogarnet_candidate_and_hydrous_control_not_suppressed(self):
        # Ca3Al2(SiO4)2(OH)4; ordinary garnet gate must not prohibit this
        # separate chemical hypothesis or transform OH into a measured value.
        h=ideal(SiO2=2,CaO=3,Al2O3=1,H2O=2)
        self.assertEqual(recognize_mineral_extended(h).target,'Ca-Al garnet / hydrogarnet-like')
        c=ideal(SiO2=3,MgO=5,Al2O3=1,H2O=4)
        self.assertEqual(recognize_mineral_extended(c).target,'chlorite-smectite-like phyllosilicate')

    def test_labeled_or_unlabeled_ambiguous_internal_and_service_input(self):
        a=ideal(SiO2=6,CaO=2,MgO=3.25,FeO=.75,Al2O3=1.5,Na2O=.5,H2O=1)
        for label in ('amphiboles','Гранат','unknown'):
            r=record(label,a);before=deepcopy(r);v=verify_record(r)
            self.assertIsNone(v['prediction']);self.assertIsNone(v['accepted'])
            self.assertEqual(v['confidence'],'ambiguous')
            self.assertEqual(v['reported_mineral'],label);self.assertEqual(r,before)
        g=ideal(SiO2=3,MgO=3,Al2O3=1)
        root=Path(__file__).resolve().parents[1]
        rows=[('A','amphiboles',a),('U','Гранат',{**a,'FeO':'<DL'}),
              ('G','Пироп',g),('I','Гранат',{k:v*.89 for k,v in g.items()})]
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'synthetic-amph-garnet.csv';db=Path(temp)/'synthetic.sqlite';tokens={}
            with path.open('w',encoding='utf-8',newline='') as stream:
                writer=csv.writer(stream);writer.writerow(['Analysis','Mineral']+[f'{f} (wt.%)' for f in FIELDS]+['Total (wt.%)'])
                for identity,label,values in rows:
                    vals=[str(values[k]) if isinstance(values[k],str) else f'{values[k]:.6f}' for k in FIELDS]
                    tokens[identity]=dict(zip(FIELDS,vals))
                    writer.writerow([identity,label]+vals+['100'])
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
                self.assertEqual([r['prediction'] for r in reviews],[None,None,'garnet',None])
                self.assertTrue(all(r['accepted'] is None for r in reviews))
                self.assertEqual([r['reported_mineral'] for r in reviews],[r[1] for r in rows])
                sess=current['session'];denied=req('import.workspace.apply_decision',workspace_id=sess['workspace_id'],
                    source_id=sess['active_source_id'],expected_revision=sess['draft_revision'],decision={'kind':'accept_mineral','preview_id':planned[0]['preview_id']})
                self.assertEqual(denied['error']['code'],'MINERAL_UNRESOLVED')
                decide(kind='accept_mineral',preview_id=planned[2]['preview_id'],input_fingerprint=reviews[2]['input_fingerprint'])
                sess=current['session'];call('import.workspace.commit',workspace_id=sess['workspace_id'],expected_revision=sess['draft_revision'])
                before=call('project.mineral_identification.list')['identifications'];self.assertEqual(sum(r['accepted'] is not None for r in before),1)
                stop();process=start();self.assertEqual(call('project.mineral_identification.list')['identifications'],before)
                for r in call('project.analyses.list')['analyses']:
                    for field,token in tokens[r['identity']['Analysis']].items():
                        v=r['measurements'][field];self.assertEqual(v['raw_token'],token)
                        self.assertEqual(v['unit'],'wt.%');self.assertIsNotNone(v['source_cell'])
                        if token=='<DL':self.assertIsNone(v['numeric_value'])
                self.assertEqual(path.read_bytes(),original)
            finally:
                if process.poll() is None:stop()


if __name__=='__main__':unittest.main()

"""Independent calcic amphibole/pyroxene ratios with missing major constituents."""
from copy import deepcopy
import csv
import json
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest
from uuid import uuid4

from petrolab.mineral_recognition_extended import recognize_mineral_extended
from petrolab.mineral_verification import verify_record

FIELDS=('SiO2','Al2O3','MgO','CaO','Na2O','K2O','FeO')
MASSES=dict(SiO2=60.0843,CaO=56.0774,MgO=40.3044,FeO=71.8444,H2O=18.01528)


def ideal(**moles):
    masses={k:v*MASSES[k] for k,v in moles.items()};total=sum(masses.values())
    # H2O only belongs to the independently constructed synthetic
    # composition's denominator. Never pass it to the recognizer.
    return dict.fromkeys(FIELDS,0)|{k:100*v/total for k,v in masses.items() if k!='H2O'}


def record(label, values):
    return dict(preview_id='symbolic',analysis_domain='mineral',
        reported_mineral={'value':label,'raw_token':label},
        measurements=[dict(field=k,unit='wt.%',source_header=f'{k} (wt.%)',
          raw_token=str(v),value_status='numeric') for k,v in values.items()])


class PartialCpxAmphiboleUncertainty(unittest.TestCase):
    def test_partial_iron_bearing_actinolite_keeps_only_uncertainty(self):
        # Independent Ca2(Mg2.5Fe2.5)Si8O22(OH)2, not source fixture values.
        v=ideal(SiO2=8,CaO=2,MgO=2.5,FeO=2.5,H2O=1)
        self.assertEqual(recognize_mineral_extended(v).target,'calcic amphibole')
        for partial in ({k:x for k,x in v.items() if k!='FeO'},v|{'FeO':0},v|{'FeO':float('nan')}):
            result=recognize_mineral_extended(partial|{'Total':100})
            self.assertFalse(result.target);self.assertEqual(result.confidence,'ambiguous')
            self.assertIn('clinopyroxene',{c.target for c in result.candidates})
            self.assertIn('pyroxene/amphibole unresolved',result.reasons[0])
            self.assertFalse(any('amphibole' in c.target for c in result.candidates))
        for label in ('Amphibole','Clinopyroxene','unknown'):
            r=record(label,v|{'FeO':0});before=deepcopy(r);review=verify_record(r)
            self.assertIsNone(review['prediction']);self.assertIsNone(review['accepted'])
            self.assertEqual(r,before);self.assertEqual(review['reported_mineral'],label)
        r=record('Amphibole',{k:x for k,x in v.items() if k!='FeO'})
        self.assertEqual(verify_record(r)['status'],'insufficient_input')

    def test_independent_genuine_calcic_pyroxene_and_complete_amphibole_controls(self):
        # Ca(Mg0.5Fe0.5)Si2O6 has Ca/Si=.5 even if Fe is unavailable,
        # unlike calcic amphibole. The broad chemistry candidate stays medium,
        # not verified species and not confirmation of missing Fe.
        c=ideal(SiO2=2,CaO=1,MgO=.5,FeO=.5)
        for row in (c,{k:x for k,x in c.items() if k!='FeO'}):
            pred=recognize_mineral_extended(row)
            self.assertEqual((pred.target,pred.confidence),('clinopyroxene','medium'))
        full=ideal(SiO2=8,CaO=2,MgO=5,H2O=1)
        self.assertEqual((recognize_mineral_extended(full).target,recognize_mineral_extended(full).confidence),
                         ('calcic amphibole','medium'))

    def test_real_service_does_not_accept_ambiguous_partial_inputs(self):
        a=ideal(SiO2=8,CaO=2,MgO=2.5,FeO=2.5,H2O=1)
        c=ideal(SiO2=2,CaO=1,MgO=.5,FeO=.5)
        rows=[('A','Amphibole',a),('P','Clinopyroxene',a|{'FeO':0}),
              ('B','Amphibole',a|{'FeO':'<DL'}),('C','Clinopyroxene',c)]
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'synthetic-partial.csv';db=Path(temp)/'synthetic.sqlite';tokens={}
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
                self.assertEqual([r['prediction'] for r in reviews],['calcic amphibole',None,None,'clinopyroxene'])
                self.assertTrue(all(r['accepted'] is None for r in reviews))
                self.assertEqual([r['reported_mineral'] for r in reviews],[r[1] for r in rows])
                sess=current['session'];denied=req('import.workspace.apply_decision',workspace_id=sess['workspace_id'],
                    source_id=sess['active_source_id'],expected_revision=sess['draft_revision'],decision={'kind':'accept_mineral','preview_id':planned[1]['preview_id']})
                self.assertEqual(denied['error']['code'],'MINERAL_UNRESOLVED')
                sess=current['session'];call('import.workspace.commit',workspace_id=sess['workspace_id'],expected_revision=sess['draft_revision'])
                before=call('project.mineral_identification.list')['identifications'];self.assertTrue(all(r['accepted'] is None for r in before))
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

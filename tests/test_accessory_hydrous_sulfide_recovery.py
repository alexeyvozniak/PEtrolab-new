"""Synthetic independent mineral-family controls and real NDJSON acceptance.
No external or user-private analytical records are included in these fixtures.
"""
from copy import deepcopy
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4
from petrolab.mineral_recognition_extended import (recognize_mineral_extended,
    EXTENDED_REFERENCE_VERSION, EXTENDED_CATALOG_HASH)
from petrolab.mineral_verification import verify_record


def ox(**v):
    return {**dict(SiO2=0, Al2O3=0, MgO=0, CaO=0, Na2O=0, K2O=0, FeO=0), **v}


def evidence(label, values):
    return dict(preview_id='synthetic', analysis_domain='mineral',reported_mineral={'value':label,'raw_token':label},
        measurements=[dict(field=k,unit='wt.%',source_header=f'{k} (wt.%)',raw_token=str(v),
                           reported_fe_form='unresolved' if k=='Fe' else None,value_status='numeric') for k,v in values.items()])


class FamilyRecognitionSafety(unittest.TestCase):
    def test_fluorite_carbonate_sulfate_independent_endmembers(self):
        for vals,target,confidence in [(ox(CaO=71.82,F=48.67),'Ca-F fluoride','high'),
                (ox(CaO=56.03,CO2=43.97),'Ca-carbonate','medium'),
                (ox(CaO=30.41,MgO=21.86,CO2=47.73),'Ca-Mg carbonate','medium'),
                (ox(SrO=70.18,CO2=29.82),'Sr-carbonate','medium'),
                (ox(SrO=56.4,SO3=43.6),'celestine','high'), (ox(Fe2O3=100),'Fe-oxide','medium')]:
            with self.subTest(vals=vals):
                r=recognize_mineral_extended(vals)
                self.assertEqual((r.target,r.confidence),(target,confidence))
        for vals in (ox(CaO=40,F=12),ox(SrO=55,CaO=10,F=18)):
            self.assertFalse(any('carbonate' in c.target for c in recognize_mineral_extended(vals).candidates))
        r=verify_record(evidence('Флюорит',ox(CaO=71.82,F=48.67)))
        self.assertEqual(r['reported_chemical_target'],'Ca-F fluoride');self.assertIsNone(r['accepted'])
        raw=evidence('fluorite',ox(CaO=71.82,F=48.67));raw['measurements'][-1].update(raw_token='<DL>',value_status='below_detection_limit')
        before=deepcopy(raw);self.assertIsNone(verify_record(raw)['prediction']);self.assertEqual(raw,before)

    def test_columbite_pyrochlore_and_lueshite_are_not_conflated(self):
        for vals,target in [(ox(FeO=21.28,Nb2O5=78.72),'Fe-Mn Nb-Ta oxide'),
                    (ox(MnO=13.83,Ta2O5=86.17),'Fe-Mn Nb-Ta oxide'),
                    (ox(CaO=15.41,Na2O=8.52,Nb2O5=73.05,F=5.22),'pyrochlore-supergroup'),
                    (ox(CaO=17.42,Nb2O5=82.58),'Nb-Ta oxide'), (ox(Na2O=18.91,Nb2O5=81.09),'Nb-Ta oxide'),
                    (ox(Nb2O5=75),'Nb-Ta oxide')]:
            with self.subTest(vals=vals):
                r=recognize_mineral_extended(vals);self.assertEqual((r.target,r.confidence),(target,'medium'))
                self.assertEqual(r.catalog_hash,EXTENDED_CATALOG_HASH);self.assertEqual(r.reference_version,EXTENDED_REFERENCE_VERSION)
        r=verify_record(evidence('Колумбит',ox(FeO=21.28,Nb2O5=78.72)))
        self.assertEqual(r['reported_chemical_target'],'Fe-Mn Nb-Ta oxide');self.assertIsNone(r['accepted'])
        self.assertEqual(r['catalog_hash'],EXTENDED_CATALOG_HASH)

    def test_serpentine_not_olivine_or_brucite(self):
        for vals,target,confidence in [(ox(SiO2=43.36,MgO=43.64),'serpentine-like silicate','medium'),
                          (ox(SiO2=42.70,MgO=57.30),'olivine','high'),
                          (ox(SiO2=29.5,FeO=70.5),'olivine','high'),
                          (ox(SiO2=38.7,MgO=57.6,FeO=1.8,MnO=1.1),'olivine','medium'),
                          (ox(MgO=69.11),'Mg-rich non-silicate','medium')]:
            with self.subTest(vals=vals):
                r=recognize_mineral_extended(vals);self.assertEqual((r.target,r.confidence),(target,confidence))
        r=recognize_mineral_extended(ox(SiO2=35,MgO=39,FeO=5))
        self.assertNotEqual(r.target,'olivine');self.assertNotEqual(r.confidence,'high')
        r=recognize_mineral_extended(ox(SiO2=7.1,MgO=39,FeO=17))
        self.assertFalse(any('carbonate' in c.target or 'serpentine' in c.target for c in r.candidates))

    def test_chlorite_mixed_layer_and_garnet_control(self):
        for vals in (ox(SiO2=32.43,Al2O3=18.35,MgO=36.26), ox(SiO2=32.5,Al2O3=14.5,MgO=17,FeO=26,CaO=.4,Na2O=.2)):
            r=recognize_mineral_extended(vals);self.assertEqual((r.target,r.confidence),('chlorite-smectite-like phyllosilicate','medium'))
            self.assertNotIn('garnet',{c.target for c in r.candidates})
        self.assertEqual(recognize_mineral_extended(ox(SiO2=44.7,Al2O3=25.3,MgO=30.0)).target,'garnet')
        r=verify_record(evidence('Хлорит-смектит',ox(SiO2=32.5,Al2O3=14.5,MgO=17,FeO=26,CaO=.4,Na2O=.2)))
        self.assertEqual(r['reported_chemical_target'],'chlorite-smectite-like phyllosilicate');self.assertIsNone(r['accepted'])

    def test_zeolite_na_ca_framework_versus_feldspar_nepheline(self):
        for vals,target,confidence in [(ox(SiO2=47.4,Al2O3=26.8,Na2O=16.3),'Na-dominant zeolite-like framework','medium'),
                   (ox(SiO2=47.46,Al2O3=20.13,CaO=11.07),'Ca-dominant zeolite-like framework','medium'),
                   (ox(SiO2=54.58,Al2O3=23.16,Na2O=14.08),'Na-dominant zeolite-like framework','medium'),
                   (ox(SiO2=68.74,Al2O3=19.46,Na2O=11.8),'plagioclase','high'),
                   (ox(SiO2=42.30,Al2O3=35.89,Na2O=21.81),'nepheline','high')]:
            with self.subTest(vals=vals):
                out=recognize_mineral_extended(vals);self.assertEqual((out.target,out.confidence),(target,confidence))
        r=verify_record(evidence('Analcite',ox(SiO2=54.58,Al2O3=23.16,Na2O=14.08)))
        self.assertIn('Na-dominant zeolite-like framework',r['reported_compatible_targets']);self.assertIsNone(r['accepted'])
        missing=ox(SiO2=47.4,Al2O3=26.8,Na2O=16.3);del missing['CaO']
        self.assertNotEqual(recognize_mineral_extended(missing).target,'Na-dominant zeolite-like framework')
        self.assertIsNone(verify_record(evidence('natrolite',missing))['prediction'])

    def test_elemental_sulfide_families_require_positive_mass_closure(self):
        for label,values,target in [('Пирит',dict(Fe=46.55,S=53.45),'Fe-disulfide-like'),
                 ('Халькопирит',dict(Fe=30.43,Cu=34.63,S=34.94),'Cu-Fe sulfide-like'),
                 ('Сфалерит',dict(Zn=67.1,S=32.9),'Zn-dominant sulfide-like'),('Галенит',dict(Pb=86.6,S=13.4),'Pb-dominant sulfide-like')]:
            with self.subTest(label=label):
                r=recognize_mineral_extended(values);self.assertEqual((r.target,r.confidence),(target,'medium'))
                source=evidence(label,values);source['measurements'].append(dict(field='As',unit='wt.%',raw_token='<DL',value_status='below_detection_limit'))
                before=deepcopy(source);v=verify_record(source)
                self.assertEqual(v['prediction'],target);self.assertEqual(v['reported_chemical_target'],target)
                self.assertEqual(v['confidence'],'medium');self.assertIsNone(v['accepted'])
                self.assertIn('As',v['unquantified_optional_fields']);self.assertEqual(source,before)
        for vals in (dict(Fe=20,S=20),dict(Fe=46.55,S=53.45,FeO=2),dict(Pb=68,S=10.5,O=21.5)):
            self.assertFalse(recognize_mineral_extended(vals).target);self.assertIsNone(verify_record(evidence('unknown',vals))['prediction'])
        src=evidence('pyrite',dict(Fe=46.55,S=53.45));src['measurements'][1].update(raw_token='ND',value_status='not_determined')
        v=verify_record(src);self.assertIsNone(v['prediction']);self.assertNotIn('S',v['unquantified_optional_fields']);self.assertIn('S',v['unquantified_fields'])
        src=evidence('pyrite',dict(Fe=46.55,S=53.45));src['measurements'][0].update(source_header='FeO (wt.%)',reported_fe_form='FeO')
        self.assertIsNone(verify_record(src)['prediction'])
        # Routine oxide table with trace elemental S/Cu is not a sulfide table.
        r=verify_record(evidence('olivine',ox(SiO2=42.70,MgO=57.30,S=0.01,Cu=0.02)))
        self.assertEqual(r['prediction'],'olivine');self.assertEqual(r['chemical_basis'],'oxide_major_elements')

    def test_real_ndjson_two_bases_raw_tokens_and_confirmation(self):
        root=Path(__file__).resolve().parents[1]
        groups=[(('Fe','Cu','Zn','Pb','S','As'), [
                    ('P1','Пирит',{'Fe':'46.55','S':'53.45','As':'<DL'}),
                    ('C1','Халькопирит',{'Fe':'30.43','Cu':'34.63','S':'34.94','As':'ND'}),
                    ('Z1','Сфалерит',{'Zn':'67.1','S':'32.9','As':'<DL'}),
                    ('G1','Галенит',{'Pb':'86.6','S':'13.4','As':'ND'}),
                    ('U1','unknown',{'Fe':'46.55','S':'ND','As':'<DL'})],
                   ['Fe-disulfide-like','Cu-Fe sulfide-like','Zn-dominant sulfide-like','Pb-dominant sulfide-like',None]),
                (('SiO2','Al2O3','MgO','CaO','Na2O','K2O','FeO','F','Nb2O5','Ta2O5','SrO'), [
                    ('A1','Флюорит',{'CaO':'71.82','F':'48.67'}),
                    ('A2','Колумбит',{'FeO':'21.28','Nb2O5':'78.72'}),
                    ('A3','Пирохлор',{'CaO':'15.41','Na2O':'8.52','Nb2O5':'73.05','F':'5.22'}),
                    ('A4','Стронцианит',{'SrO':'70.18'}),
                    ('H1','Антигорит',{'SiO2':'43.36','MgO':'43.64'}),
                    ('H2','Хлорит-смектит',{'SiO2':'32.5','Al2O3':'14.5','MgO':'17','FeO':'26','CaO':'.4','Na2O':'.2'}),
                    ('H3','Analcite',{'SiO2':'54.58','Al2O3':'23.16','Na2O':'14.08'}),
                    ('H4','Оливин',{'SiO2':'42.70','MgO':'57.30'}),
                    ('U2','fluorite',{'CaO':'71.82','F':'<DL'})],
                   ['Ca-F fluoride','Fe-Mn Nb-Ta oxide','pyrochlore-supergroup','Sr-carbonate','serpentine-like silicate','chlorite-smectite-like phyllosilicate','Na-dominant zeolite-like framework','olivine',None])]
        with tempfile.TemporaryDirectory() as temp:
            db=Path(temp)/'synthetic.sqlite'
            def start():return subprocess.Popen([sys.executable,str(root/'scripts/petrolab_service.py')],cwd=root,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8')
            process=start()
            def call(op,**payload):
                process.stdin.write(json.dumps({'protocol_version':'1.0','request_id':str(uuid4()),'command':op,
                    'payload':{'project_database_path':str(db),**payload}},ensure_ascii=False)+'\n');process.stdin.flush()
                r=json.loads(process.stdout.readline());self.assertIn('result',r,r);return r['result']
            def stop():process.stdin.close();process.wait(timeout=10);process.stdout.close();process.stderr.close()
            try:
                expected={}
                for i,(fields,samples,predictions) in enumerate(groups):
                    source=Path(temp)/f'group-{i}.csv'
                    with source.open('w',encoding='utf-8',newline='') as stream:
                        writer=csv.writer(stream);writer.writerow(['Analysis','Mineral']+[f'{f} (wt.%)' for f in fields])
                        for identity,label,values in samples:
                            writer.writerow([identity,label]+[values.get(f,'0') for f in fields]);expected[identity]=(label,fields,values)
                    original=source.read_bytes();current=call('import.workspace.create',sources=[{'staged_path':str(source)}])
                    def decide(**decision):
                        nonlocal current
                        ses=current['session'];current=call('import.workspace.apply_decision',workspace_id=ses['workspace_id'],source_id=ses['active_source_id'],
                            expected_revision=ses['draft_revision'],decision=decision)
                    block=current['active']['plan']['block_summaries'][0]
                    decide(kind='analysis_domain',block_id=block['block_id'],scope_fingerprint=block['domain_scope_fingerprint'],
                           preview_ids=[r['preview_id'] for r in current['active']['plan']['planned_records']],domain='mineral',author='QA',basis='synthetic')
                    decide(kind='verify_minerals');reviews=[r['mineral_verification'] for r in current['active']['plan']['planned_records']]
                    self.assertEqual([r['prediction'] for r in reviews],predictions)
                    self.assertTrue(all(r['accepted'] is None for r in reviews))
                    scopes=current['active']['mineral_acceptance_scopes']
                    if i==0:self.assertFalse(scopes)
                    else:
                        self.assertEqual({s['target'] for s in scopes},{'Ca-F fluoride','olivine'})
                        # Accept just fluoride manually; all other source labels remain unchanged.
                        decide(kind='accept_mineral',scope_id=next(s['scope_id'] for s in scopes if s['target']=='Ca-F fluoride'))
                    ses=current['session'];call('import.workspace.commit',workspace_id=ses['workspace_id'],expected_revision=ses['draft_revision'])
                    self.assertEqual(source.read_bytes(),original)
                before=call('project.mineral_identification.list')['identifications']
                self.assertEqual(sum(r['accepted'] is not None for r in before),1)
                self.assertEqual([r['accepted']['target'] for r in before if r['accepted']],['Ca-F fluoride'])
                stop();process=start();self.assertEqual(call('project.mineral_identification.list')['identifications'],before)
                rows=call('project.analyses.list')['analyses'];self.assertEqual(len(rows),len(expected))
                for rec in rows:
                    ident=rec['identity']['Analysis'];label,fields,vals=expected[ident]
                    for field in fields:
                        m=rec['measurements'][field];self.assertEqual(m['raw_token'],vals.get(field,'0'));self.assertEqual(m['unit'],'wt.%');self.assertIsNotNone(m['source_cell'])
                        if m['raw_token'] in {'<DL','ND'}:self.assertIsNone(m['numeric_value'])
            finally:
                if process.poll() is None:stop()


if __name__=='__main__':unittest.main()

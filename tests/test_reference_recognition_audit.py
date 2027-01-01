"""Synthetic audit fixtures: no published or private chemistry is embedded."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from petrolab.reference_recognition_audit import audit_reference_recognition


def sha(data): return hashlib.sha256(data).hexdigest()


def component(field, value, i, *, unit='wt.%', qualifier=None, kind=None, measurement_set=None):
    obj = {'field': field, 'unit': unit, 'value': value, 'qualifier': qualifier,
           'raw_token': ('<DL' if qualifier == 'below_detection_limit' else '' if value is None else str(value)),
           'source_cell': f'X{i}', 'source_header': f'{field} ({unit})'}
    if kind is not None: obj['value_kind'] = kind
    if measurement_set is not None: obj['measurement_set'] = measurement_set
    if field in {'Fe', 'FeO', 'FeOt', 'Fe2O3', 'Fe2O3t'}: obj['reported_fe_form'] = field
    return obj


def record(identity, phase, measurements, *, original=None, observation='measured', domain='mineral', **extra):
    return {'source_record_id': identity, 'source_locator': 'Synthetic fixture ' + identity,
            'phase': phase, 'phase_original': original or phase, 'measurements': measurements,
            'method': 'EPMA', 'observation_kind': observation, 'domain': domain, **extra}


def olivine():
    return [component(k,v,i) for i,(k,v) in enumerate({'SiO2':42.7,'Al2O3':0,'MgO':57.3,'CaO':0,'Na2O':0,'K2O':0,'FeO':0,'Total':100}.items())]


def write_pack(root, rows, dataset_id='synthetic-audit', *, license_name='CC0-1.0', license_url='https://creativecommons.org/publicdomain/zero/1.0/'):
    pack=root/'datasets'/dataset_id;pack.mkdir(parents=True)
    data=b''.join((json.dumps(x,ensure_ascii=False)+'\n').encode() for x in rows)
    (pack/'analyses.ndjson').write_bytes(data)
    raw_dir=pack/'raw';raw_dir.mkdir();raw=b'This is synthetic test evidence, not a published mineral record.';(raw_dir/'synthetic.txt').write_bytes(raw)
    manifest={'schema_version':1,'dataset_id':dataset_id,'version':'test-1','title':'Synthetic audit fixture',
              'source_url':'https://example.org/synthetic','license':license_name,'license_url':license_url,
              'citation':'Synthetic test fixture (not research evidence)','redistributable':True,'data_sha256':sha(data),
              'raw_filename':'synthetic.txt','raw_sha256':sha(raw),'phase_vocabulary':'synthetic-v1'}
    (pack/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
    return pack


class ReferenceRecognitionAuditTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)/'bundle';self.root.mkdir()
        sulf=[component('Fe',46.55,0),component('S',53.45,1),component('As',None,2,qualifier='below_detection_limit'),component('Total',100,3)]
        derived=olivine();derived[-2]['value_kind']='source_derived'
        unknown=olivine();unknown[1]['value_kind']='unknown'
        multi=olivine();multi[0]['measurement_set']='separate method'
        duplicate=olivine();duplicate.append(component('MgO',57.3,20))
        self.rows=[record('sulf','pyrite',sulf),record('mismatch','garnet',olivine()),
                   record('fallback','olivine',olivine(),original='unmapped author spelling'),
                   record('unmapped','unmapped species',olivine()),
                   record('conflict','olivine',olivine(),original='garnet'),
                   record('unresolved-label','olivine',olivine(),phase_status='unresolved'),
                   record('derived','olivine',derived),record('unknown-component','olivine',unknown),
                   record('unknown-record','olivine',olivine(),observation='unknown'),
                   record('aggregate','olivine',olivine(),observation='aggregate'),
                   record('whole-rock','whole rock',olivine(),domain='whole-rock'),
                   record('trace','olivine',[component('Mg',100,0,unit='ppm')]),
                   record('multi','olivine',multi),record('duplicate','olivine',duplicate)]
        self.pack=write_pack(self.root,self.rows)
        self._index()

    def _index(self):
        files=[p for p in self.root.rglob('*') if p.is_file() and p.name!='CHECKSUMS.sha256']
        (self.root/'CHECKSUMS.sha256').write_text(''.join(f'{sha(p.read_bytes())}  {p.relative_to(self.root).as_posix()}\n' for p in sorted(files)),encoding='utf-8')

    def test_denominators_ground_truth_and_censored_optional(self):
        before={p.relative_to(self.root):sha(p.read_bytes()) for p in self.root.rglob('*') if p.is_file()}
        r=audit_reference_recognition(self.root)
        c=r['overall']['counts']
        self.assertEqual((r['pack_count'],r['source_record_count'],r['accepted_assignment_count']),(1,14,0))
        self.assertEqual(c['source_records'],14)
        self.assertEqual(c['source_measurements'],sum(len(x['measurements']) for x in self.rows))
        self.assertEqual(c['excluded_observation_kind_unknown'],1)
        self.assertEqual(c['excluded_observation_kind_aggregate'],1)
        self.assertEqual(c['excluded_non_mineral_domain'],1)
        self.assertEqual(c['excluded_no_component_wt_percent'],1)
        self.assertEqual(c['excluded_multiple_wt_measurement_sets'],1)
        self.assertEqual(c['direct_excluded_duplicate_component'],1)
        self.assertEqual(c['strict_attempted'],9)
        self.assertEqual(c['strict_evaluable'],6)
        self.assertEqual(c['strict_insufficient'],3)
        self.assertEqual(sum(v['count'] for v in r['overall']['strict_confusion']),c['strict_evaluable'])
        self.assertEqual(sum(v['count'] for v in r['overall']['direct_confusion']),c['direct_attempted'])
        self.assertEqual(sum(v['counts']['source_records'] for v in r['phases']),14)
        self.assertEqual(r['overall']['labels']['staged_label_fallback'],1)
        self.assertEqual(r['overall']['labels']['unmapped_publication_label'],2) # whole rock plus unknown mineral
        self.assertEqual(r['overall']['labels']['label_mapping_disagreement'],1)
        self.assertEqual(r['overall']['labels']['source_phase_status_unresolved'],1)
        self.assertEqual(r['cohorts']['source_derived_iron']['counts']['strict_insufficient'],1)
        self.assertEqual(r['cohorts']['elemental_sulfide_requested']['counts']['strict_medium_agree'],1)
        self.assertEqual(r['overall']['source_qualifier']['below_detection_limit'],1)
        self.assertGreater(r['overall']['source_value_kind']['source_derived'],0)
        self.assertEqual(r['overall']['source_value_kind']['unknown'],1)
        self.assertTrue(any(x['publication_label']=='garnet' and x['prediction']=='olivine' for x in r['disagreement_counts']))
        self.assertEqual({p.relative_to(self.root):sha(p.read_bytes()) for p in self.root.rglob('*') if p.is_file()},before)

    def test_archive_directory_checksums_and_bounded_examples(self):
        base=audit_reference_recognition(self.root,examples_per_group=0)
        zip_path=self.root.parent/'synthetic.zip'
        with zipfile.ZipFile(zip_path,'w') as archive:
            for p in sorted(self.root.rglob('*')):
                if p.is_file():archive.write(p,p.relative_to(self.root).as_posix())
        r=audit_reference_recognition(zip_path,examples_per_group=1)
        self.assertEqual(r['source_archive_sha256'],sha(zip_path.read_bytes()))
        self.assertEqual(r['verified_inventory_sha256'],base['verified_inventory_sha256'])
        self.assertEqual(r['overall'],base['overall'])
        self.assertEqual(base['bounded_disagreement_examples'],[])
        self.assertLessEqual(len(r['bounded_disagreement_examples']),2) # direct and strict same synthetic class
        self.assertEqual(r['packs'][0]['declared_raw_sha256'],sha((self.pack/'raw/synthetic.txt').read_bytes()))
        with self.assertRaisesRegex(ValueError,'record limit'):audit_reference_recognition(zip_path,max_records=2)

    def test_tampered_data_raw_or_checksum_fails_closed(self):
        raw=self.pack/'raw/synthetic.txt';before=raw.read_bytes();raw.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'raw source SHA-256 mismatch'):audit_reference_recognition(self.root)
        raw.write_bytes(before)
        f=self.pack/'analyses.ndjson';data=f.read_bytes();f.write_bytes(data+b'\n')
        with self.assertRaisesRegex(ValueError,'empty NDJSON line'):audit_reference_recognition(self.root)
        f.write_bytes(data)
        index=self.root/'CHECKSUMS.sha256';raw=index.read_text();index.write_text(raw.replace(sha(data),'0'*64))
        with self.assertRaisesRegex(ValueError,'checksum index mismatch'):audit_reference_recognition(self.root)

    def test_unlicensed_and_unsafe_zip_member_rejected(self):
        other=self.root.parent/'unlicensed';other.mkdir();write_pack(other,self.rows,license_name='all rights reserved',license_url='https://example.org/terms')
        with self.assertRaisesRegex(ValueError,'open licence'):audit_reference_recognition(other)
        archive=self.root.parent/'unsafe.zip'
        with zipfile.ZipFile(archive,'w') as z:z.writestr('../escape.txt','not a pack')
        with self.assertRaisesRegex(ValueError,'unsafe'):audit_reference_recognition(archive)

    def test_cli_writes_new_report_only_outside_reference_source(self):
        script=Path(__file__).resolve().parents[1]/'scripts/audit_reference_recognition.py'
        output=self.root.parent/'report.json'
        bad=subprocess.run([sys.executable,str(script),str(self.root),'--output',str(self.root/'report.json')],capture_output=True,text=True)
        self.assertEqual(bad.returncode,2);self.assertFalse((self.root/'report.json').exists())
        good=subprocess.run([sys.executable,str(script),str(self.root),'--output',str(output)],capture_output=True,text=True)
        self.assertEqual(good.returncode,0,good.stderr)
        self.assertEqual(json.loads(output.read_text())['source_record_count'],14)
        bad=subprocess.run([sys.executable,str(script),str(self.root),'--output',str(output)],capture_output=True,text=True)
        self.assertEqual(bad.returncode,2)


if __name__=='__main__':unittest.main()

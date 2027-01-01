"""One licensed original pilot plus invented schema fixtures, never synthetic reference data."""
from collections import Counter
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('major_adapter',ROOT/'scripts/stage_reference_major.py')
a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a)
RAW=(ROOT/'fixtures/reference-major/PANGAEA.772275.tab').read_bytes()


def m(record, field):
    return next(x for x in record['measurements'] if x['field']==field)


class MajorStaging(unittest.TestCase):
    def test_pangaea_entire_real_table(self):
        manifest, rs=a.stage_pangaea(RAW)
        self.assertEqual(len(rs),5)
        self.assertEqual(manifest['license'],'CC-BY-3.0')
        self.assertEqual(manifest['doi'],'10.1594/PANGAEA.772275')
        self.assertEqual(sha256(RAW).hexdigest(),'0005c22de28f6d95457d07ceb5bb883050251150bf43926db0d020030cdd0c00')
        self.assertEqual(len({r['sample'] for r in rs}),1)
        self.assertEqual([m(r,'TiO2')['raw_token'] for r in rs],['<0.08']*4+['0.08'])
        self.assertTrue(all(m(r,'TiO2')['value'] is None and m(r,'TiO2')['detection_limit']==.08 for r in rs[:4]))
        self.assertEqual(m(rs[-1],'TiO2')['value'],.08)
        self.assertEqual([m(r,'Total')['value'] for r in rs],[93.37,93.02,92.81,92.10,92.80])
        self.assertEqual(m(rs[0],'FeOt')['source_header'],'FeO [%]')
        self.assertEqual(m(rs[0],'FeOt')['reported_fe_form'],'FeOt')
        self.assertEqual(m(rs[0],'FeOt')['value'],2.45)
        self.assertEqual(m(rs[0],'Mg#')['value'],.946)
        self.assertEqual(m(rs[0],'Mg#')['unit'],'ratio')
        self.assertEqual(m(rs[0],'Mg#')['value_kind'],'source_derived')
        self.assertFalse(any(x['field']=='FeO' for r in rs for x in r['measurements']))
        self.assertEqual(sum(m['qualifier']=='below_detection_limit' for r in rs for m in r['measurements']),14)

    def test_pinned_input_and_immutable_output(self):
        with self.assertRaises(ValueError):
            a.stage_pangaea(RAW.replace(b'39.60',b'39.61'))
        manifest,rs=a.stage_pangaea(RAW)
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'data'
            counts=a.write_pack(out,RAW,'PANGAEA.772275.tab',manifest,rs)
            self.assertEqual(counts,{'analyses':5,'qualifiers':{'numeric':46,'below_detection_limit':14}})
            emitted=json.loads((out/'manifest.json').read_text())
            self.assertEqual(emitted['data_sha256'],sha256((out/'analyses.ndjson').read_bytes()).hexdigest())
            self.assertEqual((out/'raw/PANGAEA.772275.tab').read_bytes(), RAW)
            with self.assertRaises(FileExistsError):a.write_pack(out,RAW,'PANGAEA.772275.tab',manifest,rs)

    def test_georoc_documented_shape_and_provenance(self):
        # INVENTED rows to exercise documented precompiled CSV format; not measurements.
        fixture=b'''"CITATIONS","SAMPLE NAME","ROCK NAME","LOCATION","MINERAL","MATERIAL","SIO2(WT%)","TIO2(WT%)","SiO2 (wt.%)","RB(PPM)","UNKNOWN","UNIQUE_ID",\n"[1]","A [1]","DUNITE [1]","area","PHLOGOPITE [1]","MIN [1] ","39.5 [1]","<0.08 [1]","40.1","5","keep","123",\n"[1]","B","BASALT","area","","WR [1]","51","1","50","2","keep","456",\nAbbreviations\nReferences:\n"[1] Fictional reference only"\n'''
        manifest,rs=a.stage_georoc(fixture,'mica','2024-12-SGFTFN_MICA.csv',encoding='utf-8')
        self.assertEqual(len(rs),1)
        self.assertEqual(manifest['doi'],'10.25625/SGFTFN/PKXZKM')
        self.assertEqual(manifest['license'],'CC-BY-SA-4.0')
        self.assertEqual(manifest['source_metadata']['skipped_count'],1)
        r=rs[0];self.assertEqual(r['phase_original'],'PHLOGOPITE [1]')
        self.assertEqual(r['phase'],'phlogopite');self.assertEqual(r['sample'],'A')
        self.assertEqual(r['source_metadata']['georoc_unique_id'],'123')
        self.assertEqual(r['source_metadata']['original_bibliography'],{'1':'Fictional reference only'})
        self.assertEqual(m(r,'TiO2')['raw_token'],'<0.08 [1]')
        self.assertEqual(m(r,'TiO2')['detection_limit'],.08)
        self.assertIsNone(m(r,'TiO2')['value'])
        self.assertEqual([x['value'] for x in r['measurements'] if x['field']=='SiO2'],[39.5,40.1])
        self.assertEqual(m(r,'Rb')['unit'],'ppm')
        self.assertEqual(m(r,'SiO2')['source_metadata']['reference_marker'],'1')
        self.assertEqual(m(r,'SiO2')['source_metadata']['references'],{'1':'Fictional reference only'})
        self.assertIn(['UNKNOWN','keep'],r['source_metadata']['raw_non_measurement_cells'])
        with self.assertRaises(ValueError): a.stage_georoc(fixture,'mica','wrong.csv',encoding='utf-8')
        with self.assertRaises(ValueError): a.stage_georoc(b'broken','mica','2024-12-SGFTFN_MICA.csv',encoding='utf-8')

    def test_raw_qualifiers(self):
        for raw,qualifier in [('', 'missing'),('b.d.','below_detection_limit'),('not applicable','not_applicable'),('n/a','unresolved'),('=1+1','unresolved'),('4/5','unresolved'),('nan','unresolved')]:
            self.assertEqual(a.parse_measurement('SiO2','wt.%',raw,'SiO2','A1')['qualifier'],qualifier)
        z=a.parse_measurement('SiO2','wt.%','0','SiO2','A1');self.assertEqual(z['value'],0)
        self.assertIsNone(z['qualifier'])
        v=a.parse_measurement('SiO2','wt.%','[1] 3','SiO2','A1',strip_reference_marker=True);self.assertEqual(v['qualifier'],'unresolved')

    def test_esmd_explicit_map_only_no_formula_cache(self):
        synthetic=b'Project ID,Reported mineral,Si(Wt),FeOT,Old formula\nA,garnet,39,12,=SUM(1+2)\n'
        mapping={'source_sha256':sha256(synthetic).hexdigest(),'source_doi':'10.48484/camh-xy98','license':'CC-BY-4.0','reviewed_release':'example-only',
                 'identity':{'project_id':'Project ID','phase':'Reported mineral'},
                 'measurements':[{'header':'Si(Wt)','field':'SiO2','unit':'wt.%','value_kind':'measured'},
                                 {'header':'FeOT','field':'FeOt','unit':'wt.%','value_kind':'measured'},
                                 {'header':'Old formula','field':'MgO','unit':'wt.%','value_kind':'measured'}]}
        manifest,rs=a.stage_esmd_garnet(synthetic,'test.csv',mapping)
        self.assertEqual(manifest['license'],'CC-BY-4.0')
        self.assertEqual(m(rs[0],'MgO')['qualifier'],'unresolved')
        self.assertEqual(m(rs[0],'MgO')['raw_token'],'=SUM(1+2)')
        with self.assertRaises(ValueError): a.stage_esmd_garnet(synthetic+b'X','test.csv',mapping)
        mapping['measurements'][1]['field']='FeO'
        with self.assertRaises(ValueError): a.stage_esmd_garnet(synthetic,'test.csv',mapping)

    @unittest.skipUnless(os.environ.get('PETROLAB_MAJOR_RAW_DIR'),'Optional original public snapshots are held outside repo')
    def test_additional_real_pangaea_snapshots(self):
        folder=Path(os.environ['PETROLAB_MAJOR_RAW_DIR'])
        all_rows=[]
        for doi,(_,phase,group,count,table) in a.PANGAEA_EXTRA.items():
            manifest,rs=a.stage_pangaea_additional((folder/f'PANGAEA.{doi}.tab').read_bytes())
            self.assertEqual(len(rs),count);self.assertEqual(manifest['doi'],f'10.1594/PANGAEA.{doi}')
            all_rows.extend(rs)
            if doi=='904648':
                self.assertEqual(m(rs[0],'K2O')['raw_token'],'#0');self.assertEqual(m(rs[0],'K2O')['qualifier'],'below_detection_limit')
                self.assertIsNone(m(rs[0],'K2O')['value']);self.assertNotIn('detection_limit', m(rs[0],'K2O'))
            if doi=='772272':
                self.assertTrue(all(m(r,'Fe2O3')['value_kind']=='source_derived' for r in rs))
        self.assertEqual(len(all_rows),173)
        self.assertEqual(Counter(m['qualifier'] or 'numeric' for r in all_rows for m in r['measurements']),{'numeric':1383,'below_detection_limit':467})

if __name__=='__main__':unittest.main()

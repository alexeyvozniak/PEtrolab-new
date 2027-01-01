"""Conservative structural detection for WDS numbered columns and ICP channel labels."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4

from openpyxl import Workbook
from petrolab.analyte_dictionary import ELEMENTS, recognize_analyte
from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_preview import inspect_source, create_import_plan, _numeric_oxide_axis, _element_isotope_axis


class NumericOxideIsotopeHeaders(unittest.TestCase):
    def make_source(self, folder):
        p=Path(folder)/'synthetic-wds-icp.xlsx';b=Workbook();s=b.active;s.title='WDS'
        s['A1']='Fluorite';s.merge_cells('A1:D1')
        s['A2']='Oxides %';s.merge_cells('A2:D2')
        s.append([None,1,2,3])
        s.append(['SiO2',0,0.02,0.03])
        s.append(['CaO',50,51,52])
        s.append(['F',47,46,45])
        s.append(['Total %',97,97.02,97.03])
        s.append([])
        s['A9']='Calcite';s.merge_cells('A9:D9')
        s['A10']='Oxides %';s.merge_cells('A10:D10')
        s.append([None,1,2,'-'])
        s.append(['SiO2',0.1,0.2,'-'])
        s.append(['MgO',0.3,0.4,'-'])
        s.append(['CaO',55,56,'-'])
        s.append(['Total %',55.4,56.6,'-'])
        q=b.create_sheet('ICP')
        q.append(['ICP-MS results (ppm)',None,None,None,None])
        q.append(['Elements','Isotopes','S1',None,'S2'])
        q.merge_cells('C2:D2')
        q.append([None,None,'Fluorite',None,'Fluorite'])
        q.append(['Sr','88Sr',12,None,13])
        q.append(['Ba','137Ba',34,None,35])
        q.append(['La','139La',5,None,6])
        q.append(['Total',None,51,None,54])
        m=b.create_sheet('Misaligned')
        m.append(['ICP-MS results (ppm)',None,None,None,None,None])
        m.append(['Elements','Isotopes','S1','S2','S3',None])
        m.merge_cells('E2:F2')
        m.append([None,None,'Fluorite','Fluorite','Fluorite',None])
        m.append(['Sr','88Sr',12,13,None,14])
        m.append(['Ba','137Ba',34,35,None,36])
        m.append(['La','139La',5,6,None,7])
        b.save(p);b.close();return p

    def test_numeric_axis_and_isotope_axis_are_specific_not_unit_inference(self):
        with tempfile.TemporaryDirectory() as temp:
            path=self.make_source(temp);r=suggest_import_recipe(path)['recipe'];plan=create_import_plan(inspect_source(path),r)
            wds=[s for s in r['sections'] if s['sheet_name']=='WDS'];self.assertEqual(len(wds),2)
            self.assertEqual([(s['header_row'],s['data_start_row'],s['data_end_row'],s['data_start_column'],s['data_end_column']) for s in wds],
                [(3,4,6,2,4),(11,12,14,2,3)])
            icp=next(s for s in r['sections'] if s['sheet_name']=='ICP')
            self.assertEqual((icp['header_row'],icp['data_start_row'],icp['data_end_row'],icp['data_start_column'],icp['data_end_column']),(2,4,6,3,5))
            self.assertTrue(all(not rec['measurements'] for rec in plan['planned_records']))
            self.assertFalse(any(i['code']=='TRANSPOSED_FIELDS_DIFFER' for i in plan['issues']))
            self.assertTrue(any(i['code']=='ANALYSIS_IDENTITY_REQUIRED' and i['sheet_name']=='Misaligned' and i['source_column_index']==5 for i in plan['issues']))
            self.assertEqual([r['source_column_number'] for r in plan['planned_records'] if r['sheet_name']=='ICP'],[3,5])

    def test_negative_numeric_or_isotope_tables_stay_unrecognized(self):
        no_oxide=[('Oxides %',),(None,'1','2'),('Si','1','2'),('Al','3','4'),('Ca','5','6')]
        no_caption=[('Scores',),(None,'1','2'),('SiO2','1','2'),('Al2O3','3','4'),('CaO','5','6')]
        duplicate_ids=[('Oxides %',),(None,'1','1'),('SiO2','1','2'),('Al2O3','3','4'),('CaO','5','6')]
        for v in (no_oxide,no_caption,duplicate_ids):
            self.assertIsNone(_numeric_oxide_axis(v,1))
        mismatched=[('Elements','Isotopes','S1','S2'),('Sr','137Ba','1','2'),('Ba','88Sr','3','4'),('La','87Sr/86Sr','5','6')]
        self.assertIsNone(_element_isotope_axis(mismatched,0))

    def test_actual_service_two_blocks_after_explicit_unit_review_and_restart(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp:
            path=self.make_source(temp);db=Path(temp)/'project.sqlite';original=path.read_bytes()
            def start():return subprocess.Popen([sys.executable,str(root/'scripts/petrolab_service.py')],
                cwd=root,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8')
            process=start()
            def req(op,**payload):
                process.stdin.write(json.dumps({'protocol_version':'1.0','request_id':str(uuid4()),'command':op,
                    'payload':{'project_database_path':str(db),**payload}})+'\n');process.stdin.flush()
                return json.loads(process.stdout.readline())
            def call(op,**payload):
                r=req(op,**payload);self.assertIn('result',r,r);return r['result']
            def stop():process.stdin.close();process.wait(timeout=10);process.stdout.close();process.stderr.close()
            try:
                cur=call('import.workspace.create',sources=[{'staged_path':str(path)}])
                sections=cur['active']['recipe']['sections']
                wds=[s for s in sections if s['sheet_name']=='WDS']
                def decide(**decision):
                    nonlocal cur
                    sess=cur['session'];cur=call('import.workspace.apply_decision',workspace_id=sess['workspace_id'],
                        source_id=sess['active_source_id'],expected_revision=sess['draft_revision'],decision=decision)
                decide(kind='sections',decisions=[{'block_id':s['block_id'],'enabled':False} for s in sections if s['sheet_name']!='WDS'])
                sess=cur['session'];blocked=req('import.workspace.commit',workspace_id=sess['workspace_id'],expected_revision=sess['draft_revision'])
                self.assertEqual(blocked['error']['code'],'WORKSPACE_NOT_READY')
                decide(kind='mappings',decisions=[dict(block_id=s['block_id'],source_axis='row',source_index=m['source_row_index'],
                    target='Measurement',canonical_field=m['source_header'],unit='wt.%',method='WDS')
                    for s in wds for m in s['mappings']])
                plan=cur['active']['plan'];self.assertEqual(plan['summary']['planned_analysis_count'],5)
                self.assertEqual(plan['summary']['planned_measurement_count'],15)
                self.assertGreater(plan['summary']['duplicate_candidate_groups'],0)
                self.assertFalse(cur['session']['readiness']['ready_to_commit'])
                decide(kind='duplicates')
                self.assertTrue(cur['session']['readiness']['ready_to_commit'])
                sess=cur['session'];call('import.workspace.commit',workspace_id=sess['workspace_id'],expected_revision=sess['draft_revision'])
                rows=call('project.analyses.list')['analyses'];self.assertEqual(len(rows),5)
                actual={m['source_cell'] for r in rows for m in r['measurement_list']}
                expected={f'{c}{r}' for c in 'BCD' for r in (4,5,6)}|{f'{c}{r}' for c in 'BC' for r in (12,13,14)}
                self.assertEqual(actual,expected)
                self.assertTrue(all(r['sample_association']['sample_id'] is None for r in rows))
                stop();process=start();self.assertEqual(call('project.analyses.list')['analyses'],rows)
                self.assertEqual(path.read_bytes(),original)
            finally:
                if process.poll() is None:stop()


if __name__=='__main__':unittest.main()

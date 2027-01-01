"""Merged source Sample captions are not point IDs or inferred chemistry units."""
import json
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest
from uuid import uuid4

from openpyxl import Workbook

from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_preview import inspect_source, create_import_plan
from petrolab.manual_mapping import revise_import_sections, revise_import_mappings


class TransposedMergedSampleColumns(unittest.TestCase):
    def make_source(self, folder):
        path=Path(folder)/'symbolic-merged.xlsx'
        book=Workbook();s=book.active;s.title='Data'
        s['D2']='Table. Mineral chemistry (wt%)'
        s['B5']='Sample number'
        s['C5']='Synthetic A';s.merge_cells('C5:E5')
        s['F5']='Synthetic A';s.merge_cells('F5:H5')
        s['I5']='Empty caption';s.merge_cells('I5:J5')
        for r,field,values in [(6,'SiO2',[50,51,52,53,54,55]),
                               (7,'Al2O3',[10,11,12,13,14,15]),
                               (8,'MgO',[6,7,8,9,10,11]),
                               (9,'FeO',[2,3,'bdl',4,5,6])]:
            s.cell(r,2,field)
            for c,v in enumerate(values,3):s.cell(r,c,v)
        s['B10']='Total'
        for c in range(3,9):s.cell(10,c,f'=SUM({chr(64+c)}6:{chr(64+c)}9)')
        # An APFU-like row and a summary alone cannot create a chemical local ID.
        s['B12']='Si';s['B13']='Mg'
        for c in range(3,11):
            s.cell(12,c,6);s.cell(13,c,2)
        book.save(path);book.close();return path

    def test_expanded_merged_extent_explicit_units_and_real_service_commit(self):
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
                sec=next(s for s in cur['active']['recipe']['sections'] if s.get('analysis_identity_policy')=='source_column')
                self.assertEqual(sec['analysis_axis_field'],'Sample')
                self.assertGreaterEqual(sec['data_end_column'],8)
                # Repeated sample names and a title cannot silently make wt.% units or APFU measurements.
                self.assertEqual(cur['active']['plan']['summary']['planned_measurement_count'],0)
                def decide(**decision):
                    nonlocal cur
                    sess=cur['session'];cur=call('import.workspace.apply_decision',workspace_id=sess['workspace_id'],
                        source_id=sess['active_source_id'],expected_revision=sess['draft_revision'],decision=decision)
                decide(kind='sections',decisions=[{'block_id':s['block_id'],'enabled':False} for s in cur['active']['recipe']['sections']
                    if s['block_id']!=sec['block_id']]+[dict(block_id=sec['block_id'],data_start_row=6,data_end_row=9,
                    data_start_column=3,data_end_column=10,rebuild_mappings=True)])
                decide(kind='mappings',decisions=[dict(block_id=sec['block_id'],source_axis='row',source_index=i,
                    target='Measurement',canonical_field=f,unit='wt.%') for i,f in zip(range(5,9),('SiO2','Al2O3','MgO','FeO'))])
                plan=cur['active']['plan'];self.assertTrue(cur['session']['readiness']['ready_to_commit'])
                self.assertEqual((plan['summary']['planned_analysis_count'],plan['summary']['planned_measurement_count']),(6,24))
                self.assertEqual(plan['summary']['duplicate_candidate_groups'],0)
                self.assertEqual([r['source_column_number'] for r in plan['planned_records']],list(range(3,9)))
                self.assertEqual([r['identity'][0] for r in plan['planned_records']],['Synthetic A','','','Synthetic A','',''])
                self.assertEqual(sum(r['sample_association']['reported'] is not None for r in plan['planned_records']),2)
                self.assertTrue(all(r['sample_association']['sample_id'] is None for r in plan['planned_records']))
                sess=cur['session'];call('import.workspace.commit',workspace_id=sess['workspace_id'],expected_revision=sess['draft_revision'])
                rows=call('project.analyses.list')['analyses'];self.assertEqual(len(rows),6)
                by={r['source_column_number']:r for r in rows}
                self.assertEqual(by[5]['measurements']['FeO']['raw_token'],'bdl')
                self.assertIsNone(by[5]['measurements']['FeO']['numeric_value'])
                self.assertEqual(by[5]['measurements']['FeO']['source_cell'],'E9')
                for c in range(3,9):
                    r=by[c]
                    self.assertEqual(r['identity']['Source column'],f'Data!{chr(64+c)}5')
                    self.assertEqual(set(r['measurements']),{'SiO2','Al2O3','MgO','FeO'})
                    self.assertEqual(r['measurements']['SiO2']['raw_token'],str(47+c))
                stop();process=start();self.assertEqual(call('project.analyses.list')['analyses'],rows)
                self.assertEqual(path.read_bytes(),original)
            finally:
                if process.poll() is None:stop()

    def test_unrelated_or_apfu_only_merged_caption_no_source_column_policy(self):
        for heading in ('Sample number','Group name'):
            with self.subTest(heading=heading),tempfile.TemporaryDirectory() as temp:
                path=Path(temp)/'source.xlsx';b=Workbook();s=b.active
                s['A1']=heading;s['B1']='Group1';s.merge_cells('B1:C1')
                s['D1']='Group2';s.merge_cells('D1:E1')
                for n,field in enumerate(('Si','Al','Mg','Fe'),2):
                    s.cell(n,1,field)
                    for c in range(2,6):s.cell(n,c,2)
                b.save(path);b.close()
                r=suggest_import_recipe(path)['recipe']
                self.assertFalse(any(s.get('analysis_identity_policy')=='source_column' for s in r['sections']))

    def test_changed_heading_drops_source_column_policy(self):
        with tempfile.TemporaryDirectory() as temp:
            path=self.make_source(temp);r=suggest_import_recipe(path)['recipe']
            sec=next(s for s in r['sections'] if s.get('analysis_identity_policy')=='source_column')
            changed=revise_import_sections(path,r,[dict(block_id=sec['block_id'],header_row=4)])['recipe']
            target=next(s for s in changed['sections'] if s['block_id']==sec['block_id'])
            self.assertNotIn('analysis_identity_policy',target)
            self.assertEqual(target['analysis_axis_field'],'Analysis')


if __name__=='__main__':unittest.main()

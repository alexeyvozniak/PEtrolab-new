"""Strict caption-scoped analyte units and original qualifier/metadata retention."""
from pathlib import Path
import tempfile
import json
import subprocess
import sys
import unittest
from uuid import uuid4

from openpyxl import Workbook
from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_preview import inspect_source, create_import_plan, value_status
from petrolab.import_recognition import _published_caption_unit_hints


class PublishedCaptionUnits(unittest.TestCase):
    def make_source(self, folder, title="Supplementary Table 18: Whole-rock major-element (wt.%) and trace-element (ppm) compositions."):
        p=Path(folder)/'mixed.xlsx';b=Workbook();s=b.active;s.title='Bulk'
        for row in ([title],[],['Lithotype','A','B'],['Sample','S1','S2'],['Sample location','N.M.',4],
                    ['SiO2',40,50],['Fe2O3t',5,4],['MgO',20,10],['LOI',1,2],[],
                    ['Ba','90.00','1,010.00'],['Zr','b.d.l.','> 10000'],['Rb','< 0.1',2]):
            s.append(row)
        e=b.create_sheet('EPMA')
        for row in (['Supplementary Table 6: Representative EPMA analyses. Oxide concentrations are reported in wt.% and structural formulae in a.p.f.u.'],
                    [],['Sample','A','B'],['Sample location',1,2],['SiO2',40,41],['MgO',5,6],
                    ['FeO(t)',7,8],['Li2O*',0.1,0.2],['H2O',3,4],['B2O3**',10,11],['F',1,2],['Total',66,72],
                    [None,'Structural formula on the basis of oxygen'],
                    ['Si',6,7],['Al',4,5],['Mg',1,2],['F',0.1,0.2]):
            e.append(row)
        b.save(p);b.close();return p

    def test_exact_caption_provenance_split_units_and_no_derived_automatic(self):
        with tempfile.TemporaryDirectory() as temp:
            path=self.make_source(temp);r=suggest_import_recipe(path)['recipe'];plan=create_import_plan(inspect_source(path),r)
            bulk=next(s for s in r['sections'] if s['sheet_name']=='Bulk')
            fs={m['source_header']:m for m in bulk['mappings']}
            self.assertEqual(fs['Sample location']['target_role'],'metadata')
            self.assertEqual(fs['Sample location']['canonical_field'],'Position')
            self.assertEqual({m['source_header']:m['unit'] for m in bulk['mappings'] if m['target_role']=='measurement'},
                {'SiO2':'wt.%','Fe2O3t':'wt.%','MgO':'wt.%','Ba':'ppm','Zr':'ppm','Rb':'ppm'})
            self.assertEqual(fs['Ba']['recognition']['unit_evidence']['source_cell'],'A1')
            self.assertEqual(fs['LOI']['target_role'],'ignore')
            epma=next(s for s in r['sections'] if s['sheet_name']=='EPMA')
            self.assertEqual({m['canonical_field']:m['unit'] for m in epma['mappings'] if m['target_role']=='measurement'},
                {'SiO2':'wt.%','MgO':'wt.%','FeOt':'wt.%'})
            self.assertFalse(any(m['unit']=='apfu' for m in epma['mappings']))
            self.assertEqual(value_status('b.d.l.'),'below_detection_limit')
            self.assertEqual(value_status('b.d.l?'),'non_numeric')
            self.assertEqual(value_status('> 10000'),'non_numeric')
            self.assertEqual(value_status('1,010.00'),'non_numeric')

    def test_ambiguous_citation_and_missing_group_separator_not_inferred(self):
        for title in ('Reference: whole-rock major-element (wt.%) and trace-element (ppm) compositions',
                      'Supplementary Table 18: chemical compositions, wt.% / ppm (unspecified scope)',
                      'Supplementary Table 18: Whole-rock major-element (wt.%) and trace-element (ppb) compositions'):
            with self.subTest(title=title),tempfile.TemporaryDirectory() as temp:
                path=self.make_source(temp,title);r=suggest_import_recipe(path)['recipe']
                bulk=next(s for s in r['sections'] if s['sheet_name']=='Bulk')
                self.assertFalse(any(m['target_role']=='measurement' for m in bulk['mappings']))
        rows=[('Table 18: Whole-rock major-element (wt.%) and trace-element (ppm) composition',),
            ('Sample','A','B'),('SiO2','50','51'),('MgO','4','5'),('Ba','1','2'),('Rb','3','4')]
        self.assertEqual(_published_caption_unit_hints(rows,2,1,3,6),{})

    def test_explicit_header_unit_conflict_requires_review(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'conflict.xlsx';b=Workbook();s=b.active
            for row in (['Table 18: Whole-rock major-element (wt.%) and trace-element (ppm) composition'],
                        ['Sample','A','B'],['SiO2 [ppm]',40,50],['MgO',5,6],[],['Ba',1,2],['Rb',3,4]):
                s.append(row)
            b.save(p);b.close()
            r=suggest_import_recipe(p)['recipe'];f=next(m for m in r['sections'][0]['mappings'] if m['source_header']=='SiO2 [ppm]')
            self.assertEqual(f['review_decision'],'unresolved');self.assertIsNone(f['unit'])

    def test_service_exact_raw_tokens_and_explicit_review_survive_restart(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp:
            path=self.make_source(temp);db=Path(temp)/'project.sqlite';original=path.read_bytes()
            def start():return subprocess.Popen([sys.executable,str(root/'scripts/petrolab_service.py')],
                cwd=root,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8')
            proc=start()
            def req(op,**payload):
                proc.stdin.write(json.dumps({'protocol_version':'1.0','request_id':str(uuid4()),'command':op,
                    'payload':{'project_database_path':str(db),**payload}})+'\n');proc.stdin.flush()
                return json.loads(proc.stdout.readline())
            def call(op,**payload):
                r=req(op,**payload);self.assertIn('result',r,r);return r['result']
            def stop():proc.stdin.close();proc.wait(timeout=10);proc.stdout.close();proc.stderr.close()
            try:
                cur=call('import.workspace.create',sources=[{'staged_path':str(path)}]);sections=cur['active']['recipe']['sections']
                bulk=next(s for s in sections if s['sheet_name']=='Bulk')
                def decide(**decision):
                    nonlocal cur
                    sess=cur['session'];cur=call('import.workspace.apply_decision',workspace_id=sess['workspace_id'],
                        source_id=sess['active_source_id'],expected_revision=sess['draft_revision'],decision=decision)
                decide(kind='sections',decisions=[{'block_id':s['block_id'],'enabled':False} for s in sections if s['sheet_name']!='Bulk'])
                self.assertFalse(cur['session']['readiness']['ready_to_commit'])
                decide(kind='mappings',decisions=[dict(block_id=bulk['block_id'],source_axis='row',source_index=m['source_row_index'],target='Ignore')
                    for m in bulk['mappings'] if m['target_role']=='ignore'])
                self.assertTrue(cur['session']['readiness']['ready_to_commit'])
                sess=cur['session'];call('import.workspace.commit',workspace_id=sess['workspace_id'],expected_revision=sess['draft_revision'])
                rows=call('project.analyses.list')['analyses'];self.assertEqual(len(rows),2)
                by={r['identity']['Analysis']:r for r in rows}
                self.assertNotIn('Sample',by['S1']['identity'])
                for item,field,token,status,unit in [(by['S1'],'Ba','90.00','numeric','ppm'),
                    (by['S1'],'Zr','b.d.l.','below_detection_limit','ppm'),
                    (by['S1'],'Rb','< 0.1','below_detection_limit','ppm'),
                    (by['S2'],'Ba','1,010.00','non_numeric','ppm'),(by['S2'],'Zr','> 10000','non_numeric','ppm')]:
                    m=item['measurements'][field]
                    self.assertEqual((m['raw_token'],m['value_status'],m['unit']),(token,status,unit))
                    if status!='numeric':self.assertIsNone(m['numeric_value'])
                self.assertEqual(by['S1']['measurements']['Fe2O3t']['unit'],'wt.%')
                stop();proc=start();self.assertEqual(call('project.analyses.list')['analyses'],rows)
                self.assertEqual(path.read_bytes(),original)
            finally:
                if proc.poll() is None:stop()


if __name__=='__main__':unittest.main()

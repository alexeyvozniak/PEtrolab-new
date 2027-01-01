"""Diavik reference adapter checks; source excerpt values are CC BY 4.0."""
import json
import os
from pathlib import Path
import tempfile
import unittest

import openpyxl

from scripts import stage_diavik_reference as diavik


class DiavikStagingTests(unittest.TestCase):
    def test_published_tokens_and_iron_not_inferred(self):
        # Published ICP garnet, DDM-16 (row 23, B23); DDM-81 (D23) bdl.
        # Citation: Gose et al. 2025, doi:10.1594/PANGAEA.975214, CC BY 4.0.
        v=diavik.diavik_measure('Li','ppm',2.1,'ICP analyses - garnet!B23','2.1')
        self.assertEqual(v['value'],2.1)
        self.assertEqual(v['raw_token'],'2.1')
        bdl=diavik.diavik_measure('Li','ppm','bdl','ICP analyses - garnet!D23')
        self.assertEqual(bdl['qualifier'],'below_detection_limit')
        self.assertIsNone(bdl['value'])
        self.assertNotIn('detection_limit',bdl)
        fe=diavik.diavik_measure('FeO','wt.%',13.987832069396973,'EPMA analyses - garnet!B26')
        self.assertEqual(fe['field'],'FeO')
        self.assertNotIn('reported_fe_form',fe)
        self.assertIn('iron_form_note',fe['source_metadata'])
        total=diavik.diavik_measure('Total','wt.%',100.05082702636719,'EPMA analyses - garnet!B34')
        self.assertEqual(total['value_kind'],'source_derived')

    def test_summary_columns_not_individual_observations(self):
        # Synthetic layout test only. Source hashes are reviewed in stage_diavik().
        w=openpyxl.Workbook(); s=w.active; s.title='ICP analyses - garnet'
        s.cell(3,1,'ICP-MS analyses (sample averages) given in ppm.')
        s.cell(14,1,'Sample #');s.cell(14,2,'DDM-1')
        s.cell(14,3,'Mean');s.cell(14,4,'Mean')
        s.cell(18,2,'eclogite');s.cell(19,2,'Ec A')
        s.cell(20,1,'Mineral:');s.cell(20,2,'Grt')
        for r,h in zip(list(range(23,43))+list(range(44,65)),diavik.TRACE_HEADERS):
            s.cell(r,1,h);s.cell(r,2,'bdl' if h=='La' else 1);s.cell(r,3,100);s.cell(r,4,200)
        rs=diavik.rows_for_sheet(s,{}, {'DDM-1':{'campaign_label_raw':'DDM_1'}},
            'DDM_-_ICP-MS_analyses.xlsx','garnet','Grt',True,1)
        self.assertEqual(len(rs),1)
        self.assertEqual(rs[0]['observation_kind'],'aggregate')
        self.assertEqual(rs[0]['source_metadata']['campaign_label_raw'],'DDM_1')
        self.assertEqual(len(rs[0]['measurements']),41)
        self.assertIsNone(next(m['value'] for m in rs[0]['measurements'] if m['field']=='La'))
        self.assertFalse(any(m['value'] in (100,200) for m in rs[0]['measurements']))

    def test_source_hash_gate(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/'DDM_-_Campaign_Data.xlsx').write_bytes(b'changed source')
            with self.assertRaisesRegex(ValueError,'Source digest mismatch'):
                diavik.stage_diavik(root,root/'out')
            self.assertFalse((root/'out').exists())

    @unittest.skipUnless(os.environ.get('PETROLAB_DIAVIK_RAW_DIR'),'optional: exact original licensed workbooks not in Git')
    def test_real_external_source(self):
        source=Path(os.environ['PETROLAB_DIAVIK_RAW_DIR'])
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            result=diavik.stage_diavik(source,root)
            self.assertEqual(result['diavik-gose-2025-epma']['records'],45)
            self.assertEqual(result['diavik-gose-2025-la-icp-ms']['records'],40)
            p=root/'diavik-gose-2025-la-icp-ms'
            data=[json.loads(line) for line in (p/'analyses.ndjson').read_text().splitlines()]
            self.assertEqual(sum(m['qualifier']=='below_detection_limit' for r in data for m in r['measurements']),84)
            self.assertTrue(all(r['observation_kind']=='aggregate' for r in data))
            self.assertEqual(diavik.stage_diavik(source,root),result)

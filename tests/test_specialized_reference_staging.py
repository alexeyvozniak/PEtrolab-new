import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import openpyxl

from scripts import stage_specialized_reference as stage


ROOT = Path(__file__).resolve().parents[1]


def records(path):
    return [json.loads(r) for r in (path/'analyses.ndjson').read_text(encoding='utf-8').splitlines()]


class SpecializedStagingTests(unittest.TestCase):
    def test_numeric_and_censoring_tokens(self):
        for token,value,qualifier in [('0',0.0,None), ('-',None,'missing'), ('',None,'missing'),
                                     ('< 0.1',None,'below_detection_limit'), ('over-spikedb',None,'unresolved')]:
            m=stage.measure('Rb','ppm',token,'A1','Rb (ppm)')
            self.assertEqual((m['raw_token'],m['value'],m['qualifier']),(token,value,qualifier))
            if qualifier=='below_detection_limit': self.assertEqual(m['detection_limit'],0.1)
        self.assertEqual(stage.measure('Sr','ppm','10\u2009400','A1','Sr, ppm')['value'],10400)
        with self.assertRaises(ValueError):
            stage.measure('unknown','ppm',1,'A1','unknown')

    def test_published_odikh_table_preserves_crystal_parts_and_grouped_numbers(self):
        source=ROOT/'fixtures/reference-specialized/odikhincha-table3-extract.html'
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)
            result=stage.odikh(source,out)
            slug='odikhincha-kostitsyn-2023-rb-sr'
            self.assertEqual(result[slug]['phases'],{'calcite':5,'phlogopite':17})
            self.assertEqual(result[slug]['measurements'],88)
            rr=records(out/slug)
            by_id={r['source_record_id']:r for r in rr}
            cal2=by_id['T3-Od-16-19-C2']['measurements'][1]
            self.assertEqual(cal2['raw_token'],'10\u2009400')
            self.assertEqual(cal2['value'],10400)
            p=by_id['T3-Od-16-19-Fl-1.2 L']
            self.assertEqual(p['source_metadata']['grain_id'],'Od-16-19-Fl-1')
            self.assertTrue(p['source_metadata']['washed_glacial_acetic_acid'])
            self.assertEqual(p['measurements'][3]['field'],'87Sr/86Sr')
            self.assertEqual(p['measurements'][3]['value'],0.710284)
            self.assertEqual(p['measurements'][3]['source_metadata']['reported_uncertainty_raw'],'±13')
            manifest=json.loads((out/slug/'manifest.json').read_text())
            self.assertEqual(manifest['license'],'CC-BY-4.0')
            self.assertEqual(manifest['data_sha256'],hashlib.sha256((out/slug/'analyses.ndjson').read_bytes()).hexdigest())
            self.assertEqual(stage.odikh(source,out),result)

    def test_alberta_adapter_requires_verified_source_and_complete_layout(self):
        # Synthetic unit fixture: not part of the AGS dataset and never shipped as data.
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/'synthetic.xlsx'
            book=openpyxl.Workbook(); sheet=book.active; sheet.title='synthetic'
            sheet.append(['Mineral name','Sample identifier','Grain identifier','FeO wt%','MgO wt%'])
            sheet.append(['PHL','example','A',12,25])
            book.save(source)
            layout={'source_sha256':stage.sha(source.read_bytes()),
                    'sheets':[{'name':'synthetic','header_row':1,'first_data_row':2,'last_data_row':2,
                               'columns':{'phase':'Mineral name','sample':'Sample identifier','grain':'Grain identifier'},
                               'phase_map':{'PHL':'phlogopite'},
                               'measurements':[{'header':'FeO wt%','field':'FeO','unit':'wt.%'},
                                               {'header':'MgO wt%','field':'MgO','unit':'wt.%'}]}]}
            # A read-only openpyxl workbook owns an open ZIP, including when
            # validation rejects a reviewed layout. Check both exit paths.
            real_load = openpyxl.load_workbook
            open_books = []
            def tracked_load(*args, **kwargs):
                loaded = real_load(*args, **kwargs)
                open_books.append(loaded)
                return loaded
            with patch.object(stage.openpyxl, 'load_workbook', side_effect=tracked_load):
                with self.assertRaisesRegex(ValueError,'counts mismatch'):
                    stage.alberta(source,layout,root/'strict')
                self.assertFalse((root/'strict').exists())
                result=stage.alberta(source,layout,root/'unit',expected_counts={'phlogopite':1})
            self.assertEqual(len(open_books), 2)
            for loaded in open_books:
                with self.assertRaises((ValueError, KeyError)):
                    list(loaded['synthetic'].values)
            slug='alberta-kimberlite-xenocryst-2008'
            self.assertEqual(result[slug]['records'],1)
            row=records(root/'unit'/slug)[0]
            self.assertEqual(row['phase'],'phlogopite')
            self.assertEqual(row['source_metadata']['grain_id_original'],'A')
            self.assertEqual(row['measurements'][0]['source_cell'],'synthetic!D2')
            layout['source_sha256']='0'*64
            with self.assertRaisesRegex(ValueError,'SHA'):
                stage.alberta(source,layout,root/'invalid')

    def test_grib_unverified_workbook_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'not-source.xlsx'
            path.write_bytes(b'Not the published workbook')
            with self.assertRaisesRegex(ValueError,'Unrecognized Grib workbook'):
                stage.grib(path,Path(tmp)/'staged')

"""AT-02: separate reported sample codes from descriptions of their position."""
from pathlib import Path
import tempfile
import unittest

from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_preview import create_import_plan, inspect_source
from real_world_fixtures import write_xlsx


class ExcelSampleHeadersTests(unittest.TestCase):
    def plan(self, rows):
        with tempfile.TemporaryDirectory() as directory:
            source = write_xlsx(Path(directory) / 'data.xlsx', {'Data': rows})
            original = source.read_bytes()
            recipe = suggest_import_recipe(source)['recipe']
            plan = create_import_plan(inspect_source(source), recipe)
            self.assertEqual(source.read_bytes(), original)
            return recipe['sections'][0]['mappings'], plan['planned_records']

    def test_sample_position_does_not_replace_or_join_sample_number(self):
        for labels in (['Sample number', 'Sample position within dyke'],
                       ['Sample position', 'Sample number']):
            with self.subTest(labels=labels):
                i = labels.index('Sample number')
                row = ['rim', 'rim']
                row[i] = 'K-17'
                mappings, (record,) = self.plan([labels + ['SiO2 (wt.%)'], row + [40.5]])
                position = mappings[1 - i]
                self.assertEqual((position['target_role'], position['canonical_field']),
                                 ('metadata', 'Position'))
                self.assertEqual(position['source_header'], labels[1 - i])
                self.assertEqual(record['identity'], ('K-17',))
                association = record['sample_association']
                self.assertEqual(association['reported']['column'], i)
                self.assertEqual(association['reported']['raw_token'], 'K-17')
                self.assertIsNone(association['sample_id'])

    def test_smp_no_reports_sample_without_creating_a_physical_link(self):
        _, (record, second) = self.plan([
            ['Smp No.', '87Sr/86Sr', 'Sr (ppm)'],
            ['K-12', 0.704, 125],
            ['K-13', 0.705, 200],
        ])
        self.assertEqual(record['identity'], ('K-12',))
        self.assertEqual(second['identity'], ('K-13',))
        association = record['sample_association']
        self.assertEqual(association['reported']['raw_header'], 'Smp No.')
        self.assertEqual(association['reported']['raw_token'], 'K-12')
        self.assertIsNone(association['sample_id'])

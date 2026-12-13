from pathlib import Path
import tempfile
import unittest

from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_preview import create_import_plan, inspect_source
from real_world_fixtures import write_xlsx


class CompoundReportTests(unittest.TestCase):
    def test_explicit_report_footer_is_not_probe_data_and_basis_is_not_guessed(self):
        rows = [
            ["All results in compound%"],
            ["Spectrum", "In stats.", "Na", "Si", "Total"],
            [None],
            ["Example-01", "Yes", 2, 55, 96],
            ["Example-02", "Yes", 4, 56, 97],
            [None],
            ["Mean", None, 3, 55.5, 96.5],
            ["Std. deviation", None, 1, 0.5, 0.5],
            ["Max.", None, 4, 56, 97],
            ["Min.", None, 2, 55, 96],
        ]
        with tempfile.TemporaryDirectory() as folder:
            source = write_xlsx(Path(folder) / "probe-report.xlsx", {
                "Labelled": rows, "Unlabelled": [["Other report"], *rows[1:]]
            })
            recipe = suggest_import_recipe(source)["recipe"]
            by_sheet = {section["sheet_name"]:section for section in recipe["sections"]}
            self.assertEqual(by_sheet["Labelled"]["data_end_row"], 5)
            self.assertEqual(by_sheet["Unlabelled"]["data_end_row"], 10)
            summary = create_import_plan(inspect_source(source), recipe)["summary"]
            self.assertEqual(summary["planned_measurement_count"], 0)

    def test_formula_error_values_do_not_split_a_generic_table(self):
        rows = [
            ["Label", "channel a", "channel b", "calculation 1", "calculation 2"],
            ["A1", 1, 2, 1, 1],
            ["A2", 2, 3, 1, 1],
            ["subgroup", None, None, "#DIV/0!", "#REF!"],
            ["B1", 1, 3, 2, 2],
            ["B2", 2, 4, 2, 2],
        ]
        with tempfile.TemporaryDirectory() as folder:
            source = write_xlsx(Path(folder) / "trace-report.xlsx", {"Group": rows})
            sheet, = inspect_source(source).sheets
            self.assertEqual(sheet.header_rows, (1,))
            self.assertEqual(sheet.rows[3][3:], ("#DIV/0!", "#REF!"))

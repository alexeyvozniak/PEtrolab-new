"""AT-02/03: synthetic multi-source layouts, never copies of private workbooks."""
from pathlib import Path
import tempfile
import unittest

from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_preview import create_import_plan, inspect_source
from real_world_fixtures import write_xlsx


class ExcelStructuralUnitsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def plan(self, sheets):
        path = write_xlsx(self.root / "example.xlsx", sheets)
        before = path.read_bytes()
        recipe = suggest_import_recipe(path)["recipe"]
        plan = create_import_plan(inspect_source(path), recipe)
        self.assertEqual(path.read_bytes(), before)
        return recipe["sections"], plan["planned_records"]

    def test_citation_and_other_table_do_not_assign_block_units(self):
        sections, _ = self.plan({
            "Literature": [
                ["Reference: major (wt.%) and trace (ppm) element composition"],
                ["Sample", "SiO2", "TiO2", "Zr"],
                ["X-1", 50, 0.1, 150],
            ],
            "Adjacent": [
                ["Analysis", "La (ppm)", "Ce (ppm)"], ["X-1", 4, 8],
                ["Analysis", "SiO2", "TiO2"], ["X-1", 50, 0.1],
            ],
        })
        self.assertEqual(len(sections), 3)
        for section in (sections[0], sections[2]):
            self.assertIsNone(section["unit_context"])
            for field in section["mappings"][1:]:
                self.assertIsNone(field["unit"])
                self.assertEqual(field["review_decision"], "unresolved")

    def test_method_band_never_replaces_chemical_header_or_spreads_to_adjacent_fields(self):
        sections, records = self.plan({"Published": [
            ["Sample", "SiO2", "FeO", "Zr", "La", "Ce"],
            ["Reference 1"], ["Group A"],
            [None, "XRF data (wt%)", None, "XRF data (ppm)", "LA-ICP-MS data (ppm)"],
            ["R1", 44, 9, 300, 6, 8], ["R2", 45, 10, 290, 7, 9],
        ]})
        self.assertEqual([(s["header_row"], s["data_start_row"]) for s in sections], [(1, 5)])
        self.assertEqual([r["identity"] for r in records], [("R1",), ("R2",)])
        self.assertTrue(all(m["unit"] is None for m in sections[0]["mappings"]))

    def test_detection_only_rows_never_split_an_export(self):
        sections, records = self.plan({"Trace": [
            ["Sample", "La (ppm)", "Ce (ppm)"],
            ["X1", "<0,05", "<DL"], ["X2", 4, 6], ["X3", 5, 7],
        ]})
        self.assertEqual(len(sections), 1)
        self.assertEqual(len(records), 3)
        self.assertEqual(records[0]["measurements"][0]["source_cell"], "B2")
        self.assertEqual(records[0]["measurements"][0]["detection_limit"], 0.05)
        self.assertEqual(records[0]["measurements"][1]["raw_token"], "<DL")

    def test_adjacent_units_are_local_not_a_default_and_are_bound_to_source(self):
        from petrolab.import_preview import recipe_sheet_layout
        sheets = {"Trace": [
            ["Sample", "MgO", "CaO", "Ce", "Zr", "Nb", "Ta", "La"],
            ["Units", "мас.%", "(%)", "ppm(г/т)", "ppb", None, "ppm", "LREE"],
            ["X1", "3,2", 7, "<0,05", 0, 5, None, 2],
            ["X2", 1, 7, 0, 200, 3, 10, 4],
        ]}
        sections, records = self.plan(sheets)
        self.assertEqual(len(sections), 1)
        self.assertEqual([r["row_number"] for r in records], [3, 4])
        fields = sections[0]["mappings"]
        self.assertEqual([m["unit"] for m in fields], [None, "wt.%", None, "ppm", "ppb", None, "ppm", None])
        self.assertEqual(fields[3]["recognition"]["unit_evidence"], {"source_cell": "D2", "raw_token": "ppm(г/т)"})
        self.assertEqual([m["source_cell"] for m in records[0]["measurements"]], ["B3", "D3", "E3", "G3"])
        self.assertEqual([m["value_status"] for m in records[0]["measurements"]],
                         ["numeric", "below_detection_limit", "numeric", "missing"])
        before = inspect_source(self.root / "example.xlsx")
        sheets["Trace"][1][4] = "ppm"
        after = inspect_source(write_xlsx(self.root / "changed.xlsx", sheets))
        self.assertNotEqual(recipe_sheet_layout(before.sheets[0], sections), recipe_sheet_layout(after.sheets[0], sections))

    def test_conflicting_units_return_to_review_even_with_clean_table_header(self):
        from petrolab.clean_table import classify_clean_table
        sections, _ = self.plan({"Mixed": [
            ["Analysis", "CaO [wt.%]", "Zr [ppm]"], ["Units", "wt.%", "ppb"],
            ["X1", 10, 5], ["X2", 8, 6],
        ]})
        self.assertEqual(classify_clean_table(inspect_source(self.root / "example.xlsx"))["mode"], "raw_review")
        self.assertEqual(sections[0]["mappings"][2]["review_decision"], "unresolved")
        self.assertIsNone(sections[0]["mappings"][2]["unit"])

    def test_side_by_side_instrument_declarations_are_bounded_by_repeated_headers(self):
        sections, _ = self.plan({"Instrument": [
            ["All results in weight%", None, "All results in compound%", None, "All results in atomic%"],
            [], ["Spectrum", "Mg", "Spectrum", "MgO", "Spectrum", "Mg"],
            ["A1", 40, "A1", 67, "A1", 52],
            ["A2", 38, "A2", 62, "A2", 49],
        ]})
        fields = sections[0]["mappings"]
        self.assertEqual([m["unit"] for m in fields], [None, "wt.%", None, None, None, "at.%"])
        self.assertEqual([m["recognition"]["unit_evidence"]["source_cell"] for m in fields[1::2]],
                         ["A1", "C1", "E1"])
        self.assertEqual(fields[3]["review_decision"], "unresolved")

    def test_transposed_explicit_unit_column_cannot_become_an_analysis(self):
        from petrolab.import_apply import apply_import_plan
        sheets = {"Vertical": [
            ["Field", "Unit", "X1", "X2"],
            ["Zr", "ppm", 0, 8],
            ["Li", "ppb", "<1,2", "<1,2"],
            ["MgO", "wt.%", 9, 3],
            ["La", "ppm", 7, 10],
        ]}
        sections, records = self.plan(sheets)
        self.assertEqual(len(sections), 1)
        self.assertEqual([r["identity"] for r in records], [("X1",), ("X2",)])
        self.assertEqual([m["unit"] for m in records[0]["measurements"]], ["ppm", "ppb", "wt.%", "ppm"])
        self.assertEqual([m["source_cell"] for m in records[0]["measurements"]], ["C2", "C3", "C4", "C5"])
        self.assertEqual(sections[0]["mappings"][1]["recognition"]["unit_evidence"]["source_cell"], "B3")
        path = self.root / "example.xlsx"
        before = path.read_bytes()
        result = apply_import_plan(self.root / "test.sqlite", path, suggest_import_recipe(path)["recipe"])
        self.assertEqual((result["analysis_count"], result["measurement_count"]), (2, 8))
        self.assertEqual(path.read_bytes(), before)

    def test_transposed_mirrored_field_names_and_descriptions_preserve_sample_axis(self):
        sections, records = self.plan({"Vertical": [
            [None, "Sample", None, "X1", "X2", "X3", None, "X4"],
            [None, None, None, "one", "two", "three"],
            [None, "CI"],
            [None, "La", None, 15, 14, 8, "La", 1],
            [None, "Ce", None, 10, 11, 12, "Ce", 2],
            [None, "Nd", None, 8, 9, 10, "Nd", 3],
            [None, "Sm", None, 7, 6, 8, "Sm", 4],
        ]})
        self.assertEqual(len(sections), 1)
        self.assertEqual(sections[0]["orientation"], "columns_are_analyses")
        self.assertEqual([r["identity"] for r in records], [("X1",), ("X2",), ("X3",), ("X4",)])
        self.assertEqual([r["source_column_number"] for r in records], [4, 5, 6, 8])
        self.assertTrue(all(not r["measurements"] for r in records))

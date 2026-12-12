from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from petrolab.desktop_workflow import list_project_analyses, suggest_import_recipe  # noqa: E402
from petrolab.import_apply import apply_import_plan  # noqa: E402
from petrolab.import_preview import ImportCommandError, create_import_plan, inspect_source  # noqa: E402
from real_world_fixtures import long_preamble_weight_percent, repeated_headers, transposed_weight_percent, write_xlsx  # noqa: E402


class TransposedOrientationSuggestionTests(unittest.TestCase):
    def test_numeric_axis_with_repeated_mixed_units_preserves_each_field(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = write_xlsx(Path(directory) / "mixed.xlsx", {"Data": [
                ["Field", 1, "Field", 2],
                ["SiO2 [wt.%]", 50, "SiO₂ [wt.%]", 51],
                ["MgO [wt.%]", 10, "MgO [wt.%]", 11],
                ["Sr [ppm]", "<DL", "Sr [ppm]", 0],
            ]})
            original = source.read_bytes()
            database = Path(directory) / "mixed.sqlite"
            apply_import_plan(database, source, suggest_import_recipe(source)["recipe"])
            records = list_project_analyses(database)["analyses"]
            self.assertCountEqual([row["identity"]["Analysis"] for row in records], ["1", "2"])
            for record in records:
                measurements = record["measurements"]
                self.assertEqual({name: m["unit"] for name, m in measurements.items()},
                                 {"SiO2": "wt.%", "MgO": "wt.%", "Sr": "ppm"})
            self.assertCountEqual([row["measurements"]["Sr"]["source_cell"] for row in records], ["B4", "D4"])
            self.assertEqual(source.read_bytes(), original)

    def test_conflicting_repeated_units_or_labels_block_commit(self) -> None:
        for label in (None, "Sr [ppb]", "Ba [ppm]", "all units differ"):
            with self.subTest(label=label), tempfile.TemporaryDirectory() as directory:
                changed_units = label == "all units differ"
                source = write_xlsx(Path(directory) / "conflict.xlsx", {"Data": [
                    ["Field", "A", "Field", "B"],
                    ["SiO2 [wt.%]", 50, "SiO2 [mol%]" if changed_units else "SiO2 [wt.%]", 51],
                    ["MgO [wt.%]", 10, "MgO [mol%]" if changed_units else "MgO [wt.%]", 11],
                    ["Sr [ppm]", 12, "Sr [ppb]" if changed_units else label, 13],
                ]})
                original = source.read_bytes()
                recipe = suggest_import_recipe(source)["recipe"]
                plan = create_import_plan(inspect_source(source), recipe)
                self.assertFalse(plan["ready_to_commit"])
                self.assertEqual([row["source_column_number"] for row in plan["planned_records"]], [2])
                issue, = plan["issues"]
                self.assertEqual((issue["code"], issue["source_column_index"], issue["row_number"]),
                                 ("TRANSPOSED_FIELDS_DIFFER", 2, 2 if changed_units else 4))
                database = Path(directory) / "blocked.sqlite"
                with self.assertRaises(ImportCommandError) as caught:
                    apply_import_plan(database, source, recipe)
                self.assertEqual(caught.exception.code, issue["code"])
                self.assertFalse(database.exists())
                self.assertEqual(source.read_bytes(), original)

    def test_repeated_headers_keep_a_fully_censored_field(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = write_xlsx(Path(directory) / "censored.xlsx", {"Data": [
                ["All results in weight%"],
                ["Field", "A-1", "Field", "A-2"],
                ["SiO2", 50, "SiO2", 51],
                ["MgO", "<DL", "MgO", "<DL"],
                ["FeO", 10, "FeO", 11],
            ]})
            database = Path(directory) / "project.sqlite"
            apply_import_plan(database, source, suggest_import_recipe(source)["recipe"])
            records = list_project_analyses(database)["analyses"]
            values = [record["measurements"]["MgO"] for record in records]
            self.assertCountEqual([(m["source_cell"], m["raw_token"], m["value_status"]) for m in values],
                                  [("B4", "<DL", "below_detection_limit"),
                                   ("D4", "<DL", "below_detection_limit")])

    def test_repeated_field_column_and_whitespace_keep_original_analysis_coordinates(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = write_xlsx(Path(directory) / "repeated-columns.xlsx", {"Data": [
                ["All results in weight%"],
                ["Field", "A-1", " ", "Field", "A-2", "Field"],
                ["SiO2", 50, "\u00a0", "SiO₂", 51, 52],
                ["MgO", 0, None, "MgO", " <DL ", 12],
                ["FeO", 7, "\t", "FeO", 8, 9],
            ]})
            original = source.read_bytes()
            suggestion = suggest_import_recipe(source)
            recipe = suggestion["recipe"]
            section, = recipe["sections"]
            self.assertEqual(section["orientation"], "columns_are_analyses")
            warning, = [item for item in suggestion["warnings"] if item["code"] == "TRANSPOSED_TABLE_LIKELY"]
            self.assertEqual(warning["analysis_column_count"], 3)
            plan = create_import_plan(inspect_source(source), recipe)
            self.assertEqual([row["source_column_number"] for row in plan["planned_records"]], [2, 5, 6])
            database = Path(directory) / "project.sqlite"
            apply_import_plan(database, source, recipe)
            analyses = list_project_analyses(database)["analyses"]
            self.assertEqual(len(analyses), 3)
            magnesium = {row["identity"]["Analysis"]: row["measurements"]["MgO"] for row in analyses}
            self.assertEqual({key: (m["source_cell"], m["raw_token"], m["value_status"])
                              for key, m in magnesium.items()}, {
                "A-1": ("B4", "0", "numeric"),
                "A-2": ("E4", " <DL ", "below_detection_limit"),
                "Field": ("F4", "12", "numeric"),
            })
            self.assertEqual(source.read_bytes(), original)

    def test_wide_table_with_spectrum_identity_is_not_false_positive_transposed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = write_xlsx(Path(directory) / "wide-spectra.xlsx", {
                "summary": [
                    ["in oxides", None, None, None],
                    ["Метка спектра", "Si", "Ca", "Fe"],
                    ["Спектр 1", 30.47, 31.45, 22.8],
                    ["Спектр 2", 35.05, 6.6, 12.1],
                ],
            })
            suggestion = suggest_import_recipe(source)
            section = suggestion["recipe"]["sections"][0]
            self.assertEqual(section["orientation"], "rows_are_analyses")
            self.assertEqual(section["mappings"][0]["target_role"], "identity")
            self.assertEqual(
                [mapping["suggested_canonical_field"] for mapping in section["mappings"][1:]],
                ["Si", "Ca", "Fe"],
            )

    def test_clear_transposed_table_is_suggested_and_plans_without_manual_toggle(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = transposed_weight_percent(Path(directory) / "transposed.xlsx")
            suggestion = suggest_import_recipe(source)
            self.assertEqual(len(suggestion["recipe"]["sections"]), 1)
            section = suggestion["recipe"]["sections"][0]

            self.assertEqual(section["orientation"], "columns_are_analyses")
            self.assertEqual(section["header_row"], 2)
            self.assertEqual(section["header_column"], 1)
            self.assertEqual(section["data_start_column"], 2)
            self.assertEqual(section["data_end_column"], 3)
            self.assertEqual(section["analysis_axis_role"], "Analysis")
            self.assertTrue(any(warning["code"] == "TRANSPOSED_TABLE_LIKELY" for warning in suggestion["warnings"]))

            plan = create_import_plan(inspect_source(source), suggestion["recipe"])
            self.assertEqual(plan["summary"]["planned_analysis_count"], 2)
            self.assertEqual(plan["summary"]["planned_measurement_count"], 6)
            self.assertEqual(plan["planned_records"][0]["identity"], ("A-1",))
            self.assertEqual(plan["planned_records"][0]["measurements"][0]["source_cell"], "B3")

    def test_saved_projection_keeps_column_origin_for_transposed_analyses(self) -> None:
        with tempfile.TemporaryDirectory() as directory_name:
            directory = Path(directory_name)
            source = transposed_weight_percent(directory / "transposed.xlsx")
            recipe = suggest_import_recipe(source)["recipe"]
            database = directory / "project.sqlite"

            applied = apply_import_plan(database, source, recipe)
            projection = list_project_analyses(database)

            self.assertEqual(applied["analysis_count"], 2)
            self.assertEqual(projection["total"], 2)
            origins = {
                (analysis["source_orientation"], analysis["source_column_number"], analysis["source_row_number"])
                for analysis in projection["analyses"]
            }
            self.assertEqual(origins, {("columns_are_analyses", 2, 2), ("columns_are_analyses", 3, 2)})
            self.assertEqual({analysis["identity"]["Analysis"] for analysis in projection["analyses"]}, {"A-1", "A-2"})

    def test_ordinary_row_table_is_not_falsely_transposed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = long_preamble_weight_percent(Path(directory) / "ordinary.xlsx")
            suggestion = suggest_import_recipe(source)
            self.assertTrue(all(section["orientation"] == "rows_are_analyses" for section in suggestion["recipe"]["sections"]))
            self.assertFalse(any(warning["code"] == "TRANSPOSED_TABLE_LIKELY" for warning in suggestion["warnings"]))

    def test_repeated_row_headers_remain_separate_row_oriented_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = repeated_headers(Path(directory) / "repeated.xlsx")
            suggestion = suggest_import_recipe(source)
            self.assertEqual(len(suggestion["recipe"]["sections"]), 2)
            self.assertEqual([section["orientation"] for section in suggestion["recipe"]["sections"]], ["rows_are_analyses", "rows_are_analyses"])
            self.assertFalse(any(warning["code"] == "TRANSPOSED_TABLE_LIKELY" for warning in suggestion["warnings"]))


if __name__ == "__main__":
    unittest.main()

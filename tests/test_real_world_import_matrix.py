from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import zipfile

from openpyxl import Workbook


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from petrolab.desktop_workflow import analysis_identity, list_project_analyses, suggest_import_recipe  # noqa: E402
from petrolab.import_apply import apply_import_plan  # noqa: E402
from petrolab.import_preview import ImportCommandError, create_import_plan, inspect_source, preview_source_window  # noqa: E402
from petrolab.manual_mapping import review_duplicate_candidates, revise_import_mappings, revise_import_sections  # noqa: E402
from real_world_fixtures import (  # noqa: E402
    atomic_percent,
    complementary_duplicate_blocks,
    duplicate_field_methods,
    generic_isotope,
    long_preamble_weight_percent,
    multiple_blocks,
    repeated_headers,
    transposed_weight_percent,
)


class RealWorldImportMatrixTests(unittest.TestCase):
    def test_two_point_columns_survive_reopening_without_metadata_remapping(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "mixed.xlsx"
            book = Workbook()
            book.active.append(["Analysis", "Sample", "Mineral", "Generation", "Point EPMA", "Ni", "Point SIMS", "Ni"])
            book.active.append(["A1", "S1", "olivine", "core", "E01", 0.15, "S01", 1500])
            book.active.append(["A2", "S1", "olivine", "rim", "E02", 0, "S02", "<0.02"])
            book.save(path)
            book.close()
            original = path.read_bytes()
            recipe = suggest_import_recipe(path)["recipe"]
            section = recipe["sections"][0]
            changes = [
                dict(block_id=section["block_id"], source_axis="column", source_index=index,
                     target="Measurement", canonical_field="Ni", unit=unit, method=method, measurement_set=method)
                for index, method, unit in [(5, "EPMA", "wt.%"), (7, "SIMS", "ppm")]
            ]
            revised = revise_import_mappings(path, recipe, changes)["recipe"]
            db = Path(folder) / "project.sqlite"
            apply_import_plan(db, path, revised)
            for _ in range(2):
                rows = list_project_analyses(db)["analyses"]
                self.assertEqual(len(rows), 2)
                for row in rows:
                    i = row["source_row_number"] - 1
                    self.assertEqual(row["identity"], {"Analysis": f"A{i}", "Sample": "S1",
                                                       "Point EPMA": f"E0{i}", "Point SIMS": f"S0{i}"})
                    self.assertEqual([(m["method"], m["unit"], m["source_cell"]) for m in row["measurement_list"]],
                                     [("EPMA", "wt.%", f"F{i+1}"), ("SIMS", "ppm", f"H{i+1}")])
            self.assertEqual(path.read_bytes(), original)

    def test_repeated_headers_and_transposed_axis_do_not_shadow_unique_keys(self):
        row = dict(identity_json='["A", "B", "C", "D"]', sheet_name="S", block_id="1")
        mappings = [dict(target_role="identity", canonical_field=key, source_header=key)
                    for key in ("Point", "Point", "Point [2]")]
        section = dict(sheet_name="S", block_id="1", orientation="columns_are_analyses",
                       analysis_axis_field="Point", mappings=mappings)
        fields = analysis_identity(row, recipe={"sections": [section]})
        self.assertEqual(list(fields.values()), ["A", "B", "C", "D"])
        self.assertEqual(fields["Point [2]"], "D")

    def _formula_source(self, directory, rows):
        book = Workbook()
        for row in rows:
            book.active.append(row)
        seed = directory / "seed.xlsx"
        book.save(seed)
        source = directory / "mixed.xlsx"
        with zipfile.ZipFile(seed) as original, zipfile.ZipFile(source, "w") as result:
            for path in original.namelist():
                data = original.read(path)
                if path == "xl/worksheets/sheet1.xml":
                    for expression, cached in [(b"41+1", b"42"), (b"0/1", b"0")]:
                        tag = b"<f>" + expression + b"</f><v>"
                        data = data.replace(tag, tag + cached)
                result.writestr(path, data)
        return source

    def test_cached_formula_blocks_measurement_but_allows_selected_literal_and_reported_index(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            source = self._formula_source(directory, [
                ["Analysis", "SiO2 (wt.%)", "MgO (wt.%)", "Mg# [ratio]"],
                ["A", 41, 5, "=0/1"], ["B", "=41+1", 6, 0.6], ["C", "=0/1", 7, 0.7],
            ])
            original = source.read_bytes()
            recipe = suggest_import_recipe(source)["recipe"]
            plan = create_import_plan(inspect_source(source), recipe)
            self.assertFalse(plan["ready_to_commit"])
            self.assertEqual([(i["code"], i["source_cell"]) for i in plan["issues"]],
                             [("FORMULA_IN_MEASURED_FIELD", "B3")])
            database = directory / "project.sqlite"
            with self.assertRaises(ImportCommandError) as error:
                apply_import_plan(database, source, recipe)
            self.assertEqual(error.exception.code, "FORMULA_IN_MEASURED_FIELD")
            section = recipe["sections"][0]
            recipe = revise_import_sections(source, recipe, [{
                "block_id": section["block_id"], "data_start_row": 4, "data_end_row": 4,
            }])["recipe"]
            self.assertEqual(create_import_plan(inspect_source(source), recipe)["issues"][0]["source_cell"], "B4")
            recipe = revise_import_sections(source, recipe, [{
                "block_id": section["block_id"], "data_start_row": 2, "data_end_row": 2,
            }])["recipe"]
            applied = apply_import_plan(database, source, recipe)
            self.assertEqual(applied["analysis_count"], 1)
            self.assertEqual(applied["measurement_count"], 3)
            self.assertEqual(source.read_bytes(), original)

    def test_cached_formula_in_transposed_field_uses_physical_coordinates(self):
        with tempfile.TemporaryDirectory() as folder:
            source = self._formula_source(Path(folder), [
                ["All results in weight%"], ["Field", "A-1", "A-2"],
                ["SiO2", 50.1, 51.2], ["MgO", 10.2, "=0/1"], ["FeO", 7.0, 7.4],
            ])
            recipe = suggest_import_recipe(source)["recipe"]
            revised = revise_import_sections(source, recipe, [{
                "block_id": recipe["sections"][0]["block_id"], "orientation": "columns_are_analyses",
                "header_column": 1, "data_start_column": 2, "data_end_column": 3,
                "analysis_axis_role": "Analysis", "analysis_axis_field": "Analysis", "rebuild_mappings": True,
            }])["recipe"]
            issue, = create_import_plan(inspect_source(source), revised)["issues"]
            self.assertEqual(issue["code"], "FORMULA_IN_MEASURED_FIELD")
            self.assertEqual((issue["source_cell"], issue["row_number"], issue["source_column_index"]), ("C4", 4, 2))

    def test_cached_epsilon_is_an_index_while_raw_ratio_is_measured(self):
        with tempfile.TemporaryDirectory() as folder:
            source = self._formula_source(Path(folder), [
                ["(87Sr/86Sr)0", "eSr(T)", "eNd(T)"],
                [0.7031, "=0/1", 4.1], [0.7032, -11.9, 3.8], [0.7030, -13.1, 4.4],
            ])
            recipe = suggest_import_recipe(source)["recipe"]
            mappings = recipe["sections"][0]["mappings"]
            self.assertEqual([m["measurement_semantics"] for m in mappings],
                             ["measured", "source_derived", "source_derived"])
            plan = create_import_plan(inspect_source(source), recipe)
            self.assertTrue(plan["ready_to_commit"])
            self.assertEqual(plan["planned_records"][0]["measurements"][1]["raw_token"], "0")
            self.assertEqual(apply_import_plan(Path(folder) / "project.sqlite", source, recipe)["measurement_count"], 9)

    def test_common_isotope_headers_are_imported_with_explicit_dimensionless_units(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = generic_isotope(Path(directory) / "MORB-like.xlsx")
            inspection = inspect_source(source)
            self.assertEqual(inspection.sheets[0].header_rows, (1,))
            suggestion = suggest_import_recipe(source)
            section = suggestion["recipe"]["sections"][0]
            self.assertEqual(section["header_row"], 1)
            self.assertTrue(all(mapping["target_role"] == "measurement" for mapping in section["mappings"]))
            self.assertEqual([mapping["unit"] for mapping in section["mappings"]], ["ratio", "epsilon", "epsilon"])
            plan = create_import_plan(inspection, suggestion["recipe"])
            self.assertEqual(plan["summary"]["planned_analysis_count"], 3)
            self.assertEqual(plan["summary"]["planned_measurement_count"], 9)

    def test_long_preamble_supplies_explicit_weight_percent_context_and_skips_blank_line(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = long_preamble_weight_percent(Path(directory) / "instrument.xlsx")
            suggestion = suggest_import_recipe(source)
            self.assertEqual(len(suggestion["recipe"]["sections"]), 1)
            section = suggestion["recipe"]["sections"][0]
            self.assertEqual(section["header_row"], 5)
            self.assertEqual(section["data_start_row"], 7)
            self.assertEqual(section["unit_context"]["unit"], "wt.%")
            mapped = {mapping["canonical_field"]: mapping for mapping in section["mappings"]}
            self.assertEqual(mapped["SiO2"]["unit"], "wt.%")
            self.assertEqual(mapped["MgO"]["unit"], "wt.%")
            self.assertFalse(any(warning["code"] == "UNIT_REQUIRES_REVIEW" for warning in suggestion["warnings"]))

    def test_repeated_headers_create_separate_blocks_and_never_become_analysis_rows(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = repeated_headers(Path(directory) / "repeated.xlsx")
            suggestion = suggest_import_recipe(source)
            sections = suggestion["recipe"]["sections"]
            self.assertEqual([section["header_row"] for section in sections], [1, 5])
            plan = create_import_plan(inspect_source(source), suggestion["recipe"])
            self.assertEqual(plan["summary"]["planned_analysis_count"], 4)
            self.assertEqual([record["row_number"] for record in plan["planned_records"]], [2, 3, 6, 7])
            revised = revise_import_sections(source, suggestion["recipe"], [{"block_id": sections[1]["block_id"], "enabled": False}])["recipe"]
            reduced = create_import_plan(inspect_source(source), revised)
            self.assertEqual(reduced["summary"]["planned_analysis_count"], 2)
            self.assertEqual(reduced["summary"]["enabled_block_count"], 1)

    def test_two_tables_on_one_sheet_are_exposed_as_two_reviewable_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = multiple_blocks(Path(directory) / "two-blocks.xlsx")
            suggestion = suggest_import_recipe(source)
            sections = suggestion["recipe"]["sections"]
            self.assertEqual(len(sections), 2)
            self.assertEqual([section["header_row"] for section in sections], [1, 5])
            self.assertEqual([section["data_end_row"] for section in sections], [3, 7])

    def test_complementary_blocks_with_same_identity_require_review_and_are_never_silently_merged(self) -> None:
        with tempfile.TemporaryDirectory() as directory_name:
            directory = Path(directory_name)
            source = complementary_duplicate_blocks(directory / "complementary.xlsx")
            suggestion = suggest_import_recipe(source)
            plan = create_import_plan(inspect_source(source), suggestion["recipe"])
            self.assertEqual(plan["summary"]["planned_analysis_count"], 4)
            self.assertEqual(plan["summary"]["duplicate_candidate_groups"], 2)
            self.assertEqual(len(plan["warnings"]), 1)
            self.assertEqual(plan["warnings"][0]["code"], "DUPLICATE_CANDIDATES")
            self.assertEqual(sorted(len(group) for group in plan["warnings"][0]["preview_ids"]), [2, 2])
            first_block_fields = {item["field"] for item in plan["planned_records"][0]["measurements"]}
            second_block_fields = {item["field"] for item in plan["planned_records"][2]["measurements"]}
            self.assertEqual(first_block_fields, {"SiO2", "MgO"})
            self.assertEqual(second_block_fields, {"La", "Ce"})

            with self.assertRaises(ImportCommandError) as blocked:
                apply_import_plan(directory / "blocked.sqlite", source, suggestion["recipe"])
            self.assertEqual(blocked.exception.code, "DUPLICATE_REVIEW_REQUIRED")
            self.assertFalse((directory / "blocked.sqlite").exists())

            reviewed = review_duplicate_candidates(source, suggestion["recipe"], "keep_all")
            self.assertEqual(reviewed["duplicate_review"]["candidate_group_count"], 2)
            self.assertEqual(reviewed["recipe"]["global_decisions"]["duplicate_policy"], "keep_all")
            applied = apply_import_plan(directory / "project.sqlite", source, reviewed["recipe"])
            self.assertEqual(applied["analysis_count"], 4)
            with closing(sqlite3.connect(directory / "project.sqlite")) as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM analysis").fetchone()[0], 4)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM measurement").fetchone()[0], 8)

    def test_transposed_block_is_normalized_in_memory_and_preserves_physical_cells(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            source = transposed_weight_percent(directory / "transposed.xlsx")
            suggestion = suggest_import_recipe(source)
            section = suggestion["recipe"]["sections"][0]
            revised = revise_import_sections(source, suggestion["recipe"], [{
                "block_id": section["block_id"],
                "orientation": "columns_are_analyses",
                "header_column": 1,
                "data_start_column": 2,
                "data_end_column": 3,
                "analysis_axis_role": "Analysis",
                "analysis_axis_field": "Analysis",
                "rebuild_mappings": True,
            }])["recipe"]
            plan = create_import_plan(inspect_source(source), revised)
            self.assertEqual(plan["summary"]["planned_analysis_count"], 2)
            self.assertEqual(plan["summary"]["planned_measurement_count"], 6)
            first = plan["planned_records"][0]
            self.assertEqual(first["orientation"], "columns_are_analyses")
            self.assertEqual(first["identity"], ("A-1",))
            self.assertEqual(first["measurements"][0]["field"], "SiO2")
            self.assertEqual(first["measurements"][0]["unit"], "wt.%")
            self.assertEqual(first["measurements"][0]["source_cell"], "B3")
            self.assertEqual(first["measurements"][1]["source_cell"], "B4")

            database = directory / "project.sqlite"
            applied = apply_import_plan(database, source, revised)
            self.assertEqual(applied["analysis_count"], 2)
            self.assertEqual(applied["measurement_count"], 6)
            with closing(sqlite3.connect(database)) as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM source_cell_provenance").fetchone()[0], 6)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM source_row_provenance").fetchone()[0], 0)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM analysis WHERE source_orientation = 'columns_are_analyses'").fetchone()[0], 2)
                self.assertEqual(connection.execute("SELECT source_cell FROM measurement ORDER BY rowid LIMIT 2").fetchall(), [("B3",), ("B4",)])

    def test_atomic_percent_is_not_collapsed_into_mol_percent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = atomic_percent(Path(directory) / "atomic.xlsx")
            suggestion = suggest_import_recipe(source)
            section = suggestion["recipe"]["sections"][0]
            self.assertEqual(section["unit_context"]["unit"], "at.%")
            units = {
                mapping["unit"]
                for mapping in section["mappings"]
                if mapping["target_role"] == "measurement"
            }
            self.assertEqual(units, {"at.%"})

    def test_same_canonical_field_from_two_methods_stays_distinguishable(self) -> None:
        with tempfile.TemporaryDirectory() as directory_name:
            directory = Path(directory_name)
            source = duplicate_field_methods(directory / "mixed-methods.xlsx")
            suggestion = suggest_import_recipe(source)
            section = suggestion["recipe"]["sections"][0]
            mappings = {item["source_header"]: item for item in section["mappings"]}
            decisions = []
            for header, method in (("SiO2 EPMA (wt.%)", "EPMA"), ("SiO2 SIMS (wt.%)", "SIMS")):
                mapping = mappings[header]
                decisions.append({
                    "block_id": section["block_id"],
                    "source_axis": "column",
                    "source_index": mapping["source_column_index"],
                    "target": "Measurement",
                    "canonical_field": "SiO2",
                    "unit": "wt.%",
                    "method": method,
                    "measurement_set": method,
                })
            revised = revise_import_mappings(source, suggestion["recipe"], decisions)["recipe"]
            plan = create_import_plan(inspect_source(source), revised)
            self.assertEqual([item["method"] for item in plan["planned_records"][0]["measurements"]], ["EPMA", "SIMS"])

            database = directory / "project.sqlite"
            applied = apply_import_plan(database, source, revised)
            projection = list_project_analyses(database)
            first = projection["analyses"][0]
            self.assertEqual(applied["source_metadata_count"], 4)
            self.assertEqual(first["source_metadata"]["Mineral"], "Phlogopite")
            self.assertIn(first["source_metadata"]["Generation"], {"core", "rim"})
            self.assertEqual(set(first["measurements"]), {"SiO2 · EPMA", "SiO2 · SIMS"})
            self.assertEqual({item["method"] for item in first["measurement_list"]}, {"EPMA", "SIMS"})
            self.assertTrue(all(item["source_cell"] for item in first["source_metadata_list"]))

    def test_raw_preview_returns_physical_rows_without_normalizing_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = long_preamble_weight_percent(Path(directory) / "preview.xlsx")
            preview = preview_source_window(source, "EPMA", 4, 4, 0, 4)
            self.assertEqual(preview["rows"][0]["values"][0], "All results in weight%")
            self.assertEqual(preview["rows"][1]["values"], ["Analysis", "SiO2", "MgO", "FeO"])
            self.assertEqual(preview["rows"][2]["values"], [None, None, None, None])

    def test_legacy_xls_is_read_natively_without_rewriting_the_source(self) -> None:
        source = ROOT / "fixtures" / "import" / "ui-clean-table.xls"
        original = source.read_bytes()
        inspection = inspect_source(source)
        self.assertEqual(inspection.source_format, "xls")
        self.assertEqual(inspection.sheets[0].rows[0][0], "Analysis")
        suggestion = suggest_import_recipe(source)
        plan = create_import_plan(inspection, suggestion["recipe"])
        self.assertGreater(plan["summary"]["planned_analysis_count"], 0)
        self.assertGreater(plan["summary"]["planned_measurement_count"], 0)
        self.assertEqual(source.read_bytes(), original)

    def test_broken_legacy_xls_is_reported_honestly_instead_of_called_encrypted_xlsx(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "legacy.xls"
            source.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"synthetic-biff")
            with self.assertRaises(ImportCommandError) as raised:
                inspect_source(source)
            self.assertEqual(raised.exception.code, "SOURCE_UNREADABLE")


if __name__ == "__main__":
    unittest.main()

import copy
import io
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET
import zipfile

from openpyxl import Workbook

from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_preview import ImportCommandError, create_import_plan, inspect_source


class EmptyIgnoredExcelHeaderTests(unittest.TestCase):
    def test_explicit_empty_header_plans_without_accepting_renamed_headers(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "empty-header.xlsx"
            workbook = Workbook()
            workbook.active.append(["Analysis", "SiO2 [wt.%]", "MgO [wt.%]", "replace"])
            workbook.active.append(["A1", 42, 0, "data without a header"])
            workbook.active.append(["A2", 43, "<0.01", "another entry"])
            stream = io.BytesIO()
            workbook.save(stream)
            namespace = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
            with zipfile.ZipFile(stream) as before, zipfile.ZipFile(source, "w") as after:
                for name in before.namelist():
                    data = before.read(name)
                    if name == "xl/worksheets/sheet1.xml":
                        worksheet = ET.fromstring(data)
                        cell = worksheet.find(f".//{namespace}c[@r='D1']/{namespace}is/{namespace}t")
                        self.assertEqual(cell.text, "replace")
                        cell.text = ""
                        data = ET.tostring(worksheet)
                    after.writestr(name, data)

            original = source.read_bytes()
            inspection = inspect_source(source)
            self.assertEqual(inspection.sheets[0].rows[0][3], "")
            recipe = suggest_import_recipe(source)["recipe"]
            mapping = next(item for item in recipe["sections"][0]["mappings"]
                           if item["source_column_index"] == 3)
            self.assertIsNone(mapping["source_header"])
            self.assertEqual(mapping["target_role"], "ignore")
            plan = create_import_plan(inspection, recipe)
            self.assertEqual(plan["summary"]["planned_measurement_count"], 4)
            self.assertEqual(source.read_bytes(), original)

            stale = copy.deepcopy(recipe)
            stale["sections"][0]["mappings"][-1]["source_header"] = "previous name"
            with self.assertRaisesRegex(ImportCommandError, "Source header differs"):
                create_import_plan(inspection, stale)

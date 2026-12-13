"""Regression for exports formatted through the bottom of a worksheet."""
from pathlib import Path
import tempfile
import unittest
import zipfile

from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_preview import inspect_source, create_import_plan
from real_world_fixtures import write_xlsx


class XlsxStyleTailTests(unittest.TestCase):
    def test_only_empty_formatting_tail_is_omitted_and_row_addresses_survive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base = write_xlsx(root / "base.xlsx", {"Trace": [["Analysis", "MgO (wt.%)"]]})
            source = root / "formatted.xlsx"
            with zipfile.ZipFile(base) as original, zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as output:
                for name in original.namelist():
                    content = original.read(name)
                    if name == "xl/worksheets/sheet1.xml":
                        # Leave physical gaps and a row with an implicit index.
                        # Multiple XML chunks exercise streaming and metadata
                        # encountered after the last output row.
                        rows = (
                            '<row r="2" hidden="1"><c r="XFD2" s="1"/></row>'
                            '<row><c r="A3" t="inlineStr"><is><t>A1</t></is></c><c r="B3"><v>0</v></c></row>'
                            '<row r="7"><c r="A7" t="inlineStr"><is><t>A2</t></is></c>'
                            '<c r="B7"><f>1+2</f><v>3</v></c></row>'
                            '<row r="8"><c r="B8" t="inlineStr"><is><t/></is></c></row>'
                            '<row r="9"><c r="B9"><f>1+2</f></c></row>'
                            + ''.join(f'<row r="{n}"><c r="AH{n}" s="1"/></row>' for n in range(10, 2010))
                            + '<row r="1048576" hidden="1" s="1"/>'
                        )
                        content = content.replace(b"</sheetData>", rows.encode() + b"</sheetData>"
                                                  b'<mergeCells><mergeCell ref="D1:E1"/></mergeCells><drawing/>')
                    output.writestr(name, content)
            before = source.read_bytes()
            inspection = inspect_source(source)
            sheet = inspection.sheets[0]
            self.assertEqual(len(sheet.rows), 9)
            self.assertEqual(sheet.rows[1:3], ((), ("A1", "0")))
            self.assertEqual(sheet.rows[3:6], ((), (), ()))
            self.assertEqual(sheet.rows[6:], (("A2", "3"), (None, ""), (None, None)))
            self.assertEqual([w["code"] for w in sheet.warnings], [
                "EMBEDDED_DRAWINGS_NOT_PREVIEWED", "MERGED_HEADERS", "HIDDEN_ROWS", "FORMULA_WITHOUT_CACHED_VALUE",
            ])
            self.assertEqual(sheet.warnings[1]["ranges"], ["D1:E1"])
            self.assertEqual(sheet.warnings[2]["row_numbers"], [2, 1048576])
            self.assertEqual(sheet.warnings[3]["cells"], ["B9"])
            plan = create_import_plan(inspection, suggest_import_recipe(source)["recipe"])
            self.assertEqual([r["measurements"][0]["source_cell"] for r in plan["planned_records"]], ["B3", "B7"])
            self.assertEqual(source.read_bytes(), before)

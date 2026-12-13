from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook

from petrolab.desktop_workflow import list_project_analyses
from petrolab.import_workspace import ImportWorkspaceStore


class IsotopeInstrumentExportTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name) / "instrument.xlsx"
        self.database = self.source.with_suffix(".sqlite")
        self.store = ImportWorkspaceStore()

    def create(self, *, extra=False, partial=False, footer="laboratory notes"):
        workbook = Workbook()
        sheet = workbook.active
        sheet.append([None, "Identifier 1", "Area All", "Delta VSMOW", "FeO", "SiO2"])
        sheet.append([3, "2024"])
        sheet.append([])
        sheet.append([1, "A", 9, -34.5, 1, 0.6])
        sheet.append([2])
        sheet.append([3, "B", 8, None if partial else 0, 3, 0.3])
        sheet.append([])
        sheet.append([None, None, None, None, footer])
        if extra:
            sheet["H1"] = "Area All"
            sheet["I1"] = "Delta VSMOW"
            sheet["I2"] = -20
        workbook.save(self.source)
        self.original = self.source.read_bytes()
        return self.store.command("create", {
            "project_database_path": str(self.database), "sources": [{"staged_path": str(self.source)}]})

    def test_only_local_analysis_labels_are_proposed_until_unit_review(self):
        review = self.create()
        section, = review["active"]["recipe"]["sections"]
        self.assertEqual((section["data_start_row"], section["data_end_row"]), (4, 6))
        records = review["active"]["plan"]["planned_records"]
        self.assertEqual([tuple(r["identity"]) for r in records], [("A",), ("B",)])
        self.assertTrue(all(not r["measurements"] for r in records))
        self.assertFalse(review["session"]["readiness"]["ready_to_commit"])
        # Explicit test decision: a reference alone proves neither species nor unit.
        decisions = []
        for field in section["mappings"]:
            index = field["source_column_index"]
            if index != 1:
                choice = ({"target": "Measurement", "canonical_field": "Delta VSMOW", "unit": "permil"}
                          if index == 3 else {"target": "Ignore"})
                decisions.append({"block_id": section["block_id"], "source_axis": "column",
                                  "source_index": index, **choice})
        session = review["session"]
        updated = self.store.command("apply_decision", {
            "workspace_id": session["workspace_id"], "source_id": session["active_source_id"],
            "expected_revision": session["draft_revision"], "decision": {"kind": "mappings", "decisions": decisions}})
        session = updated["session"]
        self.assertTrue(session["readiness"]["ready_to_commit"])
        self.store.command("commit", {"workspace_id": session["workspace_id"],
                                      "expected_revision": session["draft_revision"]})
        records = list_project_analyses(self.database)["analyses"]
        values = {m["source_cell"]: (m["field"], m["unit"], m["raw_token"]) for r in records
                  for m in r["measurement_list"]}
        self.assertEqual(values, {"D4": ("Delta VSMOW", "permil", "-34.5"),
                                  "D6": ("Delta VSMOW", "permil", "0")})
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_adjacent_stream_missing_signal_or_numeric_footer_requires_review(self):
        for case in ({"extra": True}, {"partial": True}, {"footer": 1.5}):
            with self.subTest(case=case):
                review = self.create(**case)
                section, = review["active"]["recipe"]["sections"]
                self.assertEqual((section["data_start_row"], section["data_end_row"]), (2, 8))
                self.assertFalse(any(m["target_role"] == "identity" for m in section["mappings"]))
                self.assertFalse(review["session"]["readiness"]["ready_to_commit"])

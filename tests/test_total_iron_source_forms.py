"""Total iron notation must not become a valence-specific measurement."""
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from petrolab.ndjson_service import handle_request
from real_world_fixtures import write_xlsx


class TotalIronSourceFormTests(unittest.TestCase):
    def test_exact_total_iron_aliases_survive_real_import_entries_and_reopen(self):
        forms = {"FeO*": "FeOt", "FeO(t)": "FeOt", "Fe2O3*": "Fe2O3t", "Fe2O3(T)": "Fe2O3t"}
        # Parentheses use raw review; square brackets also exercise the
        # explicit Clean Table shortcut.
        for marker in (" (wt.%)", " [wt.%]"):
            for name, form in forms.items():
                with self.subTest(header=name + marker), tempfile.TemporaryDirectory() as folder:
                    header = name + marker
                    source = write_xlsx(Path(folder) / "probe.xlsx", {"Probe": [
                        ["Analysis", header, "MgO" + marker],
                        ["A", "04.200", "12.5"], ["B", "<0.01", "13.1"]]})
                    database = Path(folder) / "project.sqlite"
                    original = source.read_bytes()

                    def call(command, **payload):
                        return handle_request({"protocol_version": "1.0", "request_id": str(uuid4()),
                            "command": command, "payload": {"project_database_path": str(database), **payload}})

                    workspace = call("import.workspace.create", sources=[{"staged_path": str(source)}])["result"]
                    planned = [m for record in workspace["active"]["plan"]["planned_records"]
                               for m in record["measurements"] if m["source_header"] == header]
                    self.assertEqual([(m["field"], m["unit"], m["reported_fe_form"], m["raw_token"], m["source_cell"])
                                      for m in planned],
                                     [(form, "wt.%", form, "04.200", "B2"), (form, "wt.%", form, "<0.01", "B3")])
                    ctx = workspace["session"]
                    self.assertTrue(ctx["readiness"]["ready_to_commit"], ctx["readiness"])
                    committed = call("import.workspace.commit", workspace_id=ctx["workspace_id"],
                                     expected_revision=ctx["draft_revision"])["result"]
                    self.assertEqual(committed["analysis_count"], 2)
                    saved = call("project.analyses.list")["result"]["analyses"]
                    iron = sorted((m for row in saved for m in row["measurement_list"] if m["source_header"] == header),
                                  key=lambda m: m["source_cell"])
                    self.assertEqual([(m["field"], m["reported_fe_form"], m["raw_token"], m["source_cell"], m["numeric_value"])
                                      for m in iron],
                                     [(form, form, "04.200", "B2", 4.2), (form, form, "<0.01", "B3", None)])
                    self.assertEqual(iron[1]["value_status"], "below_detection_limit")
                    self.assertEqual(source.read_bytes(), original)

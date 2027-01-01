"""Scientific phase gates: explicit taxonomy and confirmed project identity."""
from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from petrolab.formula_service import list_formula_methods, review_formula, run_formula
from petrolab.reference_formula_phase import MODEL_DOMAINS, project_phase_evidence, reference_phase_evidence
from petrolab.desktop_workflow import list_project_analyses, suggest_import_recipe
from petrolab.import_apply import apply_import_plan, open_project
from petrolab.import_workspace import ImportWorkspaceStore
from petrolab.olivine_formula import OLIVINE
from petrolab.semantic_import import apply_semantic_decision


def ref(phase, group=None, original=None, status=None):
    return {"phase": phase, "phase_original": phase if original is None else original,
            "phase_group": group, "phase_status": status}


class ReferencePhaseGuardTests(unittest.TestCase):
    def setUp(self):
        self.methods = {m["method_id"]: m for m in list_formula_methods()}

    def check(self, model, phase, group=None, reason=None, original=None, status=None):
        evidence, actual = reference_phase_evidence(ref(phase, group, original, status), self.methods[model])
        self.assertEqual(actual, reason, (model, phase, group, original, status))
        if reason is None:
            self.assertEqual(evidence["kind"], "source_phase_label")
            self.assertEqual(evidence["method_id"], model)
            self.assertTrue(evidence["phase_evidence_is_not_species_determination"])
        else:
            self.assertIsNone(evidence)
        return evidence

    def test_all_current_methods_have_independently_specified_phase_cases(self):
        # Each currently supported version is explicitly covered by one positive
        # named phase. These are not names reverse-generated from model IDs.
        cases = {
            "formula.olivine.4o": ("forsterite", "olivine"),
            "formula.feldspar.8o": ("albite", "feldspar"),
            "formula.pyroxene.6o": ("diopside", "pyroxene"),
            "formula.pyroxene.6o.droop": ("augite", "pyroxene"),
            "formula.spinel.4o": ("chromite", "spinel"),
            "formula.spinel.4o.droop": ("magnetite", "oxide"),
            "formula.ilmenite.3o": ("ilmenite", "oxide"),
            "formula.ilmenite.3o.droop": ("ilmenite", "oxide"),
            "formula.zircon.4o": ("zircon", "accessory"),
            "formula.perovskite.3o": ("perovskite", "oxide"),
            "formula.carbonate.1cat": ("siderite", "carbonate"),
            "formula.carbonate.2cat": ("ankerite", "carbonate"),
            "formula.garnet.12o": ("almandine", "garnet"),
            "formula.garnet.12o.droop": ("andradite", "garnet"),
            "formula.garnet.12o.grew_mco4": ("schorlomite", "garnet"),
            "formula.garnet.12o.grew_mco4.droop": ("Ti-rich garnet", "garnet"),
            "formula.nepheline.32o": ("nepheline", "feldspathoid"),
            "formula.apatite.25oeq": ("fluorapatite", "phosphate"),
            "formula.titanite.2cat": ("titanite", "accessory"),
            "formula.mica.11oeq": ("phlogopite", "mica"),
            "formula.mica.22oeq": ("muscovite", "mica"),
            "formula.amphibole.23oeq": ("tremolite", "amphibole"),
            "formula.amphibole.li.free.li2020.pcr": ("magnesio-hornblende", "amphibole"),
            "formula.amphibole.li.bearing.li2020.pcr": ("arfvedsonite", "amphibole"),
            "formula.biotite.li2020.pcr": ("phlogopite", "mica"),
            "formula.monazite.4o": ("monazite-(Ce)", "phosphate"),
            "formula.monazite.1p": ("monazite-(Ce)", "phosphate"),
            "formula.xenotime.1p": ("xenotime-(Y)", "phosphate"),
            "formula.pyrite.1s": ("pyrite", "sulfide"),
            "formula.chalcopyrite.1s": ("chalcopyrite", "sulfide"),
            "formula.galena.1s": ("galena", "sulfide"),
            "formula.xenotime.4o": ("xenotime-(Y)", "phosphate"),
            "formula.baddeleyite.2o": ("baddeleyite", "oxide"),
            "formula.barite.4o": ("barite", "sulfate"),
            "formula.analcime.6o": ("analcime", "zeolite"),
            "formula.epidote.12_5oeq": ("clinozoisite", "epidote"),
            "formula.sphalerite.1s": ("sphalerite", "sulfide"),
            "formula.melilite.7o": ("melilite", "melilite"),
        }
        self.assertEqual(set(cases), set(self.methods))
        self.assertEqual(set(MODEL_DOMAINS), {(m["method_id"], m["version"]) for m in self.methods.values()})
        for method, (phase, group) in cases.items():
            with self.subTest(method=method):
                self.check(method, phase, group)
                unrelated = "quartz"
                self.check(method, unrelated, reason="reference_phase_model_mismatch")
        future = {**OLIVINE, "version": "99.0.0"}
        self.assertEqual(reference_phase_evidence(ref("olivine"), future)[1], "reference_phase_model_unreviewed")

    def test_group_scope_and_specialist_domains_are_not_interchangeable(self):
        mismatch = "reference_phase_model_mismatch"
        unknown = "reference_phase_unverified"
        cases = [
            ("formula.carbonate.1cat", "dolomite", mismatch),
            ("formula.carbonate.2cat", "calcite", mismatch),
            ("formula.carbonate.2cat", "carbonate", unknown),
            ("formula.carbonate.1cat", "bastnasite-(Ce)", mismatch),
            ("formula.carbonate.1cat", "strontianite", mismatch),
            ("formula.monazite.4o", "xenotime-(Y)", mismatch),
            ("formula.xenotime.4o", "monazite-(Ce)", mismatch),
            ("formula.apatite.25oeq", "monazite-(Ce)", mismatch),
            ("formula.apatite.25oeq", "phosphate", unknown),
            ("formula.epidote.12_5oeq", "allanite-(Ce)", mismatch),
            ("formula.garnet.12o", "katoite", mismatch),
            ("formula.garnet.12o.droop", "hydrogrossular", mismatch),
            ("formula.garnet.12o.grew_mco4", "garnet", mismatch),
            ("formula.garnet.12o.grew_mco4", "andradite", mismatch),
            ("formula.biotite.li2020.pcr", "muscovite", mismatch),
            ("formula.biotite.li2020.pcr", "mica", mismatch),
            ("formula.biotite.li2020.pcr", "tetraferriphlogopite", mismatch),
            ("formula.mica.11oeq", "lepidolite", mismatch),
            ("formula.amphibole.23oeq", "diopside", mismatch),
            ("formula.pyroxene.6o", "spodumene", mismatch),
            ("formula.ilmenite.3o", "ulvospinel", mismatch),
            ("formula.spinel.4o", "ilmenite", mismatch),
            ("formula.perovskite.3o", "loparite-(Ce)", mismatch),
            ("formula.zircon.4o", "baddeleyite", mismatch),
            ("formula.nepheline.32o", "kalsilite", mismatch),
            ("formula.analcime.6o", "natrolite", mismatch),
            ("formula.barite.4o", "celestine", mismatch),
            ("formula.sphalerite.1s", "wurtzite", mismatch),
            ("formula.sphalerite.1s", "pyrite", mismatch),
            ("formula.melilite.7o", "monticellite", mismatch),
            ("formula.melilite.7o", "garnet", mismatch),
        ]
        for method, phase, reason in cases:
            with self.subTest(method=method, phase=phase):
                self.check(method, phase, reason=reason)

    def test_exact_source_aliases_and_explicit_groups_without_species_claim(self):
        for model, phase, original, group in [
                ("formula.mica.11oeq", "phlogopite", "phlogopite grains", "mica"),
                ("formula.mica.22oeq", "phlogopite", "Флогопит", "mica"),
                ("formula.pyroxene.6o", "clinopyroxene", "Cpx", "pyroxene"),
                ("formula.garnet.12o", "garnet", "Grt", "garnet"),
                ("formula.apatite.25oeq", "apatite", "Ap", "phosphate"),
                ("formula.feldspar.8o", "k-feldspar", "K-feldspar", "feldspar"),
                ("formula.amphibole.23oeq", "edenitric hornblende", "edenitric hornblende", "amphibole"),
                ("formula.mica.11oeq", "mica", "Late mica", "mica"),
                ("formula.amphibole.23oeq", "k-richterite", "krt", "amphibole"),
                ("formula.mica.11oeq", "tetraferriphlogopite", "Тетраферрифлогопит", "mica"),
                ("formula.feldspar.8o", "celsian", "цельзиан", "feldspar"),
                ("formula.melilite.7o", "akermanite", "åkermanite", "melilite"),
                ("formula.melilite.7o", "gehlenite", "геленит", "melilite"),
                ("formula.melilite.7o", "melilite", "Mel", "melilite")]:
            with self.subTest(phase=phase):
                self.check(model, phase, group, original=original)
        self.check("formula.mica.11oeq", "phlogopite", original="biotite")
        self.check("formula.mica.11oeq", "phlogopite", original="mica")
        self.check("formula.feldspar.8o", "albite", original="plagioclase")

    def test_conflicts_unknown_mixed_and_unresolved_source_status_fail_closed(self):
        model = "formula.mica.11oeq"
        for phase in ("mica + chlorite", "unknown", "possible phlogopite", "phlogopite?", None):
            self.check(model, phase, "mica", "reference_phase_unverified")
        self.check(model, "phlogopite", "mica", "reference_phase_unverified", original="phlogopite/biotite")
        self.check(model, "phlogopite", "mica", "reference_phase_unverified", status="ambiguous")
        self.check(model, "phlogopite", "mica", "reference_phase_unverified", status="unresolved")
        self.check(model, "phlogopite", "garnet", "reference_phase_metadata_conflict")
        self.check(model, "phlogopite", "mica", "reference_phase_metadata_conflict", original="annite")
        self.check(model, "phlogopite", "mica", "reference_phase_metadata_conflict", original="olivine")
        self.check("formula.pyroxene.6o", "diopside", "pyroxene", "reference_phase_metadata_conflict", original="aegirine")
        self.check("formula.carbonate.2cat", "dolomite", "carbonate", "reference_phase_metadata_conflict", original="ankerite")
        self.check("formula.apatite.25oeq", "apatite", "carbonate", "reference_phase_metadata_conflict")
        self.check("formula.mica.11oeq", "phlogopite", "mica", original="phlogopite", status="confirmed")


class ProjectPhaseGuardTests(unittest.TestCase):
    def setUp(self):
        self.root = TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.folder = Path(self.root.name)

    def source(self, name, reported="olivine"):
        source = self.folder / (name + ".csv")
        source.write_text("Analysis,Mineral,SiO2 (wt.%),Al2O3 (wt.%),MgO (wt.%),CaO (wt.%),Na2O (wt.%),K2O (wt.%),FeO (wt.%)\n"
                          f"A1,{reported},40,0,50,0,0,0,10\n", encoding="utf-8")
        return source

    def run_for(self, source, recipe):
        database = source.with_suffix(".sqlite")
        apply_import_plan(database, source, recipe)
        row, = list_project_analyses(database)["analyses"]
        ids = [m["measurement_id"] for m in row["measurement_list"]]
        reviewed = review_formula(database, OLIVINE["method_id"], row["analysis_id"], ids)
        run = run_formula(database, OLIVINE["method_id"], row["analysis_id"], ids,
                          reviewed["input_fingerprint"], reviewed["method_definition_fingerprint"])
        return database, run

    def confirm(self, source, recipe, label):
        return apply_semantic_decision(source, recipe, {
            "role": "mineral", "value": label, "block_id": recipe["sections"][0]["block_id"],
            "range": {"start_row": 2, "end_row": 2, "start_column": 0, "end_column": 8},
        })

    def test_model_selection_or_source_label_does_not_confirm_identity(self):
        source = self.source("plain")
        database, run = self.run_for(source, suggest_import_recipe(source)["recipe"])
        with closing(open_project(database)) as conn:
            self.assertEqual(project_phase_evidence(conn, run, OLIVINE), (None, "project_phase_unconfirmed"))

    def test_real_range_assignment_and_conflicting_or_wrong_phase(self):
        cases = [("confirmed", "olivine", "оливин", None),
                 ("different", "garnet", "garnet", "project_phase_model_mismatch"),
                 ("conflict", "garnet", "olivine", "project_phase_metadata_conflict"),
                 ("mixed", "", "olivine + garnet", "project_phase_unconfirmed")]
        for name, reported, assigned, expected in cases:
            with self.subTest(name=name):
                source = self.source(name, reported)
                recipe = self.confirm(source, suggest_import_recipe(source)["recipe"], assigned)
                database, run = self.run_for(source, recipe)
                with closing(open_project(database)) as conn:
                    evidence, reason = project_phase_evidence(conn, run, OLIVINE)
                    self.assertEqual(reason, expected)
                    if reason is None:
                        self.assertEqual(evidence["kind"], "user_assigned_phase")
                        self.assertEqual(evidence["assignment"]["value"], assigned)
                        self.assertEqual(evidence["phase_family"], "olivine")
                        self.assertEqual(evidence["reported_mineral"]["value"], reported)
                    else:
                        self.assertIsNone(evidence)

    def test_actual_mineral_acceptance_is_revalidated_not_inferred(self):
        source = self.source("accepted")
        store = ImportWorkspaceStore()
        state = store.command("create", {"sources": [{"staged_path": str(source)}]})
        def decide(current, **decision):
            session = current["session"]
            return store.command("apply_decision", {"workspace_id": session["workspace_id"],
                "expected_revision": session["draft_revision"], "source_id": session["active_source_id"],
                "decision": decision})
        state = decide(state, kind="verify_minerals")
        record, = state["active"]["plan"]["planned_records"]
        verification = record["mineral_verification"]
        self.assertEqual(verification["status"], "consistent")
        state = decide(state, kind="accept_mineral", preview_id=record["preview_id"],
                       input_fingerprint=verification["input_fingerprint"])
        database, run = self.run_for(source, state["active"]["recipe"])
        with closing(open_project(database)) as conn:
            evidence, reason = project_phase_evidence(conn, run, OLIVINE)
            self.assertIsNone(reason)
            self.assertEqual(evidence["kind"], "user_accepted_phase")
            self.assertEqual(evidence["acceptance"]["target"], "olivine")
            # Deliberately stale acceptance in a disposable fixture, never a user project.
            stored = json.loads(conn.execute("SELECT mineral_verification_json FROM analysis_import_semantics").fetchone()[0])
            stored["accepted"]["input_fingerprint"] = "0"*64
            conn.execute("UPDATE analysis_import_semantics SET mineral_verification_json = ?", (json.dumps(stored),))
            self.assertEqual(project_phase_evidence(conn, run, OLIVINE), (None, "project_phase_unconfirmed"))

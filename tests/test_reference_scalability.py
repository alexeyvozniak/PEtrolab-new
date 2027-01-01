"""Small deterministic regressions for large-pack optimizations; all rows synthetic."""
import sqlite3
from contextlib import closing
import unittest
from unittest.mock import patch
from petrolab.reference_library import ReferenceLibrary, DICTIONARY_VERSION, _record
from test_reference_library import row, axes
import test_reference_library
import test_reference_bundle

class ScaleTests(unittest.TestCase):
    setUp = test_reference_library.ReferenceTests.setUp
    call = test_reference_library.ReferenceTests.call
    ok = test_reference_library.ReferenceTests.ok
    stage = test_reference_library.ReferenceTests.stage
    install = test_reference_library.ReferenceTests.install

    def test_exact_reinstall_shortcut_and_no_quiet_trust(self):
        staged, selector = self.install([row()], raw=b"original")
        path = ReferenceLibrary()._filename(selector)
        before = path.read_bytes()
        with patch("petrolab.reference_library._record", side_effect=AssertionError("revalidation should be skipped only for identical verified input")):
            self.assertFalse(self.ok("reference.install", path=str(staged))["installed"])
        raw = staged / "raw" / "data.tsv"
        raw.write_bytes(b"tampered")
        self.assertIn("error", self.call("reference.install", path=str(staged)))
        raw.write_bytes(b"original")
        ndjson = staged / "analyses.ndjson"
        data = ndjson.read_bytes()
        ndjson.write_bytes(data+b" ")
        self.assertIn("error", self.call("reference.install", path=str(staged)))
        ndjson.write_bytes(data)
        # A dictionary tag revision is not a source revision. It must rebuild
        # and verify the rendering rather than take the same-tag shortcut.
        original = self.ok("reference.list")["datasets"][0]
        old_mtime = path.stat().st_mtime_ns
        with patch("petrolab.reference_library.DICTIONARY_VERSION", DICTIONARY_VERSION+"-different"):
            with patch("petrolab.reference_library._record", wraps=_record) as rebuilt:
                self.assertEqual(self.ok("reference.install", path=str(staged)),
                                 {"dataset": original, "installed": False})
                self.assertEqual(rebuilt.call_count, 1)
            def differing_rendering(obj):
                result = _record(obj)
                result["measurements"][0]["value"] = 4.25
                return result
            with patch("petrolab.reference_library._record", side_effect=differing_rendering):
                reply = self.call("reference.install", path=str(staged))
                self.assertEqual(reply["error"]["code"], "REFERENCE_VERSION_CONFLICT")
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(path.stat().st_mtime_ns, old_mtime)

    def test_verified_caches_page_exact_and_tamper_detected(self):
        records = [row(i, phase="garnet" if i%2 else "phlogopite") for i in range(1,21)]
        staged, selector = self.install(records)
        path = ReferenceLibrary()._filename(selector)
        with closing(sqlite3.connect(path)) as db, db:
            indexes = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        self.assertIn("scope_order_filter", indexes)
        self.assertIn("phase_standalone_filter", indexes)
        payload=dict(datasets=[selector], filters={"phase":"garnet"}, axes=axes("SiO2","FeOt"), limit=3)
        first=self.ok("reference.query", **payload, offset=0)
        self.assertEqual((first["total"],first["plottable_total"]),(10,10))
        with patch.object(ReferenceLibrary, "_counts", side_effect=AssertionError("exact count was cached")):
            next_page=self.ok("reference.query", **payload, offset=3)
        self.assertEqual([x["source_record_id"] for x in first["rows"]+next_page["rows"]], ["1","3","5","7","9","11"])
        coverage=self.ok("reference.coverage", datasets=[selector])
        with patch("petrolab.reference_coverage._records_and_slots", side_effect=AssertionError("exact inventory was cached")):
            self.assertEqual(self.ok("reference.coverage", datasets=[selector]),coverage)
        self.assertEqual(self.ok("reference.coverage", datasets=[selector],filters={"phase":"garnet"})["totals"]["records"],10)
        sidecar=path.with_name(path.name+"-wal")
        sidecar.write_bytes(b"unexpected mutable sidecar")
        self.assertIn("error", self.call("reference.query", **payload))
        sidecar.unlink()
        self.assertEqual(self.ok("reference.query", **payload),first)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE reference_measurement SET value=123 WHERE field='MgO'")
        self.assertEqual(self.call("reference.query", **payload)["error"]["code"], "REFERENCE_DATASET_INVALID")
        self.assertEqual(self.call("reference.coverage", datasets=[selector])["error"]["code"],"REFERENCE_DATASET_INVALID")
        self.assertIn("error", self.call("reference.install", path=str(staged)))
        self.assertEqual(self.ok("reference.list")["datasets"],[])

    def test_inventory_cache_follows_version_and_unavailable(self):
        _,sel1=self.install([row(1)])
        old=self.ok("reference.coverage")
        self.assertEqual(old["totals"]["records"],1)
        _,sel2=self.install([row(2)],dataset_id="other")
        new=self.ok("reference.coverage")
        self.assertEqual(new["totals"]["records"],2)
        file=ReferenceLibrary()._filename(sel2)
        with closing(sqlite3.connect(file)) as db, db:
            db.execute("UPDATE reference_measurement SET value=123 WHERE field='MgO'")
        after=self.ok("reference.coverage")
        self.assertEqual(after["totals"]["records"],1)
        self.assertIn("unavailable_installed_datasets",after["warnings"])
        self.assertNotEqual(after,old)

class ScaleBundleTests(unittest.TestCase):
    setUp = test_reference_bundle.BundleTests.setUp
    call = test_reference_bundle.BundleTests.call
    ok = test_reference_bundle.BundleTests.ok
    files = test_reference_bundle.BundleTests.files
    zip = test_reference_bundle.BundleTests.zip

    def test_verified_bundle_no_rebuild(self):
        source=self.zip(self.files(("one","1",[row(1)]),("two","1",[row(2)])))
        before=self.ok("reference.install_bundle", path=str(source))
        self.ok("reference.install_bundle", path=str(source),preview_sha256=before["preview_sha256"])
        with patch("petrolab.reference_library._record",side_effect=AssertionError("same fully verified pack rebuilt")):
            again=self.ok("reference.install_bundle",path=str(source))
            self.assertEqual(again["already_installed_count"],2)
            self.assertEqual(self.ok("reference.install_bundle",path=str(source),preview_sha256=again["preview_sha256"])["installed_count"],0)

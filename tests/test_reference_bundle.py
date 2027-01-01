"""Atomic bundle installation via actual NDJSON entry point."""
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from petrolab.ndjson_service import serve
from petrolab.reference_library import ReferenceLibrary
from test_reference_library import row


def checksums(files):
    return "".join(f"{sha256(data).hexdigest()}  {name}\n" for name,data in sorted(files.items())).encode()


class BundleTests(unittest.TestCase):
    def setUp(self):
        stack=tempfile.TemporaryDirectory()
        self.addCleanup(stack.cleanup)
        self.root=Path(stack.name)
        self.library=self.root/"library"
        env=patch.dict(os.environ,{"PETROLAB_REFERENCE_LIBRARY_DIR":str(self.library)})
        self.addCleanup(env.stop)
        env.start()

    def call(self, operation, **payload):
        request={"protocol_version":"1.0","request_id":str(uuid4()),"command":operation,"payload":payload}
        out=io.StringIO()
        serve(io.StringIO(json.dumps(request)+"\n"),out)
        return json.loads(out.getvalue())

    def ok(self, operation, **payload):
        response=self.call(operation,**payload)
        self.assertIn("result",response,response)
        return response["result"]

    def files(self,*packs):
        result={"README_RU.md":b"Fixture docs; not executable", "INDEX.tsv":b"fixture index"}
        for dataset_id, version, records in packs:
            data="".join(json.dumps(r,ensure_ascii=False)+"\n" for r in records).encode()
            manifest={"schema_version":1,"dataset_id":dataset_id,"version":version,"title":"Fixture",
                      "source_url":"https://example.com/data","license":"CC-BY-4.0",
                      "license_url":"https://creativecommons.org/licenses/by/4.0/",
                      "citation":"Fixture citation","data_sha256":sha256(data).hexdigest(),"redistributable":True}
            prefix=f"datasets/{dataset_id}/"
            result[prefix+"manifest.json"]=json.dumps(manifest).encode()
            result[prefix+"analyses.ndjson"]=data
        result["CHECKSUMS.sha256"]=checksums(result)
        return result

    def zip(self, files, extra=()):
        target=self.root/(str(uuid4())+".zip")
        with ZipFile(target,"w",compression=ZIP_DEFLATED) as z:
            for name,data in files.items():
                z.writestr(name,data)
            for name,data in extra:
                z.writestr(name,data)
        return target

    def folder(self, files):
        target=self.root/str(uuid4())
        target.mkdir()
        for name,data in files.items():
            dest=target/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(data)
        return target

    def test_zip_folder_same_preview_install_once_mixed_flat_and_bundle(self):
        files=self.files(("one","1",[row(1)]),("two","1",[row(2)]))
        archive=self.zip(files)
        folder=self.folder(files)
        digest=sha256(archive.read_bytes()).hexdigest()
        dry=self.ok("reference.install_bundle",path=str(archive))
        self.assertEqual(dry,self.ok("reference.install_bundle",path=str(folder)))
        self.assertEqual((dry["new_count"],dry["analysis_count"],dry["conflict_count"]),(2,2,0))
        self.assertFalse(dry["installed"])
        self.assertFalse(self.library.exists())
        # A standalone existing version invalidates the first preview.
        self.ok("reference.install",path=str(folder/"datasets"/"one"))
        stale=self.call("reference.install_bundle",path=str(archive),preview_sha256=dry["preview_sha256"])
        self.assertEqual(stale["error"]["code"],"REFERENCE_BUNDLE_PREVIEW_CHANGED")
        preview=stale["error"]["details"]["preview"]
        self.assertEqual((preview["new_count"],preview["already_installed_count"]),(1,1))
        done=self.ok("reference.install_bundle",path=str(archive),preview_sha256=preview["preview_sha256"])
        self.assertEqual(done["installed_count"],1)
        self.assertEqual(len(list(self.library.glob("bundle-*"))),1)
        datasets=self.ok("reference.list")["datasets"]
        self.assertEqual([x["dataset_id"] for x in datasets],["one","two"])
        ref=self.ok("reference.query",datasets=[{"dataset_id":"two","version":"1"}])
        self.assertEqual(ref["rows"][0]["source_record_id"],"2")
        self.assertFalse(self.ok("reference.install",path=str(folder/"datasets"/"two"))["installed"])
        again=self.ok("reference.install_bundle",path=str(folder))
        self.assertEqual((again["new_count"],again["already_installed_count"]),(0,2))
        self.assertEqual(self.ok("reference.install_bundle",path=str(archive),preview_sha256=again["preview_sha256"])["installed_count"],0)
        self.assertEqual(sha256(archive.read_bytes()).hexdigest(),digest)

    def test_old_dictionary_tagged_bundle_exact_noop_and_modified_rendering_conflict(self):
        from petrolab.reference_library import DICTIONARY_VERSION, _record
        archive_old=self.zip(self.files(("old","1",[row(1)])))
        with patch("petrolab.reference_library.DICTIONARY_VERSION","2026.09.3"):
            preview=self.ok("reference.install_bundle",path=str(archive_old))
            self.ok("reference.install_bundle",path=str(archive_old),preview_sha256=preview["preview_sha256"])
        library=ReferenceLibrary();selector={"dataset_id":"old","version":"1"}
        installed=library._filename(selector);before=installed.read_bytes()
        original=self.ok("reference.list")["datasets"][0]
        self.assertEqual(original["dictionary_version"],"2026.09.3")
        archive_new=self.zip(self.files(("old","1",[row(1)]),("new","1",[row(2)])))
        preview=self.ok("reference.install_bundle",path=str(archive_new))
        self.assertTrue(preview["can_install"])
        self.assertEqual((preview["already_installed_count"],preview["new_count"],preview["conflict_count"]),(1,1,0))
        self.assertEqual(preview["datasets"][0]["dataset_id"],"new")
        preserved=next(item for item in preview["datasets"] if item["dataset_id"]=="old")
        self.assertEqual({k:v for k,v in preserved.items() if k not in {"status","reason","exportable"}},original)
        self.assertEqual(installed.read_bytes(),before)
        single=self.folder(self.files(("old","1",[row(1)])))
        self.assertEqual(self.ok("reference.install",path=str(single/"datasets"/"old")),{"dataset":original,"installed":False})
        def rerender(obj):
            value=_record(obj)
            if value["source_record_id"]=="1":value["measurements"][0]["value"]=4.25
            return value
        with patch("petrolab.reference_library._record",side_effect=rerender):
            conflict=self.ok("reference.install_bundle",path=str(archive_new))
            self.assertEqual(conflict["conflict_count"],1)
            denied=self.call("reference.install_bundle",path=str(archive_new),preview_sha256=conflict["preview_sha256"])
            self.assertEqual(denied["error"]["code"],"REFERENCE_BUNDLE_CONFLICT")
        self.assertEqual(installed.read_bytes(),before); self.assertEqual(len(self.ok("reference.list")["datasets"]),1)
        done=self.ok("reference.install_bundle",path=str(archive_new),preview_sha256=preview["preview_sha256"])
        self.assertEqual(done["installed_count"],1)
        all_datasets=self.ok("reference.list")["datasets"]
        self.assertEqual(next(x for x in all_datasets if x["dataset_id"]=="new")["dictionary_version"],DICTIONARY_VERSION)
        self.assertEqual(next(x for x in all_datasets if x["dataset_id"]=="old"),original)
        self.assertEqual(installed.read_bytes(),before)
        again=self.ok("reference.install_bundle",path=str(archive_new));self.assertEqual((again["already_installed_count"],again["new_count"]),(2,0))
        self.assertEqual(self.ok("reference.install_bundle",path=str(archive_new),preview_sha256=again["preview_sha256"])["installed_count"],0)
        self.assertEqual(installed.read_bytes(),before)

    def test_conflicting_version_and_duplicate_content_block_all(self):
        installed=self.folder(self.files(("one","1",[row(1)])))
        self.ok("reference.install",path=str(installed/"datasets"/"one"))
        for files in (
            self.files(("one","1",[row(2)]),("two","1",[row(3)])),
            self.files(("different-id","1",[row(1)]),("two","1",[row(3)])),
        ):
            path=self.zip(files)
            preview=self.ok("reference.install_bundle",path=str(path))
            self.assertEqual(preview["conflict_count"],1)
            self.assertFalse(preview["can_install"])
            rejected=self.call("reference.install_bundle",path=str(path),preview_sha256=preview["preview_sha256"])
            self.assertEqual(rejected["error"]["code"],"REFERENCE_BUNDLE_CONFLICT")
            self.assertEqual(len(self.ok("reference.list")["datasets"]),1)
            self.assertFalse(list(self.library.glob("bundle-*")))

    def test_reject_unsafe_zip_and_directory_without_any_install(self):
        base=self.files(("one","1",[row()]))
        symlink=ZipInfo("datasets/one/raw/bad")
        symlink.create_system=3
        symlink.external_attr=(stat.S_IFLNK|0o777)<<16
        attacks=[
            self.zip(base,[(name,b"bad")]) for name in
            ("../escaped","/tmp/absolute-file","datasets/one/raw/../bad","datasets/one/raw/..\\bad",
             "datasets/one/raw/CON","README_ru.md","data.txt")
        ]
        attacks.append(self.zip(base,[(symlink,b"target")]))
        checksum_bad={**base,"datasets/one/analyses.ndjson":b"changed"}
        attacks.append(self.zip(checksum_bad))
        invalid=row()
        invalid["measurements"][0]["value"]=123  # Not the original number.
        attacks.append(self.zip(self.files(("one","1",[row()]),("two","1",[invalid]))))
        folder=self.folder(base)
        try:
            (folder/"datasets"/"one"/"link").symlink_to(self.root)
        except (OSError,NotImplementedError):
            pass
        else:
            attacks.append(folder)
        for attack in attacks:
            rejected=self.call("reference.install_bundle",path=str(attack))
            self.assertEqual(rejected["error"]["code"],"REFERENCE_BUNDLE_INVALID",rejected)
            self.assertFalse(self.library.exists(),attack)
        with patch("petrolab.reference_bundle.MAX_TOTAL_BYTES",10):
            rejected=self.call("reference.install_bundle",path=str(self.zip(base)))
            self.assertEqual(rejected["error"]["code"],"REFERENCE_BUNDLE_INVALID")

    def test_only_atomic_publication_and_lock_contention(self):
        path=self.zip(self.files(("one","1",[row(1)]),("two","1",[row(2)])))
        preview=self.ok("reference.install_bundle",path=str(path))
        with patch("petrolab.reference_bundle.os.rename",side_effect=OSError("publication failure")):
            failed=self.call("reference.install_bundle",path=str(path),preview_sha256=preview["preview_sha256"])
        self.assertEqual(failed["error"]["code"],"REFERENCE_BUNDLE_INSTALL_FAILED")
        self.assertEqual(self.ok("reference.list")["datasets"],[])
        self.assertFalse(list(self.library.glob(".reference-bundle-*")))
        with ReferenceLibrary()._locked():
            locked=self.call("reference.install_bundle",path=str(path),preview_sha256=preview["preview_sha256"])
        self.assertEqual(locked["error"]["code"],"REFERENCE_INSTALL_BUSY")
        self.assertEqual(self.ok("reference.install_bundle",path=str(path),preview_sha256=preview["preview_sha256"])["installed_count"],2)
        self.assertEqual(len(self.ok("reference.list")["datasets"]),2)

    def test_exact_facet_coverage_filter_alternatives_and_explicit_version(self):
        garnet=row(2,phase="garnet",phase_original="Grt",phase_group="garnet")
        aggregate=row(3,observation_kind="aggregate",phase="phlogopite")
        path=self.zip(self.files(("one","1",[row(),garnet,aggregate]),("two","1",[row(4,phase="garnet",phase_original="Grt")])))
        preview=self.ok("reference.install_bundle",path=str(path))
        self.ok("reference.install_bundle",path=str(path),preview_sha256=preview["preview_sha256"])
        q=self.ok("reference.facets",filters={"domain":"mineral","observation_kind":"measured","phase":"phlogopite"},
                  axes=[{"field":"SiO2","unit":"wt.%"},{"field":"FeOt","unit":"wt.%"}])
        self.assertEqual([(i["dataset_id"],i["total"],i["plottable_total"]) for i in q["datasets"]],
                         [("one",1,1),("two",0,0)])
        self.assertEqual(q["facets"]["phase"],[{"value":"garnet","count":2},{"value":"phlogopite","count":1}])
        self.assertEqual(q["facets"]["observation_kind"],[{"value":"aggregate","count":1},{"value":"measured","count":1}])
        self.assertEqual(q["compatible_datasets"],[{"dataset_id":"one","version":"1"}])
        self.assertEqual(q["compatibility_basis"],"exact_raw_numeric_axes")
        # Exact Fe reporting: FeOt is not substituted for FeO.
        wrong=self.ok("reference.facets",filters={"phase":"phlogopite"},axes=[{"field":"FeO","unit":"wt.%"}])
        self.assertEqual(wrong["compatible_datasets"],[])
        new=self.folder(self.files(("one","2",[row(5)])))
        self.ok("reference.install",path=str(new/"datasets"/"one"))
        versions=self.ok("reference.facets",filters={"phase":"phlogopite"})
        self.assertEqual(versions["ambiguous_dataset_ids"],["one"])
        self.assertEqual(versions["compatible_datasets"],[])
        self.assertEqual(versions["compatibility_basis"],"filters_only")
        explicit=self.ok("reference.facets",datasets=[{"dataset_id":"one","version":"2"}],filters={"phase":"phlogopite"})
        self.assertEqual(explicit["compatible_datasets"],[{"dataset_id":"one","version":"2"}])

    def test_checksum_verified_coverage_documents_are_metadata_not_analyses(self):
        files=self.files(("one","1",[row()]))
        files.pop("CHECKSUMS.sha256")
        files["COVERAGE.json"]=b'{"records":1000000000,"example":"manifest-unrelated summary"}'
        files["COVERAGE.tsv"]=b"phase\tcount\nexample\t1000000000\n"
        files["CHECKSUMS.sha256"]=checksums(files)
        archive=self.zip(files)
        preview=self.ok("reference.install_bundle",path=str(archive))
        self.assertEqual(preview["analysis_count"],1)
        self.assertEqual(self.ok("reference.install_bundle",path=str(archive),preview_sha256=preview["preview_sha256"])["installed_count"],1)
        self.assertEqual(self.ok("reference.list")["datasets"][0]["analysis_count"],1)
        modified={**files,"COVERAGE.tsv":b"changed"}
        self.assertEqual(self.call("reference.install_bundle",path=str(self.zip(modified)))["error"]["code"],
                         "REFERENCE_BUNDLE_INVALID")

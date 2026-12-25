
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4
from openpyxl import load_workbook

root = Path("build/main-a3982cb").resolve()
exe = Path(os.environ.get("PETROLAB_QA_SERVICE", root / "image/PFiles/PetroLab/binaries/petrolab-service.exe")).resolve()
class Service:
    def __init__(self):
        self.p = subprocess.Popen([exe],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding="utf-8")
    def close(self):
        self.p.stdin.close()
        assert self.p.wait(timeout=30)==0
        self.p.stdout.close()
    def call(self, cmd, error=None, **args):
        env={"protocol_version":"1.0","request_id":str(uuid4()),"command":cmd,
             "payload":{"project_database_path":str(db),**args}}
        self.p.stdin.write(json.dumps(env)+"\n")
        self.p.stdin.flush()
        out=json.loads(self.p.stdout.readline())
        assert out["request_id"]==env["request_id"]
        if error:
            assert out["error"]["code"]==error,out
            return out["error"]
        assert "result" in out,out
        return out["result"]




run=root/"cohort"
run.mkdir()
db=run/"project.sqlite"
s = Service()
sources = {}
header = "Analysis,Mineral,SiO2 [wt.%],MgO [wt.%],DOI,Publication title,Publication authors\n"
for name, data in {
    "primary.csv": [(f"P{i:02}", "apatite", 30+i/10, 4+i/100, "10.1234/qa-north", "QA North", "Reviewer")
                    for i in range(1, 35)] + [("N35", "olivine", 40, 50, "10.1234/qa-north", "QA North", "Reviewer")],
    "neighbor.csv": [("P01", "apatite", 34, 5, "10.1234/qa-south", "QA South", "Reviewer")],
}.items():
    path = run / name
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(header)
        csv.writer(handle).writerows(data)
    sources[path] = path.read_bytes()
    classified = s.call("import.clean_table.classify", source_path=str(path))
    assert classified["mode"] == "clean_table_fast", classified
    s.call("import.plan.apply", source_path=str(path), recipe=classified["recipe"])
original = s.call("project.analyses.list")["analyses"]
criteria = {"mineral": "apatite", "source": "https://doi.org/10.1234/qa-north"}
pages = [s.call("analysis.query", **criteria, offset=offset, limit=10) for offset in range(0, 40, 10)]
assert [len(page["analyses"]) for page in pages] == [10,10,10,4]
assert [page["has_more"] for page in pages] == [True,True,True,False]
assert all(page["total"] == 34 for page in pages)
hits = [row for page in pages for row in page["analyses"]]
ids = [row["analysis_id"] for row in hits]
assert [row["identity"] for row in hits] == [f"P{i:02}" for i in range(1,35)]
assert s.call("analysis.query.ids", **criteria)["analysis_ids"] == ids
hit = hits[0]
doi = next(item for item in hit["publication_metadata"] if item["field"] == "DOI")
assert doi == {"field": "DOI", "value": "10.1234/qa-north", "source_cell": "E2", "url": criteria["source"]}, doi
full_source = s.call("analysis.query", source_id=hit["source_id"], limit=50)
assert full_source["total"] == 35 and full_source["analyses"][-1]["identity"] == "N35"
outside = {row["analysis_id"] for row in original} - set(ids)
assert len(outside) == 2

visible_group = s.call("work_group.create", name="First page", analysis_ids=ids[:10], created_by="QA")
result_group = s.call("work_group.create", name="All four pages", analysis_ids=ids, created_by="QA")
operation = s.call("generation.assign", analysis_ids=result_group["analysis_ids"], new_name="QA rim", actor="QA")
assert [entry["entity_id"] for entry in operation["scope"]] == ids
s.close()

s = Service()
groups = {record["group"]["id"]: record["group"]["analysis_ids"] for record in s.call("work_group.list")["groups"]}
assert groups == {visible_group["id"]:ids[:10], result_group["id"]:ids}
projected = {row["analysis_id"]: row["generation"] for row in s.call("project.analyses.list")["analyses"]}
assert {identifier for identifier, generation in projected.items() if generation} == set(ids)
assert s.call("analysis.query", source="no matching publication")["total"] == 0
reverse = s.call("generation.undo", operation_id=operation["id"], actor="QA")
assert [entry["entity_id"] for entry in reverse["scope"]] == ids
assert s.call("operation_journal.open", operation_id=operation["id"])["state"] == "undone"
assert s.call("project.analyses.list")["analyses"] == original
assert {record["group"]["id"]: record["group"]["analysis_ids"] for record in s.call("work_group.list")["groups"]} == groups
s.close()
assert all(path.read_bytes() == initial for path, initial in sources.items())
report = {
    "artifact":json.loads(Path(os.environ["PETROLAB_QA_BUILD_INFO"]).read_text("utf-8-sig")),
    "criteria":criteria,"firstHitDoiEvidence":doi,"sourceId":hit["source_id"],"fullSourceCount":full_source["total"],
    "pages":[[row["analysis_id"] for row in page["analyses"]] for page in pages],
    "wholeQueryIds":ids,"outOfScopeIds":sorted(outside),"emptySearch":True,
    "workGroupsAfterRestart":groups,"generationOperationId":operation["id"],"generationUndoId":reverse["id"],
    "sourceSha256":{path.name:sha256(content).hexdigest() for path,content in sources.items()},
    "analysesAndSourcesUnchangedAfterUndo":True,
}
(run / "acceptance.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(run, {k:len(v) for k,v in groups.items()}, [len(page["analyses"]) for page in pages])



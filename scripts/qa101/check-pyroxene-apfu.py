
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




run=root/"check-pyroxene-apfu"
run.mkdir()
db=run/"project.sqlite"
from math import isclose
from openpyxl import Workbook
from petrolab.import_preview import semantic_fingerprint
from zipfile import ZipFile

source=run/"pyroxene.xlsx"
book=Workbook()
book.active.append(["Analysis",*[f"{field} (wt.%)" for field in ("SiO2","TiO2","Al2O3","Cr2O3","FeO","MgO","CaO","Na2O","K2O")]])
book.active.append(["E17-016 Opx",52.43,0.21,9.10,0.65,6.73,30.39,1.19,0.06,0])
book.active.append(["E16-085 Cpx",50,0.48,8.39,0.62,5.78,19,14.79,0.20,0.02])
book.active.append(["Synthetic without formula",50,0,0,0,10,24,10,0,0])
book.save(source)
book.close()
original=source.read_bytes()
s=Service()
recipe=s.call("import.recipe.suggest",source_path=str(source))["recipe"]
recipe["ownership_mode"]="linked_external"
recipe["semantic_fingerprint"]=semantic_fingerprint(recipe)
s.call("import.plan.apply",source_path=str(source),recipe=recipe)
baseline=s.call("project.analyses.list")["analyses"]
by_label={row["identity"]["Analysis"]:row for row in baseline}
def calculate(label):
    row=by_label[label]
    params={"method_id":"formula.pyroxene.6o","analysis_id":row["analysis_id"],
            "measurement_ids":[m["measurement_id"] for m in row["measurement_list"]]}
    review=s.call("formula.review",**params)
    return s.call("formula.run",**params,**{key:review[key] for key in ("input_fingerprint","method_definition_fingerprint")})
opx=calculate("E17-016 Opx")
cpx=calculate("E16-085 Cpx")
also_opx=calculate("E17-016 Opx")
binding={"version":1,"method_id":opx["method_id"],"method_version":opx["method_version"],
         "method_definition_fingerprint":opx["method_definition_fingerprint"],"run_ids":[opx["id"],cpx["id"]]}
axes=[{"field":f"apfu.{el}","unit":"APFU","method":None,"measurement_set":None,"formula":binding} for el in ("Mg","Fe2+","Ca")]
panel={"id":str(uuid4()),"kind":"ternary","axes":axes}
query={"kind":"ternary","axes":axes}
projection=s.call("plot_data.query",**query)
assert [e["reason"] for e in projection["exclusions"]]==["formula_run_missing"]
assert projection["exclusions"][0]["analysis_id"]==by_label["Synthetic without formula"]["analysis_id"]
labels={point["label"]:point for point in projection["points"]}
references={"E17-016 Opx":[2.45,86.76,10.79],"E16-085 Cpx":[32.34,57.79,9.87]}
for label,record in [("E17-016 Opx",opx),("E16-085 Cpx",cpx)]:
    point=labels[label]
    wo,en,fs=references[label]
    assert isclose(point["u"],(fs+wo/2)/100,abs_tol=0.002)
    assert isclose(point["v"],wo/100,abs_tol=0.002)
    assert all(isclose(record["result_manifest"]["end_member_mol_percent"][k],v,abs_tol=.12)
               for k,v in zip(("Wo","En","Fs"),(wo,en,fs),strict=True))
    assert {axis["run_id"] for axis in point["axis_inputs"]}=={record["id"]}
    assert all(axis["input_measurement_ids"]==record["input_measurement_ids"] and axis["oxygen_basis"]==6
               for axis in point["axis_inputs"])
    derived_ids={axis["derived_value_id"] for axis in point["axis_inputs"]}
    assert len(derived_ids)==3 and derived_ids <= {item["id"] for item in record["result_manifest"]["derived_values"]}
duplicate_axes=[{**a,"formula":{**binding,"run_ids":[*binding["run_ids"],also_opx["id"]]}} for a in axes]
s.call("plot_data.query",error="PLOT_FORMULA_AMBIGUOUS",kind="ternary",axes=duplicate_axes)
layout=s.call("plot_spec.save",name="Pyroxene ternary APFU",panels=[panel],colors={})
s.close()
s=Service()
assert s.call("plot_spec.open",id=layout["id"])==layout
assert s.call("plot_data.query",**query)==projection
svg='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 300"><g id="panel-a"><path d="M25 260 L275 260 L150 40 Z" fill="none" stroke="#333"/>'
for point in projection["points"]:
    svg+=f'<circle cx="{25+250*point["u"]}" cy="{260-220*point["v"]}" r="4" fill="#436451"/>'
svg+='</g></svg>'
capture={"name":"Pyroxene ternary APFU","format":"svg","width_mm":90,"dpi":600,"include_csv":True,
         "svg":svg,"analysis_ids":None,"hidden_analysis_ids":[],"hidden_source_ids":[],"layers":[],"colors":{},
         "panels":[{**panel,"projection_sha256":projection["projection_sha256"]}]}
item=s.call("publication.capture_plot",capture=capture,caption="AT-07 service verification")
publication={"name":"Pyroxene ternary APFU","items":[item]}
prepared=s.call("publication.prepare",**publication)
path=run/"pyroxene.zip"
s.call("publication.export",**publication,expected_fingerprint=prepared["fingerprint"],output_path=str(path))
with ZipFile(path) as archive:
    saved,=json.loads(archive.read("materials/01-plot_capture.json"))["panels"]
    assert saved["axes"]==axes and saved["points"]==projection["points"] and saved["exclusions"]==projection["exclusions"]
assert source.read_bytes()==original
mg=next(m for m in by_label["E17-016 Opx"]["measurement_list"] if m["field"]=="MgO")
draft=s.call("edit_draft.save",measurement_id=mg["measurement_id"],new_value="30.10")
corrected=s.call("edit_draft.commit",draft_id=draft["id"],actor="QA",reason="Artificial correction in isolated verification workbook")
assert corrected["applied"] and Path(corrected["operation"]["parameters"]["backup_path"]).read_bytes()==original
assert load_workbook(source,read_only=True).active["G2"].value==30.10
stale=s.call("plot_data.query",**query)
assert [point["analysis_id"] for point in stale["points"]]==[cpx["analysis_id"]]
assert {e["analysis_id"]:e["reason"] for e in stale["exclusions"]}=={
    opx["analysis_id"]:"formula_run_stale",by_label["Synthetic without formula"]["analysis_id"]:"formula_run_missing"}
assert s.call("formula.run.open",run_id=opx["id"])["stale_reasons"]==["inputs_changed"]
s.call("publication.prepare",error="PUBLICATION_PLOT_CHANGED",**publication)
assert s.call("project.analyses.list")["analyses"]==baseline
s.close()
report={
    "artifact":json.loads(Path(os.environ["PETROLAB_QA_BUILD_INFO"]).read_text("utf-8-sig")),
    "publicationTable":"https://academic.oup.com/view-large/392420083",
    "publishedWoEnFs":references,"included":labels,"missingFormula":projection["exclusions"][0],
    "ambiguousRunsRejected":"PLOT_FORMULA_AMBIGUOUS","restoredLayoutId":layout["id"],"zipSha256":sha256(path.read_bytes()).hexdigest(),
    "originalWorkbookSha256":sha256(original).hexdigest(),
    "afterExplicitCorrection":{"excluded":stale["exclusions"],"remainingAnalysisId":cpx["analysis_id"],
        "stalePublicationRejected":"PUBLICATION_PLOT_CHANGED","backupMatchesOriginal":True,"importedMeasurementsPreserved":True},
}
(run/"acceptance.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
print(run, {k:(v["u"],v["v"]) for k,v in labels.items()})


print('Verified', sorted(report))

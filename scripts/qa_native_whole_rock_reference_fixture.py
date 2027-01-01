"""Generate *synthetic only* private project and reference bundles for native QA."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
def sha(data):
    return hashlib.sha256(data).hexdigest()

def point(number, domain, kind, mg, ca, *, region="QA Site A", method="XRF"):
    fields = [("MgO", "wt.%", mg, method), ("CaO", "wt.%", ca, method), ("SiO2", "wt.%", 41, method),
              ("La", "ppm", 2.3, "ICP-MS"), ("Ce", "ppm", 4.2, "ICP-MS"),
              ("Nd", "ppm", 1.1, "ICP-MS"), ("Lu", "ppm", 0.2, "ICP-MS")]
    measurements = [
        dict(field=field, unit=unit, value=value, raw_token=str(value), qualifier=None,
             source_cell=f"QA-{number}!{i+1}", source_header=f"{field} ({unit})",
             method=tech, value_kind="source_derived" if kind=="source_derived" else "measured")
        for i, (field, unit, value, tech) in enumerate(fields)
    ]
    return dict(source_record_id=number, source_locator=f"Wholly synthetic QA {number}",
                phase="whole-rock" if domain=="whole-rock" else "olivine",
                phase_original="whole-rock" if domain=="whole-rock" else "olivine",
                domain=domain, observation_kind=kind, rock="QA rock", region=region, sample=number,
                method=method, measurements=measurements)

def pack(dataset_id, version, rows):
    raw = ("\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True) for row in rows)+"\n").encode()
    manifest = dict(schema_version=1, dataset_id=dataset_id, version=version,
                    title=f"Synthetic native QA {dataset_id}", citation="Synthetic acceptance data; not a publication.",
                    source_url="https://example.test/native-fixture", license="CC0-1.0",
                    license_url="https://creativecommons.org/publicdomain/zero/1.0/", redistributable=True,
                    data_sha256=sha(raw))
    base=f"datasets/{dataset_id}/"
    return {base+"manifest.json":json.dumps(manifest,ensure_ascii=False,sort_keys=True).encode(),
            base+"analyses.ndjson":raw}

def bundle(path, packs):
    files={}
    for p in packs:
        assert not files.keys() & p.keys()
        files.update(p)
    files["CHECKSUMS.sha256"]="".join(f"{sha(data)}  {name}\n" for name,data in sorted(files.items())).encode()
    with zipfile.ZipFile(path,"w",zipfile.ZIP_DEFLATED) as z:
        for name,data in sorted(files.items()):
            info=zipfile.ZipInfo(name,date_time=(2027,1,1,0,0,0))
            info.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(info,data)
    return dict(path=str(path),sha256=sha(path.read_bytes()))

def create(directory):
    directory.mkdir()
    project=json.loads(subprocess.check_output([sys.executable,str(ROOT/"desktop/tests/rocks_reference_fixture.py"),
        str(directory/"project")],env={**os.environ,"PYTHONPATH":str(ROOT/"src"),"PYTHONUTF8":"1"},text=True,encoding="utf-8"))
    pack1=bundle(directory/"synthetic-reference-1.zip",[
        pack("native-qa-bulk","1",[
            point("bulk-A","whole-rock","measured",10,8),
            point("bulk-B","whole-rock","measured",4,25,region="QA Site B")]),
        pack("native-qa-derived","1",[point("derived-only","whole-rock","source_derived",99,99)]),
        pack("native-qa-mineral-first","1",[point("mineral-first","mineral","measured",36,5)]),
        pack("native-qa-mineral-second","1",[point("mineral-second","mineral","measured",33,7)]),
    ])
    pack2=bundle(directory/"synthetic-reference-2.zip",[pack("native-qa-bulk","2",[
        point("bulk-new-edition","whole-rock","measured",27,3,region="QA New edition")])])
    samples={r["sample_name"]:{"sample_id":r["sample_id"],"analysis_id":r["analysis_id"]} for r in project["analyses"]}
    assert set(samples)=={"S1","S2","S3","S4","Mineral"} and len(set(project["ids"]))==5
    source=directory/"project/test chemistry.csv"
    return dict(projectPath=project["path"],samples=samples,bundles=[pack1,pack2],sourcePath=str(source),sourceSha256=sha(source.read_bytes()))

if __name__=="__main__":
    print(json.dumps(create(Path(sys.argv[1]).resolve()),ensure_ascii=False))

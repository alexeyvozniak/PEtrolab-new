"""Produce a deliberately synthetic, checksummed ZIP for isolated Windows QA."""
import hashlib,json,sys,zipfile
from pathlib import Path
root=Path(sys.argv[1]);root.mkdir(parents=True,exist_ok=True)
record={"source_record_id":"synthetic-point-1","source_locator":"Synthetic row 2","phase":"olivine","phase_original":"olivine","phase_group":"olivine","method":"EPMA","domain":"mineral","observation_kind":"measured","measurements":[{"field":"SiO2","unit":"wt.%","value":41.25,"raw_token":"41.25","qualifier":None,"source_cell":"B2","source_header":"SiO2"},{"field":"MgO","unit":"wt.%","value":42.2,"raw_token":"42.2","qualifier":None,"source_cell":"C2","source_header":"MgO"}]}
raw=(json.dumps(record,ensure_ascii=False)+"\n").encode();manifest={"schema_version":1,"dataset_id":"native-acceptance-synthetic","version":"1","title":"Synthetic Windows acceptance fixture","citation":"Synthetic test only, not a publication","source_url":"https://example.test/fixture","license":"CC0-1.0","license_url":"https://creativecommons.org/publicdomain/zero/1.0/","redistributable":True,"data_sha256":hashlib.sha256(raw).hexdigest()}
files={"datasets/native-acceptance-synthetic/manifest.json":json.dumps(manifest,ensure_ascii=False).encode(),"datasets/native-acceptance-synthetic/analyses.ndjson":raw}
files['CHECKSUMS.sha256']=''.join(f'{hashlib.sha256(v).hexdigest()}  {k}\n' for k,v in sorted(files.items())).encode()
zip_path=root/'Справочная библиотека native QA.zip'
with zipfile.ZipFile(zip_path,'w',zipfile.ZIP_DEFLATED) as z:
 for key,data in files.items():z.writestr(key,data)
print(json.dumps({'zip':str(zip_path),'sha256':hashlib.sha256(zip_path.read_bytes()).hexdigest()}))

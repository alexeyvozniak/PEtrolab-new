from pathlib import Path
from openpyxl import Workbook
import hashlib,sys,subprocess,json,uuid,sqlite3,tempfile
root=Path(sys.argv[1]).resolve()
cmd=[sys.argv[2]]
def exchange(*commands):
 payload=''.join(json.dumps(dict(protocol_version="1.0",request_id=str(uuid.uuid4()),command=k,payload=dict(project_database_path=str(db),**v)))+'\n' for k,v in commands)
 res=subprocess.run(cmd,input=payload.encode(),capture_output=True,check=True,timeout=180)
 responses=[json.loads(line) for line in res.stdout.splitlines()]
 assert len(responses)==len(commands),res.stderr[-250:]
 for x in responses:assert not x.get("error"),str(x)[:450]
 return [x["result"] for x in responses]
import shutil,csv
OXIDES = ("SiO2", "TiO2", "Al2O3", "FeO", "MnO", "MgO", "CaO", "Na2O", "K2O", "Cr2O3", "NiO", "P2O5")


def rows(count, start=0, censored_first=False):
    yield ["Analysis", *[f"{oxide} [wt.%]" for oxide in OXIDES]]
    for index in range(start, start + count):
        values = [f"{(index + col) % 50 + 1}.{col:02}" for col in range(len(OXIDES))]
        if censored_first and index == start:
            values[OXIDES.index("FeO")] = "<DL>"
        yield [f"A{index + 1:07}", *values]


def fixture(directory, count, fmt, sheet_counts):
    directory.mkdir(parents=True, exist_ok=True)
    suffix = f"-{len(sheet_counts)}sheets" if len(sheet_counts) > 1 else ""
    source = directory / f"synthetic-{count}{suffix}.{fmt}"
    if not source.exists():
        if fmt == "csv":
            with source.open("w", encoding="utf-8", newline="") as stream:
                csv.writer(stream).writerows(rows(count))
        else:
            book = Workbook(write_only=True)
            start = 0
            for name, sheet_count in sheet_counts.items():
                sheet = book.create_sheet(name)
                for row in rows(sheet_count, start, censored_first=len(sheet_counts) > 1):
                    sheet.append(row)
                start += sheet_count
            book.save(source)
    return source



root.mkdir()
db=root/'AT-02.sqlite'
f=fixture(Path('build/import-multisheet/fixtures'),10000,'xlsx',{f'Analyses {i:02}':2500 for i in range(1,5)})
source=root/f.name
shutil.copyfile(f,source)
prep,=exchange(('import.workspace.create',dict(sources=[dict(staged_path=str(source))])))
s=prep['session']
print(s['readiness'])
assert s['readiness']['ready_to_commit']
del prep
_,saved=exchange(('import.workspace.restore',{}),('import.workspace.commit',dict(workspace_id=s['workspace_id'],expected_revision=s['draft_revision'])))
assert saved['analysis_count']==10000 and saved['measurement_count']==120000

from test_olivine_formula import *
import sys
path=Path(sys.argv[1]).resolve()
path.mkdir(parents=True,exist_ok=True)
database = path / "project.sqlite"
from openpyxl import Workbook,load_workbook
source=path/"published.xlsx"
assert not source.exists() and not database.exists()
book=Workbook()
book.active.title="Olivine"
book.active.append(["Analysis", *[f"{oxide} (wt.%)" for oxide in PUBLISHED_OXIDES]])
book.active.append(["O1", *PUBLISHED_OXIDES.values()])
book.save(source)
book.close()
apply_import_plan(database, source, suggest_import_recipe(source)["recipe"])
with closing(open_project(database)) as c:
    aid = c.execute("SELECT analysis_id FROM analysis").fetchone()[0]
    ids = {row["canonical_field"]: row["measurement_id"] for row in c.execute("SELECT * FROM measurement")}
from petrolab.formula_service import review_formula,run_formula
args=(database,OLIVINE["method_id"],aid,list(ids.values()))
r=review_formula(*args)
run_formula(*args,r["input_fingerprint"],r["method_definition_fingerprint"])
draft=save_edit_draft(database,ids["MgO"],"46.5")
commit_edit_draft(database,draft["id"],"QA","Контрольная поправка")
with closing(load_workbook(source,read_only=True)) as book:
    assert book.active["H2"].value==46.5


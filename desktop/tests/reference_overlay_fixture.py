"""Synthetic mineral EPMA/trace project, independent of the empirical reference package."""
import json
from contextlib import closing
from pathlib import Path
import sys
from uuid import uuid4
from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_apply import apply_import_plan, open_project
from petrolab.import_preview import create_import_plan, inspect_source, semantic_fingerprint

root = Path(sys.argv[1]);root.mkdir(parents=True,exist_ok=True)
dbfile=root/'synthetic.sqlite';source=root/'test chemistry.csv'
oxides=['SiO2','MgO','Al2O3','TiO2','FeOt','K2O','Na2O','MnO','CaO']
header=['Analysis','Mineral',*[f'{field} [wt.%]' for field in oxides],'La [ppm]','Ce [ppm]','Nd [ppm]']
rows=[['A','phlogopite',39,22,15,0.2,3,9,.2,'.03','<0.1',2,3,1],
      ['B','phlogopite',40,23,14,0.3,4,8,.2,.04,0.1,3,4,2],
      ['C','phlogopite',41,20,16,0.4,5,8,.2,0.05,0.2,1,2,1],
      ['D','phlogopite',40,19,17,0.5,6,9,.2,0.07,0.3,2,4,2],
      ['E','phlogopite',38,18,16,0.6,7,9,.2,0.08,0.4,3,5,2]]
source.write_text('\n'.join(','.join(map(str,row)) for row in [header,*rows])+'\n',encoding='utf-8')
recipe=suggest_import_recipe(source)['recipe']
for field in recipe['sections'][0]['mappings']:
    if field['target_role']!='measurement':continue
    trace=field['source_header'].split(' ')[0] in ('La','Ce','Nd')
    field.update(method='LA-ICP-MS' if trace else 'EPMA',measurement_set='trace' if trace else 'major')
recipe['semantic_fingerprint']=semantic_fingerprint(recipe)
planned=create_import_plan(inspect_source(source),recipe)['planned_records']
recipe['global_decisions']['sample_assignments']={row['preview_id']:{'sample_id':str(uuid4()),'sample_name':'S'+str(i+1),'mode':'new','decided_at':'2027-01-01T00:00:00Z'} for i,row in enumerate(planned)}
recipe['semantic_fingerprint']=semantic_fingerprint(recipe)
apply_import_plan(dbfile,source,recipe)
with closing(open_project(dbfile)) as db,db:
    ids=[row[0] for row in db.execute('SELECT analysis_id FROM rock_active_analysis ORDER BY source_row_number')]
    db.executemany("INSERT INTO analysis_domain_revision VALUES (?,1,'mineral','tester','synthetic specimen','now')",[(aid,) for aid in ids])
print(json.dumps({'path':str(dbfile),'ids':ids}))

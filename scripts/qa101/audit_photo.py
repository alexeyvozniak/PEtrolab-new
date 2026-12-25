import sqlite3,json,hashlib,sys
from pathlib import Path
import xml.etree.ElementTree as ET
d=Path('build/main-a3982cb/photo-route')
def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def load(n):return json.loads((d/n).read_text(encoding="utf8"))
c=sqlite3.connect((d/'project.sqlite').resolve().as_uri()+'?mode=ro',uri=True)
assert c.execute("pragma integrity_check").fetchone()==('ok',)
assert not c.execute("pragma foreign_key_check").fetchall()
records={t:hashlib.sha256(repr(c.execute(f'SELECT * FROM "{t}" ORDER BY rowid').fetchall()).encode()).hexdigest() for t, in c.execute("select name from sqlite_master where type='table' and name!='operation_journal'")}
log=[json.loads(r[2]) for r in c.execute('select * from operation_journal order by rowid')]
sources={str(p.relative_to(d)):digest(p) for g in ['*.csv','sources/*','media/*','thin-section-test.png'] for p in d.glob(g) if p.is_file()}
if 'before' in sys.argv:
 (d/'snapshot.json').write_text(json.dumps([records,log,sources]))
 sys.exit()
before,old,files=load('snapshot.json')
assert before==records and files==sources and log[:len(old)]==old
delta=log[len(old):]
assert [r['action'] for r in delta]==['hide_plot_points','restore_plot_points']
route=load('route.json')
ident=route['expected']
assert all(r['category']=='view_only' and r['scope'][0]['entity_id']==ident for r in delta)
seed=load('media-seed.json')
assert set(c.execute('select * from analytical_point_analysis').fetchone()[:1])=={route['point']}
assert {r[1] for r in c.execute('select * from analytical_point_analysis') if r[0]==route['point']}==set(seed['members'])
assert any(a[0]==route['point'] and a[1]==seed['annotationIds'][0] for a in c.execute('select * from analytical_point_annotation'))
assert any(a[0]==seed['annotationIds'][0] and seed['assetId'] in a for a in c.execute('select * from spatial_annotation'))
assert dict(c.execute('select source_cell,raw_token from source_cell_provenance where analysis_id=?',(ident,)))=={'C2':'39','D2':'19'}
svg=d/route['svg']
assert digest(svg)==route['hash']
root=ET.parse(svg).getroot()
marker,=root.findall('.//{*}circle')
assert any(t.text=='39' and t.get('x')==marker.get('cx') for t in root.findall('.//{*}text'))
assert any(t.text=='19' and float(t.get('y'))==float(marker.get('cy'))+3 for t in root.findall('.//{*}text'))
(d/'audit.json').write_text(json.dumps(dict(unchangedTables=records,unchangedFiles=sources,addedOperations=delta,route=route,visibility=load('visibility.json')),indent=2))
print(len(records),len(sources),len(delta))

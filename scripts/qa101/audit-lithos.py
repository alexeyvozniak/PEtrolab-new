from pathlib import Path
import math,csv,hashlib,sys,json
from io import BytesIO,StringIO
from zipfile import ZipFile
from pypdf import PdfReader
from openpyxl.utils.cell import coordinate_to_tuple
from petrolab.trace_patterns import _REFERENCE_ROWS,_C1,_MANTLE
d=Path(sys.argv[1])
raw=list(csv.reader((d/'val-d-ala-trace-averages.csv').open(encoding='utf-8-sig')))
def sha(b):return hashlib.sha256(b).hexdigest()
with ZipFile(d/'published-val-d-ala.zip') as z:
 assert z.testzip() is None
 m=json.loads(z.read('manifest.json'))
 for f in m['files']:
  b=z.read(f['path'])
  assert sha(b)==f['sha256'] and len(b)==f['size']
 data={}
 for x in map(json.loads,z.read('data/measurements.jsonl').splitlines()):
  i,j=coordinate_to_tuple(x['source_cell'])
  assert raw[i-1][j-1]==x['raw_token'] and raw[0][j-1]==x['field']+' (ppm)' and x['unit']=='ppm'
  data[x['analysis_id'],x['field']]=float(x['raw_token'])
 points=list(csv.DictReader(StringIO(z.read('data/01-plot_capture.csv').decode('utf-8-sig'))))
 assert len(data)==54 and len(points)==96,(len(data),len(points))
 assert len({(x['panel'],x['analysis_id'],x['field']) for x in points})==96
 for row in points:
  column=['panel-a','panel-b'].index(row['panel'])
  assert row['normalization_id']==[_C1,_MANTLE][column]
  expected=data[row['analysis_id'],row['field']]/_REFERENCE_ROWS[row['field']][column]
  assert math.isclose(float(row['value']),expected,rel_tol=1e-12)
 pdf=z.read('figures/Figure_01.pdf')
 page,=PdfReader(BytesIO(pdf)).pages
 width=float(page.mediabox.width)*25.4/72
 assert abs(width-90)<0.001 and '/XObject' not in page['/Resources']
 assert all('/FontFile2' in font.get_object()['/FontDescriptor'] for font in page['/Resources']['/Font'].values())
 assert all(k in page.extract_text() for k in ['Примитивная мантия','Хондрит C1'])
 (d/'Figure_01.pdf').write_bytes(pdf)
 report=dict(verified_files=len(m['files']),width_mm=width,embedded_font=True,raw_cells=len(data),normalized_points=len(points),pdf_sha256=sha(pdf))
 (d/'audit.json').write_text(json.dumps(report,indent=2))
 print(report)


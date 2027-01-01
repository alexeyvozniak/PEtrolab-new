"""Actual built desktop App + Python on the public Amba Dongar ICP-MS and WDS XLSX.
Manual sheet selection, elemental ICP-MS scope and ppm units; WDS and unresolved Table4 only reviewed.
No reliance on generated chemistry templates. The original workbook is never written.
Usage: PETROLAB_CHROMIUM=/tmp/chromium python desktop/scripts/verify-real-amba-xlsx.py OUT INPUT_XLSX [--label-groups]
"""
import hashlib,json,mimetypes,os,shutil,sys
from pathlib import Path
from urllib.parse import unquote,urlsplit
from uuid import uuid4
import openpyxl
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from petrolab.ndjson_service import handle_request
from petrolab.analyte_dictionary import ELEMENTS,recognize_analyte


def run(out,source,group_units=False):
 out.mkdir(parents=True,exist_ok=False);source_hash=hashlib.sha256(source.read_bytes()).hexdigest()
 assert source_hash=='16fd7cc2e486e694e4b5223450d910850f03c77788b25d5face703b1592e5335'
 staged=out/'staged.xlsx';shutil.copyfile(source,staged);db=out/'project.sqlite';dist=ROOT/'desktop/dist/client';assert(dist/'index.html').is_file()
 book=openpyxl.load_workbook(source,data_only=True);sheet=book['Table 3'];fields={r:recognize_analyte(str(sheet.cell(r,1).value or ''))['canonical_field'] for r in range(8,54)};fields={r:f for r,f in fields.items() if f in ELEMENTS};assert len(fields)==31;errors=[];calls=[];snapshots=[]
 def handle(envelope):
  reply=handle_request(envelope);calls.append(envelope['command'])
  result=reply.get('result',{});active=result.get('active') if isinstance(result,dict) else None
  if isinstance(active,dict) and active.get('recipe') and active.get('plan'):snapshots.append(result)
  return reply
 def rpc(command,**params):
  result=handle({'protocol_version':'1.0','request_id':str(uuid4()),'command':command,'payload':{'project_database_path':str(db),**params}});assert 'result' in result,result;return result['result']
 def bridge(command,args):
  if command=='project_database_path':return str(db)
  if command=='pick_import_file':return str(source)
  if command=='stage_import_file':assert Path(args['sourcePath'])==source;return {'local_path':str(staged),'original_path':str(source)}
  if command=='clear_import_staging':return None
  assert command=='petrolab_command',command
  return handle(json.loads(json.dumps(args['envelope'])))
 def local_asset(route):
  uri=urlsplit(route.request.url);assert uri.hostname=='localhost';file=(dist/(unquote(uri.path).lstrip('/')or'index.html')).resolve()
  if not file.is_relative_to(dist) or not file.is_file():route.abort();return
  route.fulfill(body=file.read_bytes(),content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.environ.get('PETROLAB_CHROMIUM') or None,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu'])
  page=browser.new_page(viewport={'width':1500,'height':1000});page.expose_function('petrolabTestBridge',bridge);page.add_init_script('window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}');page.route('**/*',local_asset);page.on('pageerror',lambda e:errors.append(str(e)));page.goto('http://localhost:8214')
  try:
   page.get_by_role('button',name='Выбрать файл',exact=True).click(timeout=15000)
   tabs=page.locator('.import-sheet-list');tabs.locator('.import-sheet-row').filter(has_text='Table 3').wait_for(timeout=20000)
   assert snapshots,'No real import workspace saved';first=snapshots[0];recipe=first['active']['recipe'];plan=first['active']['plan']
   t3=next(s for s in recipe['sections'] if s['sheet_name']=='Table 3');t4=next(s for s in recipe['sections'] if s['sheet_name']=='Table 4');wds=[s for s in recipe['sections'] if s['sheet_name']=='Table 5']
   assert (t3['header_row'],t3['data_start_row'],t3['data_end_row'],t3['data_start_column'],t3['data_end_column'])==(2,8,53,4,12)
   assert [(s['header_row'],s['data_start_row'],s['data_end_row'],s['data_start_column'],s['data_end_column']) for s in wds]==[(4,5,15,2,11),(20,21,23,2,11),(28,29,31,2,11),(36,37,39,2,10)]
   assert sum(row['block_id'] in {s['block_id'] for s in wds} for row in plan['planned_records'])==39 and plan['summary']['planned_measurement_count']==0
   assert any(i['code']=='ANALYSIS_IDENTITY_REQUIRED' and i['block_id']==t4['block_id'] and i['source_column_index']==7 for i in plan['issues'])
   # Show WDS blocks and the still unresolved Table4 to the researcher; never fill a blank header.
   tabs.locator('.import-sheet-row').filter(has_text='Table 5').click();tables=tabs.get_by_label('Таблицы листа Table 5');tables.get_by_role('button',name='Таблица 4',exact=False).wait_for(timeout=20000);assert tables.get_by_role('button').count()==4;page.screenshot(path=out/'01-wds-four-blocks-preview.png')
   tabs.locator('.import-sheet-row').filter(has_text='Table 4').click();page.locator('.import-block-card').get_by_text('Table 4',exact=False).first.wait_for(timeout=20000);page.screenshot(path=out/'02-icp4-unresolved.png')
   tabs.locator('.import-sheet-row').filter(has_text='Table 3').click();box=page.locator('.import-block-card');box.get_by_text('Table 3',exact=False).first.wait_for(timeout=18000)
   toggles=tabs.locator('.import-sheet-group:not(.excluded):not(:has(.import-sheet-copy b:text-is("Table 3"))) button.import-sheet-toggle')
   while toggles.count():
    btn=toggles.first;label=btn.get_attribute('aria-label');assert 'Table 3' not in label
    btn.click(timeout=20000);page.wait_for_function("name=>!Array.from(document.querySelectorAll('button.import-sheet-toggle')).some(e=>e.getAttribute('aria-label')===name)",arg=label,timeout=20000)
   assert tabs.locator('.import-sheet-group:not(.excluded)').count()==1
   tabs.locator('.import-sheet-row').filter(has_text='Table 3').click();box=page.locator('.import-block-card');box.locator('.block-structure-settings summary').click()
   assert box.get_by_label('Строка заголовка').input_value()=='2' and box.get_by_label('Первая строка полей').input_value()=='8' and box.get_by_label('Последняя строка полей').input_value()=='53'
   assert box.get_by_label('Первая колонка Analysis').input_value()=='4' and box.get_by_label('Последняя колонка Analysis').input_value()=='12'
   all_fields=page.get_by_role('group',name='Какие поля показывать').get_by_role('button',name='Все 37',exact=True);all_fields.click();mappings=page.locator('.mapping-review-list')
   if group_units:
    group=page.get_by_role('region',name='Обозначения элементов',exact=True);selector=group.get_by_role('combobox');stage=group.get_by_role('button',name='Назначить в черновике (31)',exact=True)
    assert selector.input_value()=='' and not stage.is_enabled()
    before_stage=list(calls);before_plan=snapshots[-1]
    selector.select_option('ppm');assert stage.is_enabled()
    assert group.locator('li').count()==31
    for physical,field in fields.items():assert group.locator('li',has_text=f'строка {physical} · {field}').count()==1
    page.screenshot(path=out/'02a-exact-label-group-review.png');stage.click()
    assert calls==before_stage and snapshots[-1]==before_plan
    assert group.count()==0
   for m in t3['mappings']:
    physical=m['source_row_index']+1;row=mappings.locator('.mapping-review-item').filter(has=page.locator('.mapping-review-source small',has_text=f'строка {physical}').filter(has_text=__import__('re').compile(r'^строка '+str(physical)+r'$')));assert row.count()==1,physical
    if physical in fields:
     field=fields[physical]
     if group_units:
      assert row.get_by_label('Что это').input_value()=='Measurement' and row.get_by_label(f'Поле {m["source_header"]}',exact=True).input_value()==field and row.get_by_label(f'Единица {m["source_header"]}',exact=True).input_value()=='ppm'
     else:
      row.get_by_label('Что это').select_option('Measurement');row.get_by_label(f'Поле {m["source_header"]}',exact=True).fill(field);row.get_by_label(f'Единица {m["source_header"]}',exact=True).select_option('ppm')
     row.locator('details.mapping-advanced summary').click();row.get_by_label(f'Метод {m["source_header"]}',exact=True).fill('ICP-MS')
    else:row.get_by_label('Что это').select_option('Ignore')
   ignore=page.get_by_role('button',name='Не импортировать нераспознанные поля',exact=True)
   if ignore.count() and ignore.is_visible() and ignore.is_enabled():ignore.click()
   page.get_by_role('button',name=__import__('re').compile(r'^Применить сопоставление \(\d+\)$')).click(timeout=20000)
   ready=page.get_by_role('button',name='Сохранить импорт в проект',exact=True);ready.wait_for(timeout=20000)
   page.locator('.import-footer-metrics').get_by_text('248',exact=True).wait_for(timeout=20000)
   assert ready.is_enabled();before_commit=snapshots[-1];assert before_commit['active']['plan']['summary']['planned_analysis_count']==8 and before_commit['active']['plan']['summary']['planned_measurement_count']==248
   page.screenshot(path=out/'03-ready-icp3.png');ready.click();page.get_by_role('heading',name='Анализы',exact=True).wait_for(timeout=20000)
   saved=rpc('project.analyses.list')['analyses'];assert len(saved)==8;by={r['source_column_number']:r for r in saved};count=0
   for c in [4,*range(6,13)]:
    r=by[c];assert r['identity']['Analysis']==sheet.cell(2,c).value;assert r['sample_association']['sample_id'] is None
    assert set(r['measurements'])==set(fields.values())
    for physical,field in fields.items():
     cell=sheet.cell(physical,c);actual=cell.value;m=r['measurements'][field]
     assert m['source_cell']==cell.coordinate and m['unit']=='ppm'
     if isinstance(actual,(int,float)):assert float(m['raw_token'])==actual
     elif actual is None:assert m['raw_token'] is None
     else:assert m['raw_token']==actual and m['numeric_value'] is None
     count+=1
   assert count==248;page.screenshot(path=out/'04-committed-icp3.png');page.reload();page.get_by_role('button',name='Анализы',exact=True).click();page.get_by_role('heading',name='Анализы',exact=True).wait_for(timeout=20000);assert rpc('project.analyses.list')['analyses']==saved
   assert not errors,errors
  except Exception:
   page.screenshot(path=out/'failure.png');(out/'failure-text.txt').write_text(page.locator('body').inner_text());raise
  finally:browser.close()
 assert source_hash==hashlib.sha256(source.read_bytes()).hexdigest()==hashlib.sha256(staged.read_bytes()).hexdigest()
 acceptance={'source_sha256':source_hash,'actual_workbook':True,'native_picker_and_stage_replaced':True,'auto_icp3':'header2 rows8:53 columnsD:L','scope':'31 elemental fields, explicit ppm ICP-MS','committed_analyses':8,'exact_raw_source_cells':248,'wds_blocks':4,'wds_reviewable_analyses':39,'wds_auto_measurements':0,'table4_blank_identity_unresolved':True,'sample_links_inferred':0,'explicit_bulk_label_groups':group_units,'raw_and_staged_unchanged':True,'restart_identical':True,'page_errors':errors,'calls':calls}
 (out/'acceptance.json').write_text(json.dumps(acceptance,ensure_ascii=False,indent=2));print('PASS',acceptance)
if __name__=='__main__':run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve(),'--label-groups' in sys.argv[3:])

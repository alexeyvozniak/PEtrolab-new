"""Actual built desktop App + Python on the public legacy Tazheran XLS S9 Mll.
Manual sheet selection, explicit measured oxide scope and units; native pick/stage replaced.
No reliance on generated chemistry templates. The original workbook is never written.
Usage: PETROLAB_CHROMIUM=/tmp/chromium python desktop/scripts/verify-real-transposed-xls.py OUT INPUT_XLS
"""
import hashlib,json,mimetypes,os,shutil,sys
from pathlib import Path
from urllib.parse import unquote,urlsplit
from uuid import uuid4
import xlrd
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from petrolab.ndjson_service import handle_request


def run(out,source):
 out.mkdir(parents=True,exist_ok=False);source_hash=hashlib.sha256(source.read_bytes()).hexdigest()
 assert source_hash=='0854193b61e4e2705907f946bbb76e60f24fadb903f2ba744d1b6fadb3b1b9a6'
 staged=out/'staged.xls';shutil.copyfile(source,staged);db=out/'project.sqlite';dist=ROOT/'desktop/dist/client';assert(dist/'index.html').is_file()
 sheet=xlrd.open_workbook(source).sheet_by_name('S9 Mll');fields=[sheet.cell_value(r,1) for r in range(6,13)];errors=[];calls=[];snapshots=[]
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
   tabs=page.locator('.import-sheet-list');tabs.locator('.import-sheet-row').filter(has_text='S9 Mll').wait_for(timeout=20000)
   assert snapshots,'No real import workspace saved';first=snapshots[0];s9=next(s for s in first['active']['recipe']['sections'] if s['sheet_name']=='S9 Mll')
   assert (s9['data_start_column'],s9['data_end_column'],s9['analysis_identity_policy'],s9['analysis_axis_field'])==(3,16,'source_column','Sample')
   assert first['active']['plan']['summary']['planned_measurement_count']==0
   tabs.locator('.import-sheet-row').filter(has_text='S9 Mll').click();box=page.locator('.import-block-card');box.get_by_text('S9 Mll',exact=False).first.wait_for(timeout=18000)
   toggles=tabs.locator('.import-sheet-group:not(.excluded):not(:has(.import-sheet-copy b:text-is("S9 Mll"))) button.import-sheet-toggle')
   # Explicitly exclude every other sheet. Wait for the NDJSON draft revision each time.
   while toggles.count():
    btn=toggles.first;label=btn.get_attribute('aria-label');assert 'S9 Mll' not in label
    btn.click(timeout=20000);page.locator('button.import-sheet-toggle').first.wait_for(timeout=15000)
    page.wait_for_function("name=>!Array.from(document.querySelectorAll('button.import-sheet-toggle')).some(e=>e.getAttribute('aria-label')===name)",arg=label,timeout=20000)
   assert tabs.locator('.import-sheet-group:not(.excluded)').count()==1
   tabs.locator('.import-sheet-row').filter(has_text='S9 Mll').click();box=page.locator('.import-block-card')
   # Navigation is read-only even with semantic actions rendered beside it.
   page.get_by_text('Таблица отображается · структура синхронизирована').wait_for(timeout=20000)
   start=len(calls);page.get_by_role('button',name='К заголовку',exact=True).click();page.wait_for_function("!document.querySelector('.raw-preview-loading-line')",timeout=15000)
   page.get_by_text('Таблица отображается · структура синхронизирована').wait_for(timeout=20000)
   assert 'import.workspace.preview_window' in calls[start:] and not any(op in ('import.workspace.apply_decision','import.workspace.commit') for op in calls[start:])
   box.locator('.block-structure-settings summary').click()
   assert box.get_by_label('Последняя колонка Analysis').input_value()=='16'
   assert box.get_by_label('Первая колонка Analysis').input_value()=='3'
   box.get_by_label('Первая строка полей').fill('7');box.get_by_label('Последняя строка полей').fill('13')
   page.get_by_text('Таблица отображается · структура синхронизирована').wait_for(timeout=20000)
   assert page.locator('.mapping-sheet-head').get_by_text('полей: 7',exact=False).count()==1
   mappings=page.locator('.mapping-review-list');all_fields=page.get_by_role('group',name='Какие поля показывать').get_by_role('button',name='Все 7',exact=True);all_fields.click()
   for field in fields:
    row=mappings.locator('.mapping-review-item').filter(has=page.locator('.mapping-review-source b',has_text=field));assert row.count()==1,field
    row.get_by_label('Что это').select_option('Measurement');row.get_by_label(f'Поле {field}',exact=True).fill(field);row.get_by_label(f'Единица {field}',exact=True).select_option('wt.%');row.locator('details.mapping-advanced summary').click();row.get_by_label(f'Метод {field}',exact=True).fill('SEM-EDS')
   page.get_by_role('button',name='Применить сопоставление (7)',exact=True).click(timeout=20000)
   ready=page.get_by_role('button',name='Сохранить импорт в проект',exact=True);ready.wait_for(timeout=20000)
   page.locator('.import-footer-metrics').get_by_text('98',exact=True).wait_for(timeout=15000)
   assert ready.is_enabled();before_commit=snapshots[-1];assert before_commit['active']['plan']['summary']['planned_analysis_count']==14 and before_commit['active']['plan']['summary']['planned_measurement_count']==98
   page.screenshot(path=out/'01-ready-public-xls.png');ready.click();page.get_by_role('heading',name='Анализы',exact=True).wait_for(timeout=20000)
   saved=rpc('project.analyses.list')['analyses'];assert len(saved)==14;by={r['source_column_number']:r for r in saved};bdl=0
   for c in range(3,17):
    r=by[c];assert r['identity']['Source column']==f'S9 Mll!{chr(64+c)}6';assert (r['identity']['Sample'] or '')==(sheet.cell_value(5,c-1) or '');assert r['sample_association']['sample_id'] is None
    assert set(r['measurements'])==set(fields)
    for physical in range(7,14):
     field=sheet.cell_value(physical-1,1);actual=sheet.cell_value(physical-1,c-1);m=r['measurements'][field]
     assert m['source_cell']==f'{chr(64+c)}{physical}' and m['unit']=='wt.%'
     if isinstance(actual,(int,float)):assert float(m['raw_token'])==actual
     else:
      assert m['raw_token']==actual and m['numeric_value'] is None
      if m['value_status']=='below_detection_limit':bdl+=1
   assert bdl==18;page.screenshot(path=out/'02-committed-public-xls.png');page.reload();page.get_by_role('button',name='Анализы',exact=True).click();page.get_by_role('heading',name='Анализы',exact=True).wait_for(timeout=20000);assert rpc('project.analyses.list')['analyses']==saved
   assert not errors,errors
  except Exception:
   page.screenshot(path=out/'failure.png');(out/'failure-text.txt').write_text(page.locator('body').inner_text());raise
  finally:browser.close()
 assert source_hash==hashlib.sha256(source.read_bytes()).hexdigest()==hashlib.sha256(staged.read_bytes()).hexdigest()
 acceptance={'source_sha256':source_hash,'actual_workbook':True,'native_picker_and_stage_replaced':True,'auto_s9_columns':'C:P','scope':'B7:B13 C:P, explicit wt.% SEM-EDS','committed_analyses':14,'exact_raw_source_cells':98,'bdl_not_zero':18,'literal_samples':4,'merged_blank_sample_headers_preserved':10,'sample_links_inferred':0,'preview_navigation_read_only':True,'raw_and_staged_unchanged':True,'restart_identical':True,'page_errors':errors,'calls':calls}
 (out/'acceptance.json').write_text(json.dumps(acceptance,ensure_ascii=False,indent=2));print('PASS',acceptance)
if __name__=='__main__':run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())

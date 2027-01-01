"""Actual built App + Python on real C2C mixed-unit whole-rock and EPMA/APFU spreadsheets.
Explicit sheet, omitted rows and analysis domain; exact source caption units, no guessed scope.
Usage: PETROLAB_CHROMIUM=/tmp/chromium python desktop/scripts/verify-real-c2c-caption-xlsx.py OUT BULK_XLSX EPMA_XLSX
"""
import collections,hashlib,json,mimetypes,os,re,shutil,sqlite3,sys
from pathlib import Path
from urllib.parse import unquote,urlsplit
from uuid import uuid4
import openpyxl
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from petrolab.ndjson_service import handle_request


def run(root,bulk,epma):
 root.mkdir(parents=True,exist_ok=False);dist=ROOT/'desktop/dist/client';assert(dist/'index.html').is_file();results=[]
 cases=[('whole-rock',bulk,'Supplementary Table 18','4eaa57c834603a900073716d61cc7fc24c118abb0c0ecb87fcb561947e10ce15',20,1160,171),('mineral',epma,'Supl. Table 6 tourm','c26a784a22c0eee13b913ab5466434543e74380c6f6a547ba7952362f68cc828',22,220,6)]
 sha=lambda f:hashlib.sha256(f.read_bytes()).hexdigest()
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.environ.get('PETROLAB_CHROMIUM') or None,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu'])
  for domain,source,focus,expected_hash,expected_rows,expected_cells,expected_bdl in cases:
   out=root/domain;out.mkdir();assert sha(source)==expected_hash;staged=out/'staged.xlsx';shutil.copyfile(source,staged);db=out/'project.sqlite';book=openpyxl.load_workbook(source,data_only=True);sheet=book[focus];errors=[];calls=[];snapshots=[]
   def handle(envelope):
    reply=handle_request(envelope);calls.append(envelope['command']);result=reply.get('result',{});active=result.get('active') if isinstance(result,dict) else None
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
   page=browser.new_page(viewport={'width':1500,'height':1000});page.expose_function('petrolabTestBridge',bridge);page.add_init_script('window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}');page.route('**/*',local_asset);page.on('pageerror',lambda e:errors.append(str(e)));page.goto('http://localhost:8214')
   try:
    page.get_by_role('button',name='Выбрать файл',exact=True).click(timeout=15000)
    tabs=page.locator('.import-sheet-list');tab=tabs.locator('.import-sheet-row').filter(has_text=focus);tab.wait_for(timeout=25000)
    assert snapshots;first=snapshots[0];sec=next(s for s in first['active']['recipe']['sections'] if s['sheet_name']==focus and s['orientation']=='columns_are_analyses')
    mapped=[m for m in sec['mappings'] if m['target_role']=='measurement'];ignored=[m for m in sec['mappings'] if m['target_role']=='ignore']
    assert len(mapped)==expected_cells//expected_rows and all(m['recognition']['unit_evidence']['source_cell']=='A1' for m in mapped)
    assert all('*' not in (m.get('source_header') or '') for m in mapped)
    location=next(m for m in sec['mappings'] if m.get('source_header')=='Sample location');assert location['target_role']=='metadata' and location['canonical_field']=='Position'
    tab.click();box=page.locator('.import-block-card');box.get_by_text(focus,exact=False).first.wait_for(timeout=20000)
    toggles=tabs.locator(f'.import-sheet-group:not(.excluded):not(:has(.import-sheet-copy b:text-is("{focus}"))) button.import-sheet-toggle')
    while toggles.count():
     btn=toggles.first;label=btn.get_attribute('aria-label');assert focus not in label
     btn.click(timeout=25000);page.wait_for_function("name=>!Array.from(document.querySelectorAll('button.import-sheet-toggle')).some(e=>e.getAttribute('aria-label')===name)",arg=label,timeout=25000)
    assert tabs.locator('.import-sheet-group:not(.excluded)').count()==1
    tab.click();box=page.locator('.import-block-card');box.get_by_text(focus,exact=False).first.wait_for(timeout=20000)
    all_fields=page.get_by_role('group',name='Какие поля показывать').get_by_role('button',name=f'Все {len(sec["mappings"])}',exact=True);all_fields.click();mappings=page.locator('.mapping-review-list')
    def mapping_item(m):
     rownum=m['source_row_index']+1
     return mappings.locator('.mapping-review-item').filter(has=page.locator('.mapping-review-source small',has_text=re.compile(r'^строка '+str(rownum)+r'$')))
    for m in mapped:
     item=mapping_item(m);assert item.count()==1
     assert item.get_by_label('Что это').input_value()=='Measurement'
     assert item.get_by_label(f'Единица {m["source_header"]}',exact=True).input_value()==m['unit']
    for m in ignored:
     item=mapping_item(m);assert item.count()==1;item.get_by_label('Что это').select_option('Ignore')
    ignore_btn=page.get_by_role('button',name='Не импортировать нераспознанные поля',exact=True)
    if ignore_btn.count() and ignore_btn.is_visible() and ignore_btn.is_enabled():ignore_btn.click()
    page.get_by_role('button',name=re.compile(r'^Применить сопоставление \(\d+\)$')).click(timeout=25000)
    panel=page.get_by_role('region',name='Материал анализов');panel.get_by_role('button',name=re.compile('Что измерено')).click(timeout=20000)
    panel.get_by_role('button',name=f'Выбрать весь блок ({expected_rows})',exact=True).click(timeout=20000)
    panel.get_by_label('Измеренный материал').select_option(domain);panel.get_by_label('Кто подтвердил').fill('Public QA reviewer');panel.get_by_label('Основание').fill('Explicit published table caption and manually verified chemical scope');panel.get_by_role('button',name='Подтвердить материал выбранных',exact=True).click(timeout=20000)
    ready=page.get_by_role('button',name='Сохранить импорт в проект',exact=True);ready.wait_for(timeout=25000)
    page.locator('.import-footer-metrics').get_by_text(str(expected_cells),exact=True).wait_for(timeout=25000)
    assert ready.is_enabled();before_commit=snapshots[-1];assert before_commit['active']['plan']['summary']['planned_analysis_count']==expected_rows and before_commit['active']['plan']['summary']['planned_measurement_count']==expected_cells
    page.screenshot(path=out/'01-ready.png');ready.click();page.get_by_role('heading',name='Анализы',exact=True).wait_for(timeout=25000)
    rows=rpc('project.analyses.list')['analyses'];assert len(rows)==expected_rows;qualifiers=collections.Counter();fields={m['canonical_field']:(m['source_row_index']+1,m['unit']) for m in mapped};count=0
    with sqlite3.connect(f'file:{db}?mode=ro',uri=True) as conn:
     actual_domains=dict(conn.execute('SELECT analysis_id,domain FROM analysis_domain_current'))
    assert actual_domains=={r['analysis_id']:domain for r in rows}
    for rr in rows:
     c=rr['source_column_number'];assert rr['identity']['Analysis']==str(sheet.cell(sec['header_row'],c).value);assert rr['sample_association']['sample_id'] is None and 'Sample' not in rr['identity']
     position=next(m for m in rr['source_metadata_list'] if m['field']=='Position');raw_position=sheet.cell(location['source_row_index']+1,c);assert position['source_cell']==raw_position.coordinate
     actual=raw_position.value;token=position['raw_token'];assert (float(token)==actual) if isinstance(actual,(int,float)) else (token==actual)
     assert set(rr['measurements'])==set(fields)
     for field,(physical,unit) in fields.items():
      cell=sheet.cell(physical,c);actual=cell.value;m=rr['measurements'][field];assert m['source_cell']==cell.coordinate and m['unit']==unit
      if isinstance(actual,(int,float)):assert float(m['raw_token'])==actual
      elif actual is None:assert m['raw_token'] is None
      else:
       assert m['raw_token']==actual
       try:n=float(str(actual).strip().replace(',','.'))
       except ValueError:assert m['numeric_value'] is None
       else:assert m['numeric_value']==n
      qualifiers[m['value_status']]+=1;count+=1
    assert count==expected_cells and qualifiers['below_detection_limit']==expected_bdl
    page.screenshot(path=out/'02-committed.png');page.reload();page.get_by_role('button',name='Анализы',exact=True).click();page.get_by_role('heading',name='Анализы',exact=True).wait_for(timeout=25000);assert rpc('project.analyses.list')['analyses']==rows
    assert not errors,errors;assert sha(source)==sha(staged)==expected_hash
    results.append({'actual_workbook':True,'source_sha256':expected_hash,'sheet':focus,'explicit_domain':domain,'caption_typed_fields':dict(collections.Counter(m['unit'] for m in mapped)),'committed_analyses':expected_rows,'exact_measurement_cells':count,'exact_position_metadata':expected_rows,'qualifiers':dict(qualifiers),'sample_links':0,'raw_and_staged_unchanged':True,'restart_identical':True,'page_errors':errors,'calls':calls})
   except Exception:
    page.screenshot(path=out/'failure.png');(out/'failure-text.txt').write_text(page.locator('body').inner_text());raise
   finally:book.close();page.close()
  browser.close()
 (root/'acceptance.json').write_text(json.dumps({'native_picker_and_stage_replaced':True,'cases':results},ensure_ascii=False,indent=2));print('PASS',results)
if __name__=='__main__':run(*(Path(s).resolve() for s in sys.argv[1:4]))

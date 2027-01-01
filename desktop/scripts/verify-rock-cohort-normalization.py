"""Synthetic-only whole-rock A/B UI acceptance in actual built App and Python service.
Usage PETROLAB_CHROMIUM=/tmp/chromium python desktop/scripts/verify-rock-cohort-normalization.py OUT [--baseline]
Native Windows/Tauri outside harness; no private data or external services.
"""
import json,mimetypes,os,subprocess,sys,tempfile
from pathlib import Path
from urllib.parse import unquote,urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from petrolab.ndjson_service import handle_request

def run(out,baseline):
 out.mkdir(exist_ok=True,parents=True);dist=ROOT/'desktop/dist/client';assert (dist/'index.html').is_file()
 with tempfile.TemporaryDirectory() as tmp:
  fixture=json.loads(subprocess.check_output([sys.executable,str(ROOT/'desktop/tests/rocks_normalization_fixture.py'),tmp],env={**os.environ,'PYTHONPATH':str(ROOT/'src')},text=True));db=Path(fixture['path']);source=Path(tmp)/'test chemistry.csv';ids=fixture['ids'];before=db.read_bytes(),source.read_bytes();calls=[];errors=[];last={}
  def bridge(command,args):
   if command=='project_database_path':return str(db)
   assert command=='petrolab_command',command
   request=json.loads(json.dumps(args['envelope']));calls.append(request['command']);response=handle_request(request)
   if request['command']=='project.rocks.normalization.review':last['result']=response['result']
   return response
  def asset(route):
   uri=urlsplit(route.request.url);assert uri.hostname=='localhost'
   file=(dist/(unquote(uri.path).lstrip('/') or 'index.html')).resolve()
   if not file.is_relative_to(dist) or not file.is_file():route.abort();return
   route.fulfill(body=file.read_bytes(),content_type=mimetypes.guess_type(file)[0] or 'application/octet-stream')
  with sync_playwright() as pw:
   browser=pw.chromium.launch(executable_path=os.getenv('PETROLAB_CHROMIUM') or None,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu','--disable-software-rasterizer']);page=browser.new_page(viewport={'width':1280,'height':900},device_scale_factor=1)
   page.expose_function('petrolabTestBridge',bridge);page.add_init_script('window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}');page.route('**/*',asset);page.on('pageerror',lambda e:errors.append(str(e)));page.goto('http://localhost:8211');page.get_by_role('button',name='Породы',exact=True).click()
   def choose(group,items):
    page.get_by_role('button',name='Изменить выборку '+group).click();dialog=page.get_by_role('dialog')
    if group=='B':
     dialog.locator('.rk-choice-list > button').filter(has=page.get_by_text('S1',exact=True)).click()
     assert dialog.locator('label.rk-assay').filter(has_text=ids[0]).locator('input').is_disabled()
    for i in items:
     dialog.locator('.rk-choice-list > button').filter(has=page.get_by_text(f'S{i+1}',exact=True)).click()
     dialog.locator('label.rk-assay').filter(has_text=ids[i]).locator('input').check()
    dialog.get_by_role('button',name=f'Применить · {len(items)}').click()
   choose('A',[0,2]);choose('B',[1,3]);page.locator('.rk-table').wait_for();page.locator('.rk-table').screenshot(path=out/'00-raw-AB.png')
   page.get_by_role('button',name='К 100 %',exact=True).click();panel=page.get_by_role('region',name='Нормировки валовой химии')
   panel.get_by_label('Материал и база',exact=False).fill('Synthetic QA: same block, explicitly reviewed bulk basis')
   panel.get_by_label('Представление железа').select_option('as_reported_FeOt');panel.get_by_role('button',name='Рассчитать нормировку').click();result=page.get_by_role('region',name='Результат нормировки');result.wait_for()
   major=last['result'];assert major['counts']=={'selected_analyses':4,'in_scope_analyses':4,'calculated_analyses':3}
   table=result.get_by_role('region',name='Сравнение выбранных анализов');table.wait_for()
   assert result.get_by_text('Сумма 110 мас.% превышает 100',exact=False).is_visible()
   def groups(expected):
    by_group=result.locator('[data-normalization-cohort-summary]');assert by_group.count()==1
    for g,(selected,scope,computed,drawn) in expected.items():
     row=by_group.locator(f'[data-rock-cohort="{g}"]');assert row.count()==1
     assert row.get_attribute('data-selected')==str(selected) and row.get_attribute('data-in-scope')==str(scope) and row.get_attribute('data-calculated')==str(computed)
     if drawn is not None:assert row.get_attribute('data-drawn')==str(drawn)
    headers=table.locator('thead th[data-analysis-id]');assert headers.count()==4
    assert [r['group'] for r in headers.evaluate_all('e=>e.map(n=>({group:n.dataset.rockCohort}))')]==['A','A','B','B']
   if baseline:assert not table.locator('[data-rock-cohort]').count();assert not result.locator('[data-normalization-cohort-summary]').count()
   else:groups({'A':(2,2,2,None),'B':(2,2,1,None)})
   table.get_by_role('button',name='Измерено',exact=True).click();assert '<0.02 wt.%' in table.inner_text();table.screenshot(path=out/'01-major-raw.png')
   table.get_by_role('button',name='К 100 % суммы',exact=True).click();table.screenshot(path=out/'02-major-normalized.png')
   page.get_by_role('button',name='Элементы и РЗЭ',exact=True).click();page.locator('.rk-table').wait_for();page.get_by_role('button',name='Нормирование РЗЭ / спайдер').click()
   panel.get_by_label('Материал и база',exact=False).fill('Synthetic QA: same block, explicitly reviewed bulk basis');panel.get_by_role('button',name='Рассчитать нормировку').click();result.wait_for()
   assert last['result']['counts']=={'selected_analyses':4,'in_scope_analyses':4,'calculated_analyses':4}
   plot=result.get_by_role('img',name='Нормированные спектры, логарифмическая шкала');assert plot.locator('path').count()==4
   assert result.get_by_text('Хондрит C1',exact=False).count()>0;table.get_by_role('button',name='Измерено',exact=True).click();assert '306 ppb' in table.inner_text()
   table.get_by_role('button',name='Хондрит C1',exact=True).click();first=last['result']['pattern_plot'];assert len(first['series'])==4
   if baseline:assert not plot.locator('[data-rock-cohort]').count();assert not result.locator('.rnorm-legend [data-rock-cohort]').count()
   else:
    groups({'A':(2,2,2,2),'B':(2,2,2,2)})
    assert plot.locator('[data-rock-cohort="A"] path').count()==2;assert plot.locator('[data-rock-cohort="B"] path').count()==2
    assert all(v=='6 3' for v in plot.locator('[data-rock-cohort="B"] path').evaluate_all('e=>e.map(n=>n.getAttribute("stroke-dasharray"))'))
   result.locator('.rnorm-figure').screenshot(path=out/'03-REE-C1.png')
   panel.get_by_label('Представление',exact=True).select_option('spider');assert not result.count();panel.get_by_label('Эталон').select_option('sun_mcdonough_1989_mantle_diagram_v1');panel.get_by_role('button',name='Рассчитать нормировку').click();result.wait_for()
   assert last['result']['input']['reference']['id']=='sun_mcdonough_1989_mantle_diagram_v1';assert last['result']['method']['method_id']=='rocks.normalize.spider'
   if not baseline:groups({'A':(2,2,2,2),'B':(2,2,2,2)})
   page.set_viewport_size({'width':1024,'height':768});assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth');result.locator('.rnorm-figure').screenshot(path=out/'04-spider-mantle-1024.png')
   assert not errors,errors;browser.close()
  assert (db.read_bytes(),source.read_bytes())==before;assert not any(c.endswith('.save') or c.endswith('.commit') for c in calls)
  summary={'synthetic_fixture':True,'baseline':baseline,'major_selected':4,'major_calculated':3,'trace_calculated':4,'REE_C1':True,'spider_mantle':True,'AB_visible':not baseline,'source_database_unchanged':True,'browser_errors':0,'calls':len(calls)};(out/'acceptance.json').write_text(json.dumps(summary,indent=2));print('PASS',summary)
if __name__=='__main__':run(Path(sys.argv[1]).resolve(),'--baseline' in sys.argv[2:])

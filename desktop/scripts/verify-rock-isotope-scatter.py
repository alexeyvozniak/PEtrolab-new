"""Opt-in built App Chromium + actual Python service; synthetic-only Sr/Nd source fixture.
Usage: PETROLAB_CHROMIUM=/path/to/chrome python desktop/scripts/verify-rock-isotope-scatter.py OUT [--baseline]
Native Windows/Tauri not tested here. No user source data or external requests.
"""
import json,mimetypes,os,sys
from pathlib import Path
from urllib.parse import unquote,urlsplit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'tests')]
from petrolab.ndjson_service import handle_request
from test_rock_isotopes import IsotopeComparisonTests

def run(out,baseline):
    out.mkdir(parents=True,exist_ok=True)
    dist=ROOT/'desktop/dist/client';fixture=IsotopeComparisonTests()
    try:
        fixture.setUp();original=fixture.db.read_bytes(),fixture.src.read_bytes();errors=[];sent=[];last={}
        def bridge(command,args):
            if command=='project_database_path':return str(fixture.db)
            if command!='petrolab_command':raise ValueError(f'Native command outside QA: {command}')
            env=json.loads(json.dumps(args['envelope']));assert env['payload'].get('project_database_path',str(fixture.db))==str(fixture.db)
            sent.append(env['command']);reply=handle_request(env)
            if env['command']=='project.rocks.isotopes.preview' and env['payload'].get('axes'):last['reply']=reply
            return reply
        def asset(route):
            uri=urlsplit(route.request.url);assert uri.hostname=='localhost'
            filename=(dist/(unquote(uri.path).lstrip('/') or 'index.html')).resolve()
            if not filename.is_relative_to(dist) or not filename.is_file():route.abort();return
            route.fulfill(body=filename.read_bytes(),content_type=mimetypes.guess_type(filename)[0] or 'application/octet-stream')
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('PETROLAB_CHROMIUM') or None,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu','--disable-software-rasterizer'])
            page=browser.new_page(viewport={'width':1280,'height':900},device_scale_factor=1)
            page.expose_function('petrolabTestBridge',bridge);page.add_init_script('window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}')
            page.route('**/*',asset);page.on('pageerror',lambda e: errors.append(str(e)));page.goto('http://localhost:8211');page.get_by_role('button',name='Породы',exact=True).click()
            def choose(group,selected):
                page.get_by_role('button',name='Изменить выборку '+group).click();dialog=page.get_by_role('dialog')
                dialog.locator('.rk-choice-list > button').filter(has=page.get_by_text('A',exact=True)).click()
                for aid in selected:dialog.locator('label.rk-assay').filter(has_text=aid).locator('input').check()
                dialog.get_by_role('button',name='Применить · '+str(len(selected))).click()
            choose('A',fixture.ids[:1]);choose('B',fixture.ids[1:]);page.get_by_role('button',name='Изотопия',exact=True).click()
            def confirm(aid,field,basis,ref,slot,read_note=False):
                c=fixture.cells[aid,field]
                page.get_by_role('button',name=f'Открыть {field}: {c["source_name"]} / {c["sheet_name"]} / {c["source_cell"]}, анализ {aid}',exact=True).click()
                editor=page.get_by_role('region',name='Проверка ячейки')
                editor.get_by_label('Форма значения').select_option(basis);editor.get_by_label('Навеска или материал').fill('powder p')
                editor.get_by_label('Кто сверил').fill('Synthetic QA author');editor.get_by_label('Возраст из источника, млн лет').fill('375')
                editor.get_by_label('Референс или методика из источника').fill(ref)
                if read_note:editor.get_by_role('button',name='Показать заметки образца').click()
                note=editor.get_by_role('option',name='Заметка: Lab',exact=False);note.wait_for(state='attached')
                editor.get_by_label('Основание из проекта').select_option(note.get_attribute('value'));editor.get_by_role('button',name=slot,exact=True).click()
            for i,aid in enumerate(fixture.ids[:2]):
                confirm(aid,'87Sr/86Sr(i)','reported_initial_ratio','Rb-Sr method A','Выбрать для X' if i==0 else 'Добавить ячейку без смены осей',read_note=i==0)
                confirm(aid,'εNd(t)','reported_epsilon','epsilon model B','Выбрать для Y' if i==0 else 'Добавить ячейку без смены осей')
            page.get_by_role('button',name='Проверить сопоставимость').click();result=page.get_by_role('region',name='Результат проверки');result.wait_for()
            reply=last['reply']['result'];assert reply['summary']=={'selected_analyses':3,'aligned_analyses':2,'aligned_samples':1}
            assert [(r['x'],r['y']) for r in reply['pairs']]==[(.7,-2.5),(.71,0)];assert reply['excluded'][0]['analysis_id']==fixture.ids[2]
            assert result.get_by_role('button',name='-2.5',exact=True).is_visible();assert result.get_by_role('button',name='0',exact=True).is_visible()
            if baseline:
                assert not result.get_by_role('group',name='Изотопная диаграмма X–Y').count();result.screenshot(path=out/'00-baseline-verified-pairs-no-chart.png')
            else:
                scatter=result.get_by_role('region',name='Диаграмма изотопных пар');chart=scatter.get_by_role('group',name='Изотопная диаграмма X–Y');chart.wait_for()
                assert scatter.get_by_text('375 млн лет',exact=False).count()>=2
                points=chart.locator('[data-isotope-point]');assert points.count()==2
                assert set(points.evaluate_all('e=>e.map(n=>[n.dataset.x,n.dataset.y].join(","))'))=={'0.7,-2.5','0.71,0'}
                assert chart.locator('[data-isotope-point][data-groups="A"]').count()==chart.locator('[data-isotope-point][data-groups="B"]').count()==1
                before_ticks=chart.locator('text').all_text_contents();scatter.screenshot(path=out/'01-both-groups-1280.png')
                scatter.get_by_role('checkbox',name='Показать выборку B').uncheck();assert points.count()==1;assert before_ticks==chart.locator('text').all_text_contents()
                scatter.get_by_role('checkbox',name='Показать выборку B').check();chart.locator('[data-isotope-point][data-groups="B"]').click()
                inspector=scatter.get_by_role('region',name='Исходные значения выбранных точек')
                assert inspector.get_by_text('0.71',exact=True).is_visible();assert inspector.get_by_text('0',exact=True).is_visible();assert inspector.get_by_text(fixture.ids[1],exact=True).is_visible()
                scatter.screenshot(path=out/'02-selected-source-1280.png');page.set_viewport_size({'width':1024,'height':768})
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth');scatter.screenshot(path=out/'03-selected-source-1024.png')
                inspector.get_by_role('button',name='Проверить ячейку Y').click();editor=page.get_by_role('region',name='Проверка ячейки')
                assert editor.get_by_role('heading',name='εNd(t)',exact=False).is_visible();editor.get_by_label('Возраст из источника, млн лет').fill('100')
                assert not page.get_by_role('group',name='Изотопная диаграмма X–Y').count();assert not page.get_by_role('region',name='Результат проверки').count()
            assert not errors,errors;browser.close()
        assert (fixture.db.read_bytes(),fixture.src.read_bytes())==original;assert not any(c.endswith('.save') or c.endswith('.commit') for c in sent)
        summary={'synthetic_fixture':True,'baseline':baseline,'selected':3,'aligned':2,'excluded':1,'protocol_calls':len(sent),'source_database_unchanged':True,'browser_errors':0}
        if not baseline:summary.update({'1280_1024':True,'fixed_axes_after_group_filter':True,'source_point_drilldown':True,'stale_chart_cleared':True})
        (out/'acceptance.json').write_text(json.dumps(summary,indent=2),encoding='utf-8');print(json.dumps(summary,ensure_ascii=False))
    finally:fixture.doCleanups()
if __name__=='__main__':run(Path(sys.argv[1]).resolve(),'--baseline' in sys.argv[2:])

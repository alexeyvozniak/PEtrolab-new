"""Actual Chromium + production React + Python density acceptance.
Usage: PETROLAB_CHROMIUM=/usr/bin/chromium python desktop/scripts/verify-reference-density.py OUT PUBLIC_PACK_DIR
Only native desktop file pickers/transport replaced. Fixture project is synthetic;
the reference pack is the licensed real PANGAEA Cr-spinel observations.
"""
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import sys
from urllib.parse import unquote,urlsplit
from uuid import uuid4

from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"src"))
from petrolab.ndjson_service import handle_request

def run(out,pack):
    out.mkdir(parents=True,exist_ok=True)
    os.environ["PETROLAB_REFERENCE_LIBRARY_DIR"]=str(out/"reference-library")
    dist=ROOT/"desktop/dist/client"
    assert (dist/"index.html").is_file()
    def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
    def rpc(command,**payload):
        response=handle_request(dict(request_id=str(uuid4()),protocol_version="1.0",command=command,payload=payload))
        assert "result" in response,response
        return response["result"]
    source=out/"synthetic_project.csv";db=out/"synthetic_project.sqlite";provenance=out/"density-provenance.json"
    assert not db.exists(),"Use a fresh output directory"
    source.write_text("Analysis,Method,Cr2O3 [wt.%],Al2O3 [wt.%]\nSynthetic_A,EPMA,20,10\nSynthetic_B,EPMA,50,40\nSynthetic_C,EPMA,30,25\n")
    recipe=rpc("import.recipe.suggest",source_path=str(source))["recipe"]
    rpc("import.plan.apply",source_path=str(source),recipe=recipe,project_database_path=str(db))
    axes=rpc("plot_data.catalog",project_database_path=str(db))["axes"]
    keys=[next(item for item in axes if item["field"]==field and item["unit"]=="wt.%") for field in ("Cr2O3","Al2O3")]
    project=rpc("plot_data.query",project_database_path=str(db),kind="binary",axes=keys)
    for aid in project["input_analysis_ids"]:
        rpc("project.rocks.analysis_domain.save",project_database_path=str(db),analysis_id=aid,domain="mineral",author="Synthetic QA",basis="Synthetic fixture; not user data",expected_revision=0)
    before=(sha(db),sha(source),sha(pack/"analyses.ndjson"))
    manifest=json.loads((pack/"manifest.json").read_text())
    assert manifest["dataset_id"]=="pangaea-920972-vienna-epma"
    # The v2 QC revision retains source rows but makes uncertain measurements
    # and observation granularity explicit. Compute independent raw-axis counts
    # from immutable source tokens, not from the service result or UI.
    observations=[json.loads(line) for line in (pack/"analyses.ndjson").read_text().splitlines()]
    measured=[r for r in observations if r.get("observation_kind", "measured")=="measured"]
    def raw_axis(row,field):
        exact=[m for m in row["measurements"] if m["field"]==field and m["unit"]=="wt.%"]
        return len(exact)==1 and exact[0].get("qualifier") is None and exact[0].get("value_kind","measured")=="measured" and isinstance(exact[0].get("value"),(float,int))
    eligible=sum(all(raw_axis(row,f) for f in ("Cr2O3","Al2O3")) for row in measured)
    expected={"2020-vienna-oxide-audited-2027-01-01":(2418,2418),"2020-vienna-oxide-audited-2027-01-01-v2-feot-qc":(2417,2399)}
    assert (len(measured),eligible)==expected[manifest["version"]]
    errors=[];console=[];calls=[];results={}; screenshots=[]
    def bridge(command,args):
        if command=="project_database_path":return str(db)
        if command=="pick_media_folder":return str(pack)
        if command=="pick_plot_export_path":
            assert args.get("name","").endswith(".json"),"Legacy graphic export unexpectedly reached native picker"
            return str(provenance)
        assert command=="petrolab_command",f"Unexpected native call {command}"
        envelope=json.loads(json.dumps(args["envelope"]))
        payload=envelope["payload"]
        assert payload.get("project_database_path",str(db))==str(db)
        if "project_query" in payload:assert payload["project_query"]["project_database_path"]==str(db)
        calls.append(envelope["command"])
        response=handle_request(envelope)
        if envelope["command"]=="reference.density":
            if "result" in response:results["density"]=response["result"]
            else:print("DENSITY RPC ERROR",response.get("error"),"PAYLOAD KEYS",list(payload),"QUERY KEYS",list(payload.get("project_query",{})),"NORMALIZATION",repr(payload.get("project_query",{}).get("normalization")),flush=True)
        return response
    def local_asset(route):
        uri=urlsplit(route.request.url)
        assert uri.hostname=="localhost"
        file=(dist/(unquote(uri.path).lstrip("/") or "index.html")).resolve()
        if not file.is_relative_to(dist) or not file.is_file():route.abort();return
        route.fulfill(body=file.read_bytes(),content_type=mimetypes.guess_type(file)[0] or "application/octet-stream")
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.getenv("PETROLAB_CHROMIUM","/usr/bin/chromium"),args=["--no-sandbox","--disable-dev-shm-usage","--disable-gpu"])
        page=browser.new_page(viewport={"width":1280,"height":900},device_scale_factor=1)
        page.expose_function("petrolabTestBridge",bridge)
        page.add_init_script("window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}")
        page.route("**/*",local_asset)
        page.on("pageerror",lambda error:errors.append(str(error)))
        page.on("console",lambda msg:console.append({"type":msg.type,"text":msg.text}) if msg.type in ("error","warning") else None)
        page.goto("http://localhost:8217")
        page.get_by_role("button",name="Построение",exact=True).click()
        panel=page.locator(".plot-panel").first
        panel.locator("svg.plot-canvas").wait_for()
        panel.get_by_label("Тип диаграммы").select_option("binary")
        for number,field in [(1,"Cr2O3"),(2,"Al2O3")]:
            axis=panel.get_by_label(f"Ось {number}")
            options=axis.locator("option").evaluate_all("els=>els.map(e=>e.value)")
            axis.select_option(next(v for v in options if json.loads(v)[0]==field and json.loads(v)[1]=="wt.%"))
        own=panel.locator(".plot-point").first
        own.wait_for()
        own.press("Enter");own_id=own.get_attribute("data-analysis-id")
        footer=page.locator(".plot-selection-footer")
        assert "Выбранные анализы · 1" in footer.inner_text()
        control=page.locator(".reference-control");control.locator("summary").first.click()
        control.get_by_role("button",name="Подключить один пакет").click()
        label=control.locator("label.reference-dataset").filter(has_text=manifest["title"]).first
        label.wait_for(timeout=15000);label.locator("input").check()
        control.locator(".reference-filter-details summary").click()
        control.get_by_label("Литература: Минерал",exact=True).fill("cr-spinel")
        control.get_by_role("button",name="Применить фильтры").click()
        control.get_by_role("button",name="Показать литературу").click()
        offer=panel.get_by_role("button",name="Построить точный обзор плотности")
        offer.wait_for(timeout=15000)
        assert calls.count("reference.density")==0 and panel.locator(".reference-density-cell").count()==0
        offer.click()
        overview=panel.get_by_role("region",name="Обзор плотности справочных наблюдений")
        try:overview.wait_for(timeout=15000)
        except Exception:
            page.screenshot(path=out/"debug-density-timeout.png")
            print("PANEL",panel.inner_text(),"ERRORS",errors,"CONSOLE",console,"CALLS",calls,flush=True)
            raise
        cells=panel.locator(".reference-density-cell")
        def exact_grid():
            return cells.evaluate_all("els=>({n:els.length,sum:els.reduce((s,e)=>s+Number(e.dataset.densityCount),0),none:els.every(e=>e.getAttribute('pointer-events')==='none')})")
        grid=exact_grid();assert grid["sum"]==eligible and grid["none"]
        assert panel.locator(".reference-point").count()==0
        assert panel.get_attribute("data-reference-state")=="density"
        assert panel.locator(f'[data-analysis-id="{own_id}"]').first.get_attribute("aria-pressed")=="true"
        # Collapse selection sidebar to show the actual graph with legend.
        settings=page.get_by_role("button",name="Раскладка, слои и цвета")
        if settings.is_visible():settings.click()
        panel.locator("svg.plot-canvas").scroll_into_view_if_needed()
        page.screenshot(path=out/"01-density-grid-1280.png")
        screenshots.append("01-density-grid-1280.png")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth+1"),"Unexpected page overflow"
        # In normal mode project marker remains the only selection target.
        # The workspace default can be additive; deliberately choose replace
        # to distinguish an actual accidental selection from intended union.
        page.locator(".plot-toolbar select").nth(1).select_option("replace")
        second=panel.locator(".plot-point").nth(1);second.scroll_into_view_if_needed();second.click()
        selected_id=second.get_attribute("data-analysis-id")
        assert second.get_attribute("aria-pressed")=="true"
        assert "Выбранные анализы · 1" in footer.inner_text()
        overview.get_by_role("button",name="Просмотреть исходные записи в интервале").click()
        assert cells.evaluate_all("els=>els.every(e=>e.getAttribute('pointer-events')==='auto')")
        # The exact peak may differ if synthetic project bounds differ; choose
        # the largest real cell from the current backend result instead.
        top=max(results["density"]["cells"],key=lambda cell:cell["count"])
        peak=panel.locator(f'[data-density-cell="{top["x"]}:{top["y"]}"]')
        peak.scroll_into_view_if_needed();peak.click()
        rows=overview.get_by_role("region",name="Исходные записи интервала")
        rows.get_by_role("button",name="Далее").wait_for(timeout=10000)
        assert rows.locator(".density-row").count()==min(12,top["count"])
        assert "Выбранные анализы · 1" in footer.inner_text()
        assert panel.locator(f'[data-analysis-id="{selected_id}"]').first.get_attribute("aria-pressed")=="true"
        rows.locator(".density-row").first.click()
        inspector=rows.get_by_role("region",name="Карточка опубликованного анализа");inspector.wait_for(timeout=10000)
        assert manifest["version"] in inspector.inner_text() and manifest["doi"] in inspector.inner_text()
        inspector.scroll_into_view_if_needed();page.screenshot(path=out/"02-source-inspector-1280.png")
        screenshots.append("02-source-inspector-1280.png")
        # Narrow viewport: plot + legend and raw source inspector must remain usable.
        page.set_viewport_size({"width":1024,"height":768})
        panel.locator("svg.plot-canvas").scroll_into_view_if_needed();page.screenshot(path=out/"03-density-grid-1024.png")
        screenshots.append("03-density-grid-1024.png")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth+1"),"Unexpected narrow page overflow"
        inspector.scroll_into_view_if_needed();page.screenshot(path=out/"04-source-inspector-1024.png")
        screenshots.append("04-source-inspector-1024.png")
        overview.get_by_role("button",name="Вернуться к отбору своих точек").click()
        assert exact_grid()["none"]
        assert panel.locator(f'[data-analysis-id="{selected_id}"]').first.get_attribute("aria-pressed")=="true"
        overview.get_by_role("button",name="Выгрузить обзор и источники (JSON)").click()
        overview.get_by_text("Сохранены интервалы, точные подсчёты и источники (JSON).",exact=True).wait_for(timeout=10000)
        exported=json.loads(provenance.read_text())
        assert exported["density"]["plottable_total"]==eligible and exported["density"]["total"]==len(measured)
        assert exported["density"]["density_sha256"]==results["density"]["density_sha256"]
        overview.get_by_label("Размер сетки плотности").select_option("16")
        overview.wait_for(timeout=15000)
        page.wait_for_function("document.querySelector('.reference-density-panel select[aria-label=\"Размер сетки плотности\"]')?.value==='16' && document.querySelector('.plot-panel')?.dataset.referenceState==='density'")
        assert exact_grid()["sum"]==eligible and exact_grid()["none"]
        assert not overview.get_by_role("region",name="Исходные записи интервала").count()
        page.set_viewport_size({"width":1280,"height":900})
        panel.locator("svg.plot-canvas").scroll_into_view_if_needed();page.screenshot(path=out/"05-density-16x16-1280.png")
        screenshots.append("05-density-16x16-1280.png")
        overview.get_by_role("button",name="Закрыть обзор",exact=True).click()
        offer.wait_for(timeout=10000)
        assert cells.count()==0 and panel.locator(f'[data-analysis-id="{selected_id}"]').first.get_attribute("aria-pressed")=="true"
        assert calls.count("reference.density")==2
        assert not errors,errors
        assert not [item for item in console if item["type"]=="error"],console
        browser.close()
    assert before==(sha(db),sha(source),sha(pack/"analyses.ndjson"))
    result={"actual_reference_dataset":manifest["dataset_id"],"reference_version":manifest["version"],"measured_records":len(measured),"unknown_granularity_records":len(observations)-len(measured),"real_eligible_records":eligible,"excluded_measured_records":len(measured)-eligible,"initial_grid_cells":grid["n"],
            "peak_cell":top,"own_selection_preserved":True,"normal_selection_pointer_transparent":True,"explicit_cell_inspection":True,
            "grid_resize_exact":True,"license_json_export":True,"project_and_source_unchanged":True,
            "screenshot_viewports":[[1280,900],[1024,768]],"screenshots":screenshots,"native_boundary_substituted":True,"page_errors":errors,"console_warnings":console,"calls":calls}
    (out/"acceptance.json").write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print("PASS",json.dumps(result,ensure_ascii=False))

if __name__=="__main__":run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())

"""Actual production Chromium + NDJSON revision workflow.
Usage: PETROLAB_CHROMIUM=/tmp/chromium python desktop/scripts/verify-reference-version-workflow-ui.py OUT V1_PACK V2_PACK
Synthetic project only; both public Maronia packs are real, immutable, licensed.
"""
import hashlib,json,mimetypes,os,sys
from pathlib import Path
from urllib.parse import unquote,urlsplit
from uuid import uuid4
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"src"))
from petrolab.ndjson_service import handle_request
from petrolab.reference_library import ReferenceLibrary

def run(out,v1,v2):
    out.mkdir(parents=True,exist_ok=True)
    os.environ["PETROLAB_REFERENCE_LIBRARY_DIR"]=str(out/"library")
    dist=ROOT/"desktop/dist/client"
    assert (dist/"index.html").is_file()
    def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
    def key(item):return json.dumps([item["dataset_id"],item["version"]],ensure_ascii=False,separators=(",",":"))
    calls=[]; errors=[];console=[];screens=[]
    def request(command,payload,check=True):
        calls.append(command)
        response=handle_request(dict(request_id=str(uuid4()),protocol_version="1.0",command=command,payload=payload))
        if check:assert "result" in response,response;return response["result"]
        return response
    def rpc(command,**payload):return request(command,payload)
    old_info=rpc("reference.install",path=str(v1))["dataset"];old={k:old_info[k] for k in ("dataset_id","version")}
    assert old_info["analysis_count"]==123
    source=out/"synthetic_project.csv";db=out/"synthetic_project.sqlite"
    assert not db.exists(),"Use a fresh output directory"
    source.write_text("Analysis,Method,TiO2 [wt.%],Al2O3 [wt.%],FeOt [wt.%]\nSynthetic_A,EPMA,20,10,60\nSynthetic_B,EPMA,50,5,50\n")
    recipe=rpc("import.recipe.suggest",source_path=str(source))["recipe"]
    rpc("import.plan.apply",source_path=str(source),recipe=recipe,project_database_path=str(db))
    axes=rpc("plot_data.catalog",project_database_path=str(db))["axes"]
    def query(field1,field2):
        fields=[next(a for a in axes if a["field"]==field and a["unit"]=="wt.%") for field in (field1,field2)]
        q={"kind":"binary","axes":fields,"project_database_path":str(db)}
        p=rpc("plot_data.query",**q);return fields,q,p
    fields,q,projection=query("TiO2","Al2O3")
    for aid in projection["input_analysis_ids"]:
        rpc("project.rocks.analysis_domain.save",project_database_path=str(db),analysis_id=aid,domain="mineral",author="Synthetic QA",basis="Synthetic project fixture",expected_revision=0)
    fields,q,projection=query("TiO2","Al2O3")
    filters={"domain":"mineral","observation_kind":"measured"}
    def comparison(sel,query=q,p=projection,axes=fields):
        return rpc("reference.project",datasets=[sel],filters=filters,axes=[{k:a[k] for k in ("field","unit")} for a in axes],project_query=query,project_projection=p)
    raw_old=comparison(old);assert raw_old["plottable_total"]==119
    layer={k:raw_old[k] for k in ("datasets","filters","reference_projection_sha256","project_projection_sha256")}
    saved=rpc("plot_spec.save",project_database_path=str(db),name="Pinned Maronia original",analysis_ids=projection["input_analysis_ids"],panels=[{"id":str(uuid4()),"kind":"binary","axes":fields,"reference_layer":layer}],colors={})
    old_sqlite=ReferenceLibrary()._filename(old);old_hash=sha(old_sqlite)
    new_info=rpc("reference.install",path=str(v2))["dataset"];newer={k:new_info[k] for k in ("dataset_id","version")}
    assert new_info["analysis_count"]==123 and new_info["source_metadata"]["revision_parent"]=={**old,"data_sha256":old_info["data_sha256"]}
    assert rpc("plot_spec.open",project_database_path=str(db),id=saved["id"])==saved and sha(old_sqlite)==old_hash
    assert rpc("reference.coverage",limit=1)["totals"] is None
    fe_fields,fe_query,fe_projection=query("FeOt","TiO2")
    old_fe=comparison(old,fe_query,fe_projection,fe_fields);new_fe=comparison(newer,fe_query,fe_projection,fe_fields)
    assert old_fe["plottable_total"]==0 and new_fe["plottable_total"]==123
    before=(sha(db),sha(source),sha(v1/"analyses.ndjson"),sha(v2/"analyses.ndjson"),sha(old_sqlite))
    def bridge(command,args):
        if command=="project_database_path":return str(db)
        assert command=="petrolab_command",f"Unexpected native call {command}"
        envelope=json.loads(json.dumps(args["envelope"]))
        payload=envelope["payload"]
        assert payload.get("project_database_path",str(db))==str(db)
        return request(envelope["command"],payload,check=False)
    def local_asset(route):
        uri=urlsplit(route.request.url);assert uri.hostname=="localhost"
        file=(dist/(unquote(uri.path).lstrip("/") or "index.html")).resolve()
        if not file.is_relative_to(dist) or not file.is_file():route.abort();return
        route.fulfill(body=file.read_bytes(),content_type=mimetypes.guess_type(file)[0] or "application/octet-stream")
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.getenv("PETROLAB_CHROMIUM","/tmp/chromium"),args=["--no-sandbox","--disable-dev-shm-usage","--disable-gpu"])
        page=browser.new_page(viewport={"width":1280,"height":900},device_scale_factor=1)
        page.expose_function("petrolabTestBridge",bridge)
        page.add_init_script("window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}")
        page.route("**/*",local_asset)
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.on("console",lambda msg:console.append({"type":msg.type,"text":msg.text}) if msg.type in ("error","warning") else None)
        page.goto("http://localhost:8218")
        page.get_by_role("button",name="Минералы",exact=True).click()
        versions=page.get_by_role("region",name="Выбор редакций для общего покрытия");versions.wait_for(timeout=15000)
        page.get_by_text("Совокупный итог не определён",exact=False).wait_for(timeout=15000)
        assert page.get_by_role("region",name="Покрытие библиотеки").count()==0
        option=page.get_by_label("Каталог: Минерал").locator("option[value='magnetite']")
        assert "·" not in option.inner_text(),"Unresolved alternative releases produced a summed count"
        versions.scroll_into_view_if_needed();page.screenshot(path=out/"01-unresolved-versions-1280.png");screens.append("01-unresolved-versions-1280.png")
        choice=versions.get_by_label("Редакция для покрытия: "+old["dataset_id"])
        choice.select_option(key(newer))
        summary=page.get_by_role("region",name="Покрытие библиотеки");summary.wait_for(timeout=15000)
        assert summary.locator("b").first.inner_text()=="123"
        assert option.inner_text().endswith("63")
        entry=versions.locator(".reference-version-entry").filter(has=page.get_by_text(newer["version"],exact=True)).last
        entry.locator("details summary").click()
        entry.get_by_text("Родительская версия установлена: SHA-256 содержимого совпадает.",exact=True).wait_for()
        assert new_info["source_metadata"]["revision_reason"] in entry.inner_text()
        assert "Природных анализов в сверке: 123" in entry.inner_text()
        assert "Авторский расчёт не является измерением валентности железа" in entry.inner_text()
        entry.scroll_into_view_if_needed();page.screenshot(path=out/"02-revision-evidence-1280.png");screens.append("02-revision-evidence-1280.png")
        page.get_by_label("Версия справочного набора").select_option(key(newer))
        side=page.locator(".reference-library-source");side.wait_for(timeout=10000)
        assert newer["version"] in side.inner_text() and new_info["source_metadata"]["revision_reason"] in side.inner_text()
        page.set_viewport_size({"width":1024,"height":768})
        side.scroll_into_view_if_needed();page.screenshot(path=out/"03-selected-revision-1024.png");screens.append("03-selected-revision-1024.png")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth+1"),"Catalog horizontal overflow"
        page.set_viewport_size({"width":1280,"height":900})
        page.get_by_role("button",name="Построение",exact=True).click()
        panel=page.locator(".plot-panel").first;panel.locator("svg.plot-canvas").wait_for()
        layouts=page.locator(".plot-saved-layouts");layouts.locator("summary").click()
        layouts.get_by_role("button",name="Открыть «Pinned Maronia original»").click()
        panel.locator(".reference-point").first.wait_for(timeout=15000)
        assert panel.locator(".reference-point").count()==119
        assert json.loads(panel.get_attribute("data-reference-layer"))==layer
        panel.locator("svg.plot-canvas").scroll_into_view_if_needed();page.screenshot(path=out/"04-pinned-v1-plot-1280.png");screens.append("04-pinned-v1-plot-1280.png")
        control=page.locator(".reference-control");control.get_by_role("button",name="Скрыть литературу").click()
        for number,field in [(1,"FeOt"),(2,"TiO2")]:
            axis=panel.get_by_label(f"Ось {number}")
            options=axis.locator("option").evaluate_all("els=>els.map(e=>e.value)")
            axis.select_option(next(v for v in options if json.loads(v)[0]==field and json.loads(v)[1]=="wt.%"))
        control.get_by_role("button",name="Показать литературу").click()
        panel.get_by_text("Литература: 0 из 123",exact=False).wait_for(timeout=15000)
        assert panel.locator(".reference-point").count()==0
        opt=control.get_by_role("button",name="Все подходящие · 0",exact=True);opt.wait_for(timeout=15000);assert opt.is_disabled()
        old_label=control.locator("label.reference-dataset").filter(has_text=old["version"]).first
        assert old_label.locator("input").is_checked()
        new_label=control.locator("label.reference-dataset").filter(has_text=newer["version"]).first
        new_label.locator("input").check()
        assert control.locator(".reference-dataset input:checked").count()==1
        assert control.get_by_role("button",name="Показать литературу").is_visible()
        assert panel.locator(".reference-point").count()==0
        control.get_by_text("Выбрана редакция "+newer["version"],exact=False).wait_for()
        control.get_by_role("button",name="Показать литературу").click()
        panel.get_by_text("Литература: 123 из 123",exact=False).wait_for(timeout=15000)
        assert panel.locator(".reference-point").count()==123
        assert json.loads(panel.get_attribute("data-reference-layer"))["datasets"]==[newer]
        panel.locator("svg.plot-canvas").scroll_into_view_if_needed();page.screenshot(path=out/"05-v2-feot-plot-1280.png");screens.append("05-v2-feot-plot-1280.png")
        # A saved original is still immutable and can be reopened after a
        # manual exploratory change to the revision.
        layouts.get_by_role("button",name="Открыть «Pinned Maronia original»").click()
        page.wait_for_function("(layer) => {const e=document.querySelector('.plot-panel');return e?.dataset.referenceState==='ready'&&JSON.stringify(JSON.parse(e.dataset.referenceLayer).datasets)===JSON.stringify(layer.datasets)}",arg=layer,timeout=15000)
        assert json.loads(panel.get_attribute("data-reference-layer"))==layer and panel.locator(".reference-point").count()==119
        assert not errors,errors
        assert not [item for item in console if item["type"]=="error"],console
        browser.close()
    assert rpc("plot_spec.open",project_database_path=str(db),id=saved["id"])==saved
    assert before==(sha(db),sha(source),sha(v1/"analyses.ndjson"),sha(v2/"analyses.ndjson"),sha(old_sqlite))
    result={"actual_dataset":old["dataset_id"],"old_records":123,"new_records":123,"unresolved_coverage_not_doubled":True,"explicit_resolved_total":123,
        "old_pinned_119_points_reopened_exactly":True,"raw_feot_old":0,"raw_feot_new":123,"manual_switch_paused":True,"auto_alternative_not_selected":True,
        "revision_parent_exact_sha":True,"source_apfu_evidence_visible":True,"project_and_old_source_unchanged":True,
        "viewport_checks":[[1280,900],[1024,768]],"screenshots":screens,"native_boundary_substituted":True,"page_errors":errors,"console_warnings":console,"calls":calls}
    (out/"acceptance.json").write_text(json.dumps(result,ensure_ascii=False,indent=2));print("PASS",json.dumps(result,ensure_ascii=False))
if __name__=="__main__":run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve(),Path(sys.argv[3]).resolve())

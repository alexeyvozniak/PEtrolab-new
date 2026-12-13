"""Opt-in browser smoke: actual built React App and Python protocol, disposable synthetic project.
No web service, real user records or remote calls. Native file dialogs/MSI are outside this harness.
Usage: PETROLAB_CHROMIUM=/path/to/chrome python desktop/scripts/verify-rocks-workspace.py <output-dir>
"""
import json
import mimetypes
import os
from pathlib import Path
import sys
from urllib.parse import unquote, urlsplit

from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"src"),str(ROOT/"tests")]
from petrolab.ndjson_service import handle_request
from test_rock_chemistry_compare import ChemicalComparisonTests

def run(out):
    out.mkdir(parents=True,exist_ok=True)
    dist=ROOT/"desktop/dist/client"
    if not (dist/"index.html").is_file(): raise SystemExit("Run the desktop build first.")
    fixture=ChemicalComparisonTests()
    try:
        fixture.setUp()
        f=fixture.f
        before=f.db.read_bytes()
        errors=[];sent=[]
        def bridge(command,args):
            if command=="project_database_path": return str(f.db)
            if command!="petrolab_command": raise ValueError(f"Native call outside QA scope: {command}")
            env=json.loads(json.dumps(args["envelope"]))
            assert env["payload"].get("project_database_path",str(f.db))==str(f.db)
            sent.append(env["command"])
            return handle_request(env)
        def local_asset(route):
            uri=urlsplit(route.request.url)
            assert uri.hostname=="localhost"
            filename=(dist/(unquote(uri.path).lstrip("/") or "index.html")).resolve()
            if not filename.is_relative_to(dist) or not filename.is_file():route.abort();return
            route.fulfill(body=filename.read_bytes(),content_type=mimetypes.guess_type(filename)[0] or "application/octet-stream")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("PETROLAB_CHROMIUM") or None,
                args=["--no-sandbox","--disable-dev-shm-usage","--disable-gpu","--disable-software-rasterizer"])
            page=browser.new_page(viewport={"width":1440,"height":920},device_scale_factor=1)
            page.expose_function("petrolabTestBridge",bridge)
            page.add_init_script("window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}")
            page.route("**/*",local_asset)
            page.on("pageerror",lambda e: errors.append(str(e)))
            page.goto("http://localhost:8211")
            page.get_by_role("button",name="Породы",exact=True).click()
            def select(group,label,aid):
                page.get_by_role("button",name="Изменить выборку "+group).click()
                dialog=page.get_by_role("dialog")
                dialog.locator(".rk-choice-list > button").filter(has=page.get_by_text(label,exact=True)).click()
                if group=="A":
                    assert dialog.locator("label.rk-assay").filter(has_text=f.ids["U1"]).locator("input").is_disabled()
                    page.screenshot(path=out/"02-explicit-selection.png")
                dialog.locator("label.rk-assay").filter(has_text=aid).locator("input").check()
                dialog.get_by_role("button",name="Применить · 1").click()
            select("A","K-17",f.ids["A1"]);select("B","K-17b",f.ids["T1"])
            page.locator(".rk-table").wait_for()
            page.get_by_role("button",name="0",exact=True).wait_for()
            page.screenshot(path=out/"01-measured-A-B.png")
            page.get_by_role("button",name="0",exact=True).click()
            assert "Дословно: 0" in page.get_by_role("dialog").inner_text()
            page.screenshot(path=out/"03-exact-zero-cell.png")
            page.get_by_role("button",name="Закрыть окно").click()
            page.locator(".rk-table thead").get_by_role("button",name="K-17",exact=True).click()
            assert not page.locator(".rk-petro").evaluate("e => e.open")
            page.locator(".rk-petro summary").click()
            assert "описание ещё не добавлено" in page.locator(".rk-petro").inner_text()
            page.screenshot(path=out/"04-specimen-description.png")
            page.get_by_role("button",name="Закрыть окно").click()
            page.get_by_role("button",name="Элементы и РЗЭ",exact=True).click()
            page.get_by_text("В выбранных анализах нет показателей этого раздела",exact=False).wait_for()
            page.screenshot(path=out/"05-missing-trace-elements.png")
            page.get_by_role("button",name="Оксиды",exact=True).click()
            page.locator(".rk-table").wait_for()
            page.get_by_role("button",name="Выбрать оси Харкера").click()
            chooser=page.get_by_role("dialog")
            chooser.get_by_label("Принятый тип и версия").select_option(index=1)
            chooser.get_by_label("Пара измеренных осей").select_option(index=1)
            chooser.get_by_text("К построению: 1 из 1",exact=True).wait_for()
            page.screenshot(path=out/"07-harker-review.png")
            chooser.get_by_role("button",name="Открыть диаграмму").click()
            page.locator(".topbar h2").get_by_text("Построение",exact=True).wait_for()
            page.locator(".plot-canvas svg, svg.plot-canvas").first.wait_for()
            page.screenshot(path=out/"08-existing-plot.png")
            page.get_by_role("button",name="Породы",exact=True).click()
            page.locator(".rk-table").wait_for()
            assert page.get_by_role("button",name="0",exact=True).is_visible()
            page.set_viewport_size({"width":1024,"height":768})
            page.screenshot(path=out/"06-narrow-desktop.png")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.set_viewport_size({"width":390,"height":844})
            page.evaluate("window.scrollTo(0,0)")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert page.get_by_role("button",name="Выбрать оси Харкера").is_visible()
            page.screenshot(path=out/"09-compact-390.png")
            page.get_by_role("button",name="0",exact=True).click()
            assert "Дословно: 0" in page.get_by_role("dialog").inner_text()
            page.screenshot(path=out/"10-compact-source-390.png")
            assert not errors,errors
            browser.close()
        assert "project.rocks.chemistry.compare" in sent and "project.sample.get" in sent
        assert not any(c.endswith("save") or c.endswith("commit") for c in sent)
        assert before==f.db.read_bytes(),"Read-only path altered the project bytes"
        print(f"PASS: actual App shell, raw A/B, 0 + partial/missing data, ineligible material, source cell, sample drawer, Harker hand-off and return, 1440/1024/390, {len(sent)} protocol calls; unchanged project bytes.")
    finally: fixture.doCleanups()

if __name__=="__main__": run(Path(sys.argv[1]).resolve())

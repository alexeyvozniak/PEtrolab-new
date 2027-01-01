"""Opt-in actual React + Python browser acceptance for a local reference package.
Usage: PETROLAB_CHROMIUM=/path/to/chromium python desktop/scripts/verify-reference-overlay.py OUTPUT PACK_DIR
Native Tauri file dialogs replaced with paths to disposable fixture/export; no scientific operations mocked.
Set PETROLAB_CORE_SRC to a separate core checkout while developing the two branches independently.
"""
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import unquote, urlsplit
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
CORE = Path(os.environ.get("PETROLAB_CORE_SRC", ROOT / "src"))
sys.path.insert(0, str(CORE))
from petrolab.ndjson_service import handle_request


def run(out, pack):
    out.mkdir(parents=True, exist_ok=True)
    os.environ["PETROLAB_REFERENCE_LIBRARY_DIR"] = str(out / "reference-library")
    dist = ROOT / "desktop/dist/client"
    assert (dist / "index.html").is_file(), "Build the frontend first"
    fixture = json.loads(subprocess.check_output([sys.executable, str(ROOT / "desktop/tests/reference_overlay_fixture.py"), str(out / "fixture")],
                                                 env={**os.environ, "PYTHONPATH": str(CORE)}, text=True))
    db = Path(fixture["path"])
    source = out / "fixture/test chemistry.csv"
    def checksum(path): return hashlib.sha256(path.read_bytes()).hexdigest()
    before = (checksum(db), checksum(source))
    pack_before = checksum(pack / "analyses.ndjson")
    manifest = json.loads((pack / "manifest.json").read_text())
    calls=[]; errors=[]; export=out / "comparison.svg"; provenance=out / "comparison.json"
    def bridge(command, args):
        if command == "project_database_path": return str(db)
        if command == "pick_media_folder": return str(pack)
        if command == "pick_plot_export_path": return str(provenance if args.get("name", "").endswith(".json") else export)
        assert command == "petrolab_command", f"Unexpected native call {command}"
        envelope = json.loads(json.dumps(args["envelope"]))
        payload = envelope["payload"]
        assert payload.get("project_database_path", str(db)) == str(db)
        if "project_query" in payload: assert payload["project_query"]["project_database_path"] == str(db)
        calls.append(envelope["command"])
        response = handle_request(envelope)
        return response
    def local_asset(route):
        uri = urlsplit(route.request.url)
        assert uri.hostname == "localhost"
        filename = (dist / (unquote(uri.path).lstrip("/") or "index.html")).resolve()
        if not filename.is_relative_to(dist) or not filename.is_file(): route.abort(); return
        route.fulfill(body=filename.read_bytes(), content_type=mimetypes.guess_type(filename)[0] or "application/octet-stream")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("PETROLAB_CHROMIUM") or None,
                                      args=["--no-sandbox","--disable-dev-shm-usage","--disable-gpu"])
        page = browser.new_page(viewport={"width":1440,"height":1024},device_scale_factor=1)
        page.expose_function("petrolabTestBridge", bridge)
        page.add_init_script("window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}")
        page.route("**/*",local_asset)
        page.on("pageerror",lambda error: errors.append(str(error)))
        page.goto("http://localhost:8212")
        page.get_by_role("button", name="Построение", exact=True).click()
        panel = page.locator(".plot-panel").first
        panel.locator("svg.plot-canvas").wait_for()
        panel.get_by_label("Тип диаграммы").select_option("binary")
        for number, field in [(1,"SiO2"),(2,"MgO")]:
            axis=panel.get_by_label(f"Ось {number}")
            options=axis.locator("option").evaluate_all("els=>els.map(e=>({label:e.textContent,value:e.value}))")
            axis.select_option(next(v["value"] for v in options if v["label"].startswith(field+" (") or v["label"].startswith(field+" ·") or json.loads(v["value"])[0]==field))
        first=panel.locator(".plot-point").first
        first.wait_for()
        first.press("Enter")
        first_id=first.get_attribute("data-analysis-id")
        footer=page.locator(".plot-selection-footer")
        assert "Выбранные анализы · 1" in footer.inner_text()
        baseline=panel.locator(".plot-point").evaluate_all("els=>els.map(x=>[x.dataset.analysisId,x.getAttribute('cx'),x.getAttribute('cy')])")
        control=page.locator(".reference-control")
        control.locator("summary").click()
        control.get_by_text("Нет установленных пакетов", exact=False).wait_for()
        page.screenshot(path=out/"01-no-package.png")
        control.get_by_role("button",name="Подключить один пакет").click()
        control.get_by_role("checkbox").first.check()
        control.get_by_role("button",name="Показать литературу").click()
        panel.locator(".reference-point").first.wait_for(timeout=15000)
        count=panel.locator(".reference-point").count()
        assert count>0
        assert "Выбранные анализы · 1" in footer.inner_text()
        chosen=panel.locator(".reference-point").first
        chosen.press("Enter")
        inspector=panel.get_by_role("region",name="Карточка опубликованного анализа")
        inspector.wait_for()
        assert manifest["version"] in inspector.inner_text()
        assert (manifest.get("doi") or manifest["source_url"]) in inspector.inner_text() or "Исходный набор данных" in inspector.inner_text()
        assert "Выбранные анализы · 1" in footer.inner_text()
        page.screenshot(path=out/"02-overlay-inspector-1440.png")
        page.set_viewport_size({"width":1024,"height":768})
        inspector.scroll_into_view_if_needed(); page.screenshot(path=out/"03-overlay-inspector-1024.png")
        page.set_viewport_size({"width":1440,"height":1024})
        panel.get_by_role("button",name="Выгрузить панель").click()
        page.get_by_role("button",name="Сохранить графики").click()
        page.get_by_text("Сохранено:",exact=False).wait_for(timeout=10000)
        content=export.read_text()
        assert "reference-legend" in content and manifest["dataset_id"] in content and "reference-" in content
        control.locator(".reference-filter-details summary").click()
        control.get_by_label("Литература: Минерал").fill("nonexistent-phase-test")
        control.get_by_role("button",name="Применить фильтры").click()
        panel.get_by_text("Литература: 0 из 0",exact=False).wait_for()
        assert panel.locator(".reference-point").count()==0
        page.screenshot(path=out/"04-empty-filter.png")
        control.get_by_label("Литература: Минерал").fill("")
        control.get_by_role("button",name="Применить фильтры").click()
        panel.locator(".reference-point").first.wait_for()
        control.get_by_role("button",name="Скрыть литературу").click()
        assert panel.locator(".reference-point").count()==0
        assert panel.locator(".plot-point").evaluate_all("els=>els.map(x=>[x.dataset.analysisId,x.getAttribute('cx'),x.getAttribute('cy')])")==baseline
        assert "Выбранные анализы · 1" in footer.inner_text()
        first=panel.locator(f'[data-analysis-id="{first_id}"]').first
        assert first.get_attribute("aria-pressed")=="true"
        assert before==(checksum(db),checksum(source)), "Read-only exploratory comparison changed project/source"
        control.get_by_role("button",name="Показать литературу").click()
        panel.locator(".reference-point").first.wait_for()
        panel.get_by_role("button", name="Выгрузить составы и источники (JSON)").click()
        panel.get_by_text("Сохранены составы и источники литературы.",exact=True).wait_for(timeout=10000)
        details=json.loads(provenance.read_text()); assert manifest["dataset_id"] in json.dumps(details)
        layer=json.loads(panel.get_attribute("data-reference-layer"))
        page.locator("article.plot-panel[data-reference-state='ready']").last.wait_for()
        layouts=page.locator(".plot-saved-layouts");layouts.locator("summary").click()
        layouts.get_by_label("Название раскладки").fill("Reference live QA")
        layouts.get_by_role("button",name="Сохранить раскладку").click()
        layouts.get_by_text("Сохранена раскладка",exact=False).wait_for(timeout=10000)
        page.wait_for_timeout(1200)
        page.reload(); page.get_by_role("button",name="Построение",exact=True).click()
        control=page.locator(".reference-control"); control.locator("summary").click()
        control.get_by_role("checkbox").first.wait_for()
        assert control.get_by_role("checkbox").first.is_checked()
        assert control.get_by_role("button",name="Показать литературу").is_enabled()
        assert page.locator(".reference-point").count()==0
        page.screenshot(path=out/"05-restart-pinned-versions.png")
        layouts=page.locator(".plot-saved-layouts");layouts.locator("summary").click()
        layouts.get_by_role("button",name="Открыть «Reference live QA»").click()
        panel=page.locator(".plot-panel").first;panel.locator(".reference-point").first.wait_for(timeout=15000)
        restored=json.loads(panel.get_attribute("data-reference-layer"));assert restored==layer,(restored,layer)
        page.screenshot(path=out/"06-saved-layout-restored.png")
        assert not errors, errors
        browser.close()
    assert before[1]==checksum(source), "Source changed during comparison/save"
    assert pack_before==checksum(pack/"analyses.ndjson"), "Reference original changed"
    assert all(c not in calls for c in ["work_group.create","edit_draft.commit","import.workspace.commit"])
    evidence={"dataset":manifest["dataset_id"],"version":manifest["version"],"reference_points":count,"project_unchanged_before_explicit_save":True,"layout_reopened_exact_hash":True,"json_provenance_exported":True,"source_unchanged":True,"reference_original_unchanged":True,"commands":calls,"native_picker_replaced":True,"browser_errors":errors}
    (out/"acceptance.json").write_text(json.dumps(evidence,ensure_ascii=False,indent=2))
    print("PASS, ",evidence)

if __name__ == "__main__": run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())

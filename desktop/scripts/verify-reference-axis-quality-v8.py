"""Production Chromium verification of opt-in exact raw-axis diagnostics on actual v7→v8 public reference data."""
import hashlib,json,mimetypes,os,sys
from pathlib import Path
from urllib.parse import unquote,urlsplit
from uuid import uuid4
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"src"))
from petrolab.ndjson_service import handle_request
base=ROOT.parent
v7=base/"reference-v7-20270101/delivery-46-reviewed/PetroLab_reference_library_2027-01-01.zip"
v8=base/"reference-v8-20270101/delivery-48-reviewed/PetroLab_reference_library_2027-01-01.zip"

def run(out):
 out.mkdir(parents=True,exist_ok=True)
 os.environ["PETROLAB_REFERENCE_LIBRARY_DIR"]=str(out/"library")
 dist=ROOT/"desktop/dist/client"
 def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
 commands=[];errors=[];console=[];captured={}
 def request(command,payload,check=True):
  commands.append(command)
  response=handle_request(dict(request_id=str(uuid4()),protocol_version="1.0",command=command,payload=payload))
  if "result" in response and command in {"reference.project","reference.density","reference.axis_quality"}:captured[command]=response["result"]
  if check:assert "result" in response,response;return response["result"]
  return response
 def rpc(command,**payload):return request(command,payload)
 assert sha(v8)=="c0a8ea7e220b9b4a52f6f9601382c65e55b6757d37eb062271ca108b3ae855e3"
 for p,n,new in ((v7,46,46),(v8,48,3)):
  b=rpc("reference.install_bundle",path=str(p));assert len(b["datasets"])==n and b["new_count"]==new
  assert rpc("reference.install_bundle",path=str(p),preview_sha256=b["preview_sha256"])["installed_count"]==new
 assert len(rpc("reference.list")["datasets"])==49
 source=out/"synthetic_project.csv";db=out/"synthetic_project.sqlite";assert not db.exists()
 source.write_text("Analysis,CaO [wt.%],MnO [wt.%],Y [ppm],Nb [ppm],Cr2O3 [wt.%],Al2O3 [wt.%]\nSynthetic_A,50,1,25,10,20,10\nSynthetic_B,48,3,40,5,50,40\n")
 recipe=rpc("import.recipe.suggest",source_path=str(source))["recipe"]
 from petrolab.import_preview import semantic_fingerprint
 for field in recipe["sections"][0]["mappings"]:
  if field["target_role"]=="measurement":
   trace="[ppm]" in field["source_header"]
   field.update(method="LA-ICP-MS" if trace else "EPMA",measurement_set="trace" if trace else "major")
 recipe["semantic_fingerprint"]=semantic_fingerprint(recipe)
 rpc("import.plan.apply",source_path=str(source),recipe=recipe,project_database_path=str(db))
 axes=rpc("plot_data.catalog",project_database_path=str(db))["axes"]
 major=[next(a for a in axes if a["field"]==field and a["unit"]=="wt.%") for field in ("CaO","MnO")]
 project=rpc("plot_data.query",project_database_path=str(db),kind="binary",axes=major)
 for aid in project["input_analysis_ids"]:rpc("project.rocks.analysis_domain.save",project_database_path=str(db),analysis_id=aid,domain="mineral",author="Synthetic QA",basis="Synthetic fixture",expected_revision=0)
 before=(sha(db),sha(source),sha(v7),sha(v8))
 def bridge(command,args):
  if command=="project_database_path":return str(db)
  assert command=="petrolab_command",f"Unexpected native call {command}"
  env=json.loads(json.dumps(args["envelope"]));payload=env["payload"]
  assert payload.get("project_database_path",str(db))==str(db)
  return request(env["command"],payload,check=False)
 def local_asset(route):
  uri=urlsplit(route.request.url);assert uri.hostname=="localhost"
  file=(dist/(unquote(uri.path).lstrip("/") or "index.html")).resolve()
  if not file.is_relative_to(dist) or not file.is_file():route.abort();return
  route.fulfill(body=file.read_bytes(),content_type=mimetypes.guess_type(file)[0] or "application/octet-stream")
 with sync_playwright() as pw:
  browser=pw.chromium.launch(executable_path=os.getenv("PETROLAB_CHROMIUM","/tmp/chromium"),args=["--no-sandbox","--disable-dev-shm-usage","--disable-gpu"])
  page=browser.new_page(viewport={"width":1280,"height":920},device_scale_factor=1)
  page.expose_function("petrolabTestBridge",bridge);page.add_init_script("window.__TAURI_INTERNALS__={invoke:(c,a)=>window.petrolabTestBridge(c,a||{})}");page.route("**/*",local_asset)
  page.on("pageerror",lambda e:errors.append(str(e)));page.on("console",lambda msg:console.append({"type":msg.type,"text":msg.text}) if msg.type in ("error","warning") else None)
  page.goto("http://localhost:8219")
  page.get_by_role("button",name="Построение",exact=True).click();panel=page.locator(".plot-panel").first;panel.locator("svg.plot-canvas").wait_for()
  panel.get_by_label("Тип диаграммы").select_option("binary")
  while page.locator(".plot-panel").count()>1:
   page.locator(".plot-panel").last.get_by_role("button",name="Убрать панель").click()
  def choose_axes(x,y,unit):
   for number,field in [(1,x),(2,y)]:
    axis=panel.get_by_label(f"Ось {number}");options=axis.locator("option").evaluate_all("els=>els.map(e=>e.value)")
    axis.select_option(next(v for v in options if json.loads(v)[0]==field and json.loads(v)[1]==unit))
  choose_axes("CaO","MnO","wt.%")
  control=page.locator(".reference-control");control.locator("summary").first.click()
  control.locator(".reference-filter-details summary").click()
  phase=control.get_by_label("Литература: Минерал",exact=True);phase.fill("scheelite")
  method=control.get_by_label("Литература: Метод",exact=True);method.fill("EPMA")
  control.get_by_role("button",name="Применить фильтры").click()
  control.get_by_role("button",name="Все подходящие · 1",exact=True).wait_for(timeout=20000)
  control.get_by_role("button",name="Все подходящие · 1",exact=True).click()
  control.get_by_role("button",name="Показать литературу").click()
  panel.get_by_text("Литература: 46 из 167",exact=False).wait_for(timeout=20000)
  assert panel.locator(".reference-point").count()==46
  raw=captured["reference.project"];assert raw["filters"]["method"]=="EPMA" and raw["excluded_count"]==121
  baseline_status=panel.locator(".reference-panel-status").first.inner_text()
  assert "Не построено: 121" in baseline_status
  assert commands.count("reference.axis_quality")==0
  panel.get_by_role("button",name="Почему справочные записи не построены?").click()
  diagnosis=panel.get_by_role("region",name="Диагностика справочных осей");diagnosis.get_by_text("Диагностика точных осей",exact=True).wait_for(timeout=15000)
  q=captured["reference.axis_quality"];assert (q["total"],q["plottable_total"],q["excluded_count"])==(167,46,121)
  assert q["primary_exclusion_counts"]=={"below_detection_limit":29,"not_applicable":92}
  assert q["dataset_counts"][0]["eligible_measurement_contexts"]==[{"method":"EPMA","measurement_set":None,"total":46,"plottable_total":46,"excluded_count":0}]
  assert "Ниже предела обнаружения" in diagnosis.inner_text() and "Не применимо (помета источника)" in diagnosis.inner_text()
  assert "EPMA" in diagnosis.inner_text() and "одного сообщённого аналитического контекста" in diagnosis.inner_text()
  diagnosis.locator("details summary").click()
  assert diagnosis.get_by_text("MnO · wt.%",exact=True).is_visible()
  diagnosis.scroll_into_view_if_needed();page.screenshot(path=out/"01-epma-exclusion-diagnostics-1280.png")
  page.set_viewport_size({"width":1024,"height":768});diagnosis.scroll_into_view_if_needed();page.screenshot(path=out/"02-epma-exclusion-diagnostics-1024.png")
  assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth+1")
  page.set_viewport_size({"width":1280,"height":920})
  # Explicitly switch method to LA trace. Raw major axes show no matches.
  method.fill("LA-ICP-MS");control.get_by_role("button",name="Применить фильтры").click()
  control.get_by_role("button",name="Все подходящие · 0",exact=True).wait_for(timeout=20000)
  assert control.get_by_role("button",name="Все подходящие · 0",exact=True).is_disabled()
  choose_axes("Y","Nb","ppm")
  control.get_by_role("button",name="Все подходящие · 1",exact=True).wait_for(timeout=20000);control.get_by_role("button",name="Все подходящие · 1",exact=True).click()
  panel.get_by_text("Литература: 153 из 153",exact=False).wait_for(timeout=20000)
  assert panel.locator(".reference-point").count()==153
  trace=captured["reference.project"];assert trace["filters"]["method"]=="LA-ICP-MS" and trace["excluded_count"]==0
  assert not panel.get_by_text("Диагностика точных осей",exact=True).count(),"Old diagnostic remained after axes/context changed"
  panel.get_by_role("button",name="Почему справочные записи не построены?").click()
  diagnosis=panel.get_by_role("region",name="Диагностика справочных осей");diagnosis.get_by_text("Диагностика точных осей",exact=True).wait_for(timeout=15000)
  q2=captured["reference.axis_quality"];assert (q2["total"],q2["plottable_total"],q2["excluded_count"])==(153,153,0)
  assert q2["dataset_counts"][0]["eligible_measurement_contexts"]==[{"method":"LA-ICP-MS","measurement_set":None,"total":153,"plottable_total":153,"excluded_count":0}]
  assert "Все записи по этому отбору подходят." in diagnosis.inner_text()
  diagnosis.scroll_into_view_if_needed();page.screenshot(path=out/"03-la-context-diagnostics-1280.png")
  # Mixed EPMA CaO and LA Nb are deliberately not assembled.
  control.get_by_role("button",name="Скрыть литературу").click()
  phase.fill("cr-spinel");method.fill("EPMA");control.get_by_role("button",name="Применить фильтры").click()
  choose_axes("Cr2O3","Al2O3","wt.%")
  control.get_by_role("button",name="Снять все · 1").click()
  control.get_by_label("Поиск набора").fill("pangaea-920972")
  revised=control.locator("label.reference-dataset").filter(has_text="2020-vienna-oxide-audited-2027-01-01-v2-feot-qc").first
  revised.locator("input").check();control.get_by_role("button",name="Показать литературу").click()
  panel.get_by_role("button",name="Построить точный обзор плотности").click(timeout=15000)
  overview=panel.get_by_role("region",name="Обзор плотности справочных наблюдений");overview.wait_for(timeout=20000)
  d=captured["reference.density"];assert (d["total"],d["plottable_total"],d["excluded_count"])==(2417,2399,18)
  overview.locator("details summary").click()
  overview.scroll_into_view_if_needed();page.screenshot(path=out/"04-calera-revised-quality-2399.png")
  assert d["exclusion_reason_counts"]=={"not_measured":18}
  assert commands.count("reference.axis_quality")==2
  assert not errors,errors;assert not [item for item in console if item["type"]=="error"],console
  browser.close()
 assert before==(sha(db),sha(source),sha(v7),sha(v8))
 result={"active_v8_records":8861,"installed_releases_after_upgrade":49,"scheelite_record_method_epma":{"selected":167,"eligible":46,"excluded":121,"visible_status":baseline_status},
  "scheelite_method_la_icp_ms":{"selected":153,"eligible":153,"excluded":0},"calera_v2_measured":{"selected":2417,"eligible":2399,"excluded":18,"density_reasons":d["exclusion_reason_counts"]},
  "method_filter_exact":True,"raw_opt_in_exact_reasons":{"below_detection_limit":29,"not_applicable":92},"method_contexts_separate":True,"diagnostic_disappears_on_selection_change":True,"opt_in_not_automatic":True,"density_exclusion_reasons_present":True,"no_user_data_changed":True,"page_errors":errors,"console_warnings":console,"calls":commands}
 (out/"audit.json").write_text(json.dumps(result,ensure_ascii=False,indent=2));print("PASS",json.dumps(result,ensure_ascii=False))
if __name__=="__main__":run(Path(sys.argv[1]).resolve())

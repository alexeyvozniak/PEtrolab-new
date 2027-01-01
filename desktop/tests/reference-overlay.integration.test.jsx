// @vitest-environment jsdom
import React, {useState} from "react";
import { afterEach, beforeAll, afterAll, expect, test } from "vitest";
import { cleanup, render, screen, fireEvent, within } from "@testing-library/react";
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync, readFileSync, writeFileSync, mkdirSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { randomUUID, createHash } from "node:crypto";
import { join, resolve } from "node:path";
import { PlotWorkspace } from "../src/PlotWorkspace";
import { referencePreferences } from "../src/referencePreferences";

const core=process.env.PETROLAB_CORE_SRC || resolve("../src");
const available=existsSync(join(core,"petrolab/reference_library.py"));
const python=process.env.PETROLAB_TEST_PYTHON || "python";
const checksum=path=>createHash("sha256").update(readFileSync(path)).digest("hex");
let env, dir, fixture, original, source, pack, manifest, axes, catalog, calls=[];
function request(command,payload){
  const envelope={request_id:randomUUID(),protocol_version:"1.0",command,payload};
  const response=JSON.parse(execFileSync(python,["-m","petrolab.ndjson_service"],{env,input:JSON.stringify(envelope)+"\n",encoding:"utf8",maxBuffer:12e6}).trim());
  calls.push(command);
  if(response.error) throw Error(response.error.message+" "+JSON.stringify(response.error.details));return response.result;
}
function syntheticPack(path){
  mkdirSync(path);
  const measurement=(field,raw,numeric,index,unit="wt.%")=>({field,unit,raw_token:raw,value:numeric,qualifier:numeric===null?"below_detection_limit":null,
    ...(numeric===null?{detection_limit:0.1}:{}),source_cell:`r${index}`,source_header:field});
  const entries=[["P1",41,"20",20],["P2",42,"<0.1",null]].map(([id,si,raw,mg],index)=>({source_record_id:id,source_locator:`table row ${index+2}`,phase:"phlogopite",
    phase_original:"phlogopite",phase_group:"mica",rock:"dunite",method:"EPMA",reference_doi:"10.0000/example",measurements:[measurement("SiO2",String(si),si,1),measurement("MgO",raw,mg,2),measurement("La","2",2,3,"ppm"),measurement("Ce","<0.1",null,4,"ppm"),measurement("Nd","2",2,5,"ppm")]}));
  writeFileSync(join(path,"analyses.ndjson"), entries.map(x=>JSON.stringify(x)).join("\n")+"\n");
  writeFileSync(join(path,"manifest.json"),JSON.stringify({schema_version:1,dataset_id:"synthetic-ui",version:"v1",title:"Synthetic UI fixture",citation:"Synthetic QA only – not empirical data",doi:"10.0000/example",source_url:"https://example.test/fixture",license:"CC0-1.0",license_url:"https://creativecommons.org/publicdomain/zero/1.0/",redistributable:true,data_sha256:checksum(join(path,"analyses.ndjson"))}));
}
function Harness({memory,exportSvg}){
  const [picked,setPicked]=useState([]);
  const plot=React.useCallback(async(kind,axes,layers,normalization)=>{
    const query={project_database_path:fixture.path,analysis_ids:fixture.ids,kind,axes,hidden_analysis_ids:[],hidden_source_ids:[],layers,normalization};
    const result=request("plot_data.query",query);Object.defineProperty(result,"projectQuery",{value:query,enumerable:false});return result;
  },[]);
  const loadCatalog=React.useCallback(async()=>catalog,[]);
  const api=React.useMemo(()=>({list:async()=>request("reference.list",{}),pick:async()=>pack,
    install:async path=>request("reference.install",{path}),project:async payload=>request("reference.project",payload)}),[]);
  return <PlotWorkspace viewMemory={memory} loadCatalog={loadCatalog} loadData={plot} selectedIds={picked} setSelectedIds={setPicked}
    inputIds={fixture.ids} referenceApi={api} onExport={async(svg)=>{exportSvg(svg);return "fixture.svg";}} />;
}
beforeAll(()=>{
  if(!available)return;
  dir=mkdtempSync(join(tmpdir(),"petrolab-ref-ui-"));env={...process.env,PYTHONPATH:core,PETROLAB_REFERENCE_LIBRARY_DIR:join(dir,"library")};
  fixture=JSON.parse(execFileSync(python,["tests/reference_overlay_fixture.py",dir],{env,encoding:"utf8"}));
  original=checksum(fixture.path); source=checksum(join(dir,"test chemistry.csv"));
  pack=process.env.PETROLAB_REFERENCE_FIXTURE_PACK || join(dir,"pack");if(!process.env.PETROLAB_REFERENCE_FIXTURE_PACK)syntheticPack(pack);
  manifest=JSON.parse(readFileSync(join(pack,"manifest.json"),"utf8"));
  catalog=request("plot_data.catalog",{project_database_path:fixture.path,analysis_ids:fixture.ids});axes=["SiO2","MgO"].map(field=>catalog.axes.find(axis=>axis.field===field&&axis.unit==="wt.%"));
});
afterEach(()=>{cleanup();if(available&&fixture){expect(checksum(fixture.path)).toBe(original);expect(checksum(join(dir,"test chemistry.csv"))).toBe(source);}});
afterAll(()=>{if(dir)rmSync(dir,{recursive:true,force:true});});
test.skipIf(!available)("reference RPC compare, source inspection, zero-match filter, direct export, hide, restart use actual Python",async()=>{
  const memory={panels:[{id:"binary",kind:"binary",axes}],views:new Map()};let svg;
  const ui=render(<Harness memory={memory} exportSvg={value=>svg=value}/>);
  fireEvent.click(await screen.findByText("Опубликованные анализы"));
  await screen.findByText(/Нет установленных пакетов/);
  fireEvent.click(screen.getByRole("button",{name:"Подключить один пакет"}));
  const control=ui.container.querySelector(".reference-control");
  const checkbox=await within(control).findByRole("checkbox");fireEvent.click(checkbox);
  const own=ui.container.querySelector(".plot-point");expect(own).toBeTruthy();fireEvent.keyDown(own,{key:"Enter"});
  const originalId=own.dataset.analysisId;
  expect(screen.getByText("Выбранные анализы · 1")).toBeTruthy();
  fireEvent.click(screen.getByRole("button",{name:"Показать литературу"}));
  const marker=(await screen.findAllByRole("button",{name:/^Опубликованный анализ /},{timeout:10000}))[0];fireEvent.click(marker);
  const inspector=await screen.findByRole("region",{name:"Карточка опубликованного анализа"});
  expect(inspector.textContent).toContain(manifest.version);expect(inspector.textContent).toContain(manifest.doi);
  expect(screen.getByText("Выбранные анализы · 1")).toBeTruthy();
  expect(ui.container.querySelector(`[data-analysis-id="${originalId}"]`).getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(screen.getByRole("button",{name:"Выгрузить панель"}));fireEvent.click(screen.getByRole("button",{name:"Сохранить графики"}));
  await screen.findByText(/Сохранено:/);expect(svg).toContain("reference-legend");expect(svg).toContain(manifest.dataset_id);expect(svg).toContain(manifest.doi);
  fireEvent.change(screen.getByLabelText("Литература: Минерал"),{target:{value:"unavailable-synthetic"}});
  fireEvent.click(screen.getByRole("button",{name:"Применить фильтры"}));await screen.findByText(/Литература: 0 из 0/);
  expect(ui.container.querySelectorAll(".reference-point").length).toBe(0);
  fireEvent.click(screen.getByRole("button",{name:"Скрыть литературу"}));
  expect(ui.container.querySelector(`[data-analysis-id="${originalId}"]`).getAttribute("aria-pressed")).toBe("true");
  const persisted=referencePreferences(memory.referenceConfig);ui.unmount();
  const next=render(<Harness memory={{...memory,referenceConfig:persisted}} exportSvg={()=>{}}/>);
  fireEvent.click(await screen.findByText("Опубликованные анализы"));
  expect((await within(next.container.querySelector(".reference-control")).findByRole("checkbox")).checked).toBe(true);
  expect(next.container.querySelectorAll(".reference-point").length).toBe(0);
  expect(calls).toContain("reference.project");expect(calls).not.toContain("work_group.create");
},30000);

test.skipIf(!available)("REE reference line uses fresh Python normalization and gaps, aggregate records require explicit selection", async()=>{
  const tracePack=process.env.PETROLAB_REFERENCE_TRACE_FIXTURE_PACK;
  if(tracePack)pack=tracePack; else {pack=join(dir,"trace-pack");syntheticPack(pack);}
  const traceManifest=JSON.parse(readFileSync(join(pack,"manifest.json"),"utf8"));
  const traceAxes=["La","Ce","Nd"].map(field=>catalog.axes.find(axis=>axis.field===field&&axis.unit==="ppm"));
  const memory={panels:[{id:"ree",kind:"ree_pattern",axes:traceAxes,normalization:"sun_mcdonough_1989_c1_v1"}],views:new Map()};let svg;
  const ui=render(<Harness memory={memory} exportSvg={value=>svg=value}/>);
  fireEvent.click(await screen.findByText("Опубликованные анализы"));
  const control=ui.container.querySelector(".reference-control");
  fireEvent.click(within(control).getByRole("button",{name:"Подключить один пакет"}));
  await within(control).findByTitle(`${traceManifest.title} · ${traceManifest.version}`);
  const label=Array.from(control.querySelectorAll('label.reference-dataset')).find(item=>item.title.includes(traceManifest.title));
  fireEvent.click(label.querySelector('input'));
  if(tracePack){
    fireEvent.change(screen.getByLabelText("Литература: Тип анализа"),{target:{value:"aggregate"}});
    fireEvent.click(screen.getByRole("button",{name:"Применить фильтры"}));
    expect(screen.getByText(/Сейчас выбран слой средних составов/)).toBeTruthy();
  }
  fireEvent.click(screen.getByRole("button",{name:"Показать литературу"}));
  const marker=(await screen.findAllByRole("button",{name:/^Опубликованный анализ /},{timeout:10000}))[0];
  expect(ui.container.querySelectorAll(".reference-series").length).toBeGreaterThan(0);
  fireEvent.click(marker);expect(screen.getByRole("region",{name:"Карточка опубликованного анализа"})).toBeTruthy();
  expect(screen.getByText("Выбранные анализы · 0")).toBeTruthy();
  fireEvent.click(screen.getByRole("button",{name:"Выгрузить панель"}));fireEvent.click(screen.getByRole("button",{name:"Сохранить графики"}));
  await screen.findByText(/Сохранено:/);expect(svg).toContain("reference-legend");expect(svg).toContain("sun_mcdonough_1989_c1_v1");
},30000);

test.skipIf(!available)("an unverified licence cannot reach graphic export even when declared redistributable",async()=>{
  pack=join(dir,"restricted-pack");syntheticPack(pack);
  const path=join(pack,"manifest.json");const restricted=JSON.parse(readFileSync(path,"utf8"));
  Object.assign(restricted,{dataset_id:"synthetic-ui-restricted",title:"Restricted fixture",license:"CC-BY-4.0",license_url:"https://example.test/not-a-license"});
  writeFileSync(path,JSON.stringify(restricted));let svg;
  const ui=render(<Harness memory={{panels:[{id:"binary-only",kind:"binary",axes}],views:new Map()}} exportSvg={value=>svg=value}/>);
  fireEvent.click(await screen.findByText("Опубликованные анализы"));
  const control=ui.container.querySelector(".reference-control");
  fireEvent.click(within(control).getByRole("button",{name:"Подключить один пакет"}));
  await within(control).findByTitle(`${restricted.title} · ${restricted.version}`);
  fireEvent.click(Array.from(control.querySelectorAll('label.reference-dataset')).find(item=>item.title.includes(restricted.title)).querySelector('input'));
  fireEvent.click(screen.getByRole("button",{name:"Показать литературу"}));
  await screen.findAllByRole("button",{name:/^Опубликованный анализ /},{timeout:10000});
  expect(ui.container.querySelector(".plot-panel").dataset.referenceExportable).toBe("false");
  fireEvent.click(screen.getByRole("button",{name:"Выгрузить панель"}));fireEvent.click(screen.getByRole("button",{name:"Сохранить графики"}));
  expect(await screen.findByText(/Одна из лицензий не разрешает распространение/)).toBeTruthy();expect(svg).toBeUndefined();
},30000);

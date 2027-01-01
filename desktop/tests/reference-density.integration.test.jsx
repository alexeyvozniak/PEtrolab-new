// @vitest-environment jsdom
import React,{useState} from "react";
import {afterEach,beforeAll,afterAll,expect,test} from "vitest";
import {cleanup,render,screen,fireEvent,within,waitFor} from "@testing-library/react";
import {execFileSync} from "node:child_process";
import {mkdtempSync,rmSync,readFileSync,writeFileSync,mkdirSync,existsSync} from "node:fs";
import {tmpdir} from "node:os";
import {randomUUID,createHash} from "node:crypto";
import {join,resolve} from "node:path";
import {PlotWorkspace} from "../src/PlotWorkspace";
import {validateReferenceDensity} from "../src/ReferenceDensity";

const core=process.env.PETROLAB_CORE_SRC||resolve("../src");
const available=existsSync(join(core,"petrolab/reference_density.py"));
const python=process.env.PETROLAB_TEST_PYTHON||"python";
const checksum=path=>createHash("sha256").update(readFileSync(path)).digest("hex");
let dir,env,db,source,original,originalSource,catalog,ids,keys,selector,manifest,expected,pack,exportPath;
let calls=[],lastDensity=null,lastRequest=null,lastProject=null,saveCalls=0,graphicCalls=0;
function request(command,payload){
  calls.push(command);
  const envelope={request_id:randomUUID(),protocol_version:"1.0",command,payload};
  const response=JSON.parse(execFileSync(python,["-m","petrolab.ndjson_service"],{env,input:JSON.stringify(envelope)+"\n",encoding:"utf8",maxBuffer:24e6}).trim());
  if(response.error){const error=new Error(response.error.message);error.code=response.error.code;error.details=response.error.details;throw error;}
  return response.result;
}
function synthetic(path){
  mkdirSync(path);
  const records=Array.from({length:2200},(_,i)=>{
    const x=20+(i%40)/2,y=5+(i%30)/2;
    const m=(field,value,cell)=>({field,unit:"wt.%",raw_token:String(value),value,qualifier:null,source_cell:cell,source_header:field});
    return {source_record_id:String(i),source_locator:"SYNTHETIC QA row "+i,phase:"cr-spinel",phase_original:"Synthetic cr-spinel label",phase_group:"spinel",
      domain:"mineral",observation_kind:"measured",method:"EPMA",reference_doi:"10.1234/synthetic",sample:"Synthetic "+i,
      measurements:[m("Cr2O3",x,"B"+(i+2)),m("Al2O3",y,"C"+(i+2))]};
  });
  const data=join(path,"analyses.ndjson");
  writeFileSync(data,records.map(row=>JSON.stringify(row)).join("\n")+"\n");
  writeFileSync(join(path,"manifest.json"),JSON.stringify({schema_version:1,dataset_id:"synthetic-density-ui",version:"1",title:"Synthetic QA only – not empirical data",
    source_url:"https://example.test/fixture",citation:"Synthetic UI fixture",doi:"10.1234/synthetic",
    license:"CC0-1.0",license_url:"https://creativecommons.org/publicdomain/zero/1.0/",redistributable:true,data_sha256:checksum(data)}));
}
function Harness({memory}) {
  const [picked,setPicked]=useState([]);
  const plot=React.useCallback(async(kind,axes,layers,normalization)=>{
    const query={project_database_path:db,analysis_ids:ids,kind,axes,hidden_analysis_ids:[],hidden_source_ids:[],layers,normalization};
    const result=request("plot_data.query",query);Object.defineProperty(result,"projectQuery",{value:query,enumerable:false});lastProject=result;return result;
  },[]);
  const loadCatalog=React.useCallback(async()=>catalog,[]);
  const loadLayouts=React.useCallback(async()=>[],[]);
  const saveLayout=React.useCallback(async()=>{saveCalls++;return {id:"should-not-save"};},[]);
  const api=React.useMemo(()=>({list:async()=>request("reference.list",{}),project:async payload=>request("reference.project",payload),
    density:async payload=>{lastRequest=payload;lastDensity=request("reference.density",payload);return lastDensity;},
    densityRows:async payload=>request("reference.density_rows",payload),
    densityExport:async payload=>request("reference.density_export",{...payload,output_path:exportPath}),open:()=>{}}),[]);
  return <PlotWorkspace viewMemory={memory} loadCatalog={loadCatalog} loadData={plot} selectedIds={picked} setSelectedIds={setPicked}
    inputIds={ids} referenceApi={api} loadLayouts={loadLayouts} saveLayout={saveLayout} onExport={async()=>{graphicCalls++;return "should-not-export.svg";}}/>;
}
beforeAll(()=>{
  if(!available)return;
  dir=mkdtempSync(join(tmpdir(),"petrolab-density-ui-"));env={...process.env,PYTHONPATH:core,PETROLAB_REFERENCE_LIBRARY_DIR:join(dir,"library")};
  source=join(dir,"synthetic project.csv");db=join(dir,"synthetic.sqlite");exportPath=join(dir,"density.json");
  writeFileSync(source,"Analysis,Method,Cr2O3 [wt.%],Al2O3 [wt.%]\nSynthetic_A,EPMA,20,10\nSynthetic_B,EPMA,50,40\n");
  const recipe=request("import.recipe.suggest",{source_path:source}).recipe;
  request("import.plan.apply",{source_path:source,recipe,project_database_path:db});
  catalog=request("plot_data.catalog",{project_database_path:db});
  keys=["Cr2O3","Al2O3"].map(field=>catalog.axes.find(axis=>axis.field===field&&axis.unit==="wt.%"));
  ids=request("plot_data.query",{project_database_path:db,kind:"binary",axes:keys}).input_analysis_ids;
  original=checksum(db);originalSource=checksum(source);
  pack=process.env.PETROLAB_REFERENCE_DENSITY_FIXTURE_PACK||join(dir,"pack");
  if(!process.env.PETROLAB_REFERENCE_DENSITY_FIXTURE_PACK)synthetic(pack);
  manifest=JSON.parse(readFileSync(join(pack,"manifest.json"),"utf8"));
  selector={dataset_id:manifest.dataset_id,version:manifest.version};
  const installed=request("reference.install",{path:pack});expect(installed.installed).toBe(true);
  expected=request("reference.query",{datasets:[selector],filters:{domain:"mineral",observation_kind:"measured",phase:"cr-spinel"},
    axes:keys.map(({field,unit})=>({field,unit})),limit:1}).plottable_total;
  expect(expected).toBeGreaterThan(2000);
  if(process.env.PETROLAB_REFERENCE_DENSITY_FIXTURE_PACK)expect(expected).toBe(2418);
});
afterEach(()=>{cleanup();if(available&&dir){expect(checksum(db)).toBe(original);expect(checksum(source)).toBe(originalSource);}});
afterAll(()=>{if(dir)rmSync(dir,{recursive:true,force:true});});

test.skipIf(!available)("explicit density uses actual Python grid, exact source rows and licensed JSON; project selection and legacy save/export unaffected",async()=>{
  const memory={panels:[{id:"oxide-binary",kind:"binary",axes:keys}],views:new Map(),
    referenceConfig:{enabled:true,datasets:[selector],filters:{phase:"cr-spinel"}}};
  const ui=render(<Harness memory={memory}/>);
  const offer=await screen.findByRole("button",{name:"Построить точный обзор плотности"},{timeout:20000});
  expect(calls.filter(x=>x==="reference.density")).toHaveLength(0);
  expect(ui.container.querySelectorAll(".reference-density-cell")).toHaveLength(0);
  const own=ui.container.querySelector(".plot-point");expect(own).toBeTruthy();
  const ownId=own.dataset.analysisId;fireEvent.keyDown(own,{key:"Enter"});
  expect(screen.getByText("Выбранные анализы · 1")).toBeTruthy();
  fireEvent.click(offer);
  const panel=await screen.findByRole("region",{name:"Обзор плотности справочных наблюдений"},{timeout:20000});
  expect(ui.container.querySelector(".plot-panel").dataset.referenceState).toBe("density");
  expect(ui.container.querySelector(".plot-panel").dataset.referenceLayer).toBeUndefined();
  expect(ui.container.querySelectorAll(".reference-point")).toHaveLength(0);
  const grid=()=>Array.from(ui.container.querySelectorAll(".reference-density-cell"));
  expect(grid().reduce((n,cell)=>n+Number(cell.dataset.densityCount),0)).toBe(expected);
  expect(grid().every(cell=>cell.getAttribute("pointer-events")==="none")).toBe(true);
  expect(ui.container.querySelector(`[data-analysis-id="${ownId}"]`).getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByText("Выбранные анализы · 1")).toBeTruthy();
  expect(screen.getByRole("button",{name:"Выгрузить панель"}).disabled).toBe(true);
  const exactPayload=lastRequest;
  expect(validateReferenceDensity(lastDensity,exactPayload,lastProject,32)).toBe(lastDensity);
  const broken=structuredClone(lastDensity);broken.cells[0].count++;
  expect(()=>validateReferenceDensity(broken,exactPayload,lastProject,32)).toThrow();
  fireEvent.click(within(panel).getByRole("button",{name:"Просмотреть исходные записи в интервале"}));
  expect(grid().every(cell=>cell.getAttribute("pointer-events")==="auto")).toBe(true);
  const peak=grid().reduce((a,b)=>Number(a.dataset.densityCount)>Number(b.dataset.densityCount)?a:b);
  const peakCount=Number(peak.dataset.densityCount);
  fireEvent.click(peak);
  const rows=await screen.findByRole("region",{name:"Исходные записи интервала"});
  await waitFor(()=>expect(rows.querySelectorAll(".density-row").length).toBe(Math.min(12,peakCount)),{timeout:10000});
  const firstText=rows.querySelector(".density-row").textContent;
  fireEvent.click(rows.querySelector(".density-row"));
  const inspector=await screen.findByRole("region",{name:"Карточка опубликованного анализа"});
  expect(inspector.textContent).toContain(manifest.version);expect(inspector.textContent).toContain("Cr2O3");
  expect(screen.getByText("Выбранные анализы · 1")).toBeTruthy();
  if(peakCount>12){
    fireEvent.click(within(rows).getByRole("button",{name:"Далее"}));
    await waitFor(()=>expect(rows.querySelector(".density-row")?.textContent).not.toBe(firstText),{timeout:10000});
  }
  expect(calls).toContain("reference.density_rows");
  fireEvent.click(within(panel).getByRole("button",{name:"Вернуться к отбору своих точек"}));
  expect(grid().every(cell=>cell.getAttribute("pointer-events")==="none")).toBe(true);
  fireEvent.click(within(panel).getByRole("button",{name:"Выгрузить обзор и источники (JSON)"}));
  await screen.findByText(/Сохранены интервалы/,{},{timeout:10000});
  const exported=JSON.parse(readFileSync(exportPath,"utf8"));
  expect(exported.density.plottable_total).toBe(expected);
  expect(exported.density.density_sha256).toBe(lastDensity.density_sha256);
  expect(exported.density.dataset_metadata[0].license).toBe(manifest.license);
  // Graphics and point snapshots must not silently capture the overview.
  fireEvent.click(screen.getByText("Сохранённые раскладки"));
  fireEvent.change(screen.getByLabelText("Название раскладки"),{target:{value:"Density must not save as points"}});
  fireEvent.click(screen.getByRole("button",{name:"Сохранить раскладку"}));
  await screen.findByText(/Сохранение раскладки с обзором плотности пока недоступно/);
  expect(saveCalls).toBe(0);
  fireEvent.click(screen.getByRole("button",{name:"Выгрузить раскладку"}));
  fireEvent.click(screen.getByRole("button",{name:"Сохранить графики"}));
  await screen.findByText(/Графический экспорт обзора плотности пока недоступен/);
  expect(graphicCalls).toBe(0);
  // Change grid resolution: prompt remains explicit, exact count unchanged,
  // previous raw-cell state cannot be shown.
  fireEvent.change(screen.getByLabelText("Размер сетки плотности"),{target:{value:"16"}});
  await waitFor(()=>expect(lastDensity.binning.bins_x).toBe(16),{timeout:10000});
  await waitFor(()=>expect(ui.container.querySelector(".plot-panel").dataset.referenceState).toBe("density"),{timeout:10000});
  expect(grid().reduce((n,cell)=>n+Number(cell.dataset.densityCount),0)).toBe(expected);
  expect(screen.queryByRole("region",{name:"Исходные записи интервала"})).toBeNull();
  fireEvent.click(screen.getByRole("button",{name:"Закрыть обзор"}));
  await screen.findByRole("button",{name:"Построить точный обзор плотности"});
  expect(grid()).toHaveLength(0);
  expect(ui.container.querySelector(`[data-analysis-id="${ownId}"]`).getAttribute("aria-pressed")).toBe("true");
  expect(calls.filter(x=>x==="reference.density").length).toBe(2);
},60000);

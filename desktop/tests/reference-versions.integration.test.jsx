// @vitest-environment jsdom
import React,{useState} from "react";
import {afterEach,beforeAll,afterAll,expect,test} from "vitest";
import {cleanup,render,screen,fireEvent,within,waitFor} from "@testing-library/react";
import {execFileSync} from "node:child_process";
import {mkdtempSync,rmSync,readFileSync,writeFileSync,mkdirSync,existsSync} from "node:fs";
import {tmpdir} from "node:os";
import {randomUUID,createHash} from "node:crypto";
import {join,resolve} from "node:path";
import {ReferenceLibraryWorkspace} from "../src/ReferenceLibraryWorkspace";
import {ReferenceControl} from "../src/ReferenceOverlay";
import {datasetKey} from "../src/referencePreferences";
import {compatibleWithPinned,revisionParent,versionChoiceOptions,resolveVersionScope,conflictingSelectedVersion} from "../src/referenceVersions";

const core=process.env.PETROLAB_CORE_SRC||resolve("../src"),available=existsSync(join(core,"petrolab/reference_library.py")),python=process.env.PETROLAB_TEST_PYTHON||"python";
const checksum=path=>createHash("sha256").update(readFileSync(path)).digest("hex");
let dir,env,old,newer,oldInfo,newInfo,records,reason,real=false;
function request(command,payload){
  const envelope={request_id:randomUUID(),protocol_version:"1.0",command,payload};
  const response=JSON.parse(execFileSync(python,["-m","petrolab.ndjson_service"],{env,input:JSON.stringify(envelope)+"\n",encoding:"utf8",maxBuffer:24e6}).trim());
  if(response.error){const err=new Error(response.error.message);err.code=response.error.code;err.details=response.error.details;throw err;}
  return response.result;
}
function synthetic(path,version,parent){
  mkdirSync(path);
  const rows=Array.from({length:3},(_,i)=>({source_record_id:String(i),source_locator:"QA only row "+i,phase:"magnetite",phase_original:"Synthetic mt label",phase_group:"spinel",
    domain:"mineral",observation_kind:"measured",method:"EPMA",reference_doi:"10.1234/synthetic",sample:"Synthetic "+i,
    measurements:[{field:"TiO2",unit:"wt.%",raw_token:"30",value:30,qualifier:null,source_cell:"B"+i,source_header:"TiO2"},
      {field:"Al2O3",unit:"wt.%",raw_token:"4",value:4,qualifier:null,source_cell:"C"+i,source_header:"Al2O3"},
      {field:parent?"FeOt":"FeO",unit:"wt.%",raw_token:"55",value:55,qualifier:null,source_cell:"D"+i,source_header:"FeO",...(parent?{reported_fe_form:"FeOt"}:{})}]}));
  const data=join(path,"analyses.ndjson");writeFileSync(data,rows.map(r=>JSON.stringify(r)).join("\n")+"\n");
  const manifest={schema_version:1,dataset_id:"synthetic-maronia",version,title:"Synthetic revision UI fixture only",
    source_url:"https://example.test/fixture",citation:"Synthetic citation, not measured source",doi:"10.1234/synthetic",license:"CC0-1.0",license_url:"https://creativecommons.org/publicdomain/zero/1.0/",redistributable:true,data_sha256:checksum(data),
    source_metadata:parent?{revision_parent:parent,revision_reason:"Synthetic revision reason",review_date:"2027-01-01",
      author_apfu_evidence:{confirmed_natural_analyses:3,matched_source_rows:3,linked_apfu_rows:6,source_derived_not_measured_valence:true,source_url:"https://example.test/apfu.xlsx"}}:{"change_description":"Synthetic old version"}};
  writeFileSync(join(path,"manifest.json"),JSON.stringify(manifest));return manifest;
}
const axes=["TiO2","Al2O3"].map(field=>({field,unit:"wt.%"}));
const filters={domain:"mineral",observation_kind:"measured"};
const api={coverage:async payload=>request("reference.coverage",payload),query:async payload=>request("reference.query",payload),list:async()=>request("reference.list",{}),facets:async payload=>request("reference.facets",payload),open:async()=>{}};
beforeAll(()=>{
  if(!available)return;
  dir=mkdtempSync(join(tmpdir(),"petrolab-versions-ui-"));env={...process.env,PYTHONPATH:core,PETROLAB_REFERENCE_LIBRARY_DIR:join(dir,"library")};
  const v1=process.env.PETROLAB_MARONIA_V1_PACK||join(dir,"v1"),v2=process.env.PETROLAB_MARONIA_V2_PACK||join(dir,"v2");
  real=Boolean(process.env.PETROLAB_MARONIA_V1_PACK&&process.env.PETROLAB_MARONIA_V2_PACK);
  if(!real){const parent=synthetic(v1,"1");synthetic(v2,"2",{dataset_id:parent.dataset_id,version:parent.version,data_sha256:parent.data_sha256});}
  oldInfo=request("reference.install",{path:v1}).dataset;newInfo=request("reference.install",{path:v2}).dataset;
  old={dataset_id:oldInfo.dataset_id,version:oldInfo.version};newer={dataset_id:newInfo.dataset_id,version:newInfo.version};
  records=oldInfo.analysis_count;expect(newInfo.analysis_count).toBe(records);if(real)expect(records).toBe(123);
  reason=newInfo.source_metadata.revision_reason;
  expect(request("reference.coverage",{limit:1}).totals).toBeNull();
});
afterEach(()=>cleanup());
afterAll(()=>{if(dir)rmSync(dir,{recursive:true,force:true});});

test.skipIf(!available)("library shows actual revision evidence, exact choices, no duplicate option counts, and pinned source transfer",async()=>{
  let compare;
  const ui=render(<ReferenceLibraryWorkspace api={api} canCompare={true} onCompare={value=>compare=value}/>);
  const versionRegion=await screen.findByRole("region",{name:"Выбор редакций для общего покрытия"},{timeout:20000});
  await screen.findByText(/Совокупный итог не определён/);
  const mineral=screen.getByLabelText("Каталог: Минерал");
  const option=within(mineral).getByRole("option",{name:/^Магнетит/});
  expect(option.textContent).not.toMatch(/·\s*\d+/);
  const v2Entry=Array.from(versionRegion.querySelectorAll(".reference-version-entry")).find(node=>node.querySelector("b").textContent===newer.version);
  fireEvent.click(within(v2Entry).getByText("Причина пересмотра и доказательства"));
  expect(within(v2Entry).getByText(/Родительская версия установлена: SHA-256 содержимого совпадает/)).toBeTruthy();
  expect(within(v2Entry).getByText(reason,{exact:false})).toBeTruthy();
  expect(within(v2Entry).getByText(/Авторский расчёт не является измерением валентности/)).toBeTruthy();
  expect(within(v2Entry).getByText(new RegExp(`Природных анализов в сверке: ${records}`))).toBeTruthy();
  const scope=within(versionRegion).getByLabelText(`Редакция для покрытия: ${old.dataset_id}`);
  fireEvent.change(scope,{target:{value:datasetKey(old)}});
  let summary=await screen.findByRole("region",{name:"Покрытие библиотеки"},{timeout:20000});
  expect(summary.querySelector("b").textContent).toBe(String(records));
  expect(scope.value).toBe(datasetKey(old));
  expect(screen.getByText(/Общее покрытие по явно выбранным редакциям/)).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Версия справочного набора"),{target:{value:datasetKey(newer)}});
  await waitFor(()=>expect(ui.container.querySelector(".reference-library-source")?.textContent).toContain(newer.version),{timeout:10000});
  expect(ui.container.querySelector(".reference-library-source").textContent).toContain(reason);
  const table=await screen.findByRole("table",{name:"Покрытие по фазам и источникам"});
  const row=within(table).getAllByRole("row").slice(1)[0];
  expect(row.textContent).toContain(newer.version);
  fireEvent.click(within(row).getByRole("button",{name:"Записи"}));
  await waitFor(()=>expect(ui.container.querySelectorAll(".reference-library-records button").length).toBeGreaterThan(0),{timeout:20000});
  fireEvent.click(ui.container.querySelector(".reference-library-records button"));
  expect((await screen.findByRole("region",{name:"Карточка опубликованного анализа"})).textContent).toContain("FeOt");
  fireEvent.click(within(row).getByRole("button",{name:"Сравнить"}));
  expect(compare.datasets).toEqual([newer]);
  fireEvent.change(screen.getByLabelText("Версия справочного набора"),{target:{value:""}});
  await waitFor(()=>expect(screen.getByLabelText(`Редакция для покрытия: ${old.dataset_id}`).value).toBe(datasetKey(old)),{timeout:20000});
  summary=await screen.findByRole("region",{name:"Покрытие библиотеки"});
  expect(summary.querySelector("b").textContent).toBe(String(records));
  fireEvent.change(screen.getByLabelText(`Редакция для покрытия: ${old.dataset_id}`),{target:{value:datasetKey(newer)}});
  await waitFor(()=>expect(screen.getByRole("table",{name:"Покрытие по фазам и источникам"}).textContent).toContain(newer.version),{timeout:20000});
  expect(screen.getByRole("region",{name:"Покрытие библиотеки"}).querySelector("b").textContent).toBe(String(records));
  fireEvent.click(screen.getByRole("button",{name:"Сбросить выбор редакций"}));
  await screen.findByText(/Совокупный итог не определён/);
},60000);

test.skipIf(!available)("plot control preserves explicit old version in all-compatible, explicitly pauses overlay on switching",async()=>{
  const onDatasets=()=>{};
  function Harness(){
    const [config,setConfig]=useState({datasets:[old],filters:{},enabled:true});
    return <><output aria-label="Текущая конфигурация">{JSON.stringify(config)}</output><ReferenceControl api={api} config={config} setConfig={setConfig} onDatasets={onDatasets} scopePanels={[{id:"p",kind:"binary",axes}]}/></>;
  }
  const ui=render(<Harness/>);
  const control=await screen.findByText(/Установлены разные редакции/,{},{timeout:20000});
  const read=()=>JSON.parse(screen.getByLabelText("Текущая конфигурация").textContent);
  const chosen=()=>Array.from(ui.container.querySelectorAll("label.reference-dataset input:checked"));
  expect(chosen()).toHaveLength(1);
  expect(read().datasets).toEqual([old]);
  const all=await screen.findByRole("button",{name:"Все подходящие · 1"},{timeout:20000});
  expect(all.disabled).toBe(false);fireEvent.click(all);
  expect(read().datasets).toEqual([old]);expect(read().enabled).toBe(true);
  const revised=Array.from(ui.container.querySelectorAll("label.reference-dataset")).find(node=>node.title.endsWith(" · "+newer.version));
  expect(revised.textContent).toContain("Выбор заменит другую редакцию");
  const evidence=revised.parentElement.querySelector("details.reference-revision-evidence");
  fireEvent.click(evidence.querySelector("summary"));
  expect(evidence.textContent).toContain(reason);expect(evidence.textContent).toContain("SHA-256 содержимого совпадает");
  fireEvent.click(revised.querySelector("input"));
  expect(chosen()).toHaveLength(1);expect(read().datasets).toEqual([newer]);expect(read().enabled).toBe(false);
  expect(screen.getByText(/Выбрана редакция .*Включите литературный слой после проверки/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button",{name:"Показать литературу"}));
  expect(read().enabled).toBe(true);
  // Current selection is single exact version, not an automatic latest pin.
  const prior=Array.from(ui.container.querySelectorAll("label.reference-dataset")).find(node=>node.title.endsWith(" · "+old.version));
  fireEvent.click(prior.querySelector("input"));
  expect(read().datasets).toEqual([old]);expect(read().enabled).toBe(false);
},60000);

test("revision link validates exact parent and never auto-picks an alternative; ambiguous option counts stay unknown",()=>{
 const a={dataset_id:"x",version:"a",data_sha256:"1".repeat(64),coverage:{dimensions:{phase:[{value:"magnetite",count:5}]}}};
 const b={dataset_id:"x",version:"b",data_sha256:"2".repeat(64),source_metadata:{revision_parent:{dataset_id:"x",version:"a",data_sha256:a.data_sha256}},coverage:{dimensions:{phase:[{value:"magnetite",count:5}]}}};
 const unrelated={dataset_id:"y",version:"1",data_sha256:"3".repeat(64)};
 const catalog=[a,b,unrelated];
 expect(revisionParent(b,catalog).status).toBe("matched");
 expect(revisionParent(b,[b]).status).toBe("not_installed");
 expect(revisionParent(b,[{...a,data_sha256:"4".repeat(64)},b]).status).toBe("checksum_mismatch");
 expect(resolveVersionScope(catalog,{}).selectors).toBeNull();
 expect(resolveVersionScope(catalog,{x:datasetKey(a)}).selectors).toEqual([{dataset_id:"x",version:"a"},{dataset_id:"y",version:"1"}]);
 expect(resolveVersionScope([b,unrelated],{x:datasetKey(a)}).selectors).toBeNull();
 const c={dataset_id:"y",version:"2",data_sha256:"4".repeat(64)};
 expect(resolveVersionScope([a,b,unrelated,c],{x:datasetKey(a)}).selectors).toBeNull();
 expect(resolveVersionScope([a,b,unrelated,c],{x:datasetKey(a),y:datasetKey(c)}).selectors).toEqual([{dataset_id:"x",version:"a"},{dataset_id:"y",version:"2"}]);
 expect(resolveVersionScope([{dataset_id:"constructor",version:"1"}],{}).selectors).toEqual([{dataset_id:"constructor",version:"1"}]);
 expect(versionChoiceOptions({datasets:catalog,totals:null}).phase).toEqual([{value:"magnetite",count:null}]);
 expect(compatibleWithPinned([b,unrelated],[a],catalog,new Map([[datasetKey(a),{plottable_total:0}]]),true)).toEqual([{dataset_id:"y",version:"1"}]);
 expect(compatibleWithPinned([b,unrelated],[],catalog,new Map(),true)).toEqual([{dataset_id:"y",version:"1"}]);
 expect(conflictingSelectedVersion({...unrelated,data_sha256:a.data_sha256},[a],catalog)).toEqual(a);
});

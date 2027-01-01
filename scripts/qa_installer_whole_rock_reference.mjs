// Native AT: isolated, synthetic, mandatory after the old native rock test.
// The exported scenario is also runnable with a strictly separate cloud preflight driver.
import assert from "node:assert/strict";
import {execFileSync,spawnSync} from "node:child_process";
import {createHash} from "node:crypto";
import {existsSync} from "node:fs";
import {mkdir,readFile} from "node:fs/promises";
import {join} from "node:path";
import {fileURLToPath} from "node:url";
const hash=bytes=>createHash("sha256").update(bytes).digest("hex");
const bulkPin={dataset_id:"native-qa-bulk",version:"1"};
const mineralPins=[{dataset_id:"native-qa-mineral-first",version:"1"},{dataset_id:"native-qa-mineral-second",version:"1"}];
const panel='[aria-label="Результат валового сравнения"]';
const rockScope='[aria-label="Сравнить валовые породы с публикациями"]';

export async function runReferenceComparisons({fixture,evaluate,screenshot,pid,until,click,saveExport}) {
  const button=(label)=>click(evaluate,label);
  const own=[fixture.samples.S1.analysis_id,fixture.samples.S2.analysis_id].sort();
  const select=async(scope,caption,value,axisField=null,unit="wt.%")=>until("select "+caption+" "+value,()=>evaluate((scope,caption,value,axisField,unit)=>{
    const node=document.querySelector(scope)?.querySelector('select[aria-label="'+caption+'"]');
    if(!node||node.disabled)return false;
    const item=[...node.options].find(o=>{
      if(!axisField)return o.value===value;
      try{const a=JSON.parse(o.value);return a[0]===axisField&&a[1]===unit;}catch{return false;}
    });
    if(!item||item.disabled)return false;
    node.value=item.value;node.dispatchEvent(new Event("change",{bubbles:true}));return true;
  },scope,caption,value,axisField,unit));
  const chooseExact=(scope,caption,key)=>select(scope,caption,JSON.stringify(key));
  const build=()=>button("Построить сравнение");
  const markerState=()=>evaluate(scope=>{
    const node=document.querySelector(scope);
    if(!node)return false;
    return {
      pins:[...node.querySelectorAll(".reference-point")].map(p=>JSON.parse(p.dataset.referenceRecord)),
      own:[...new Set([...node.querySelectorAll(".plot-point")].map(p=>p.dataset.analysisId))].sort(),
      references:node.querySelectorAll(".reference-point").length,
      series:node.querySelectorAll(".reference-series").length,
      refHash:node.dataset.referenceSha256,
      projectHash:node.dataset.projectSha256,
      status:node.querySelector(".reference-panel-status strong")?.textContent,
    };
  },panel);
  const bulkResult=async(expected,count,pattern=false)=>{
    const state=await until("native bulk projection "+expected.join(","),async()=>{
      const v=await markerState();if(!v||!v.refHash||!v.projectHash||JSON.stringify(v.own)!==JSON.stringify(own))return false;
      const records=[...new Set(v.pins.map(p=>p[2]))].sort();
      return JSON.stringify(records)===JSON.stringify([...expected].sort())&&v.pins.every(p=>p[0]===bulkPin.dataset_id&&p[1]===bulkPin.version)
        &&(pattern?v.series===count:v.references===count)?v:false;
    });
    assert.match(state.refHash,/^[a-f0-9]{64}$/);assert.match(state.projectHash,/^[a-f0-9]{64}$/);
    return state;
  };
  const capture=async (name,selector)=>{await evaluate(s=>document.querySelector(s)?.scrollIntoView({block:"start"}),selector);await screenshot(name);};

  await button("Породы");
  for(const [side,label] of [["A","S1"],["B","S2"]]){
    const target=fixture.samples[label];
    await button("Изменить выборку "+side);
    await until("native exact bulk Sample "+side,()=>evaluate((sampleId,label)=>{
      const matches=[...document.querySelectorAll('dialog[open] .rk-choice-list button')]
        .filter(b=>b.querySelector("strong")?.textContent===label&&b.querySelector("small")?.textContent.endsWith(" · "+sampleId));
      if(matches.length!==1)return false;matches[0].click();return true;
    },target.sample_id,label));
    await until("native whole-rock assay "+side,()=>evaluate(id=>{
      const row=[...document.querySelectorAll('dialog[open] label.rk-assay')].find(r=>[...r.querySelectorAll("small")].some(s=>s.textContent==="ID: "+id));
      const box=row?.querySelector("input");
      if(!box||box.disabled||![...row.querySelectorAll("small")].some(s=>s.textContent==="Валовая проба"))return false;
      if(!box.checked)box.click();return true;
    },target.analysis_id));
    await button("Применить · 1");
  }
  await button("Сравнить с публикациями");
  const installedVersions=await until("whole-rock source list excludes mineral and derived",()=>evaluate(scope=>{
    const s=document.querySelector(scope)?.querySelector('select[aria-label="Источник и редакция валовых анализов"]');
    if(!s||s.options.length<3)return false;
    return [...s.options].map(o=>o.value).filter(Boolean).map(value=>JSON.parse(value)).sort((a,b)=>a[1].localeCompare(b[1]));
  },rockScope));
  assert.deepEqual(installedVersions,[["native-qa-bulk","1"],["native-qa-bulk","2"]]);
  await chooseExact(rockScope,"Источник и редакция валовых анализов",["native-qa-bulk","1"]);
  await select(rockScope,"Валовая ось X",null,"MgO");
  await select(rockScope,"Валовая ось Y",null,"CaO");
  await build();
  const xy=await bulkResult(["bulk-A","bulk-B"],2);
  await capture("AT-rock-reference-native-binary",panel);
  const xyExport=await saveExport(evaluate,pid,"AT-rock-reference-native-binary.json",xy);
  await select(rockScope,"Регион в источнике","QA Site A");await build();
  await bulkResult(["bulk-A"],1);
  await select(rockScope,"Регион в источнике","");
  await select(rockScope,"Вид сравнения пород","ree_pattern");
  await chooseExact(rockScope,"Контекст валового профиля",["ICP-MS","trace"]);
  await select(rockScope,"Эталон валового профиля","sun_mcdonough_1989_c1_v1");
  await build();
  const ree=await bulkResult(["bulk-A","bulk-B"],2,true);
  assert.equal(ree.references,8,"La/Ce/Nd/Lu are measured; omitted Gd/Yb must produce no markers");
  await capture("AT-rock-reference-native-ree",panel);
  const reeExport=await saveExport(evaluate,pid,"AT-rock-reference-native-ree.json",ree);

  // Independent mineral overlay search: use the confirmed synthetic mineral
  // analysis alone, not the previously selected rock cohorts.
  await button("Анализы");
  await until("select only known mineral analysis",()=>evaluate(()=>{
    const box=document.querySelector('tbody input[aria-label="Выбрать E"]');
    if(!box||box.disabled)return false;if(!box.checked)box.click();return true;
  }));
  await button("Диаграммы отбора");
  await until("first ordinary plot available",()=>evaluate(()=>!!document.querySelector(".plot-workspace .plot-panel .plot-point")));
  const scope=await until("binary panel id",()=>evaluate(()=>document.querySelector(".plot-workspace .plot-panel")?.id));
  const plot="#"+scope;
  await select(plot,"Тип диаграммы","binary");
  await select(plot,"Ось 1",null,"MgO");
  await select(plot,"Ось 2",null,"CaO");
  await until("open reference chooser",()=>evaluate(()=>{
    const d=document.querySelector(".reference-control");if(!d)return false;d.open=true;return true;
  }));
  const search=async term=>until("reference catalog search "+term,()=>evaluate(value=>{
    const input=document.querySelector('.reference-control [aria-label="Поиск набора"]');
    if(!input||input.disabled)return false;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set.call(input,value);
    input.dispatchEvent(new Event("input",{bubbles:true}));return true;
  },term));
  for(const [index,pin] of mineralPins.entries()){
    await search(pin.dataset_id);
    await until("one exact searched source",()=>evaluate(id=>{
      const rows=[...document.querySelectorAll(".reference-control .reference-dataset-entry")];
      return rows.length===1&&rows[0].textContent.includes(id);
    },pin.dataset_id));
    // The first pin must survive becoming invisible after the second search.
    if(index)assert(await evaluate(id=>document.querySelector(".reference-active-sources")?.textContent.includes(id),mineralPins[0].dataset_id));
    await button("Добавить из найденных · 1");
  }
  await search("");
  await button("Показать литературу");
  const ordinary=await until("two exact pinned mineral reference points in active plot",()=>evaluate((plot,id)=>{
    const p=document.querySelector(plot);if(!p?.dataset.referenceLayer)return false;
    const data=JSON.parse(p.dataset.referenceLayer);
    const markers=[...p.querySelectorAll(".reference-point")].map(n=>JSON.parse(n.dataset.referenceRecord));
    const own=[...new Set([...p.querySelectorAll(".plot-point")].map(node=>node.dataset.analysisId))];
    return markers.length===2&&own.length===1&&own[0]===id?{...data,markers,own}:false;
  },plot,fixture.samples.Mineral.analysis_id));
  assert.deepEqual(ordinary.datasets,mineralPins);
  assert.deepEqual(ordinary.filters,{domain:"mineral",observation_kind:"measured"});
  assert.deepEqual(ordinary.markers.map(m=>m.slice(0,2)),mineralPins.map(p=>[p.dataset_id,p.version]));
  await capture("AT-reference-native-search-pins",".reference-control");
  return {installedVersions,selectedWholeRock:own,binary:{...xyExport,referenceCount:xy.references},ree:{...reeExport,seriesCount:ree.series,markerCount:ree.references},filteredRegionCount:1,
    mineralSearch:{pins:ordinary.datasets,referenceCount:ordinary.markers.length,own:ordinary.own,projectionSha256:ordinary.reference_projection_sha256}};
}

// Validate the real file bytes, not a projected screenshot or Javascript-only result.
export function checkReferenceExport(bytes,expected,kind,own){
  const doc=JSON.parse(bytes.toString("utf8")),projection=doc.projection;
  assert.equal(doc.kind,"reference_plot_provenance");assert.equal(doc.plot_kind,kind);
  assert.deepEqual(projection.datasets,[bulkPin]);
  assert.deepEqual(projection.filters,{domain:"whole-rock",observation_kind:"measured"});
  assert.deepEqual(projection.rows.map(r=>r.source_record_id).sort(),["bulk-A","bulk-B"]);
  assert.ok(projection.rows.every(r=>r.domain==="whole-rock"&&r.observation_kind==="measured"&&r.dataset_id===bulkPin.dataset_id&&r.version==="1"));
  assert.deepEqual(projection.project_points.map(r=>r.analysis_id).sort(),own);
  assert.deepEqual(projection.domain_scope.domain_counts,{"whole-rock":2});
  assert.equal(projection.domain_scope.unverified_count,0);
  assert.equal(projection.reference_projection_sha256,expected.refHash);
  assert.equal(projection.project_projection_sha256,expected.projectHash);
  assert.equal(projection.exportable,true);
  if(kind==="binary"){
    assert.deepEqual(doc.project_axes.map(a=>[a.field,a.unit]),[["MgO","wt.%"],["CaO","wt.%"]]);
    assert.deepEqual(projection.rows.map(r=>r.values),[[10,8],[4,25]]);
  }else{
    assert.equal(projection.normalization.id,"sun_mcdonough_1989_c1_v1");
    assert.deepEqual(doc.project_axes.map(a=>a.field),["La","Ce","Nd","Gd","Yb","Lu"]);
    for(const row of projection.rows)for(const v of row.vertices){
      if(["Gd","Yb"].includes(v.element)){assert.equal(v.ratio,null);assert.equal(v.v,null);}
      else{const raw=row.measurements.find(m=>m.field===v.element).value;
        assert.ok(Math.abs(v.ratio-raw/projection.normalization.concentrations[v.element])<1e-10);}
    }
  }
  return {sha256:hash(bytes),projectionSha256:expected.refHash,projectSha256:expected.projectHash};
}

export async function checkInstalledWholeRockReference({workspace,evidence,withWindow,serviceRequest,until,click}){
  assert.equal(process.platform,"win32");
  const root=join(workspace,"native-whole-rock-reference");
  const fixture=JSON.parse(execFileSync("python",["-X","utf8",fileURLToPath(new URL("./qa_native_whole_rock_reference_fixture.py",import.meta.url)),root],
    {encoding:"utf8",windowsHide:true,timeout:90000}));
  const own=[fixture.samples.S1.analysis_id,fixture.samples.S2.analysis_id].sort();
  const library=join(root,"installed-reference-library");await mkdir(library);
  const previous=process.env.PETROLAB_REFERENCE_LIBRARY_DIR;process.env.PETROLAB_REFERENCE_LIBRARY_DIR=library;
  const global=(command,payload={})=>serviceRequest(command,{project_database_path:undefined,...payload});
  try{
    assert.deepEqual(global("reference.list").datasets,[]);
    for(const [i,b] of fixture.bundles.entries()){
      assert.equal(hash(await readFile(b.path)),b.sha256);
      const preview=global("reference.install_bundle",{path:b.path});
      assert.equal(preview.new_count,i===0?4:1);assert.equal(preview.conflict_count,0);
      assert.equal(global("reference.install_bundle",{path:b.path,preview_sha256:preview.preview_sha256}).installed_count,i===0?4:1);
    }
    const before=hash(await readFile(fixture.projectPath));
    const helper=fileURLToPath(new URL("./qa_native_import.ps1",import.meta.url));
    const saveExport=async(evaluate,pid,name,expected)=>{
      const target=join(evidence,name);assert.equal(existsSync(target),false);
      await evaluate(()=>{const b=[...document.querySelectorAll('[aria-label="Результат валового сравнения"] button')].find(b=>!b.disabled&&b.textContent.trim()==="Выгрузить составы и источники (JSON)");
        if(!b)throw Error("Native whole-rock export is not enabled");setTimeout(()=>b.click(),0);});
      let picker;
      await until("native Save As for "+name,()=>{
        if(existsSync(target))return true;
        picker=spawnSync("powershell.exe",["-NoProfile","-NonInteractive","-STA","-File",helper,"-Action","File","-ProcessId",String(pid),"-Value",target,"-Name","PetroLab-reference-provenance.json"],
          {windowsHide:true,encoding:"utf8",timeout:25000});
        if(picker.error)throw picker.error;
        if(picker.status===0)return true;
        if(/No native file picker found|File dialog controls are not ready|File-name edit not found/.test(picker.stderr))return false;
        throw Error("Native Save As failed: "+picker.stderr.slice(0,600));
      });
      await until("native file saved and accepted",()=>evaluate(()=>document.querySelector('[aria-label="Результат валового сравнения"]')?.textContent.includes("Сохранены составы, оси, нормировка и закреплённые версии источников.")));
      await until("native output exists",()=>existsSync(target));
      return checkReferenceExport(await readFile(target),expected,name.includes("-binary.")?"binary":"ree_pattern",own);
    };
    const result=await withWindow((evaluate,screenshot,_command,pid)=>runReferenceComparisons({fixture,evaluate,screenshot,pid,until,click,saveExport}),{projectPath:fixture.projectPath});
    assert.equal(hash(await readFile(fixture.projectPath)),before,"Native comparison changed project DB");
    assert.equal(hash(await readFile(fixture.sourcePath)),fixture.sourceSha256);
    for(const b of fixture.bundles)assert.equal(hash(await readFile(b.path)),b.sha256);
    return {...result,actualPackagedApplication:true,nativeSaveAs:true,syntheticOnly:true,projectSha256:before,sourceSha256:fixture.sourceSha256,fixtureBundleSha256:fixture.bundles.map(b=>b.sha256)};
  }finally{if(previous===undefined)delete process.env.PETROLAB_REFERENCE_LIBRARY_DIR;else process.env.PETROLAB_REFERENCE_LIBRARY_DIR=previous;}
}

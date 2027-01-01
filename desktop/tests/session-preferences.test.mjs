import test from "node:test";
import assert from "node:assert/strict";
import {sessionKey,sanitizeSession,readSession,writeSession,memoryFromSession} from "../src/sessionPreferences.js";
const store=()=>{const data=new Map();return{getItem:key=>data.get(key)||null,setItem:(key,value)=>data.set(key,value)};};
test("presentation session survives restart and is isolated by verified project UUID",()=>{
  const storage=store(), a=sessionKey("00000000-0000-4000-8000-000000000001"), b=sessionKey("00000000-0000-4000-8000-000000000002");
  assert.notEqual(a,b);assert.equal(sessionKey(""),"");
  const state={screen:"Анализы",table:{visibleColumnIds:["identity:Analysis","measurement:MgO"],columnWidths:{"identity:Analysis":180},pinnedColumnId:"identity:Analysis",scrollLeft:260,focusedId:"secret",query:"old"},samples:{tab:"Изображения",sampleId:"old"},plot:{shape:"lasso",mode:"replace",panels:[{id:"old"}]},selection:["old"]};
  assert.equal(writeSession(storage,a,state),true);
  const saved=readSession(storage,a);
  assert.equal(saved.screen,"Анализы");assert.equal(saved.table.columnWidths["identity:Analysis"],180);
  assert.equal(saved.table.pinnedColumnId,"identity:Analysis");assert.equal(saved.table.scrollLeft,260);
  assert.equal(saved.samples.tab,"Изображения");assert.equal(saved.plot.shape,"lasso");
  assert.equal(saved.table.query,undefined);assert.equal(saved.table.focusedId,undefined);assert.equal(saved.samples.sampleId,undefined);assert.equal(saved.plot.panels,undefined);assert.equal(saved.selection,undefined);
  assert.equal(readSession(storage,b),null);assert.ok(memoryFromSession(saved).plot.views instanceof Map);
});
test("invalid or outdated preferences never become scientific state",()=>{
  const storage=store(),key=sessionKey("00000000-0000-4000-8000-000000000001");
  storage.setItem(key,'{"version":2}');assert.equal(readSession(storage,key),null);
  storage.setItem(key,'broken');assert.equal(readSession(storage,key),null);
  const safe=sanitizeSession({screen:"Импорт",table:{columnWidths:{a:9999,b:-2,c:"bad"},visibleColumnIds:["x","x",4],scrollLeft:-50},plot:{mode:"bad"}});
  assert.equal(safe.screen,"Обзор");assert.deepEqual(safe.table.columnWidths,{a:600,b:104});assert.deepEqual(safe.table.visibleColumnIds,["x"]);assert.equal(safe.table.scrollLeft,0);
  assert.equal(safe.plot.mode,"union");
  const inaccessible={getItem:()=>{throw Error("blocked");}};
  assert.equal(readSession(inaccessible,key),null);assert.equal(writeSession(inaccessible,key,safe),false);
});

test("multiple pins preserve order, reject duplicates, migrate the legacy preference",()=>{
 const saved=sanitizeSession({table:{pinnedColumnIds:["identity:Analysis","source","source","measurement:MgO","sheet"]}});
 assert.deepEqual(saved.table.pinnedColumnIds,["identity:Analysis","source","measurement:MgO"]);
 assert.equal(saved.table.pinnedColumnId,"identity:Analysis");
 assert.deepEqual(sanitizeSession({table:{pinnedColumnId:"source"}}).table.pinnedColumnIds,["source"]);
});
test("literature presentation preferences keep exact versions and filters, never auto-enable or carry reference rows",()=>{
  const saved=sanitizeSession({plot:{referenceConfig:{enabled:true,datasets:[{dataset_id:"p",version:"v1"},{dataset_id:"p",version:"v2"}],filters:{phase:"mica",unrecognized:"bad"},rows:[{private:1}]}}});
  assert.deepEqual(saved.plot.referenceConfig,{datasets:[{dataset_id:"p",version:"v1"}],filters:{phase:"mica"}});
});
test("reference reusable presets pin exact dataset versions and filters",()=>{
  const state=sanitizeSession({plot:{referencePresets:[{name:"Слюды",datasets:[{dataset_id:"pub",version:"v2"}],filters:{phase:"phlogopite",observation_kind:"aggregate"},enabled:true}],referenceConfig:{datasets:[],filters:{}}}});
  assert.deepEqual(state.plot.referencePresets,[{name:"Слюды",datasets:[{dataset_id:"pub",version:"v2"}],filters:{phase:"phlogopite",observation_kind:"aggregate"}}]);
});
test("bilingual reference labels preserve the canonical selected value",async()=>{
  const {referenceDisplayLabel,referenceColor}=await import("../src/referencePreferences.js");
  assert.equal(referenceDisplayLabel("phlogopite"),"Флогопит (phlogopite)");
  assert.equal(referenceDisplayLabel("Izu–Bonin–Mariana"),"Izu–Bonin–Mariana");
  assert.match(referenceColor({dataset_id:"pub",version:"v"}),/^#[0-9a-f]{6}$/);
});

test("unknown observation granularity persists only when explicitly selected",async()=>{
 const {referencePreferences,referenceConfigFromLayout}=await import("../src/referencePreferences.js");
 const config={datasets:[{dataset_id:"pub",version:"v"}],filters:{observation_kind:"unknown"}};
 assert.equal(referencePreferences(config).filters.observation_kind,"unknown");
 assert.deepEqual(referencePreferences({...config,filters:{observation_kind:"measured"}}).filters,{});
 assert.deepEqual(referencePreferences({...config,filters:{observation_kind:"source_derived"}}).filters,{});
 const restored=referenceConfigFromLayout({panels:[{id:"p",reference_layer:{...config,project_projection_sha256:"a",reference_projection_sha256:"b"}}]});
 assert.equal(restored.filters.observation_kind,"unknown");assert.equal(restored.expected.p.reference_projection_sha256,"b");
});

test("discovery class/group are exact independent filters, and source group remains separate",async()=>{
 const {referencePreferences,referenceDisplayLabel}=await import("../src/referencePreferences.js");
 const config={datasets:[{dataset_id:"pub",version:"v"}],filters:{mineral_class:"oxide",canonical_group:"spinel-group",phase_group:"oxide-source",phase:"spinel"}};
 assert.deepEqual(referencePreferences(config).filters,config.filters);assert.match(referenceDisplayLabel("oxide"),/Оксиды/);assert.match(referenceDisplayLabel("spinel-group"),/Шпинели/);
});


test("reviewed discovery v7 labels aid Russian search without changing phase values",async()=>{
 const {referenceDisplayLabel}=await import("../src/referencePreferences.js");
 for(const [key,ru] of [["sodalite","Содалит"],["cancrinite","Канкринит"],["rhodochrosite","Родохрозит"],["strontianite","Стронцианит"],["ancylite-(ce)","Анкилит-(Ce)"],["euxenite","Эвксенит"],["wöhlerite","Вёлерит"],["loparite","Лопарит"],["aragonite-group","Арагонитовая группа"],["euxenite-group","Группа эвксенита"],["wöhlerite-group","Группа вёлерита"],["perovskite-group","Группа перовскита"]])assert.equal(referenceDisplayLabel(key),`${ru} (${key})`);
});

test("ore discovery names display without substituting source values or changing the saved filter",async()=>{
 const {referenceDisplayLabel,referencePreferences}=await import("../src/referencePreferences.js");
 for(const [key,ru] of [["native bismuth","Самородный висмут"],["sulfosalt","Сульфосоли"],["antimonide","Антимониды"],["freibergite","Фрейбергит: название в источнике"],["gold","Золото"],["barite","Барит"]]) assert.equal(referenceDisplayLabel(key),ru+" ("+key+")");
 for(const cls of ["sulfide","sulfosalt","antimonide","native-element"]){
  const filters={mineral_class:cls,phase_original:"Freibergite"};
  assert.deepEqual(referencePreferences({filters}).filters,filters);
 }
 assert.equal(referenceDisplayLabel("argentotetrahedrite-(Fe)"),"argentotetrahedrite-(Fe)");
});

test("phosphate discovery distinguishes the mineral name from the source spelling",async()=>{
 const {referenceDisplayLabel,referencePreferences}=await import("../src/referencePreferences.js");
 assert.match(referenceDisplayLabel("hurlbutite-group"),/герлбутита/);
 assert.equal(referencePreferences({filters:{phase_original:"strontiohurbutite"}}).filters.phase_original,"strontiohurbutite");
});

test("Tolbachik phases are display labels, not replacements for exact author data",async()=>{
 const {referenceDisplayLabel,referencePreferences}=await import("../src/referencePreferences.js");
 for(const [key,ru] of [["gahnite","Ганит"],["thermaerogenite","Термаэрогенит"],["cr-spinel","Хромшпинелид"],["chromite","Хромит"]])
   assert.equal(referenceDisplayLabel(key),ru+" ("+key+")");
 for(const ph of ["cr-spinel","chromite","Cu-bearing chromite"]){
   const filters={canonical_group:"spinel-group",phase_original:ph};
   assert.deepEqual(referencePreferences({filters}).filters,filters);
 }
});

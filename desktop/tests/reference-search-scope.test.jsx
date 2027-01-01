// @vitest-environment jsdom
import React,{useState} from "react";
import {cleanup,fireEvent,render,screen,waitFor} from "@testing-library/react";
import {afterEach,expect,test} from "vitest";
import {ReferenceControl} from "../src/ReferenceOverlay";
import {referenceConfigFromLayout,referencePresetPreferences} from "../src/referencePreferences";

afterEach(cleanup);
const axes=[{field:"CaO",unit:"wt.%"},{field:"MgO",unit:"wt.%"}];
const pin=({dataset_id,version})=>({dataset_id,version});
const base=Array.from({length:26},(_,i)=>({dataset_id:"pack-"+i,version:"r1",title:(i<4?"Кольский":"Другой")+" источник "+i,
 data_sha256:(i+1).toString(16).padStart(64,"0"),analysis_count:1}));
const noOp=()=>{};
function setup(items=base,chosen=[],allowed=items,calc=false) {
 const stats=items.map(d=>({...d,total:1,plottable_total:allowed.includes(d)?1:0}));
 const api={list:async()=>({datasets:items}),facets:async()=>({datasets:stats,compatible_datasets:allowed.map(pin),facets:{}})};
 function Harness(){const [config,setConfig]=useState({datasets:chosen.map(pin),filters:{},enabled:chosen.length>0});
   return <><output aria-label="config">{JSON.stringify(config)}</output><ReferenceControl api={api} config={config} setConfig={setConfig} onDatasets={noOp}
      scopePanels={[{id:"xy",kind:calc?"ree_pattern":"binary",axes}]}/></>;}
 const ui=render(<Harness/>);ui.container.querySelector("details.reference-control").open=true;
 const setSearch=value=>fireEvent.change(screen.getByLabelText("Поиск набора"),{target:{value}});
 const read=()=>JSON.parse(screen.getByLabelText("config").textContent);
 return {read,setSearch};
}
test("a narrow search adds only compatible exact versions without losing hidden pins or enabling the layer",async()=>{
 const allowed=base.filter((_,i)=>i!==3),{read,setSearch}=setup(base,[base[24]],allowed);
 expect((await screen.findByRole("button",{name:"Все подходящие · 25"})).disabled).toBe(true);
 setSearch("  кОльСкий ");expect(screen.queryByRole("button",{name:/^Все подходящие/})).toBeNull();
 const add=screen.getByRole("button",{name:"Добавить из найденных · 3"});expect(add.disabled).toBe(false);fireEvent.click(add);
 const pins=[base[24],...base.slice(0,3)].map(pin);
 expect(read()).toEqual({datasets:pins,filters:{},enabled:false});
 expect(screen.getByRole("button",{name:"Добавить из найденных · 0"}).disabled).toBe(true);
 // Paths used by presets and opening an exported/saved layout retain exact versions and order, not search strings.
 expect(referencePresetPreferences([{name:"проверка",...read()}])[0].datasets).toEqual(pins);
 const layout={panels:[{id:"xy",reference_layer:{...read(),reference_projection_sha256:"ref",project_projection_sha256:"own"}}]};
 expect(referenceConfigFromLayout(layout).datasets).toEqual(pins);
 setSearch("   ");expect(screen.getByRole("button",{name:"Все подходящие · 25"}).disabled).toBe(true);expect(read().datasets).toEqual(pins);
});
test("over-limit union is blocked atomically; exactly 20 is allowed; unmatched or un-applied searches do not change selection",async()=>{
 const chosen=base.slice(7,25),{setSearch,read}=setup(base,chosen);
 await screen.findByRole("button",{name:"Все подходящие · 26"});setSearch("кольский");
 const add=screen.getByRole("button",{name:"Добавить из найденных · 4"});expect(add.disabled).toBe(true);expect(screen.getByText(/Получится 22 из допустимых 20/)).toBeTruthy();fireEvent.click(add);
 expect(read().datasets).toEqual(chosen.map(pin));setSearch("no such sample");expect(screen.getByRole("button",{name:"Добавить из найденных · 0"}).disabled).toBe(true);
 setSearch("pack-25");fireEvent.click(screen.getByRole("button",{name:"Добавить из найденных · 1"}));expect(read().datasets).toHaveLength(19);
 setSearch("pack-0");fireEvent.click(screen.getByRole("button",{name:"Добавить из найденных · 1"}));expect(read().datasets).toHaveLength(20);
 setSearch("pack-1");expect(screen.getByText(/из допустимых 20/)).toBeTruthy();
});
test("ambiguous revision, globally excluded duplicate and a conflict with an already pinned hidden source cannot sneak in through narrow search",async()=>{
 const v1={...base[0],dataset_id:"old",version:"r1",title:"not shown"},v2={...base[0],dataset_id:"old",version:"r2",title:"Special version",data_sha256:"a".repeat(64)};
 const duplicate={...base[1],title:"Special duplicate",data_sha256:v1.data_sha256},bad={...base[2],title:"Special global duplicate"};
 const flat={...base[3],title:"Special unique"};const items=[v1,v2,duplicate,bad,flat],{setSearch,read}=setup(items,[v1],[v1,v2,duplicate,flat],true);
 await screen.findByRole("button",{name:/^Все по фильтрам/});setSearch("Special");
 const b=await screen.findByRole("button",{name:"Добавить из найденных (предв.) · 1"});
 fireEvent.click(b);expect(read().datasets).toEqual([pin(v1),pin(flat)]);expect(read().enabled).toBe(false);
});
test("unapplied filters and missing pins block additions; no recalculation is implied for preview",async()=>{
 const {setSearch,read}=setup(base);await screen.findByRole("button",{name:"Все подходящие · 26"});setSearch("кольский");
 fireEvent.change(screen.getByLabelText("Литература: Тип анализа"),{target:{value:"aggregate"}});
 await waitFor(()=>expect(screen.getByRole("button",{name:"Добавить из найденных · 4"}).disabled).toBe(true));expect(read().datasets).toEqual([]);
 cleanup();const missing={dataset_id:"absent",version:"1"};const f=setup(base,[missing]);await screen.findByRole("button",{name:/^Все подходящие/});f.setSearch("кольский");
 expect((await screen.findByRole("button",{name:"Добавить из найденных · 4"})).disabled).toBe(true);expect(f.read().datasets).toEqual([missing]);
});

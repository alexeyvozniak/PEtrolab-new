// @vitest-environment jsdom
import {cleanup,fireEvent,render,screen,waitFor} from "@testing-library/react";
import {afterEach,test,expect,vi} from "vitest";
import {RocksReferenceComparison} from "../src/RocksReferenceComparison";
vi.mock("../src/PlotWorkspace",()=>({axisKey:a=>JSON.stringify([a.field,a.unit,a.measurement_set,a.method]),PlotCanvas:()=> <p>Проверенная проекция</p>}));
vi.mock("../src/ReferenceOverlay",()=>({ReferencePanelStatus:()=>null}));
afterEach(cleanup);
const axes=["MgO","CaO"].map(field=>({field,unit:"wt.%",method:"XRF",measurement_set:"main"}));
const pack={dataset_id:"published",version:"1",title:"Val rock",total:3,facets:{rock:[{value:"Aillikite",count:2}],region:[{value:"Turiy Mys",count:3}]}};
const older={...pack,version:"2",title:"New version"};
const mineral={...pack,dataset_id:"mineral",total:0};
const cohort=[[{sample_id:"sample",analysis_id:"a",domain:"whole-rock"}],[]];
const tuple=JSON.stringify(["published","1"]);
function setup({domain="whole-rock",defer=false,options=[pack,older,mineral]}={}){
 let response;
 const points=[{analysis_id:"a",u:.5,v:.5}];
 const invoke=vi.fn(async(cmd)=>{switch(cmd){case "plot_data.catalog":return {result:{axes,patterns:{}}};
 case "project.rocks.sample":return {result:{sample_id:"sample",analyses:[{sample_id:"sample",analysis_id:"a",domain}]}};
 case "plot_data.query":return {result:{axes,points,projection_sha256:"hash",kind:"binary"}};
 default:throw Error(cmd);}});
 const api={facets:vi.fn(async p=>({datasets:p.datasets?options.filter(s=>JSON.stringify([s.dataset_id,s.version])===JSON.stringify([p.datasets[0].dataset_id,p.datasets[0].version])):options})),
 project:vi.fn(async p=>{expect(p.filters).toEqual({domain:"whole-rock",observation_kind:"measured"});expect(p.datasets).toEqual([{dataset_id:"published",version:"1"}]);const r={filters:p.filters,datasets:p.datasets,rows:[],project_points:points,domain_scope:{unverified_count:0,domain_counts:{"whole-rock":1}},project_projection_sha256:"hash",reference_projection_sha256:"pinned",dataset_metadata:[pack],exportable:true,plottable_total:1};return defer?new Promise(resolve=>response=()=>resolve(r)):r;}),
 export:vi.fn(async p=>({sha256:"test"}))};
 const session={referenceWholeRock:{pin:tuple,x:JSON.stringify(["MgO","wt.%","main","XRF"]),y:JSON.stringify(["CaO","wt.%","main","XRF"])}};
 const c=render(<RocksReferenceComparison path="synthetic" invoke={invoke} referenceApi={api} cohorts={cohort} session={session}/>);
 return {c,api,invoke,session,response:()=>response?.()};
}
test("a pinned whole-rock source remains pinned, calculated/mineral-only options excluded, stale chart hidden when filter changes",async()=>{
 const {api}=setup();const pin=screen.getByLabelText("Источник и редакция валовых анализов");
 await waitFor(()=>expect(pin.options.length).toBe(3));expect(pin.value).toBe(tuple);expect([...pin.options].some(o=>o.value.includes('"mineral"'))).toBe(false);
 const build=screen.getByRole("button",{name:"Построить сравнение"});await waitFor(()=>expect(build.disabled).toBe(false));fireEvent.click(build);
 await screen.findByText("Проверенная проекция");fireEvent.click(screen.getByText("Выгрузить составы и источники (JSON)"));await waitFor(()=>expect(api.export).toHaveBeenCalledTimes(1));
 fireEvent.change(screen.getByLabelText("Регион в источнике"),{target:{value:"Turiy Mys"}});expect(screen.queryByText("Проверенная проекция")).toBeNull();
 fireEvent.change(screen.getByLabelText("Регион в источнике"),{target:{value:""}});expect(screen.queryByText("Проверенная проекция")).toBeNull();
 expect(api.project).toHaveBeenCalledTimes(1);
});
test("a missing pinned edition is never silently replaced",async()=>{
 const {api}=setup({options:[older,mineral]});await screen.findByText(/Закреплённая версия недоступна/);
 await waitFor(()=>expect(screen.getByRole("button",{name:"Построить сравнение"}).disabled).toBe(true));
 expect(api.project).not.toHaveBeenCalled();
});
test("changed own domain is rejected before plot request",async()=>{
 const {api,invoke}=setup({domain:"mineral"});const b=screen.getByRole("button",{name:"Построить сравнение"});await waitFor(()=>expect(b.disabled).toBe(false));fireEvent.click(b);
 await screen.findByText(/Состав выборки изменился/);expect(api.project).not.toHaveBeenCalled();expect(invoke.mock.calls.map(c=>c[0])).not.toContain("plot_data.query");
});
test("late result after changing cohorts cannot render previous project",async()=>{
 const {c,api,invoke,session,response}=setup({defer:true});const b=screen.getByRole("button",{name:"Построить сравнение"});await waitFor(()=>expect(b.disabled).toBe(false));fireEvent.click(b);
 await waitFor(()=>expect(api.project).toHaveBeenCalledTimes(1));
 c.rerender(<RocksReferenceComparison path="synthetic" invoke={invoke} referenceApi={api} cohorts={[[],[]]} session={session}/>);response();
 await waitFor(()=>expect(screen.queryByText("Проверенная проекция")).toBeNull());
 expect(screen.queryByText("Выгрузить составы и источники (JSON)")).toBeNull();
});

// @vitest-environment jsdom
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { RocksWorkspace } from "../src/RocksWorkspace";
afterEach(cleanup);
const f={field:"MgO",unit:"wt.%",method:"XRF",measurement_set:"main"};
const assay=(s,d="whole-rock")=>({sample_name:"Проба-"+s,sample_id:s,analysis_id:"id-"+s+"-"+d,source_name:"Книга",sheet_name:"XRF",source_row_number:s==="s1"?3:7,domain:d,method:{value:"XRF"}});
const samples=["s1","s2"].map(s=>({sample_id:s,sample_name:"Проба-"+s,locality:"Участок А",whole_rock_count:1}));
function mock(){const notes=[];const invoke=vi.fn(async(cmd,p)=>{
  if(cmd==="project.rocks.list") return {result:{samples,total:2}};
  if(cmd==="project.rocks.sample") return {result:{sample_id:p.sample_id,sample_name:"Проба-"+p.sample_id,analyses:[assay(p.sample_id),assay(p.sample_id,"unknown")],assignments:[]}};
  if(cmd==="project.sample.get") return {result:{sample_id:p.sample_id,sample_name:"Проба-"+p.sample_id,context:{locality:"Участок А"},notes:[...notes,{note_id:"other",body:"Не петрографическая заметка",author:"X",created_at:"now"}]}};
  if(cmd==="project.sample.note.add"){notes.push({note_id:"n1",body:p.body,author:p.author,created_at:"now"});return {result:notes[0]};}
  if(cmd==="project.rocks.chemistry.compare"&&!p.features)return {result:{status:"choose_features",available_features:[{feature:f,domain:"oxide_mass_percent",analysis_counts:[1,1]}],overlap:{sample_count:0}}};
  if(cmd==="project.rocks.chemistry.compare")return {result:{status:"reviewed",features:[f],cohorts:p.cohorts.map((c,i)=>({analysis_count:1,sample_count:1,offset:0,has_more:false,rows:[{...assay("s"+(i+1)),cells:[{value:i?null:0,reason:i?"censored":null,evidence:[{raw_token:i?"<0,1":"0",source_cell:"C3",measurement_id:"m"+i}]}]}]}))}};
  throw Error(cmd);
});return invoke;}
const Placeholder=({analysisIds})=><p>Панель: {analysisIds.join(";")}</p>;
function app(path,invoke){return <RocksWorkspace projectDatabasePath={path} invoke={invoke} Normalization={Placeholder} Isotopes={Placeholder}/>;}
async function pick(group,sid){fireEvent.click(screen.getByRole("button",{name:"Изменить выборку "+group}));let dialog=screen.getByRole("dialog");fireEvent.click(await within(dialog).findByRole("button",{name:new RegExp("^Проба-"+sid)}));const [wr,unknown]=await within(dialog).findAllByRole("checkbox");expect(unknown.disabled).toBe(true);fireEvent.click(wr);fireEvent.click(within(dialog).getByRole("button",{name:"Применить · 1"}));}
test("explicit A/B retains zero and censored raw tokens, source and sample ID, no chemistry/domain writes",async()=>{
 const invoke=mock();const r=render(app("one",invoke));await pick("A","s1");await pick("B","s2");expect(await screen.findByRole("button",{name:"0",exact:true})).toBeTruthy();fireEvent.click(screen.getByRole("button",{name:"<0,1",exact:true}));let dialog=screen.getByRole("dialog");expect(within(dialog).getByText("C3",{exact:false})).toBeTruthy();expect(within(dialog).getByText("<0,1",{exact:true})).toBeTruthy();
 const payload=invoke.mock.calls.filter(([cmd,p])=>cmd==="project.rocks.chemistry.compare"&&p.features).at(-1)[1];
 expect(payload.cohorts).toEqual([{analysis_ids:["id-s1-whole-rock"]},{analysis_ids:["id-s2-whole-rock"]}]);expect(payload.features).toEqual([f]);expect(invoke.mock.calls.some(([cmd])=>cmd.endsWith(".save"))).toBe(false);
 fireEvent.click(screen.getByRole("button",{name:"Закрыть окно"}));fireEvent.click(screen.getByRole("button",{name:"К 100 %"}));expect(screen.getByText("Панель: id-s1-whole-rock;id-s2-whole-rock")).toBeTruthy();fireEvent.click(screen.getByRole("button",{name:"Изотопия",exact:true}));expect(screen.getByText("Панель: id-s1-whole-rock;id-s2-whole-rock")).toBeTruthy();
 r.rerender(app("two",invoke));expect(screen.queryByText("Панель: id-s1-whole-rock;id-s2-whole-rock")).toBeNull();expect(screen.getByText(/Без выбора данные/)).toBeTruthy();
});
test("petrography starts collapsed, ignores unrelated notes and appends only an explicitly authored description",async()=>{
 const invoke=mock();render(app("one",invoke));await pick("A","s1");await pick("B","s2");await screen.findByRole("button",{name:"0",exact:true});fireEvent.click(screen.getAllByRole("button",{name:"Проба-s1",exact:true}).at(-1));let dialog=screen.getByRole("dialog");const summary=await within(dialog).findByText("Петрография",{selector:"summary"});expect(summary.parentElement.open).toBe(false);fireEvent.click(summary);expect(within(dialog).queryByText("Не петрографическая заметка")).toBeNull();fireEvent.click(within(dialog).getByText("Добавить описание"));fireEvent.change(within(dialog).getByLabelText("Автор описания"),{target:{value:"Геолог"}});fireEvent.change(within(dialog).getByLabelText("Текст описания"),{target:{value:"Порфировая структура."}});fireEvent.click(within(dialog).getByText("Сохранить новую запись"));await within(dialog).findByText("Порфировая структура.");expect(invoke).toHaveBeenCalledWith("project.sample.note.add",{project_database_path:"one",sample_id:"s1",author:"Геолог",body:"Петрография:\nПорфировая структура."});
});
test("project change rejects late sample-registry result and empty project never requests a database",async()=>{
 let resolve;const invoke=vi.fn(()=>new Promise(r=>resolve=r));const result=render(app("",invoke));expect(invoke).not.toHaveBeenCalled();result.rerender(app("one",invoke));fireEvent.click(screen.getByRole("button",{name:"Изменить выборку A"}));await vi.waitFor(()=>expect(invoke).toHaveBeenCalled());result.rerender(app("two",invoke));resolve({result:{samples:[samples[0]],total:1}});await Promise.resolve();expect(screen.queryByRole("dialog")).toBeNull();expect(screen.queryByText("Проба-s1")).toBeNull();
});
test("a changed Harker receipt never hands old IDs or axes to the plot workspace",async()=>{
 const base=mock(),open=vi.fn(),axes=[{...f,field:"SiO2"},f];let review=0;
 const invoke=vi.fn(async(cmd,p)=>{
   if(cmd==="project.rocks.sample"){
     const {result}=await base(cmd,p);return {result:{...result,assignments:[{purpose:"observed",scheme_id:"project",status:"accepted",rock_type_id:"type-1",name_ru:"Тестовый тип",scheme_version:"v1",type_revision:1}]}};
   }
   if(cmd==="project.rocks.harker.preview"){
     expect(p.analysis_ids).toEqual(["id-s1-whole-rock"]);expect(p.variant).toEqual({scheme_version:"v1",type_revision:1});
     return {result:!p.axes?{candidate_pairs:[{axes}]}:{status:"ready",review_sha256:String(++review),plotted_analysis_count:1,cohort_analysis_count:1,receipt:{included:[{analysis_id:p.analysis_ids[0]}],excluded:[],axes}}};
   }
   return base(cmd,p);
 });
 render(<RocksWorkspace projectDatabasePath="one" invoke={invoke} Normalization={Placeholder} Isotopes={Placeholder} onOpenHarker={open}/>);
 await pick("A","s1");fireEvent.click(screen.getByText("Выбрать оси Харкера"));const dialog=within(screen.getByRole("dialog"));
 let select=dialog.getByLabelText("Принятый тип и версия");fireEvent.change(select,{target:{value:select.options[1].value}});
 select=await dialog.findByLabelText("Пара измеренных осей");fireEvent.change(select,{target:{value:select.options[1].value}});
 await dialog.findByText("К построению: 1 из 1");fireEvent.click(dialog.getByText("Открыть диаграмму"));
 expect(await dialog.findByRole("alert")).toBeTruthy();expect(open).not.toHaveBeenCalled();expect(review).toBe(2);
});

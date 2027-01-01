// @vitest-environment jsdom
import React from "react";
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, renameSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { resolve, join } from "node:path";
import { randomUUID } from "node:crypto";
import RocksIsotopes from "../src/RocksIsotopes.jsx";
import RocksIsotopeScatter, {verifiedIsotopeScatter} from "../src/RocksIsotopeScatter.jsx";

afterEach(cleanup);
const python=process.env.PETROLAB_TEST_PYTHON || (process.platform==="win32"?"python":"python3");
const root=resolve(".."), env={...process.env,PYTHONPATH:join(root,"src"),PYTHONUTF8:"1"};
const fixture=String.raw`
from pathlib import Path
from contextlib import closing
from uuid import uuid4
import sys,json
from petrolab.import_apply import open_project,apply_import_plan
from petrolab.import_preview import inspect_source,create_import_plan,semantic_fingerprint
from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.rocks import save_domain
where=Path(sys.argv[1]); db=where/'project.sqlite'; sid=str(uuid4())
with closing(open_project(db)) as c,c:
 c.execute('INSERT INTO sample VALUES (?,?,?)',(sid,'DM-01','now'))
 c.execute('INSERT INTO sample_note VALUES (?,?,?,?,?)',(str(uuid4()),sid,'Lab','Порошок А: начальное отношение по методу М1 и ε по модели Б; 375 млн лет.','now'))
f=where/'lab.csv'
f.write_text('Analysis,Method,87Sr/86Sr(i) [ratio],εNd(t) [epsilon]\nDM-01,TIMS,0.703910,-2.5\nDM-02,TIMS,0.701111,1.3\n',encoding='utf-8')
r=suggest_import_recipe(f)['recipe']; rows=create_import_plan(inspect_source(f),r)['planned_records']
r['global_decisions']['sample_assignments']={row['preview_id']:{'sample_id':sid,'sample_name':'DM-01','mode':'existing','decided_at':'2026-12-10T00:00:00Z'} for row in rows}
r['semantic_fingerprint']=semantic_fingerprint(r); apply_import_plan(db,f,r)
with closing(open_project(db)) as c:
 aid=c.execute('SELECT analysis_id FROM analysis ORDER BY source_row_number').fetchone()[0]
save_domain(db,{'analysis_id':aid,'domain':'whole-rock','author':'Lab','basis':'Bulk powder','expected_revision':0})
print(json.dumps({'db':str(db),'aid':aid}))
`;

test("from exact Sr/Nd source cells through real NDJSON to aligned or explicitly withheld values, without modifying project", async()=>{
  const directory=mkdtempSync(join(tmpdir(),"petrolab-ui-isotope-"));
  try {
    const {db,aid}=JSON.parse(execFileSync(python,["-c",fixture,directory],{env,encoding:"utf8"}));
    const before=readFileSync(db);
    const invoke=vi.fn(async(command,payload)=>JSON.parse(execFileSync(python,[join(root,"scripts/petrolab_service.py")],{
      env,input:JSON.stringify({protocol_version:"1.0",request_id:randomUUID(),command,payload})+"\n",encoding:"utf8"
    })));
    render(<RocksIsotopes projectDatabasePath={db} analysisIds={[aid]} cohortLabels={{[aid]:"B"}} invoke={invoke}/>);
    const sr=await screen.findByRole("button",{name:/^Открыть 87Sr\/86Sr/},{timeout:8000});
    const nd=screen.getByRole("button",{name:/^Открыть εNd/});
    expect(within(sr.closest("tr")).getByText("B")).toBeTruthy();
    expect(screen.getByText("0.703910 [ratio]")).toBeTruthy();
    fireEvent.click(sr);
    expect(screen.getByLabelText("Форма значения").value).toBe("");
    fireEvent.click(screen.getByText("Паспорт исходного измерения"));
    expect(screen.getAllByText(aid).length).toBeGreaterThan(0);
    function fill(axis,basis,ref,age) {
      fireEvent.change(screen.getByLabelText("Форма значения"),{target:{value:basis}});
      fireEvent.change(screen.getByLabelText("Навеска или материал"),{target:{value:"Порошок А"}});
      fireEvent.change(screen.getByLabelText("Кто сверил"),{target:{value:"Петрограф"}});
      fireEvent.change(screen.getByLabelText(/Возраст из источника/),{target:{value:age}});
      fireEvent.change(screen.getByLabelText("Референс или методика из источника"),{target:{value:ref}});
      const note=screen.getByRole("option",{name:/Заметка: Lab/});
      fireEvent.change(screen.getByLabelText("Основание из проекта"),{target:{value:note.value}});
      fireEvent.click(screen.getByRole("button",{name:"Выбрать для "+axis}));
    }
    fireEvent.click(screen.getByRole("button",{name:"Показать заметки образца"}));
    await screen.findByRole("option",{name:/Заметка: Lab/});
    fill("X","reported_initial_ratio","метод М1","375");
    fireEvent.click(nd); fill("Y","reported_epsilon","модель Б","375");
    fireEvent.click(screen.getByRole("button",{name:"Проверить сопоставимость"}));
    const aligned=await screen.findByRole("region",{name:"Результат проверки"});
    expect(within(aligned).getByRole("button",{name:"0.70391"})).toBeTruthy();
    expect(within(aligned).getByRole("button",{name:"-2.5"})).toBeTruthy();
    expect(invoke.mock.calls.at(-1)[1].confirmations).toHaveLength(2);
    const scatter=within(aligned).getByRole("region",{name:"Диаграмма изотопных пар"});
    const mark=within(scatter).getByRole("button",{name:/X 0.70391, Y -2.5/});
    expect(mark.getAttribute("data-groups")).toBe("B");
    expect(mark.getAttribute("transform")).toBe("translate(388.5 142)");
    expect(within(scatter).getByText(/сохранение и экспорт диаграммы/)).toBeTruthy();
    fireEvent.click(mark);
    let review=within(scatter).getByRole("region",{name:"Исходные значения выбранных точек"});
    expect(within(review).getByText("0.703910",{exact:true})).toBeTruthy();
    fireEvent.click(within(scatter).getByRole("checkbox",{name:"Показать выборку B"}));
    expect(within(scatter).queryByRole("button",{name:/X 0.70391, Y -2.5/})).toBeNull();
    expect(within(aligned).getByRole("button",{name:"0.70391"})).toBeTruthy();
    fireEvent.click(within(scatter).getByRole("checkbox",{name:"Показать выборку B"}));
    expect(within(scatter).getByRole("button",{name:/X 0.70391, Y -2.5/})).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/Возраст из источника/),{target:{value:"400"}});
    expect(screen.queryByRole("region",{name:"Результат проверки"})).toBeNull();
    expect(screen.getByRole("button",{name:"Проверить сопоставимость"}).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button",{name:"Выбрать для Y"}));
    fireEvent.click(screen.getByRole("button",{name:"Проверить сопоставимость"}));
    await screen.findByText("Нет сопоставимых пар");
    expect(screen.getByText(/Разный возраст или временная основа/)).toBeTruthy();
    expect(readFileSync(db)).toEqual(before);
    renameSync(db,db+".moved");
    fireEvent.click(screen.getByRole("button",{name:"Показать заметки образца"}));
    await screen.findByRole("alert");
    expect(invoke.mock.calls.at(-1)).toEqual(["project.rocks.isotopes.preview",{project_database_path:db,analysis_ids:[aid],include_sample_notes:true}]);
    expect(existsSync(db)).toBe(false);
  } finally {rmSync(directory,{recursive:true,force:true});}
},30000);

test("late results from a previous project never replace the new empty selection", async()=>{
  let finish;
  const invoke=vi.fn(()=>new Promise(resolve=>{finish=resolve;}));
  const view=render(<RocksIsotopes projectDatabasePath="first" analysisIds={["a"]} invoke={invoke}/>);
  await waitFor(()=>expect(invoke).toHaveBeenCalledTimes(1));
  view.rerender(<RocksIsotopes projectDatabasePath="second" analysisIds={[]} invoke={invoke}/>);
  finish({result:{cells:[{measurement_id:"previous",field:"stale-old-field",raw_token:"99"}],excluded:[]}});
  await screen.findByText(/Выберите конкретные анализы/);
  expect(screen.queryByText("stale-old-field")).toBeNull();
});

// Synthetic-only contract test, independent of any user's data.
function scatterFixture(values){
  const axes={x:{field:"87Sr/86Sr(i)",unit:"ratio",method:"TIMS",measurement_set:null,basis:"reported_initial_ratio",age_ma:375,reference:"model A"},
    y:{field:"εNd(t)",unit:"epsilon",method:"TIMS",measurement_set:null,basis:"reported_epsilon",age_ma:375,reference:"model B"}};
  const cells=[],pairs=[];
  values.forEach(([x,y],i)=>{const analysis_id=`analysis${i}`,sample_id=`sample${i}`,material_id=`powder${i}`;
    pairs.push({analysis_id,sample_id,material_id,x,y,x_measurement_id:`x${i}`,y_measurement_id:`y${i}`});
    for(const [k,value] of [["x",x],["y",y]]){const {basis,age_ma,reference,...axis}=axes[k];cells.push({...axis,analysis_id,sample_id,measurement_id:`${k}${i}`,value,raw_token:String(value),reason:null,
      source_cell:`A${i}`,source_cell_provenance_id:`prov-${k}${i}`,source_fingerprint_sha256:"hash",source_name:"synthetic",review:{material_id,basis,age_ma,reference}});}});
  return {protocol:"rocks.isotopes.compare_reported/1",status:"aligned",axes,cells,pairs,excluded:[],summary:{aligned_analyses:pairs.length}};
}
test("scatter never averages duplicate coordinates, retains signed zero, and filters without rescaling",()=>{
  const result=scatterFixture([[.7,-2.5],[.7,-2.5],[.7000000000000001,0]]),groups={analysis0:"A",analysis1:"B",analysis2:"B"};
  const data=verifiedIsotopeScatter(result,groups);
  expect(data.records).toHaveLength(3);expect(data.coords).toHaveLength(2);expect(data.coords[0].records).toHaveLength(2);
  expect(data.X.position(.7)).toBe(0);expect(data.X.position(.7000000000000001)).toBe(1);expect(data.Y.position(-2.5)).toBe(0);expect(data.Y.position(0)).toBe(1);
  render(<RocksIsotopeScatter result={result} cohortLabels={groups} sampleLabels={{analysis0:"S0",analysis1:"S1"}} onInspect={vi.fn()}/>);
  const chart=screen.getByRole("group",{name:"Изотопная диаграмма X–Y"});
  const overlap=within(chart).getByRole("button",{name:/2 совпадающих анализов/});
  expect(overlap.getAttribute("data-groups")).toBe("A,B");
  fireEvent.keyDown(overlap,{key:"Enter"});
  const review=screen.getByRole("region",{name:"Исходные значения выбранных точек"});
  expect(within(review).getByText(/Выборка A · S0/)).toBeTruthy();expect(within(review).getByText(/Выборка B · S1/)).toBeTruthy();
  fireEvent.click(screen.getByRole("checkbox",{name:"Показать выборку B"}));
  const single=within(chart).getByRole("button",{name:/X 0.7, Y -2.5/});
  expect(single.getAttribute("transform")).toBe(overlap.getAttribute("transform"));
  expect(single.getAttribute("data-groups")).toBe("A");
  expect(within(review).queryByText(/Выборка B · S1/)).toBeNull();
});
test("reject chart if any pair conflicts with exact service evidence; do not partly render",()=>{
  const result=scatterFixture([[.7,-2.5],[.71,0]]);
  expect(verifiedIsotopeScatter(result)).not.toBeNull();
  for(const changed of [{...result,pairs:[result.pairs[0],{...result.pairs[1],y:2}]},
    {...result,cells:result.cells.map((c,i)=>i===1?{...c,review:{...c.review,age_ma:400}}:c)},
    {...result,cells:result.cells.map((c,i)=>i===1?{...c,source_cell_provenance_id:null}:c)},
    {...result,excluded:[{analysis_id:'analysis0'}]}])expect(verifiedIsotopeScatter(changed)).toBeNull();
  const extreme=scatterFixture([[.7,-Number.MAX_VALUE],[.7,Number.MAX_VALUE]]);
  const data=verifiedIsotopeScatter(extreme);expect(data.Y.position(-Number.MAX_VALUE)).toBe(0);expect(data.Y.position(Number.MAX_VALUE)).toBe(1);
  expect(data.X.position(.7)).toBe(.5);expect(data.X.ticks).toEqual([{at:.5,label:"0.7"}]);
});

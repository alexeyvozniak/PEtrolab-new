// @vitest-environment jsdom
import React from "react";
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { ImportMappingEditor } from "../src/ImportMappingEditor";
import { spawn } from "node:child_process";
import { createInterface } from "node:readline";
import { mkdtemp, writeFile, readFile, rm } from "node:fs/promises";
import { join, resolve } from "node:path";
import { tmpdir } from "node:os";
import { randomUUID } from "node:crypto";

afterEach(cleanup);

function pending(index, header, canonical, automatic=true) {
  return { source_column_index:index, source_axis:"column", source_header:header,
    target_role:"ignore", canonical_field:header, unit:null, review_decision:"unresolved",
    suggested_target:"measurement", suggested_canonical_field:canonical,
    recognition:{canonical_field:canonical, automatic} };
}
function groups(title) { return within(screen.getByRole("region",{name:title})); }
function stage(title, unit, count) {
  const panel=groups(title);
  fireEvent.change(panel.getByRole("combobox"),{target:{value:unit}});
  fireEvent.click(panel.getByRole("button",{name:`Назначить в черновике (${count})`}));
}

test("no default unit, exact physical preview, separated draft groups and untouched manual choices", () => {
  const section={block_id:"b",sheet_name:"Synthetic",header_row:1,orientation:"rows_are_analyses",
    mappings:[
      pending(0,"SiO2","SiO2"),
      pending(1,"FeO(t)","FeOt"),
      pending(2,"MgO","MgO"),
      pending(3,"Ni","Ni"),
      pending(4,"Ni","Ni"),
      pending(5,"Rb","Rb"),
      pending(6,"Sr","Sr"),
      pending(7,"Total","Total"),
      pending(8,"B2O3**","B2O3"),
      pending(9,"Mystery element","Zn",false),
      {source_column_index:10,source_axis:"column",source_header:"CaO (wt.%)",
        canonical_field:"CaO",target_role:"measurement",unit:"wt.%",review_decision:"recognized"},
      {source_column_index:11,source_axis:"column",source_header:"?",canonical_field:"?",
        target_role:"ignore",unit:null,review_decision:"unresolved"},
    ]};
  const onApplyAll=vi.fn();
  render(<ImportMappingEditor recipe={{sections:[section]}} activeBlockId="b" busy={false} onApplyAll={onApplyAll}/>);
  const oxide=groups("Оксидные обозначения");
  const element=groups("Обозначения элементов");
  expect(oxide.getByRole("combobox").value).toBe("");
  expect(element.getByRole("combobox").value).toBe("");
  expect(oxide.getByRole("button",{name:"Назначить в черновике (3)"}).disabled).toBe(true);
  // A deliberate local choice must not become a target of the next bulk draft.
  fireEvent.change(screen.getByLabelText("Единица MgO"),{target:{value:"at.%"}});
  fireEvent.change(screen.getByLabelText("Поле Rb"),{target:{value:"Rb-custom"}});
  fireEvent.change(screen.getByLabelText("Единица Rb"),{target:{value:"ppb"}});
  // Header alias is shown with canonical target and the exact physical coordinate.
  fireEvent.change(oxide.getByRole("combobox"),{target:{value:"wt.%"}});
  expect(oxide.getByText("FeO(t)")).toBeTruthy();
  expect(oxide.getByText("B · колонка 2 · FeOt")).toBeTruthy();
  expect(oxide.getByRole("button",{name:"Назначить в черновике (2)"})).toBeTruthy();
  fireEvent.click(oxide.getByRole("button",{name:"Назначить в черновике (2)"}));
  const trace=groups("Обозначения элементов");
  fireEvent.change(trace.getByRole("combobox"),{target:{value:"ppm"}});
  expect(trace.getByText("D · колонка 4 · Ni")).toBeTruthy();
  expect(trace.getByText("E · колонка 5 · Ni")).toBeTruthy();
  fireEvent.click(trace.getByRole("button",{name:"Назначить в черновике (3)"}));
  expect(onApplyAll).not.toHaveBeenCalled();
  expect(screen.getByLabelText("Единица Total").value).toBe("");
  expect(screen.getByLabelText("Единица B2O3**").value).toBe("");
  expect(screen.getByLabelText("Единица Mystery element").value).toBe("");
  fireEvent.click(screen.getByRole("button",{name:"Применить сопоставление (7)"}));
  const decisions=onApplyAll.mock.calls[0][0];
  expect(decisions.map(d=>[d.source_index,d.canonical_field,d.unit])).toEqual([
    [0,"SiO2","wt.%"],[1,"FeOt","wt.%"],[2,"MgO","at.%"],
    [3,"Ni","ppm"],[4,"Ni","ppm"],[5,"Rb-custom","ppb"],[6,"Sr","ppm"]
  ]);
  expect(decisions.every(d=>d.method===null && d.measurement_set===null)).toBe(true);
});

test("reset removes staged label-group decisions without sending anything",()=>{
  const section={block_id:"b",sheet_name:"Synthetic",header_row:1,orientation:"rows_are_analyses",
    mappings:[pending(0,"SiO2","SiO2"),pending(1,"Ni","Ni")]};
  const onApplyAll=vi.fn();
  render(<ImportMappingEditor recipe={{sections:[section]}} activeBlockId="b" busy={false} onApplyAll={onApplyAll}/>);
  stage("Оксидные обозначения","wt.%",1);
  fireEvent.click(screen.getByRole("button",{name:"Сбросить изменения"}));
  expect(onApplyAll).not.toHaveBeenCalled();
  expect(groups("Оксидные обозначения").getByRole("combobox").value).toBe("");
  expect(screen.getByLabelText("Единица SiO2").value).toBe("");
});

function service() {
  const proc=spawn("python",["-m","petrolab.ndjson_service"],{
    cwd:resolve(process.cwd(),".."),env:{...process.env,PYTHONPATH:resolve(process.cwd(),"../src"),PYTHONUTF8:"1",OPENBLAS_NUM_THREADS:"1"}
  });
  const pending=new Map();
  createInterface({input:proc.stdout}).on("line",line=>{
    const response=JSON.parse(line),job=pending.get(response.request_id);
    if(!job)return;pending.delete(response.request_id);
    if(response.error)job.reject(new Error(JSON.stringify(response.error)));else job.resolve(response.result);
  });
  proc.on("error",error=>{for(const r of pending.values())r.reject(error);});
  proc.on("exit",()=>{for(const r of pending.values())r.reject(new Error("Service exited"));});
  return {call:(command,payload)=>new Promise((resolve,reject)=>{
    const request_id=randomUUID();pending.set(request_id,{resolve,reject});
    proc.stdin.write(JSON.stringify({request_id,protocol_version:"1.0",command,payload})+"\n");
  }),stop:()=>new Promise(resolve=>{proc.once("exit",resolve);proc.stdin.end();})};
}

test("real NDJSON draft and commit keep duplicate physical columns and unknowns for explicit review",async()=>{
  const folder=await mkdtemp(join(tmpdir(),"petrolab-label-qa-"));
  const file=join(folder,"synthetic.csv"),db=join(folder,"project.sqlite");
  const original="Analysis,SiO2,FeO(t),Ni,Rb,Ni,Total,Unknown,Na2O (wt.%)\nA,50,5,12,100,13,55,text,2\nB,51,6,14,110,15,57,note,3\n";
  await writeFile(file,original,"utf8");
  const api=service(),project={project_database_path:db};
  try{
    let response=await api.call("import.workspace.create",{...project,sources:[{staged_path:file}]});
    const section=response.active.recipe.sections[0];
    const onApplyAll=vi.fn();
    render(<ImportMappingEditor recipe={response.active.recipe} warnings={response.active.issues}
      activeBlockId={section.block_id} busy={false} onApplyAll={onApplyAll}/>);
    expect(groups("Оксидные обозначения").getByRole("button",{name:"Назначить в черновике (2)"})).toBeTruthy();
    expect(groups("Обозначения элементов").getByRole("button",{name:"Назначить в черновике (3)"})).toBeTruthy();
    stage("Оксидные обозначения","wt.%",2);
    stage("Обозначения элементов","ppm",3);
    expect(onApplyAll).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button",{name:"Применить сопоставление (5)"}));
    const decisions=onApplyAll.mock.calls[0][0];
    let session=response.session;
    response=await api.call("import.workspace.apply_decision",{...project,workspace_id:session.workspace_id,
      source_id:session.active_source_id,expected_revision:session.draft_revision,decision:{kind:"mappings",decisions}});
    expect(response.session.readiness.ready_to_commit).toBe(false); // Total / Unknown not guessed
    const reviewed=response.active.recipe.sections[0];
    const remaining=reviewed.mappings.filter(m=>m.target_role==="ignore"&&m.review_decision==="unresolved");
    expect(remaining).toHaveLength(2);
    session=response.session;
    response=await api.call("import.workspace.apply_decision",{...project,workspace_id:session.workspace_id,
      source_id:session.active_source_id,expected_revision:session.draft_revision,decision:{kind:"mappings",decisions:remaining.map(m=>({
        block_id:reviewed.block_id,source_axis:m.source_axis,source_index:m.source_column_index,target:"Ignore"
      }))}});
    expect(response.session.readiness.ready_to_commit).toBe(true);
    session=response.session;
    const commit=await api.call("import.workspace.commit",{...project,workspace_id:session.workspace_id,expected_revision:session.draft_revision});
    expect(commit.analysis_count).toBe(2);expect(commit.measurement_count).toBe(12);
    const result=await api.call("project.analyses.list",project);
    const row=result.analyses.find(r=>r.identity.Analysis==="A");
    expect(row.measurement_list.filter(m=>m.field==="Ni").map(m=>[m.source_cell,m.raw_token,m.unit])).toEqual([["D2","12","ppm"],["F2","13","ppm"]]);
    expect(row.measurements.FeOt.unit).toBe("wt.%");
    expect(row.measurements.Na2O.unit).toBe("wt.%");
    expect(await readFile(file,"utf8")).toBe(original);
  } finally {await api.stop();await rm(folder,{recursive:true,force:true});}
},15000);

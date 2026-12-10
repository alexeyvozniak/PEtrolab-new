// @vitest-environment jsdom
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { spawn, execFileSync } from "node:child_process";
import { createInterface } from "node:readline";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { join, resolve } from "node:path";
import { tmpdir } from "node:os";
import { randomUUID } from "node:crypto";
import { useState } from "react";
import { ImportWorkspace } from "../src/ImportWorkspace";
import { ImportAnalysisDomainPanel } from "../src/ImportAnalysisDomainPanel";

afterEach(cleanup);

function service() {
  const proc = spawn("python", ["-m", "petrolab.ndjson_service"], {
    cwd: resolve(process.cwd(), ".."), env: { ...process.env, PYTHONPATH: resolve(process.cwd(), "../src"), PYTHONUTF8:"1", OPENBLAS_NUM_THREADS:"1" },
  });
  const pending = new Map();
  const lines=createInterface({input:proc.stdout});
  lines.on("line", line => { const m=JSON.parse(line); const job=pending.get(m.request_id); if (!job) return;
    pending.delete(m.request_id); if (m.error) job.reject(new Error(JSON.stringify(m.error))); else job.resolve(m.result); });
  proc.on("error", err => { for (const p of pending.values()) p.reject(err); });
  proc.on("exit", () => { for (const p of pending.values()) p.reject(new Error("Service exited")); });
  const call = (command,payload) => new Promise((resolve,reject) => {
    const id=randomUUID(); pending.set(id,{resolve,reject}); proc.stdin.write(JSON.stringify({
      request_id:id, protocol_version:"1.0", command, payload
    })+"\n");
  });
  return {call,close:async()=>{ if (proc.exitCode !== null) return; const done=new Promise(r=>proc.once("exit",r));proc.stdin.end();await done; }};
}

test("Excel import: an explicit material decision for one of three rows is saved by the real NDJSON import; unknown remains importable",async()=>{
  const dir=await mkdtemp(join(tmpdir(),"rock-domain-ui-")), file=join(dir,"chem.xlsx"), db=join(dir,"project.sqlite");
  const api=service(), requests=[];
  try {
    execFileSync("python",["-c",`import sys
from openpyxl import Workbook
w=Workbook();s=w.active;s.title='Химия'
for r in [('Analysis','Method','Rock','MgO [wt.%]'),('WR-1','XRF','айликит',0),('Point-2','XRF','порода',7),('WR-3','ICP-MS','айликит','<0.2')]:s.append(r)
w.save(sys.argv[1])`,file]);
    const src=await readFile(file);
    const state=await api.call("import.workspace.create",{project_database_path:db,sources:[{staged_path:file}]});
    function RealWorkspace(){
      const [data,setData]=useState(state),[done,setDone]=useState(false),[busy,setBusy]=useState(false),[err,setErr]=useState("");
      const {active,session}=data;
      const send=async(op,extra={})=>{
        setBusy(true);
        try{
          const payload={workspace_id:session.workspace_id,expected_revision:session.draft_revision,source_id:session.active_source_id,...extra};
          requests.push({op,payload}); const out=await api.call("import.workspace."+op,payload);
          if(op==="commit")setDone(true);else setData(out);
        }catch(e){setErr(String(e));}finally{setBusy(false);}
      };
      if(err) return <p>{err}</p>;
      if(done) return <p>Импорт проверен</p>;
      return <ImportWorkspace workspace={session} inspection={active.inspection} recipe={active.recipe} plan={active.plan}
        sourceName="chem.xlsx" sourceDisplayPath={file} blockPreviews={{}} cleanClassification={active.classification}
        recipeWarnings={[]} blockDraftDirty={false} mappingDraftDirty={false} unresolvedReviewCount={0} canSaveImport={session.readiness.ready_to_commit} busy={busy}
        onCommit={()=>send("commit")} onAnalysisDomainDecision={decision=>send("apply_decision",{decision})} />;
    }
    const {container}=render(<RealWorkspace/>);
    const save=container.querySelector('[data-tour-target="review"]');
    expect(save.disabled).toBe(false); // With no decision all three can still be imported.
    const panel=within(screen.getByRole("region",{name:"Материал анализов"}));
    fireEvent.click(panel.getByRole("button",{name:/Что измерено/}));
    expect(panel.getByText("В файле подтверждено: 0 · Не определено: 3")).toBeTruthy();
    expect(panel.getByLabelText("Измеренный материал").value).toBe("");
    expect(panel.getAllByText("Проба не привязана")).toHaveLength(3);
    fireEvent.click(panel.getByRole("checkbox",{name:/Выбрать анализ WR-1, строка 2/}));
    expect(save.disabled).toBe(true);
    fireEvent.change(panel.getByLabelText("Измеренный материал"),{target:{value:"whole-rock"}});
    expect(panel.getByRole("button",{name:"Подтвердить материал выбранных"}).disabled).toBe(true);
    fireEvent.change(panel.getByLabelText("Кто подтвердил"),{target:{value:"Алексей"}});
    fireEvent.change(panel.getByLabelText("Основание"),{target:{value:"Навеска по протоколу №7"}});
    fireEvent.click(panel.getByRole("button",{name:"Подтвердить материал выбранных"}));
    await waitFor(()=>expect(panel.getByText("В файле подтверждено: 1 · Не определено: 2")).toBeTruthy());
    await waitFor(()=>expect(save.disabled).toBe(false));
    const decision=requests[0].payload.decision;
    expect(decision.preview_ids).toEqual([state.active.plan.planned_records[0].preview_id]);
    expect(decision.scope_fingerprint).toBe(state.active.plan.block_summaries[0].domain_scope_fingerprint);
    fireEvent.click(save);
    await screen.findByText("Импорт проверен");
    const persisted=JSON.parse(execFileSync("python",["-c",`import json,sqlite3,sys
c=sqlite3.connect(sys.argv[1])
print(json.dumps(c.execute("SELECT a.source_row_number,coalesce(d.domain,'unknown'),d.author,d.basis,m.raw_token,m.source_cell FROM analysis a LEFT JOIN analysis_domain_revision d USING(analysis_id) JOIN measurement m USING(analysis_id) ORDER BY a.source_row_number").fetchall(),ensure_ascii=False))`,db],{encoding:"utf8"}));
    expect(persisted).toEqual([[2,"whole-rock","Алексей","Навеска по протоколу №7","0","D2"],
      [3,"unknown",null,null,"7","D3"],[4,"unknown",null,null,"<0.2","D4"]]);
    expect(await readFile(file)).toEqual(src);
  }finally{await api.close();await rm(dir,{recursive:true,force:true});}
},15000);

test("mixed block source changes invalidate selection; transposed labels and pagination never apply to a hidden block",()=>{
  const summary={analysis_domain_counts:{unknown:17,mineral:0,"whole-rock":0,other:0}};
  const base={summary,issues:[],block_summaries:[{block_id:"b",enabled:true,domain_scope_fingerprint:"fp",analysis_domain_counts:summary.analysis_domain_counts}],
    planned_records:[...Array.from({length:16},(_,i)=>({block_id:"b",preview_id:String(i),identity:["AX"+i],orientation:"columns_are_analyses",
        source_column_number:i+2,analysis_domain:"unknown"})),{block_id:"different",preview_id:"foreign",identity:["foreign"]}]};
  const action=vi.fn(); const props={section:{block_id:"b",sheet_name:"T"},sourceName:"one.xlsx",revision:1,onDecision:action};
  const {rerender}=render(<ImportAnalysisDomainPanel {...props} plan={base}/>);
  fireEvent.click(screen.getByRole("button",{name:/Что измерено/}));
  const choose=(q,v)=>fireEvent.change(screen.getByLabelText(q),{target:{value:v}});
  fireEvent.click(screen.getByRole("button",{name:"Следующая страница"}));
  fireEvent.click(screen.getByRole("checkbox",{name:"Выбрать анализ AX15, столбец 17"}));
  choose("Измеренный материал","mineral"); choose("Кто подтвердил","A"); choose("Основание","B");
  fireEvent.click(screen.getByRole("button",{name:"Подтвердить материал выбранных"}));
  expect(action.mock.calls[0][0].preview_ids).toEqual(["15"]);
  const stale={...base,issues:[{code:"STALE_ANALYSIS_DOMAIN_REVIEW",block_id:"b"}],
        block_summaries:[{...base.block_summaries[0],domain_scope_fingerprint:"new"}]};
  rerender(<ImportAnalysisDomainPanel {...props} plan={stale} revision={2}/>);
  expect(screen.getByRole("alert")).toBeTruthy();
  expect(screen.getByText("Выбрано анализов: 0 из 16.")).toBeTruthy();
  choose("Измеренный материал","unknown");choose("Кто подтвердил","A");choose("Основание","Пересмотр");
  fireEvent.click(screen.getByRole("button",{name:"Выбрать страницу (15)"}));
  expect(screen.getByRole("button",{name:"Снять отметку с выбранных"}).disabled).toBe(true);
  fireEvent.click(screen.getByRole("button",{name:"Выбрать весь блок (16)"}));
  fireEvent.click(screen.getByRole("button",{name:"Снять отметку с выбранных"}));
  expect(action.mock.calls[1][0]).toMatchObject({scope_fingerprint:"new",domain:"unknown",preview_ids:Array.from({length:16},(_,i)=>String(i))});
});

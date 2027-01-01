// @vitest-environment jsdom
import React from "react";
import { afterEach, expect, test } from "vitest";
import { cleanup, fireEvent, render,screen,waitFor } from "@testing-library/react";
import { execFileSync } from "node:child_process";
import { mkdtempSync,writeFileSync,rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join,resolve,delimiter } from "node:path";
import { randomUUID } from "node:crypto";
import { CalculatedAxisEditor } from "../src/CalculatedAxisEditor.jsx";
import { measuredKey } from "../src/calculatedAxes";
afterEach(cleanup);
const python=process.env.PETROLAB_TEST_PYTHON||(process.platform==="win32"?"python":"python3");
const root=resolve(".."),env={...process.env,PYTHONPATH:[join(root,"src"),process.env.PYTHONPATH].filter(Boolean).join(delimiter),PYTHONUTF8:"1"};
test("real project Al/Si–Mg/Si: select measured oxide molar ratios, no structural APFU",async()=>{
 const dir=mkdtempSync(join(tmpdir(),"petrolab-measured-oxide-molar-"));
 try{
  const db=join(dir,"project.sqlite"),source=join(dir,"source.csv");
  // Actual published Heft et al. chlorite benchmark: PANGAEA.782657, source row 1.
  writeFileSync(source,"Analysis,Method,Mineral,SiO2 (wt.%),Al2O3 (wt.%),MgO (wt.%)\nA1,EPMA,chlorite,28.53,18.43,16.65\n","utf8");
  execFileSync(python,["-c","import sys; from pathlib import Path; from petrolab.import_apply import apply_import_plan; from petrolab.desktop_workflow import suggest_import_recipe; db,src=map(Path,sys.argv[1:]); apply_import_plan(db,src,suggest_import_recipe(src)['recipe'])",db,source],{env,encoding:"utf8"});
  const command=async(command,payload={})=>{
   const r=JSON.parse(execFileSync(python,[join(root,"scripts/petrolab_service.py")],{env,input:JSON.stringify({protocol_version:"1.0",request_id:randomUUID(),command,payload:{project_database_path:db,...payload}})+"\n",encoding:"utf8"}));
   if(r.error)throw Error(r.error.message);return r.result;
  };
  const catalog=await command("plot_data.catalog"),si=catalog.axes.find(a=>a.field==="SiO2"),al=catalog.axes.find(a=>a.field==="Al2O3"),mg=catalog.axes.find(a=>a.field==="MgO");
  const plottedAxes=[al,mg], loadCatalog=async()=>catalog;
  for(const [index,numerator] of [[0,al],[1,mg]]){
   cleanup();
   let applied;
   render(<CalculatedAxisEditor axes={catalog.axes} loadCatalog={loadCatalog} panel={{kind:"binary",axes:plottedAxes}} apply={(i,a)=>{applied=a;plottedAxes[i]=a;}}/>);
   const details=screen.getByText("Расчётная ось").parentElement;
   details.open=true;fireEvent(details,new Event("toggle"));
   fireEvent.change(await screen.findByLabelText("Заменить ось"),{target:{value:String(index)}});
   fireEvent.change(screen.getByLabelText("Расчёт"),{target:{value:"molar_cation_ratio"}});
   expect(screen.getByText(/Не APFU, не нормировка к 100%/)).toBeTruthy();
   fireEvent.change(screen.getByLabelText("Компонент 1"),{target:{value:measuredKey(numerator)}});
   fireEvent.change(screen.getByLabelText("Компонент 2"),{target:{value:measuredKey(si)}});
   fireEvent.click(screen.getByRole("button",{name:"Применить расчётную ось"}));
   expect(applied.unit).toBe("mol/mol");
   expect(applied.calculation.operation).toBe("molar_cation_ratio");
  }
  const plot=await command("plot_data.query",{kind:"binary",axes:plottedAxes});
  expect(plot.points[0].values[0]).toBeCloseTo(.7613267373940386882,12);
  expect(plot.points[0].values[1]).toBeCloseTo(.8699933345689479201,12);
  expect(plot.points[0].axis_inputs[0].molar_cation_ratio_basis.basis_note).toMatch("no structural APFU");
 }finally{rmSync(dir,{recursive:true,force:true});}
},30000);

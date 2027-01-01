// @vitest-environment jsdom
import React from "react";
import { afterEach, expect, test } from "vitest";
import { cleanup, fireEvent, render, screen, within, waitFor } from "@testing-library/react";
import { execFileSync } from "node:child_process";
import { mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve, delimiter } from "node:path";
import { randomUUID } from "node:crypto";
import { CalculatedAxisEditor } from "../src/CalculatedAxisEditor.jsx";
import { AnalysisFormula } from "../src/AnalysisFormula.jsx";

afterEach(cleanup);
const python=process.env.PETROLAB_TEST_PYTHON||(process.platform==="win32"?"python":"python3");
const root=resolve(".."), env={...process.env,PYTHONPATH:[join(root,"src"),process.env.PYTHONPATH].filter(Boolean).join(delimiter),PYTHONUTF8:"1"};

for(const c of [
  {method:"formula.sphalerite.1s",label:"Сфалерит · атомные отношения на 1 S",basis:"sulfur_basis",n:1,
   csv:"Analysis,Mineral,S (wt.%),Zn (wt.%),Fe (wt.%),Cu (wt.%),As (wt.%)\nSP1,sphalerite,34.86,55.47,5.42,3.88,ND\n",
   display:"Атомы на 1 измеренный S",field:"Zn",value:.7802780408879323,expected:"0,780278",guard:/не структурная формула, не валентность/},
  {method:"formula.melilite.7o",label:"Мелилит Ca-силикатного ряда на 7 O (исходная форма Fe)",basis:"oxygen_basis",n:7,
   csv:"Analysis,Mineral,SiO2 (wt.%),Fe2O3 (wt.%),MgO (wt.%),CaO (wt.%),Na2O (wt.%)\nM1,melilite,42.7,13.9,7.6,30.8,5.2\n",
   display:"APFU",field:"Fe3+",value:.4866333078475872,expected:"0,4866333",guard:/Суммарное Fe не делится по валентностям/},
   {method:"formula.monazite.1p",label:"Монацит · атомные отношения на 1 P",basis:"phosphorus_basis",n:1,
   csv:"Analysis,Mineral,P (wt.%),Ce (wt.%),Th (wt.%),U (wt.%)\nM1,monazite,13.5337,27.295,1.0203,0.1489\n",
   display:"Атомы на 1 измеренный P (atom/P)",field:"Th",value:.01006342417301930084,expected:"0,01006342",guard:/Атомы на 1 измеренный P \(atom\/P\), не структурные APFU/,series:"element_ratio"},
   {method:"formula.pyrite.1s",label:"Пирит · атомные отношения на 1 S",basis:"sulfur_basis",n:1,
   csv:"Analysis,Mineral,S (wt.%),Fe (wt.%),Cu (wt.%)\nPy1,pyrite,53.51,46.21,0.06\n",
   display:"Атомы на 1 измеренную S (atom/S)",field:"Fe",value:.4957699966430364071,expected:"0,49577",guard:/Атомы на 1 измеренную S \(atom\/S\), не структурные APFU/,series:"element_ratio",unit:"atom/S"},
   {method:"formula.spinel.4o.droop",label:"Шпинель 4 O с оценкой Fe³⁺ по Droop",basis:"oxygen_basis",n:4,
   csv:"Analysis,Mineral,Al2O3 (wt.%),MnO (wt.%),TiO2 (wt.%),FeOt (wt.%),MgO (wt.%),Cr2O3 (wt.%),NiO (wt.%),V2O3 (wt.%),SiO2 (wt.%),CaO (wt.%)\nMt1,magnetite,0.770,0.087,0.310,89.512,0.024,0.575,0.030,1.102,0.048,0\n",
   display:"APFU",field:"Fe3+",value:1.8913284560788721,expected:"1,891328",guard:/Пробная сумма катионов: всё Fe как FeO, до оценки Fe³⁺/}
]){
  test("actual recovered formula workbench: "+c.method+" review/save/reopen",async()=>{
    const dir=mkdtempSync(join(tmpdir(),"petrolab-recovered-formula-"));
    try{
      const db=join(dir,"project.sqlite"),source=join(dir,"source.csv");writeFileSync(source,c.csv,"utf8");
      const analysis=JSON.parse(execFileSync(python,["-c",
        "import json,sys; from pathlib import Path; from petrolab.import_apply import apply_import_plan; from petrolab.desktop_workflow import suggest_import_recipe,list_project_analyses; db,src=map(Path,sys.argv[1:]); apply_import_plan(db,src,suggest_import_recipe(src)['recipe']); print(json.dumps(list_project_analyses(db)['analyses'][0]))",
        db,source],{env,encoding:"utf8"}));
      const command=async(command,payload)=>{
        const r=JSON.parse(execFileSync(python,[join(root,"scripts/petrolab_service.py")],{env,
          input:JSON.stringify({protocol_version:"1.0",request_id:randomUUID(),command,payload:{project_database_path:db,...payload}})+"\n",encoding:"utf8"}));
        if(r.error)throw new Error(r.error.message);return r.result;
      };
      render(<AnalysisFormula analysis={analysis} label="A1" command={command}/>);
      fireEvent.click(screen.getByRole("button",{name:"Рассчитать формулу"}));
      const dialog=within(await screen.findByRole("dialog",{name:"Формулы минералов"}));
      await dialog.findByRole("option",{name:c.label});
      fireEvent.change(dialog.getByLabelText("Метод пересчёта"),{target:{value:c.method}});
      await waitFor(()=>expect(dialog.getByRole("button",{name:"Проверить вход"}).disabled).toBe(false));
      if(c.method.includes("sphalerite"))expect(dialog.getByRole("checkbox",{name:/^As /}).disabled).toBe(true);
      fireEvent.click(dialog.getByRole("button",{name:"Проверить вход"}));
      expect(await dialog.findByText(c.display,{exact:true})).toBeTruthy();
      expect(dialog.getAllByText(c.expected).length).toBeGreaterThan(0);
      expect(dialog.getByText(c.guard)).toBeTruthy();
      fireEvent.click(dialog.getByRole("button",{name:"Сохранить расчёт"}));
      await waitFor(()=>expect(dialog.getByRole("button",{name:"Пересчитать"})).toBeTruthy());
      const [saved]=await command("formula.runs.list",{analysis_id:analysis.analysis_id});
      const result=await command("formula.run.open",{run_id:saved.id});
      expect(result.method_id).toBe(c.method);
      expect(result.method_definition[c.basis]).toBe(c.n);
      const values=result.result_manifest[c.series||"apfu"];
      expect(values[c.field]).toBeCloseTo(c.value,12);
      if(c.series){
        expect(result.result_manifest).not.toHaveProperty("apfu");
        cleanup();
        const catalog=await command("plot_data.catalog",{include_formula:true});
        const sulfur=c.unit==="atom/S",denominator=sulfur?"S":"P",unit=c.unit||"atom/P";
        const ce=catalog.axes.find(a=>a.field===(sulfur?"Fe":"Ce")),p=catalog.axes.find(a=>a.field===denominator);
        let applied;
        const loadCatalog=async()=>await command("plot_data.catalog",{include_formula:true});
        render(<CalculatedAxisEditor axes={catalog.axes} loadCatalog={loadCatalog} panel={{kind:"binary",axes:[ce,p]}} apply={(i,a)=>{applied=a;}}/>);
        const details=screen.getByText("Расчётная ось").parentElement;
        details.open=true;fireEvent(details,new Event("toggle"));
        fireEvent.change(await screen.findByLabelText("Расчёт"),{target:{value:sulfur?"formula_sulfur_ratio":"formula_ratio"}});
        await screen.findByRole("option",{name:new RegExp(c.label.split(" · ")[0]+" · атомные отношения")});
        fireEvent.change(screen.getByLabelText("Метод формулы"),{target:{value:"0"}});
        fireEvent.change(screen.getByLabelText("Компонент "+unit),{target:{value:"element_ratio."+c.field}});
        fireEvent.click(screen.getByRole("button",{name:"Выбрать однозначные расчёты"}));
        fireEvent.click(screen.getByRole("button",{name:"Применить расчётную ось"}));
        expect(applied).toMatchObject({field:"element_ratio."+c.field,unit});
        const plotted=await command("plot_data.query",{kind:"binary",axes:[applied,p]});
        expect(plotted.points[0].values[0]).toBeCloseTo(c.value,12);
      }
      if(c.method.endsWith(".droop")) expect(values).toHaveProperty("Fe2+");else expect(values).not.toHaveProperty("Fe2+");
      expect(result.result_manifest).not.toHaveProperty("site_occupancy_apfu");
    }finally{rmSync(dir,{recursive:true,force:true});}
  },30000);
}

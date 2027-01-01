// @vitest-environment jsdom
import React from "react";
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within, waitFor } from "@testing-library/react";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { resolve, join } from "node:path";
import { randomUUID } from "node:crypto";
import { RocksWorkspace } from "../src/RocksWorkspace.jsx";
import RocksIsotopes from "../src/RocksIsotopes.jsx";
import RocksNormalization from "../src/RocksNormalization.jsx";
import PartitionCoefficientCalculator from "../src/PartitionCoefficientCalculator.jsx";

afterEach(cleanup);
const python=process.env.PETROLAB_TEST_PYTHON||(process.platform==="win32"?"python":"python3");
const root=resolve(".."), env={...process.env,PYTHONPATH:join(root,"src"),PYTHONUTF8:"1"};
const realInvoke=()=>vi.fn(async(command,payload)=>JSON.parse(execFileSync(python,[join(root,"scripts/petrolab_service.py")],{
  env,input:JSON.stringify({protocol_version:"1.0",request_id:randomUUID(),command,payload})+"\n",encoding:"utf8"
})));
const change=(panel,label,value)=>fireEvent.change(panel.getByLabelText(label),{target:{value}});
async function open(){
  fireEvent.click(screen.getByRole("button",{name:"Коэффициенты распределения (D)"}));
  const panel=within(screen.getByRole("region",{name:"Калькулятор минерал–расплав"}));
  await panel.findByRole("option",{name:"Один эксперимент"});
  return panel;
}
function fill(panel){
  const values=[
    ["Основа подбора пары","paired_experiment"],["Шифр пары / опыта","28/M20"],["Минеральная фаза","biotite"],
    ["Материал расплава","quenched_glass"],["Источник (DOI или описание)","https://doi.org/10.1007/s00410-021-01831-3"],
    ["Условия, если известны","2 kbar, 800 °C, 30 days"],["Элемент","Ta"],["Общая единица обеих концентраций","wt.%"],
    ["Общая массовая основа","same_reported_oxide_mass"],["Точное обозначение оксида в обеих фазах","Ta oxide, same basis"],
    ["Минерал: вид значения","within_run_mean"],["Расплав: вид значения","within_run_mean"],
    ["Минерал: исходная концентрация","0,251"],["Расплав: исходная концентрация","0,133"],
    ["Минерал: исходная ячейка или строка таблицы","Table 1 / biotite"],["Расплав: исходная ячейка или строка таблицы","Table 1 / glass"],
  ];
  for(const [label,value] of values)change(panel,label,value);
}
const confirm=panel=>fireEvent.click(panel.getByLabelText(/Я сверил источник/));
const submit=panel=>panel.getByRole("button",{name:"Рассчитать D"});

test("from rocks trace workspace through real NDJSON, published Ta D and source, uncertainty and unchanged project",async()=>{
  const dir=mkdtempSync(join(tmpdir(),"petrolab-partition-ui-"));
  try{
    const db=join(dir,"project.sqlite");
    execFileSync(python,["-c","from petrolab.import_apply import open_project; import sys; open_project(sys.argv[1]).close()",db],{env});
    const before=readFileSync(db);
    const invoke=realInvoke();
    render(<RocksWorkspace projectDatabasePath={db} invoke={invoke} Normalization={RocksNormalization} Isotopes={RocksIsotopes}/>);
    fireEvent.click(screen.getByRole("button",{name:"Элементы и РЗЭ",exact:true}));
    expect(invoke.mock.calls.some(([cmd])=>cmd.startsWith("partition.coefficients"))).toBe(false);
    const panel=await open();
    expect(submit(panel).disabled).toBe(true);
    fill(panel);
    fireEvent.click(panel.getAllByText(/Неопределённость концентрации/)[0]);
    fireEvent.click(panel.getAllByText(/Неопределённость концентрации/)[1]);
    change(panel,"Минерал: вид неопределённости","replicate_sd");
    change(panel,"Минерал: неопределённость","0,028");
    change(panel,"Расплав: вид неопределённости","replicate_sd");
    change(panel,"Расплав: неопределённость","0,002");
    fireEvent.click(panel.getByText("Неопределённость D (необязательно)"));
    change(panel,"Модель распространения неопределённости","replicate_sd_dispersion");
    change(panel,/Корреляция ρ/,"0");
    fireEvent.click(panel.getByText("Сопоставить с опубликованным D (необязательно)"));
    change(panel,"Опубликованное D","1,89");change(panel,"Источник опубликованного D","Table 1 / D");
    expect(submit(panel).disabled).toBe(true);
    confirm(panel);
    fireEvent.click(submit(panel));
    const result=within(await panel.findByRole("region",{name:"Результат распределения"}));
    expect(result.getByText("1,88721805")).toBeTruthy();
    expect(result.getByText("1,89")).toBeTruthy();
    expect(result.getByText(/Условный разброс/)).toBeTruthy();
    expect(result.getByText(/не стандартная неопределённость среднего/)).toBeTruthy();
    expect(result.getByText(/Проект не изменён/)).toBeTruthy();
    fireEvent.click(result.getByText("Исходные значения, модель и источники"));
    expect(result.getByText("partition.mineral_melt.concentration_ratio · 1.0.0")).toBeTruthy();
    expect(result.getByText(/Table 1 \/ glass · 0,133/)).toBeTruthy();
    const [command,payload]=invoke.mock.calls.at(-1);
    expect(command).toBe("partition.coefficients.calculate");
    expect(payload.pair.pair_id).toBe("28/M20");
    expect(payload.rows[0].mineral.raw_token).toBe("0,251");
    expect(payload.rows[0].reported_d.value).toBe(1.89);
    expect(readFileSync(db)).toEqual(before);
    change(panel,"Минерал: исходная концентрация","0,252");
    expect(panel.queryByRole("region",{name:"Результат распределения"})).toBeNull();
    expect(submit(panel).disabled).toBe(true);
  }finally{rmSync(dir,{recursive:true,force:true});}
},30000);

test("censored mineral gives upper bound, censoring or zero melt gives explicit exclusion, never substituted values",async()=>{
  const invoke=realInvoke();
  render(<PartitionCoefficientCalculator invoke={invoke}/>);
  const panel=await open();fill(panel);
  change(panel,"Минерал: статус концентрации","below_detection_limit");
  change(panel,"Минерал: исходная концентрация","<0,08");
  confirm(panel);fireEvent.click(submit(panel));
  const result=within(await panel.findByRole("region",{name:"Результат распределения"}));
  expect(result.getByText("< 0,601503759")).toBeTruthy();
  expect(result.getByText(/Верхняя граница условна/)).toBeTruthy();
  expect(invoke.mock.calls.at(-1)[1].rows[0].mineral.value).toBeNull();
  change(panel,"Расплав: исходная концентрация","0");
  confirm(panel);fireEvent.click(submit(panel));
  expect((await panel.findByRole("alert")).textContent).toContain("Нулевая концентрация расплава");
  expect(panel.getByText("Не рассчитано")).toBeTruthy();
},30000);

test("late calculated result cannot survive a change of source/run",async()=>{
  let deliver;
  const service=realInvoke();
  const invoke=vi.fn(async(command,payload)=>{
    const data=await service(command,payload);
    if(command!=="partition.coefficients.calculate")return data;
    return new Promise(resolve=>{deliver=()=>resolve(data);});
  });
  render(<PartitionCoefficientCalculator invoke={invoke}/>);
  const panel=await open();fill(panel);confirm(panel);fireEvent.click(submit(panel));
  await waitFor(()=>expect(deliver).toBeTypeOf("function"));
  change(panel,"Шифр пары / опыта","different run");
  deliver();await new Promise(resolve=>setTimeout(resolve,0));
  expect(panel.queryByRole("region",{name:"Результат распределения"})).toBeNull();
  expect(submit(panel).disabled).toBe(true);
},30000);

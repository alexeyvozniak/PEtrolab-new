// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeAll, afterAll, expect, test, vi } from "vitest";
import { cleanup, render, screen, fireEvent, within } from "@testing-library/react";
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { randomUUID, createHash } from "node:crypto";
import { join, resolve } from "node:path";
import RocksNormalization from "../src/RocksNormalization";

const python=process.env.PETROLAB_TEST_PYTHON || "python";
const env={...process.env,PYTHONPATH:resolve("../src")};
let dir,fx,checksum;
const digest=p=>createHash("sha256").update(readFileSync(p)).digest("hex");
async function invoke(command,payload) {
  const request={request_id:randomUUID(),protocol_version:"1.0",command,payload};
  return JSON.parse(execFileSync(python,["-m","petrolab.ndjson_service"],{env,input:JSON.stringify(request)+"\n",encoding:"utf8",maxBuffer:12e6}).trim());
}
function draw(kind="ree_pattern",extra={}){return render(<RocksNormalization projectDatabasePath={fx.path} analysisIds={fx.ids}
    analyses={fx.analyses} invoke={invoke} kind={kind} {...extra}/>);}
const fill = async()=>fireEvent.change(await screen.findByLabelText(/Материал и база/),{target:{value:"Проверено по протоколу: валовая навеска."}});
const run=()=>fireEvent.click(screen.getByRole("button",{name:"Рассчитать нормировку"}));
beforeAll(()=>{dir=mkdtempSync(join(tmpdir(),"rocks-norm-ui-"));fx=JSON.parse(execFileSync(python,["tests/rocks_normalization_fixture.py",dir],{env,encoding:"utf8"}));checksum=digest(fx.path);});
afterEach(()=>{cleanup();expect(digest(fx.path)).toBe(checksum);});
afterAll(()=>{if(dir)rmSync(dir,{recursive:true,force:true});});

test("C1, primitive mantle, ppm/ppb, masked values, gaps and provenance use actual service",async()=>{
  draw(); await fill();run();
  const result=await screen.findByRole("region",{name:"Результат нормировки"});
  expect(within(result).getByRole("heading",{name:"Отношение к эталону: Хондрит C1"})).toBeTruthy();
  expect(within(result).getByText(/Не подтверждён валовый анализ/)).toBeTruthy();
  expect(within(result).getByRole("img").querySelectorAll('path').length).toBe(4);
  const a=screen.getByRole("heading",{name:/^S1 ·/}).closest("section");
  expect(within(a).getByText("100")).toBeTruthy();expect(within(a).getByText("306 ppb")).toBeTruthy();
  expect(within(a).getByText("0,5")).toBeTruthy();expect(within(a).getByText("Измеренный ноль не отображается на логарифмической шкале")).toBeTruthy();
  expect(within(a).getByText(/B2 · ID/)).toBeTruthy();
  const comparison=screen.getByRole("region",{name:"Сравнение выбранных анализов"});
  fireEvent.click(within(comparison).getByRole("button",{name:"Измерено",exact:true}));
  expect(within(comparison).getByText("23.7 ppm")).toBeTruthy();
  fireEvent.click(within(comparison).getByRole("button",{name:"Хондрит C1",exact:true}));
  expect(within(comparison).getByText("100")).toBeTruthy();
  const b=screen.getByRole("heading",{name:/^S2 ·/}).closest("section");
  expect(within(b).getByText("<0.01 ppm")).toBeTruthy();expect(within(b).getByText("Ниже предела обнаружения")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Эталон"),{target:{value:"sun_mcdonough_1989_mantle_diagram_v1"}});
  expect(screen.queryByRole("region",{name:"Результат нормировки"})).toBeNull();run();
  const updated=await screen.findByRole("heading",{name:"Отношение к эталону: Примитивная мантия"});
  expect(updated).toBeTruthy();
  expect(within(screen.getByRole("heading",{name:/^S1 ·/}).closest("section")).getByText(/^34,4978/)).toBeTruthy();
},20000);

test("oxide closure requires explicit Fe, warns above 100, retains raw and masks incomplete MnO",async()=>{
  draw("major_sum_100");await fill();
  expect(screen.getByRole("button",{name:"Рассчитать нормировку"}).disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("Представление железа"),{target:{value:"as_reported_FeOt"}});run();
  expect(await screen.findByText(/Сумма 110 мас.% превышает 100 на 10/)).toBeTruthy();
  expect(screen.getByText(/Это не безводный пересчёт/)).toBeTruthy();
  expect(screen.getByText(/Не рассчитано: MnO: Ниже предела обнаружения/)).toBeTruthy();
  const b=screen.getByRole("heading",{name:/^S2 ·/}).closest("section");
  expect(within(b).getByText("<0.02 wt.%")).toBeTruthy();
  expect(within(b).getAllByText(/Знаменатель недоступен/).length).toBeGreaterThan(0);
},15000);

test("trend is a separate review of measured axes and shows independent sample count and policies",async()=>{
  draw();await fill();fireEvent.click(screen.getByText("На чём держится тренд?"));
  for (const [label,field] of [["Ось X","SiO2"],["Ось Y","MgO"]]) {
    const sel=screen.getByLabelText(label);fireEvent.change(sel,{target:{value:[...sel.options].find(o=>o.text.startsWith(field+" [")).value}});
  }
  fireEvent.click(screen.getByRole("button",{name:"Проверить тренд"}));
  expect(await screen.findByText(/Включено 4 анализов, 4 образцов/)).toBeTruthy();
  expect(screen.getByText("Каждый образец имеет одинаковый вес")).toBeTruthy();
  expect(screen.getByText("Все анализы имеют одинаковый вес")).toBeTruthy();
},15000);

test("no selection does not query; no automatic choice between source blocks",async()=>{
  const send=vi.fn(invoke);const second={...fx.analyses[1],block_id:"Other block"};const metadata=[fx.analyses[0],second,...fx.analyses.slice(2)];
  const ui=draw("ree_pattern",{analysisIds:[],invoke:send});expect(send).not.toHaveBeenCalled();
  ui.rerender(<RocksNormalization projectDatabasePath={fx.path} analysisIds={fx.ids} analyses={metadata} invoke={send}/>);
  await fill();expect(screen.getByLabelText("Источник, лист и блок").value).toBe("");
  expect(screen.getByRole("button",{name:"Рассчитать нормировку"}).disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("Источник, лист и блок"),{target:{value:screen.getByLabelText("Источник, лист и блок").options[1].value}});
  expect(screen.getByLabelText(/Материал и база/).value).toBe("");
},10000);

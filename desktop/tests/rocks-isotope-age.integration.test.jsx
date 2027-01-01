// @vitest-environment jsdom
import React from "react";
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within, waitFor } from "@testing-library/react";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { resolve, join } from "node:path";
import { randomUUID } from "node:crypto";
import RocksIsotopes from "../src/RocksIsotopes.jsx";
import { RocksWorkspace } from "../src/RocksWorkspace.jsx";
import RocksNormalization from "../src/RocksNormalization.jsx";

afterEach(cleanup);
const python = process.env.PETROLAB_TEST_PYTHON || (process.platform === "win32" ? "python" : "python3");
const root = resolve(".."), env = {...process.env, PYTHONPATH:join(root,"src"), PYTHONUTF8:"1"};
const realInvoke = () => vi.fn(async(command,payload) => JSON.parse(execFileSync(python,[join(root,"scripts/petrolab_service.py")],{
  env,input:JSON.stringify({protocol_version:"1.0",request_id:randomUUID(),command,payload})+"\n",encoding:"utf8"
})));

function change(label, value, panel=screen) {
  fireEvent.change(panel.getByLabelText(label),{target:{value}});
}
async function openCalculator() {
  fireEvent.click(screen.getByRole("button",{name:"Рассчитать начальные отношения и εNd(t)"}));
  const panel = within(screen.getByRole("region",{name:"Калькулятор изотопных отношений"}));
  await panel.findByRole("option",{name:/^Nd ·/});
  return panel;
}
function fillNd(panel) {
  change("Изотопная система","Nd143",panel);
  change("Модель констант распада","legacy_1977_2017_v1",panel);
  change("Эталон для εNd(t)","legacy_alasino_2017_v1",panel);
  change("Возраст расчёта, млн лет","340",panel);
  change("143Nd/144Nd сегодня","0,51250",panel);
  change("147Sm/144Nd сегодня","0.160",panel);
}
const submit = panel => panel.getByRole("button",{name:"Рассчитать начальное отношение"});
const attest = panel => fireEvent.click(panel.getByRole("checkbox"));

test("actual rocks entry opens manual calculator with empty cohort; published Nd benchmark uses real service and leaves project unchanged",async () => {
  const dir=mkdtempSync(join(tmpdir(),"petrolab-age-ui-"));
  try {
    const db=join(dir,"project.sqlite");
    execFileSync(python,["-c","from petrolab.import_apply import open_project; import sys; open_project(sys.argv[1]).close()",db],{env});
    const before=readFileSync(db);
    const invoke=realInvoke();
    render(<RocksWorkspace projectDatabasePath={db} invoke={invoke} Normalization={RocksNormalization} Isotopes={RocksIsotopes}/>);
    fireEvent.click(screen.getByRole("button",{name:"Изотопия",exact:true}));
    expect(invoke.mock.calls.some(([cmd])=>cmd.startsWith("isotope.age"))).toBe(false);
    const panel=await openCalculator();
    expect(submit(panel).disabled).toBe(true);
    fillNd(panel);
    expect(submit(panel).disabled).toBe(true);
    attest(panel);
    fireEvent.click(submit(panel));
    const result=within(await panel.findByRole("region",{name:"Результат изотопного расчёта"}));
    expect(result.getByText("0,5121438282")).toBeTruthy();
    expect(result.getByText("-1,099239918")).toBeTruthy();
    expect(result.getByText(/Неопределённости не рассчитаны/)).toBeTruthy();
    expect(result.getByText(/ничего не записано/)).toBeTruthy();
    fireEvent.click(result.getByText("Параметры, допущения и источники расчёта"));
    expect(result.getByText("isotopes.initial.closed_system · 1.0.0")).toBeTruthy();
    expect(result.getByText("6.54e-12")).toBeTruthy();
    expect(result.getByText("legacy_alasino_2017_v1")).toBeTruthy();
    const [command,payload]=invoke.mock.calls.at(-1);
    expect(command).toBe("isotope.age.calculate");
    expect(payload).toEqual({system:"Nd143",decay_model_id:"legacy_1977_2017_v1",chur_reference_id:"legacy_alasino_2017_v1",
      age:{value:340,unit:"Ma"},input_basis:"present_day_atomic_ratios",closed_system_confirmed:true,
      ratios:{"143Nd/144Nd":{value:.5125,unit:"ratio"},"147Sm/144Nd":{value:.160,unit:"ratio"}}});
    expect(readFileSync(db)).toEqual(before);
    change("Возраст расчёта, млн лет","375",panel);
    expect(panel.queryByRole("region",{name:"Результат изотопного расчёта"})).toBeNull();
    expect(panel.getByRole("checkbox").checked).toBe(false);
    expect(submit(panel).disabled).toBe(true);
    change("147Sm/144Nd сегодня","<0.01",panel);
    attest(panel);
    expect(submit(panel).disabled).toBe(true);
    fireEvent.click(panel.getByRole("button",{name:"Закрыть калькулятор"}));
    expect(screen.queryByRole("region",{name:"Калькулятор изотопных отношений"})).toBeNull();
  } finally { rmSync(dir,{recursive:true,force:true}); }
},30000);

test("Pb207 requires historical constants and explicit isotope ratio; nonphysical result fails visibly",async () => {
  const invoke=realInvoke();
  render(<RocksIsotopes projectDatabasePath={null} analysisIds={[]} invoke={invoke}/>);
  const panel=await openCalculator();
  change("Изотопная система","Pb207",panel);
  expect(panel.queryByRole("option",{name:/IUGS–IUPAC/})).toBeNull();
  expect(panel.getByRole("option",{name:/Исторические значения/})).toBeTruthy();
  change("Модель констант распада","legacy_1977_2017_v1",panel);
  change("Возраст расчёта, млн лет","375",panel);
  change("207Pb/204Pb сегодня","15.6",panel);
  change("235U/204Pb сегодня","500",panel);
  attest(panel);
  fireEvent.click(submit(panel));
  expect((await panel.findByRole("alert")).textContent).toContain("Недопустимое начальное отношение");
  expect(panel.queryByRole("region",{name:"Результат изотопного расчёта"})).toBeNull();
  change("235U/204Pb сегодня","0,0617",panel);
  attest(panel);
  fireEvent.click(submit(panel));
  expect(await panel.findByText("15,57243561")).toBeTruthy();
  expect(panel.queryByText("εNd(t)",{exact:true})).toBeNull();
  expect(invoke.mock.calls.at(-1)[1].ratios["235U/204Pb"]).toEqual({value:.0617,unit:"ratio"});
},30000);

test("late real calculation response is ignored after an input edit",async () => {
  const service=realInvoke();
  let deliver;
  const invoke=vi.fn(async(cmd,payload)=>{
    const actual=await service(cmd,payload);
    if(cmd!=="isotope.age.calculate")return actual;
    return new Promise(resolve=>{deliver=()=>resolve(actual);});
  });
  render(<RocksIsotopes projectDatabasePath={null} analysisIds={[]} invoke={invoke}/>);
  const panel=await openCalculator();
  fillNd(panel);
  attest(panel);
  fireEvent.click(submit(panel));
  await waitFor(()=>expect(deliver).toBeTypeOf("function"));
  change("Возраст расчёта, млн лет","400",panel);
  deliver();
  await new Promise(resolve=>setTimeout(resolve,0));
  expect(panel.queryByRole("region",{name:"Результат изотопного расчёта"})).toBeNull();
  expect(submit(panel).disabled).toBe(true);
},30000);

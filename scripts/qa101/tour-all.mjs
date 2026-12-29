// Exercise AT-14 through the native PetroLab window on an isolated project.

import assert from "node:assert/strict";
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { once } from "node:events";
import { mkdir, mkdtemp, readdir, readFile, writeFile } from "node:fs/promises";
import { existsSync } from "node:fs";
import { get } from "node:http";
import { createServer } from "node:net";
import { dirname, join, resolve } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";

const [executableArg, evidenceArg, upgradeStatePath] = process.argv.slice(2);
assert(executableArg && evidenceArg, "Usage: node qa_installer_ui.mjs <petrolab-desktop.exe> <new evidence directory> [upgrade state JSON]");
const executable = resolve(executableArg);
const service = join(dirname(executable), "binaries", "petrolab-service.exe");
const evidence = resolve(evidenceArg);
await mkdir(evidence);
const workspace = join(evidence, "workspace");
await mkdir(workspace);
const database = join(workspace, "AT-14-Project.sqlite");
const source = join(workspace, "at14-analyses.csv");
const groupName = "AT-14 рабочая группа";
const layoutName = "AT-14 две диаграммы";
const initialTaskTitle = "Проверить импорт";
const completedTaskTitle = "Проверить импорт EPMA";
const chosenLabels = ["P2", "P6", "P4", "P1", "P7"];

function serviceRequest(command, payload = {}) {
  const request = {
    protocol_version: "1.0", request_id: randomUUID(), command,
    payload: { project_database_path: database, ...payload },
  };
  const process = spawnSync(service, [], { input: JSON.stringify(request) + "\n", encoding: "utf8", windowsHide: true, timeout: 45000 });
  if (process.error) throw process.error;
  assert.equal(process.status, 0, process.stderr);
  const response = JSON.parse(process.stdout);
  assert.equal(response.request_id, request.request_id);
  assert.ok(response.result, JSON.stringify(response));
  return response.result;
}

async function until(description, check, timeout = 25000) {
  for (const end = Date.now() + timeout; Date.now() < end;) {
    const value = await check();
    if (value) return value;
    await delay(150);
  }
  throw new Error(`AT-14 timed out: ${description}`);
}

async function debuggingPort() {
  const server = createServer().listen(0, "127.0.0.1");
  await once(server, "listening");
  const { port } = server.address();
  await new Promise((done) => server.close(done));
  return port;
}

function debugTargets(port) {
  // This request is confined to the machine running the installed app.
  // A per-request agent keeps CI proxy settings out of local discovery.
  return new Promise((resolve, reject) => {
    const request = get({ hostname: "127.0.0.1", port, path: "/json/list", agent: false }, (response) => {
      let body = "";
      response.setEncoding("utf8");
      response.on("data", (chunk) => { body += chunk; });
      response.on("error", reject);
      response.on("end", () => {
        if (response.statusCode !== 200) return reject(new Error(`WebView endpoint HTTP ${response.statusCode}`));
        try { resolve(JSON.parse(body)); } catch (error) { reject(error); }
      });
    });
    request.on("error", reject);
    request.setTimeout(2000, () => request.destroy(new Error("WebView endpoint request timed out")));
  });
}

function connect(socket) {
  let id = 0;
  const pending = new Map();
  socket.addEventListener("message", (event) => {
    const { id, result, error } = JSON.parse(event.data);
    const command = pending.get(id);
    if (!command) return;
    if (error) command.reject(new Error(error.message));
    else command.resolve(result);
  });
  return (method, params = {}) => new Promise((resolve, reject) => {
    const commandId = ++id;
    const finish = (callback) => (value) => {
      pending.delete(commandId);
      clearTimeout(timeout);
      callback(value);
    };
    const timeout = setTimeout(() => finish(reject)(new Error(`CDP timed out: ${method}`)), 10000);
    pending.set(commandId, { resolve: finish(resolve), reject: finish(reject) });
    socket.send(JSON.stringify({ id: commandId, method, params }));
  });
}

async function withWindow(check, { projectPath = database, editConfirmations = null } = {}) {
  const port = await debuggingPort();
  const profile = await mkdtemp(join(workspace, "webview-"));
  const child = spawn(executable, [], {
    cwd: dirname(executable), stdio: ["ignore", "pipe", "pipe"],
    env: { ...process.env, PETROLAB_PROJECT_DATABASE: projectPath ?? undefined, WEBVIEW2_USER_DATA_FOLDER: profile,
      WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: `--remote-debugging-port=${port} --remote-debugging-address=127.0.0.1` },
  });
  let appOutput = "";
  for (const stream of [child.stdout, child.stderr]) {
    stream.setEncoding("utf8");
    stream.on("data", (chunk) => { appOutput = (appOutput + chunk).slice(-4000); });
  }
  let socket, screenshot;
  let discovery = "no requests made";
  try {
    await once(child, "spawn");
    const target = await until("native WebView endpoint", async () => {
      assert.equal(child.exitCode, null, "PetroLab exited on startup");
      try {
        const pages = await debugTargets(port);
        const targets = pages.map((page) => ({ ...page, origin: URL.parse(page.url) }));
        discovery = `${pages.length} target(s) [${targets.map(({ type, origin }) =>
          `${type}: ${origin?.hostname || origin?.protocol || "empty"}`).join(", ")}]`;
        return targets.find(({ type, origin }) => type === "page" && origin?.hostname === "tauri.localhost");
      } catch (error) {
        discovery = `${error.code || "request failed"}: ${error.message}`;
        return null;
      }
    }, 60000);
    const address = new URL(target.webSocketDebuggerUrl);
    assert.equal(address.hostname, "127.0.0.1");
    socket = new WebSocket(address);
    await until("debugger connection", () => socket.readyState === WebSocket.OPEN, 5000);
    const command = connect(socket);
    if (editConfirmations) {
      socket.addEventListener("message", (event) => {
        const { method, params } = JSON.parse(event.data);
        if (method !== "Page.javascriptDialogOpening") return;
        const matches = params.type === "confirm" && params.message.startsWith("Записать правку в ячейку B2");
        editConfirmations.push(matches);
        command("Page.handleJavaScriptDialog", { accept: matches }).catch(() => {});
      });
    }
    const evaluate = async (fn, ...args) => {
      const { result, exceptionDetails } = await command("Runtime.evaluate", {
        expression: `(${fn.toString()})(...${JSON.stringify(args)})`, returnByValue: true, awaitPromise: true,
      });
      if (exceptionDetails) throw new Error(exceptionDetails.exception?.description || exceptionDetails.text);
      return result.value;
    };
    screenshot = async (name, selector) => {
      const clip = selector && await evaluate((selector) => {
        const { x, y, width, height } = document.querySelector(selector).getBoundingClientRect();
        return { x, y, width, height, scale: 1 };
      }, selector);
      const { data } = await command("Page.captureScreenshot", { format: "png", ...(clip ? { clip } : {}) });
      await writeFile(join(evidence, `${name}.png`), Buffer.from(data, "base64"));
    };
    await command("Page.enable");
    await command("Emulation.setDeviceMetricsOverride", { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
    const result = await check(evaluate, screenshot, command, child.pid);
    const close = `$app = Get-Process -Id ${child.pid} -ErrorAction Stop; if (-not $app.CloseMainWindow() -or -not $app.WaitForExit(15000)) { exit 1 }`;
    execFileSync("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command", close], { windowsHide: true, timeout: 18000 });
    return result;
  } catch (error) {
    if (screenshot) await screenshot("failure").catch(() => {});
    if (!socket || upgradeStatePath) {
      const inspect = `
        $port = ${port}
        $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
        $app = Get-Process -Id ${child.pid} -ErrorAction SilentlyContinue
        $workers = @(Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe'")
        $ours = @($workers | Where-Object { $_.ParentProcessId -eq ${child.pid} })
        @{
          appSession = $app.SessionId
          appHasWindow = [bool]$app.MainWindowHandle
          appWindowTitle = $app.MainWindowTitle
          listeners = $listeners.Count
          webviewChildren = $ours.Count
          webviewChildrenWithRequestedPort = @($ours | Where-Object { $_.CommandLine -like "*--remote-debugging-port=$port*" }).Count
        } | ConvertTo-Json -Compress
      `;
      let hostState;
      try {
        hostState = JSON.parse(execFileSync("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command", inspect], {
          encoding: "utf8", windowsHide: true, timeout: 8000,
        }));
      } catch { hostState = null; }
      const diagnostic = { error: error.message, port, pid: child.pid, discovery, hostState, appOutput };
      await writeFile(join(evidence, "webview-startup-failure.json"), JSON.stringify(diagnostic, null, 2));
      console.error("AT-14 WebView startup:", diagnostic);
    }
    throw error;
  } finally {
    socket?.close();
    if (child.exitCode === null) child.kill();
  }
}

async function click(evaluate, label) {
  await until(label, () => evaluate((label) => {
    const button = [...document.querySelectorAll("button")].find((button) => !button.disabled
      && (button.textContent.trim() === label || button.getAttribute("aria-label") === label));
    if (!button) return false;
    button.click();
    return true;
  }, label));
}
const csv=join(workspace,'training.csv'),svg=join(workspace,'panel.svg');
const original=await readFile("fixtures/import/ui-clean-table.csv");
assert.equal(serviceRequest("project.analyses.list").total,0);
await withWindow(async(evaluate,screenshot,command,pid)=>{
 const pick=async (path,save=false)=>until("dialog",()=>spawnSync("powershell.exe",["-NoProfile","-NonInteractive","-File",resolve("scripts/qa_native_import.ps1"),"-Action","File","-ProcessId",String(pid),"-Value",path,...(save?["-Name","ui-clean-table.csv"]:[])],{windowsHide:true,timeout:25000}).status===0);
 const step=async name=>{await until(name,()=>evaluate(name=>!!document.querySelector('.app-shell[data-tour-step="'+name+'"]'),name));console.log(name)};
 const btn=async label=>until(label,()=>evaluate(label=>{const b=[...document.querySelectorAll(".first-run-tour button")].find(x=>x.textContent.trim()===label&&!x.disabled);if(!b)return false;b.click();return true},label));
 await until("loaded",()=>evaluate(()=>!!document.querySelector(".overview-empty-actions .primary-button:enabled")));
 await click(evaluate,"Обучение");await click(evaluate,"Сохранить учебный CSV");await pick(csv,true);
 await until("csv",()=>existsSync(csv));assert.deepEqual(await readFile(csv),original);
 await btn("Показать");await step("file");await click(evaluate,"Выбрать файл");await pick(csv);
 await step("review");await screenshot("review");await click(evaluate,"Импортировать таблицу");await step("selection");
 for(const id of ["UI-1","UI-2"])await until(id,()=>evaluate(id=>{const b=document.querySelector('input[aria-label="Выбрать '+id+'"]');if(!b)return false;b.click();return true},id));
 await btn("Далее");await step("plot");await click(evaluate,"Построить диаграммы из таблицы");await step("axes");
 const select=async(label,text)=>until(label,()=>evaluate(({label,text})=>{
 const el=[...document.querySelectorAll('select')].find(x=>x.getAttribute('aria-label')===label||x.closest('label')?.firstChild?.textContent.trim()===label);
 if(!el)return false;const opt=[...el.options].find(o=>!o.disabled&&o.textContent.includes(text));if(!opt)return false;
 el.value=opt.value;el.dispatchEvent(new Event('change',{bubbles:true}));return true;},{label,text}));
 await select('Тип диаграммы','Бинарная');await select('Ось 1','SiO2');await select('Ось 2','MgO');
 await until('two points',()=>evaluate(()=>document.querySelector('.plot-panel')?.querySelectorAll('.plot-point').length===2));
 await btn("Далее");await step("export");await screenshot("export");
 await click(evaluate,"Выгрузить панель");await until("svg",()=>evaluate(()=>{const r=[...document.querySelectorAll("label")].find(x=>x.textContent.includes("SVG · Corel-safe"));if(!r)return false;r.click();return true}));
 await click(evaluate,"Сохранить графики");await pick(svg,true);await until('file',()=>existsSync(svg));
 await btn("Завершить");await click(evaluate,"Обучение");await until('restart',()=>evaluate(()=>!!document.querySelector('.first-run-tour')));await click(evaluate,'Закрыть тур');
});
const result=serviceRequest("project.analyses.list");assert.equal(result.total,2);assert.deepEqual(await readFile(csv),original);
const data=await readFile(svg,'utf8');assert.ok(data.includes('<svg')&&data.includes('SiO2')&&data.includes('MgO'));
await writeFile(join(evidence,"tour.json"),JSON.stringify({ids:result.analyses.map(a=>a.analysis_id),sha256:createHash('sha256').update(data).digest('hex')}));


const {TOUR_CHAPTERS}=await import("../../desktop/src/firstRunTourContent.js");
const hash=async p=>createHash("sha256").update(await readFile(p)).digest("hex");
async function snapshot(dir){
 const files={};
 for(const item of await readdir(dir,{withFileTypes:true})){
  if(item.name.startsWith("webview-"))continue;
  const path=join(dir,item.name);
  files[item.name]=item.isDirectory()?await snapshot(path):await hash(path);
 }
 return files;
}
const before=await snapshot(workspace);
const visits=[];
assert.deepEqual(TOUR_CHAPTERS.map(c=>c.steps.length),[6,4,4,3,3,4,3,3,2]);
await withWindow(async(evaluate,screenshot)=>{
 await until("loaded",()=>evaluate(()=>!!document.querySelector('[data-tour-target="checkpoint"]:enabled')));
 await click(evaluate,"Обучение");
 for(const [i,chapter] of TOUR_CHAPTERS.entries()){
  const title=await evaluate(index=>{
   const el=document.querySelector(".first-run-tour-chapters select");
   el.value=String(index);el.dispatchEvent(new Event("change",{bubbles:true}));
   return el.selectedOptions[0].textContent;
  },i);
  assert.equal(title,chapter.title);
  for(const [k,step] of chapter.steps.entries()){
   console.log("VISIT",i,k,step.title);
   await until("show "+step.id,()=>evaluate(expected=>{
    const box=document.querySelector(".first-run-tour");
    if(box?.querySelector("h3")?.textContent!==expected)return false;
    const show=box.querySelector(".first-run-tour-actions button:enabled");
    if(show?.textContent!=="Показать")return false;
    show.click();return true;
   },step.title));
   const target=step.target??step.id;
   await until("screen "+step.id,()=>evaluate((screen,target)=>document.querySelector(".topbar h2")?.textContent.trim()===screen&&document.querySelector(".app-shell")?.dataset.tourStep===target,step.screen,target));
   const detail=await evaluate(async target=>{
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
    const box=document.querySelector(".first-run-tour"),tips=box.querySelector("details");
    if(tips&&!tips.open)tips.querySelector("summary").click();
    const focus=document.activeElement;
    return {tips:Array.from(box.querySelectorAll("details[open] li"),x=>x.textContent),control:focus.dataset.tourTarget,nav:focus.dataset.tourScreen,match:[...document.querySelectorAll("[data-tour-target]")].some(x=>x.dataset.tourTarget.split(" ").includes(target)&&!x.disabled)};
   },target);
   assert.deepEqual(detail.tips,step.tips??[]);
   if(["axes","export","plot-kinds","publication-export","publication-profile","publication-check","project-portable"].includes(step.id)){
    if(step.id!=="publication-check")await until("enabled "+target,()=>evaluate(t=>!!document.querySelector('[data-tour-target~="'+t+'"]:enabled'),target));
    await until("show after load",()=>evaluate(()=>{
     const show=document.querySelector(".first-run-tour-actions button");
     if(!show||show.disabled)return false;
     show.click();return true;
    }));
    const settled=await evaluate(async ()=>{
     await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
     const x=document.activeElement;
     return {target:x.dataset.tourTarget,nav:x.dataset.tourScreen,label:x.getAttribute("aria-label")||x.closest("label")?.firstChild?.textContent||x.textContent.trim().slice(0,40)};
    });
    console.log("SETTLED",step.id,JSON.stringify(settled));
    if(step.id!=="publication-check")assert.equal(settled.target,target);
    detail.settled=settled;
    await screenshot("ready-"+step.id);
   }
   if(["publication-profile","publication-check","project-portable"].includes(step.id)){
    const state=await evaluate(t=>{
     const node=document.querySelector('[data-tour-target~="'+t+'"]');
     if(!node)return null;
     const r=node.getBoundingClientRect();
     return {title:document.querySelector(".topbar h2").textContent,tag:node.tagName,label:node.closest("label")?.firstChild?.textContent||node.textContent.trim(),style:getComputedStyle(node).outlineStyle,visible:r.height>0&&r.width>0&&r.right>0&&r.left<innerWidth&&r.top<innerHeight&&r.bottom>0,dialog:!!document.querySelector("dialog[open]")};
    },target);
    console.log("TARGET",step.id,JSON.stringify(state));
    assert.ok(state);
    assert.equal(state.title,step.id==="project-portable"?"Обзор":"Публикации");
    assert.equal(state.label.trim(),{"project-portable":"Перенос проекта","publication-profile":"Профиль журнала","publication-check":"Проверить пакет"}[step.id]);
    assert.equal(state.style,"dashed");
    assert.equal(state.dialog,false);
    if(step.id!=="publication-check")assert.ok(state.visible);
    detail.state=state;
   }
   visits.push({chapter:title,id:step.id,screen:step.screen,target,...detail});
   console.log("FOCUS",step.id,detail.control,detail.nav,detail.match);
   if(k===0)await screenshot("chapter-"+i);
   if(k+1<chapter.steps.length)await click(evaluate,"Далее");
  }
 }
 await click(evaluate,"Завершить");
 await until("closed",()=>evaluate(()=>!document.querySelector(".first-run-tour")&&!document.querySelector("[data-tour-step]")&&document.activeElement.textContent.trim()==="Обучение"));
});
const after=await snapshot(workspace);
const report={before,after,visits,ids:result.analyses.map(a=>a.analysis_id)};
await writeFile(join(evidence,"all-steps.json"),JSON.stringify(report,null,2));
assert.deepEqual(after,before);
assert.deepEqual(serviceRequest("project.analyses.list"),result);
console.log("READ_ONLY",visits.length,before["AT-14-Project.sqlite"],report.ids);

// Exercise AT-14 through the native PetroLab window on an isolated project.
import assert from "node:assert/strict";
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { once } from "node:events";
import { mkdir, mkdtemp, readdir, readFile, writeFile } from "node:fs/promises";
import { get } from "node:http";
import { createServer } from "node:net";
import { dirname, join, resolve } from "node:path";
import { setTimeout as delay } from "node:timers/promises";

delete process.env.PETROLAB_PYTHON;
delete process.env.PETROLAB_PYTHONPATH;
const executable = resolve(process.env.PETROLAB_RELEASE_BINARY);
const evidence = await mkdtemp(resolve("build/main-a3982cb/sample-groups-"));
const workspace = evidence;
const database = join(evidence, "AT-02.sqlite");
const source = join(evidence, "other-source.xlsx");
const upgradeStatePath = null;
const sha256 = (bytes) => createHash("sha256").update(bytes).digest("hex");
await writeFile(database, "");
console.log(evidence);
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



async function waitText(evaluate,text) {
  await until(text,()=>evaluate(text=>document.body.innerText.includes(text),text),45000);
}
async function pick(path,pid) {
  await until("Windows picker",() => {
    const action=spawnSync("powershell.exe",["-NoProfile","-NonInteractive","-File",resolve("scripts/qa_native_import.ps1"),
      "-Action","File","-Value",path,"-ProcessId",String(pid)],{windowsHide:true,timeout:5000});
    return action.status===0;
  });
}
const seed=join(evidence,"seed.csv");
const seedData="Analysis,Sample,SiO2 (wt.%)\nS1,K-17,38\n";
const incomingData="Analysis,Sample,SiO2 (wt.%)\nA1,K-17,39\nA2,K-17,40\nA3,K-17,<DL\n";
await writeFile(seed,seedData);
execFileSync(process.env.PETROLAB_QA_PYTHON,["-c",`import sys
from openpyxl import Workbook
book = Workbook()
for row in [("Analysis", "Sample", "SiO2 (wt.%)"), ("A1", "K-17", 39), ("A2", "North", 40), ("A3", "North", 41), ("A4", "South", 42), ("A5", None, 43)]:
    book.active.append(row)
book.save(sys.argv[1])
`,source],{windowsHide:true});
const originalWorkbook=await readFile(source);
async function field(evaluate,label,value,byText=false) {
  await until(label,()=>evaluate(({label,value,byText})=>{
    const control=document.querySelector(`[aria-label="${label}"]`);
    if(!control||control.disabled)return false;
    const target=byText?[...control.options].find(option=>option.textContent===value)?.value:value;
    if(target===undefined)return false;
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(control),"value").set.call(control,target);
    control.dispatchEvent(new Event(control.tagName==="SELECT"?"change":"input",{bubbles:true}));
    return true;
  },{label,value,byText}));
}
async function sourceRow(evaluate,row) {
  await until("source cell "+row,()=>evaluate(row=>{
    const cell=document.querySelector(`[aria-label="Ячейка ${row}:1"]`);
    if(!cell)return false;
    cell.dispatchEvent(new MouseEvent("contextmenu",{bubbles:true,button:2,clientX:440,clientY:280}));
    return true;
  },row));
  await until("Assign sample",()=>evaluate(()=>{
    const item=[...document.querySelectorAll('[role="menuitem"]')].find(item=>item.textContent.trim()==="Назначить образец");
    if(!item)return false;
    item.click();
    return true;
  }));
}
async function startImport(evaluate,pid,path) {
  await click(evaluate,"Импорт");
  await click(evaluate,"Выбрать файл");
  await pick(path,pid);
  await click(evaluate,"1 · Структура");
}
async function commit(evaluate) {
  await click(evaluate,"Сохранить импорт в проект");
  await until("Analyses workspace",()=>evaluate(()=>[...document.querySelectorAll("h1,h2")].some(h=>h.textContent.trim()==="Анализы")));
}
async function record(evaluate,label) {
  await until(label,()=>evaluate(label=>{
    const cell=[...document.querySelectorAll("table td")].find(cell=>cell.textContent.trim()===label);
    if(!cell)return false;
    cell.click();
    return true;
  },label));
}
async function assignment(evaluate,label) {
  return until("analysis "+label,()=>evaluate(label=>{
    const area=document.querySelector('[aria-label="Подробности анализа"]');
    if(!area||!area.innerText.includes(label))return null;
    const physical=[...area.querySelectorAll("dt")].find(item=>item.innerText==="Физический образец");
    return {name:physical?.nextElementSibling.innerText??null,id:physical?.nextElementSibling.title??null};
  },label));
}
async function groupPreview(evaluate) {
  await until("open group preview",()=>evaluate(()=>{
    const summary=[...document.querySelectorAll("summary")].find(node=>node.textContent.trim()==="Создать образцы");
    if(!summary)return false;
    if(!summary.parentElement.open)summary.click();
    return true;
  }));
  await until("sample source field",()=>evaluate(()=>{
    const label=[...document.querySelectorAll("label")].find(node=>node.innerText.startsWith("Поле для группировки"));
    const select=label?.querySelector("select");
    if(!select||select.disabled)return false;
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,"value").set.call(select,"1");
    select.dispatchEvent(new Event("change",{bubbles:true}));
    return true;
  }));
  await click(evaluate,"Предпросмотр групп образцов");
}
async function selectRows(evaluate,first,last) {
  await click(evaluate,`Выделить строку ${first}`);
  await until("extend raw range",()=>evaluate(last=>{
    const row=document.querySelector(`button[aria-label="Выделить строку ${last}"]`);
    if(!row||row.disabled)return false;
    row.dispatchEvent(new MouseEvent("click",{bubbles:true,shiftKey:true}));
    return true;
  },last));
}
await withWindow(async(evaluate,screenshot,command,pid)=>{
  await startImport(evaluate,pid,seed);
  await sourceRow(evaluate,2);
  await field(evaluate,"Физический образец","new");
  await field(evaluate,"Имя нового образца","K-17");
  await click(evaluate,"Связать с физическим образцом");
  await until("seed ready",()=>evaluate(()=>[...document.querySelectorAll("button")].some(b=>b.textContent.trim()==="Снять связь"&&!b.disabled)));
  await commit(evaluate);
  await startImport(evaluate,pid,source);
  await selectRows(evaluate,2,6);
  await groupPreview(evaluate);
  await waitText(evaluate,"K-17 · анализов: 1 · имя уже занято");
  assert.equal(await evaluate(()=>[...document.querySelectorAll("button")].find(b=>b.textContent==="Применить назначение").disabled),true);
  await evaluate(()=>document.querySelector('[aria-label="Группы образцов"]').scrollIntoView({block:"nearest"}));
  await screenshot("AT-05-group-conflict");
  await selectRows(evaluate,3,6);
  await groupPreview(evaluate);
  await waitText(evaluate,"Групп: 2 · Пустых значений: 1 · Уже назначено: 0");
  assert.ok(await evaluate(()=>document.body.innerText.includes("North · анализов: 2")&&document.body.innerText.includes("South · анализов: 1")));
  await evaluate(()=>document.querySelector('[aria-label="Группы образцов"]').scrollIntoView({block:"nearest"}));
  await screenshot("AT-05-group-preview");
  await click(evaluate,"Применить назначение");
  await waitText(evaluate,"Решение сохранено в этой очереди. Исходный файл не изменён.");
  await commit(evaluate);
});
const records=await withWindow(async(evaluate,screenshot,command,pid)=>{
  await click(evaluate,"Анализы");
  const actual={};
  for(const label of ["S1","A1","A2","A3","A4","A5"]){
    await record(evaluate,label);
    actual[label]=await assignment(evaluate,label);
  }
  assert.equal(actual.S1.name,"K-17");
  assert.deepEqual(actual.A1,{name:null,id:null});
  assert.equal(actual.A2.name,"North");
  assert.deepEqual(actual.A3,actual.A2);
  assert.equal(actual.A4.name,"South");
  assert.notEqual(actual.A4.id,actual.A2.id);
  assert.deepEqual(actual.A5,{name:null,id:null});
  await click(evaluate,"Образцы");
  await waitText(evaluate,"Образец K-17");
  await until("open North",()=>evaluate(()=>{
    const control=[...document.querySelectorAll("select")].find(e=>[...e.options].some(o=>o.textContent==="North · 2"));
    if(!control||control.disabled)return false;
    control.value=[...control.options].find(o=>o.textContent==="North · 2").value;
    control.dispatchEvent(new Event("change",{bubbles:true}));
    return true;
  }));
  await waitText(evaluate,"Образец North");
  await screenshot("AT-05-group-reopened");
  return actual;
});
assert.deepEqual(await readFile(source),originalWorkbook);
assert.equal(await readFile(seed,"utf8"),seedData);
await writeFile(join(evidence,"acceptance.json"),JSON.stringify({scenario:"AT-05 sample grouping packaged Windows window",
  selectedSourceSha256:sha256(originalWorkbook), conflictBlockedWholeDecision:true, emptyFieldsUnassigned:true, reopenedAssignments:records,
  sourcesUnchanged:true},null,2)+"\n");



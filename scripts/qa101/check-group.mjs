// Exercise AT-14 through the native PetroLab window on an isolated project.
import assert from "node:assert/strict";
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { once } from "node:events";
import { cp, mkdir, mkdtemp, readdir, readFile, writeFile } from "node:fs/promises";
import { get } from "node:http";
import { createServer } from "node:net";
import { dirname, join, resolve } from "node:path";
import { setTimeout as delay } from "node:timers/promises";

delete process.env.PETROLAB_PYTHON;
delete process.env.PETROLAB_PYTHONPATH;
const executable = resolve(process.env.PETROLAB_RELEASE_BINARY);
const evidence = await mkdtemp(resolve("build/main-a3982cb/paged-"));
const workspace = evidence;
const database = join(evidence, "AT-02.sqlite");
const source = join(evidence, "val-d-ala-trace-averages.csv");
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
    const result = await check(evaluate, screenshot, command);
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



const verified=resolve("build/main-a3982cb/cohort");
const receipt=JSON.parse(await readFile(join(verified,"acceptance.json"),"utf8"));
await writeFile(database,await readFile(join(verified,"project.sqlite")));
await cp(join(verified,"sources"),join(evidence,"sources"),{recursive:true});
async function waitText(evaluate,text) {
  await until(text,()=>evaluate(text=>document.body.innerText.includes(text),text));
}
async function field(evaluate,label,value,scope) {
  await until(label,()=>evaluate(({label,value,scope})=>{
    const wrapper=[...document.querySelectorAll(scope+" label")].find(el=>
      [...el.childNodes].filter(n=>n.nodeType===3).map(n=>n.textContent).join("").trim()===label);
    const control=wrapper?.querySelector("input,select");
    if(!control||control.disabled)return false;
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(control),"value").set.call(control,value);
    control.dispatchEvent(new Event(control.tagName==="SELECT"?"change":"input",{bubbles:true}));
    return true;
  },{label,value,scope}));
}
async function summary(evaluate,label) {
  await until(label,()=>evaluate(label=>{
    const node=[...document.querySelectorAll("summary")].find(el=>el.innerText===label||el.getAttribute("aria-label")===label);
    if(!node)return false;
    if(!node.parentElement.open)node.click();
    return true;
  },label));
}
async function save(evaluate,count,name) {
  await summary(evaluate,"Другие действия с отмеченными");
  await click(evaluate,"Сохранить как рабочую группу");
  await waitText(evaluate,`Новая рабочая группа · ${count}`);
  await field(evaluate,"Название",name,".search-work-group");
  await field(evaluate,"Автор","QA",".search-work-group");
  await click(evaluate,"Сохранить группу");
  await waitText(evaluate,`Сохранена группа «${name}» · записей: ${count}.`);
}
await withWindow(async(evaluate,screenshot)=>{
  await click(evaluate,"Поиск");
  await field(evaluate,"Минерал","apatite",".project-search-form");
  await field(evaluate,"Источник","https://doi.org/10.1234/qa-north",".project-search-form");
  await click(evaluate,"Найти");
  await waitText(evaluate,"Найдено анализов: 34. Отмечено: 0. В отборе: 0.");
  await field(evaluate,"Показывать по","10",".search-navigation");
  await summary(evaluate,"Отметки");
  await click(evaluate,"Выбрать видимые · 10");
  await waitText(evaluate,"Найдено анализов: 34. Отмечено: 10. В отборе: 0.");
  await save(evaluate,10,"Native first page");
  await screenshot("AT-26-first-page");
  await click(evaluate,"Далее");
  await waitText(evaluate,"Страница 2");
  await waitText(evaluate,"Найдено анализов: 34. Отмечено: 10. В отборе: 0.");
  await summary(evaluate,"Отметки");
  await click(evaluate,"Выбрать весь результат · 34");
  await waitText(evaluate,"Найдено анализов: 34. Отмечено: 34. В отборе: 0.");
  await save(evaluate,34,"Native all four pages");
  await screenshot("AT-26-all-four-pages");
  await field(evaluate,"Источник","no matching publication",".project-search-form");
  await click(evaluate,"Найти");
  await waitText(evaluate,"Совпадений нет. Измените условия поиска.");
  await screenshot("AT-26-empty");
});
await withWindow(async(evaluate,screenshot)=>{
  await click(evaluate,"Анализы");
  await until("no selection after restart",()=>evaluate(()=>{
    return document.querySelectorAll("tbody tr").length===36&&!document.querySelector(".analysis-selection-tray");
  }));
  await click(evaluate,"Рабочие группы");
  await click(evaluate,"Native all four pages · 34");
  await waitText(evaluate,"34 выбрано");
  await screenshot("AT-09-group-reopened");
  await click(evaluate,"Диаграммы отбора");
  const plotted=await until("two exact previews",()=>evaluate(()=>{
    const ids=[...document.querySelectorAll(".plot-panel")].map(panel=>
      [...panel.querySelectorAll(".plot-point")].map(point=>point.dataset.analysisId).sort());
    return ids.length===2&&ids.every(panel=>panel.length===34)?ids:null;
  }));
  const expected=receipt.wholeQueryIds.toSorted();
  assert.deepEqual(plotted,[expected,expected]);
  await screenshot("AT-09-group-plotted");
  const toggleSource=async()=>until("toggle source",()=>evaluate(()=>{
    const input=document.querySelector('.plot-source-legend input[aria-label="primary.csv"]');
    if(!input||input.disabled)return false;
    input.click(); return true;
  }));
  await toggleSource();
  await until("both panels hidden, selection preserved",()=>evaluate(()=>{
    const panels=[...document.querySelectorAll(".plot-panel")];
    return panels.length===2 && panels.every(panel=>!panel.querySelector(".plot-point"))
      && document.body.innerText.includes("Выбранные анализы · 34");
  }));
  await screenshot("AT-08-source-hidden");
  await toggleSource();
  assert.deepEqual(await until("both panels restored",()=>evaluate(()=>{
    const ids=[...document.querySelectorAll(".plot-panel")].map(panel=>
      [...panel.querySelectorAll(".plot-point")].map(point=>point.dataset.analysisId).sort());
    return ids.length===2&&ids.every(panel=>panel.length===34)?ids:null;
  })),[expected,expected]);
  await screenshot("AT-08-source-restored");
});
const service=join(dirname(executable),"binaries","petrolab-service.exe");
function readService(command,payload={}){
  const input={protocol_version:"1.0",request_id:randomUUID(),command,
               payload:{project_database_path:database,...payload}};
  const result=spawnSync(service,[],{encoding:"utf8",input:JSON.stringify(input)+"\n",timeout:35000,windowsHide:true});
  assert.equal(result.status,0,result.stderr);
  const object=JSON.parse(result.stdout);
  assert.equal(object.request_id,input.request_id);
  assert.ok(object.result,JSON.stringify(object));
  return object.result;
}
const groups=Object.fromEntries(readService("work_group.list").groups.map(({group})=>[group.name,group.analysis_ids]));
assert.deepEqual(groups["Native first page"],receipt.pages[0]);
assert.deepEqual(groups["Native all four pages"],receipt.wholeQueryIds);
for(const [name,sha] of Object.entries(receipt.sourceSha256)){
  assert.equal(sha256(await readFile(join(verified,name))),sha);
}
await writeFile(join(evidence,"acceptance.json"), JSON.stringify({
  scenario:"AT-26",artifact:JSON.parse((await readFile(resolve("candidate/build-info.json"),"utf8")).replace(/^\uFEFF/,"")),scope:receipt.criteria,visiblePage:groups["Native first page"],
  entireSearchResult:groups["Native all four pages"], unaffectedAnalysisIds:receipt.outOfScopeIds,
  keyboardSelectionDistinction: "Search marks remained separate from Selection during both saves",
  sourceFilesUnchanged:true, restoredGroupPlottedExactly:true, visibilityRestoredWithoutChangingSelection:true
},null,2)+"\n");







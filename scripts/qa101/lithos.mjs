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
const evidence = await mkdtemp(resolve("build/main-a3982cb/lithos-"));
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



const fixture=resolve("fixtures/import/mineral-recognition/val-d-ala-trace-averages.csv");
const original=await readFile(fixture);
await writeFile(source,original);
const layout="Гранаты Val dAla";
const zip=join(evidence,"published-val-d-ala.zip");
async function waitText(evaluate,text) {
  await until(text,()=>evaluate(text=>document.body.innerText.includes(text),text),45000);
}
async function pick(path,pid) {
  await until("Windows picker",() => {
    const action=spawnSync("powershell.exe",["-NoProfile","-NonInteractive","-File",resolve("scripts/qa_native_import.ps1"),
      "-Action","File","-Value",path,"-ProcessId",String(pid),...(path===zip?["-Name","PetroLab-publication.zip"]:[])],{windowsHide:true,timeout:8000});
    return action.status===0;
  });
}
async function fill(evaluate,label,value,selector="label",byText=false) {
  await until(label,()=>evaluate(({label,value,selector,byText})=>{
    const field=[...document.querySelectorAll(selector)].find(el=>[...el.childNodes].filter(n=>n.nodeType===3).map(n=>n.textContent).join("").trim()===label)
      ?.querySelector("input,textarea,select");
    if(!field||field.disabled) return false;
    const picked=byText?[...field.options].find(opt=>opt.textContent===value||opt.textContent.startsWith(value+" ·"))?.value:value;
    if(picked===undefined) return false;
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field),"value").set.call(field,picked);
    field.dispatchEvent(new Event(field.tagName==="SELECT"?"change":"input",{bubbles:true}));
    return true;
  },{label,value,selector,byText}));
}
async function openDetails(evaluate,label) {
  await until(label,()=>evaluate(label=>{
    const summary=[...document.querySelectorAll("summary")].find(node=>node.textContent.trim()===label);
    if(!summary)return false;
    if(!summary.parentElement.open)summary.click();
    return true;
  },label));
}

async function plotStates(evaluate) {
  return until("two patterns and three measured series on both",()=>evaluate(()=>{
    const panels=[...document.querySelectorAll(".plot-panel")].map(article=>({
      kind:article.querySelector('select[aria-label="Тип диаграммы"]')?.value,
      reference:article.querySelector('select[aria-label="Эталон нормировки"]')?.selectedOptions[0]?.textContent,
      series:[...article.querySelectorAll("path.plot-series")].map(p=>p.dataset.analysisId).sort(),
    }));
    return panels[0]?.kind==="ree_pattern"&&panels[1]?.kind==="spider"&&
      panels.every(p=>p.series.length===3)?panels:null;
  }),45000);
}
let currentPlot;
let sharedSelection;
await withWindow(async(evaluate,screenshot,command,pid)=>{
  await until("project toolbar ready",()=>evaluate(()=>[...document.querySelectorAll("button")].some(b=>b.textContent.trim()==="Рабочие состояния" && !b.disabled)),60000);
  await click(evaluate,"Импорт");
  await click(evaluate,"Выбрать файл");
  await pick(source,pid);
  await until("save import",()=>evaluate(()=>{
    const button=[...document.querySelectorAll("button")].find(b=>!b.disabled&&/^(Импортировать таблицу|Сохранить импорт в проект)$/.test(b.textContent.trim()));
    if(!button)return false;
    button.click(); return true;
  }));
  await waitText(evaluate,"анализов: 3");
  await click(evaluate,"Построение");
  for (const [index,kind] of ["ree_pattern","spider"].entries()) {
    await until(kind,()=>evaluate(([index,kind])=>{
      const fields=[...document.querySelectorAll('.plot-panel select[aria-label="Тип диаграммы"]')];
      const field=fields[index];
      if(!field||field.disabled||![...field.options].some(o=>o.value===kind))return false;
      field.value=kind;field.dispatchEvent(new Event("change",{bubbles:true}));return true;
    },[index,kind]));
  }
  currentPlot=await plotStates(evaluate);
  assert.deepEqual(currentPlot.map(x=>x.reference),["Хондрит C1","Примитивная мантия"]);
  assert.deepEqual(currentPlot[0].series,currentPlot[1].series);
  await until("select one garnet from a marker",()=>evaluate(()=>{
    const mark=document.querySelector(".plot-panel [role=button][data-analysis-id]");
    if(!mark)return false;
    mark.dispatchEvent(new KeyboardEvent("keydown",{key:"Enter",bubbles:true}));return true;
  }));
  sharedSelection=await until("selected garnet common to both panels",()=>evaluate(()=>{
    const ids=[...document.querySelectorAll(".plot-panel")].map(panel=>[...new Set([...panel.querySelectorAll("[aria-pressed=true][data-analysis-id]")].map(n=>n.dataset.analysisId))]);
    return ids.length===2&&ids.every(list=>list.length===1)&&ids[0][0]===ids[1][0]?ids[0][0]:null;
  }));
  assert.ok(currentPlot[0].series.includes(sharedSelection));
  await openDetails(evaluate,"Сохранённые раскладки");
  await fill(evaluate,"Название раскладки",layout);
  await click(evaluate,"Сохранить раскладку");
  await waitText(evaluate,`Открыть «${layout}»`);
  await screenshot("AT-18-val-d-ala-shared-selection");
});
await withWindow(async(evaluate,screenshot,command,pid)=>{
  await click(evaluate,"Построение");
  await openDetails(evaluate,"Сохранённые раскладки");
  await click(evaluate,`Открыть «${layout}»`);
  assert.deepEqual(await plotStates(evaluate),currentPlot);
  await screenshot("AT-18-val-d-ala-reopened");
  await click(evaluate,"Выгрузить раскладку");
  await until("PDF option",()=>evaluate(()=>{
    const pdf=[...document.querySelectorAll("label")].find(el=>el.textContent.trim()==="PDF · векторный")?.querySelector("input");
    if(!pdf||pdf.disabled)return false;
    pdf.click();
    return pdf.checked;
  }));
  await fill(evaluate,"Ширина","90");
  await until("add CSV",()=>evaluate(()=>{
    const box=[...document.querySelectorAll("label")].find(el=>el.textContent.trim()==="Добавить данные CSV")?.querySelector("input");
    if(!box||box.disabled)return false;
    if(!box.checked)box.click();
    return true;
  }));
  await fill(evaluate,"Подпись фигуры","Гранаты Val dAla. Diella et al., Minerals 9, 728, таблица 6, CC BY 4.0.");
  await click(evaluate,"Добавить в пакет");
  await click(evaluate,"Публикации");
  await fill(evaluate,"Название пакета","Спектры гранатов для Lithos");
  await fill(evaluate,"Профиль журнала","lithos");
  await fill(evaluate,"Ширина фигур","180");
  await click(evaluate,"Проверить пакет");
  await waitText(evaluate,"с другой шириной");
  assert.equal(await evaluate(()=>[...document.querySelectorAll("button")].some(b=>b.textContent.trim()==="Собрать ZIP")),false);
  await screenshot("AT-27-lithos-width-blocked");
  await fill(evaluate,"Ширина фигур","90");
  await click(evaluate,"Проверить пакет");
  await waitText(evaluate,"figures/Figure_01.pdf");
  await screenshot("AT-27-lithos-validated");
  await click(evaluate,"Собрать ZIP");
  await pick(zip,pid);
  await waitText(evaluate,"Пакет сохранён");
});
assert.deepEqual(await readFile(source),original);
assert.deepEqual(await readFile(fixture),original);
await writeFile(join(evidence,"lithos-acceptance.json"),JSON.stringify({plot:currentPlot,sourceSha256:sha256(original),zipSha256:sha256(await readFile(zip)),blockedAt180:true,savedAt90:true},null,2)+"\n");

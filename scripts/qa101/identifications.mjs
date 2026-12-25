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
const executable = resolve(process.argv[2]);
const service = join(dirname(executable), "binaries", "petrolab-service.exe");
const evidence = await mkdtemp(resolve("build/main-a3982cb/recognition-"));
const workspace = evidence;
const database = join(evidence, "AT-31.sqlite");
const source = join(evidence, "epma-averages.csv");
const upgradeStatePath = null;
const original=await readFile("fixtures/import/mineral-recognition/epma-averages.csv");
await writeFile(source,original);
function request(command, extra = {}) {
  const result = spawnSync(service, [], {
    cwd: process.cwd(), env: {...process.env,PYTHONPATH:resolve("src"),PYTHONUTF8:"1"}, windowsHide:true, encoding:"utf8",
    input: JSON.stringify({protocol_version:"1.0",request_id:randomUUID(),command,payload:{project_database_path:database,...extra}})+"\n",
  });
  assert.equal(result.status, 0, result.stderr);
  const response = JSON.parse(result.stdout);
  assert.ok(response.result, JSON.stringify(response));
  return response.result;
}
request("import.workspace.create",{sources:[{staged_path:source}]});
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

await withWindow(async(evaluate,screenshot)=>{
 await click(evaluate,"2 · Проверить минералы");
 await until('ambiguous',()=>evaluate(()=>[...document.querySelectorAll(".mineral-review-item")].some(e=>e.innerText.includes("Pl OlWeb Amph"))));
 const row=await evaluate(()=>{const e=[...document.querySelectorAll(".mineral-review-item")].find(e=>e.innerText.includes("Pl OlWeb Amph"));e.scrollIntoView({block:"center"});return [e.innerText,[...e.querySelectorAll('button')].map(b=>b.textContent)]});
 console.log("ambiguous",row);
 assert.ok(row[0].includes("Не определено")&&!row[1].includes("Принять предложение"));
 await screenshot("ambiguous");
 await click(evaluate,"Принять группу совпадений");
 await until("accepted",()=>evaluate(()=>![...document.querySelectorAll("button")].some(b=>b.textContent==="Принять группу совпадений")));
 await click(evaluate,"Сохранить импорт в проект");
 await until("saved",()=>evaluate(()=>!!document.querySelector(".analyses-workspace")));
});
const receipt=[];
await withWindow(async(evaluate,screenshot)=>{
 await click(evaluate,"Анализы");
 for(const [name,status,key] of [["Gabbro Pl","plagioclase","accepted"],["OlWeb Amph","Ti-rich calcic amphibole","proposal"],["Pl OlWeb Amph","Не определено","ambiguous"],["Gabbro Cpx","Не определено","missing"]]){
  await until("row "+name,()=>evaluate(name=>{const el=document.querySelector('input[aria-label="Выбрать '+name+'"]')?.closest('tr');if(!el)return false;el.click();return true},name));
  await until("focused "+name,()=>evaluate(name=>document.querySelector(".analysis-detail h2")?.textContent===name,name));
  const state=await evaluate(name=>{
   const el=document.querySelector('input[aria-label="Выбрать '+name+'"]').closest("tr");
   const card=document.querySelector(".analysis-mineral-review");card.scrollIntoView({block:"center"});
   return {name,cells:[...el.cells].map(c=>c.textContent.trim()),details:card.innerText,facts:[...card.querySelectorAll('dd')].map(d=>d.textContent)};
  },name);
  console.log("CARD",JSON.stringify(state));
  assert.ok(state.details.includes(status));
  assert.equal(state.facts[2],key==="accepted"?"plagioclase":"Не принято");
  if(key==="proposal"){assert.equal(state.facts[0],"amphibole");assert.ok(state.cells.includes("amphibole")&&!state.cells.includes(status))}
  if(key==="ambiguous")assert.ok(state.details.includes("clinopyroxene")&&state.details.includes("calcic amphibole"));
  receipt.push(state);
  await delay(350);await screenshot("card-"+key);
 }
});
assert.deepEqual(original,await readFile(source));
await writeFile(join(evidence,"cards.json"),JSON.stringify(receipt,null,2));

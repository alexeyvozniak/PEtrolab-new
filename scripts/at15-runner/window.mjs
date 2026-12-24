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
const evidence = resolve(process.env.PETROLAB_QA_MEDIA_SEED);
const workspace = evidence;
const database = join(evidence, "project.sqlite");
const upgradeStatePath = null;
const sha256 = (bytes) => createHash("sha256").update(bytes).digest("hex");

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



const fixture=join(evidence,"thin-section-test.png");
const original=await readFile(fixture);

async function waitText(evaluate,text) {
  await until(text,()=>evaluate(text=>document.body?.innerText.includes(text),text),45000);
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

async function openSection(evaluate) {
  await click(evaluate,"Образцы");
  await fill(evaluate,"Образец","K-17","label",true);
  await waitText(evaluate,"Образец K-17");
  await click(evaluate,"Шлифы");
  await openDetails(evaluate,"K-17 TS1");
  await click(evaluate,"Открыть");
  await waitText(evaluate,"P-07");
  await click(evaluate,"P-07");
  return until("two linked analyses",()=>evaluate(()=>{
    const list=[...document.querySelectorAll(".thin-section-links li")];
    const actions=list.map(row=>({name:row.querySelector("b")?.textContent,
      selected:row.querySelector("button:nth-of-type(2)")?.disabled}));
    return actions.length===2?actions:null;
  }));
}

const seed=JSON.parse(await readFile(join(evidence,"media-seed.json"),"utf8"));
const expected=seed.analyses.find(x=>x.identity.Analysis==="A1");
assert(seed.members.includes(expected.analysis_id));
assert.equal(sha256(original),seed.originalSha256);
const svg=join(evidence,"A1-"+randomUUID().slice(0,8)+".svg");

const initial=sha256(await readFile(database));
await withWindow(async(evaluate,screenshot,command,pid)=>{
try {
 await openSection(evaluate);
 await click(evaluate,"Показать связанные анализы на диаграммах");
 const select=async(label,text)=>until(label,()=>evaluate(({label,text})=>{
 const el=[...document.querySelectorAll('select')].find(x=>x.getAttribute('aria-label')===label||x.closest('label')?.firstChild?.textContent.trim()===label);
 if(!el)return false;const opt=[...el.options].find(o=>!o.disabled&&o.textContent.includes(text));if(!opt)return false;
 el.value=opt.value;el.dispatchEvent(new Event('change',{bubbles:true}));return true;},{label,text}));
 await select('Тип диаграммы','Бинарная');await select('Ось 1','SiO2');await select('Ось 2','MgO');


 const ids=()=>evaluate(()=>[...document.querySelectorAll(".plot-panel")[0].querySelectorAll(".plot-point")].map(x=>x.dataset.analysisId).sort());
 await until("two IDs",async()=>JSON.stringify(await ids())===JSON.stringify(seed.members.sort()));
 const before=await ids();

 const system=JSON.parse(execFileSync("powershell.exe",["-NoProfile","-NonInteractive","-File",resolve("scripts/at15-runner/display-state.ps1"),"-TargetProcessId",String(pid)],{windowsHide:true,encoding:"utf8",timeout:12000}));
 const ui=await evaluate(()=>({width:innerWidth,height:innerHeight,ratio:devicePixelRatio,docWidth:document.documentElement.scrollWidth,
 buttons:[...document.querySelectorAll('button')].filter(el=>['Добавить диаграмму','Выгрузить раскладку'].includes(el.textContent.trim())).map(el=>({label:el.textContent.trim(),right:el.getBoundingClientRect().right,bottom:el.getBoundingClientRect().bottom,disabled:el.disabled}))}));
 const name="system-"+system.scalePercent;
 await screenshot(name);
 if (system.scalePercent === 150) {
   await command("Input.dispatchMouseEvent",{type:"mouseWheel",x:Math.floor(ui.width/2),y:110,deltaX:0,deltaY:800});
   await delay(700);
   await screenshot(name+"-scrolled");
   ui.afterScroll=await evaluate(()=>{
     const footer=document.querySelector(".plot-selection-footer").getBoundingClientRect();
     return Array.from(document.querySelectorAll(".plot-panel .plot-canvas"),el=>{
       const b=el.getBoundingClientRect();
       return {top:b.top,bottom:b.bottom,limit:Math.min(innerHeight,footer.top),
         ids:Array.from(el.querySelectorAll(".plot-point"),p=>p.dataset.analysisId).sort()};
     });
   });
 }
 await writeFile(join(evidence,name+".json"),JSON.stringify({system,ui,ids:before,initial},null,2));
 console.log(system,ui);
 if (ui.afterScroll) {
   assert.equal(ui.afterScroll.length,2);
   for(const p of ui.afterScroll){
     assert.ok(p.top>=0 && p.bottom<=p.limit,JSON.stringify(p));
     assert.deepEqual(p.ids,before);
   }
 }
 assert.equal(ui.ratio,system.dpi/96);
 assert(system.fitsWorkArea && ui.docWidth<=ui.width);
 assert(ui.buttons.length>=2 && ui.buttons.every(b=>!b.disabled&&b.right<=ui.width&&b.bottom<=ui.height&&b.bottom>0));
}catch(e){await screenshot("dpi-failure");console.log(await evaluate(()=>document.body?.innerText.slice(-650)));throw e}
});


assert.equal(initial,sha256(await readFile(database)));

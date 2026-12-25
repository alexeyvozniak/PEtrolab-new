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



const executable = resolve(process.env.PETROLAB_RELEASE_BINARY);
const evidence = resolve(process.argv[2]);
const workspace = evidence;
const database = join(evidence, "project.sqlite");
const source = join(evidence, "second.csv");
const upgradeStatePath = null;
const original = await readFile(source);
const sha256 = (bytes) => createHash("sha256").update(bytes).digest("hex");
assert.deepEqual(await readFile(source),original);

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
    const override = process.env.PETROLAB_QA_VIEWPORT;
    if (override || process.env.PETROLAB_QA_COMPACT === "1") {
      const [width, height] = (override || "1264x626").split("x").map(Number);
      assert.ok(width > 0 && height > 0);
      await command("Emulation.setDeviceMetricsOverride", {
        width, height, deviceScaleFactor: 1, mobile: false,
      });
    }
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
    const button = [...document.querySelectorAll("button")].find((button) => !button.matches(":disabled")
      && (button.textContent.trim() === label || button.getAttribute("aria-label") === label));
    if (!button) return false;
    button.click();
    return true;
  }, label));
}


await withWindow(async(evaluate,screenshot)=>{
 await until("startup",()=>evaluate(()=>document.body?.innerText.includes("анализов: 62")));
 await click(evaluate,"Поиск");
 const mark=async name=>until(name,()=>evaluate(name=>{const el=document.querySelector('[aria-label="Отметить '+name+'"]');if(!el||el.disabled)return false;el.click();return true},name));
 await mark("A2"); await click(evaluate,"Далее"); await mark("A60"); await evaluate(()=>document.querySelector('[aria-label="Отметить A60"]').closest("tr").click());
 await click(evaluate,"Привязать публикацию");
 await click(evaluate,"Новая запись");
 async function fill(title){
 await until("fields",()=>evaluate(()=>document.querySelectorAll(".publication-links form:last-of-type input").length===6));
 await evaluate(title=>{const inputs=document.querySelectorAll("dialog form:last-of-type input");
 ["Иванов А. А.","2021",title,"Минералогия","10.1234/Article",""].forEach((value,i)=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set.call(inputs[i],value);inputs[i].dispatchEvent(new Event("input",{bubbles:true}))})},title);
 await click(evaluate,"Проверить привязку");
 await until('review',()=>evaluate(()=>!!document.querySelector("dialog fieldset > b:nth-of-type(2)")));
 await delay(350);
 }
 await fill("Апатиты Северного массива");
 await screenshot("review",".publication-links");
 await click(evaluate,"Привязать");
 await until("linked",()=>evaluate(()=>document.body?.innerText.includes("Связанные публикации")));
 await screenshot("linked");
 await click(evaluate,"Привязать публикацию");
 await click(evaluate,"Новая запись");
 await fill("Другое название статьи");
 assert.ok(await evaluate(()=>document.querySelector('.publication-links [role="alert"]')?.textContent.includes("У этого DOI уже есть другое описание")));
 await screenshot("conflict",".publication-links");
 await evaluate(()=>document.querySelector("dialog header button").click());
 await click(evaluate,"Снять связь");
 await click(evaluate,"Подтвердить снятие");
 await until("removed",()=>evaluate(()=>!document.body?.innerText.includes("Связанные публикации")));
 await screenshot("removed");
 await click(evaluate,"Журнал связей");
 await until("journal",()=>evaluate(()=>{const b=document.querySelector('dialog fieldset button');if(!b||b.matches(":disabled"))return false;b.click();return true}));
 await click(evaluate,"Отменить операцию");
 await until("restored",()=>evaluate(()=>document.body?.innerText.includes("Связанные публикации")));
});
assert.deepEqual(await readFile(source),original);



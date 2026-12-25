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
const evidence = await mkdtemp(resolve("build/main-a3982cb/queue-"));
const workspace = evidence;
const database = join(evidence, "AT-02.sqlite");
const source = join(evidence, "queue-a.csv");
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



await writeFile(source,"Analysis,SiO2 [wt.%],FeO [wt.%]\nA1,41,<DL\nA2,42,5\n");
const second=join(evidence,"queue-b.csv");
await writeFile(second,"Analysis,SiO2 [wt.%],FeO [wt.%]\nB1,45,6\nB2,46,7\n");
const original=await readFile(source);
const secondOriginal=await readFile(second);
function sqlite(code) {
  const result=spawnSync(process.env.PETROLAB_QA_PYTHON,["-c",code,database],{encoding:"utf8",windowsHide:true});
  assert.equal(result.status,0,result.stderr);
  return result.stdout.trim();
}
function snapshot() {
  return JSON.parse(sqlite(`
import json,sqlite3,sys
db=sqlite3.connect(sys.argv[1])
tables=("source_file","analysis","measurement","import_batch","source_cell_provenance")
out={"counts":{table:db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tables},
     "integrity":db.execute("PRAGMA integrity_check").fetchone()[0],
     "foreign_keys":db.execute("PRAGMA foreign_key_check").fetchall(),
     "commits":[json.loads(plan)["workspace_commit"]["commit_id"] for (plan,) in db.execute("SELECT plan_json FROM import_batch")],
     "rows":db.execute("""SELECT f.display_name,a.source_row_number,m.canonical_field,m.unit,m.raw_token,m.value_status
       FROM measurement m JOIN analysis a USING(analysis_id) JOIN source_file f ON a.source_id=f.source_id
       ORDER BY f.display_name,a.source_row_number,m.canonical_field""").fetchall()}
print(json.dumps(out))
`));
}
async function pick(path,pid) {
  await until("Windows picker",() => {
    const action=spawnSync("powershell.exe",["-NoProfile","-NonInteractive","-File",resolve("scripts/qa_native_import.ps1"),
      "-Action","File","-Value",path,"-ProcessId",String(pid)],{windowsHide:true,timeout:5000});
    return action.status===0;
  });
}
async function contains(evaluate,text) {
  await until(text,()=>evaluate(text=>document.body.innerText.includes(text),text),45000);
}
async function save(evaluate) {
  await until("enabled queue save",()=>evaluate(()=>{
    const button=[...document.querySelectorAll("button")].find(b=>!b.disabled && /^(Импортировать таблицу|Сохранить импорт в проект)$/.test(b.textContent.trim()));
    if(!button) return false;
    button.click(); return true;
  }));
}
await withWindow(async(evaluate,screenshot,command,pid)=>{
  await until("project toolbar ready",()=>evaluate(()=>[...document.querySelectorAll("button")].some(b=>b.textContent.trim()==="Рабочие состояния" && !b.disabled)),60000);
  await click(evaluate,"Импорт");
  await click(evaluate,"Выбрать файл");
  await pick(source,pid);
  await click(evaluate,"Добавить файл");
  await pick(second,pid);
  await click(evaluate,"Пропустить источник queue-b.csv");
  await contains(evaluate,"Включить");
  await screenshot("AT-02-queue-before-restart");
});
let rolledBack;
await withWindow(async(evaluate,screenshot,command,pid)=>{
  await contains(evaluate,"Черновик импорта восстановлен.");
  assert.equal(await evaluate(()=>[...document.querySelectorAll("button")].some(b=>b.getAttribute("aria-label")==="Включить источник queue-b.csv")),true);
  assert.equal(await evaluate(()=>document.querySelector(".block-confidence").innerText.trim()),"файл исключён");
  assert.equal(await evaluate(()=>document.querySelector(".block-review-intro > span").innerText.trim()),"Включено: 0 из 1");
  await screenshot("AT-02-queue-restored");
  await click(evaluate,"Включить источник queue-b.csv");
  await contains(evaluate,"queue-b.csv");
  sqlite(`import sqlite3,sys
db=sqlite3.connect(sys.argv[1])
db.execute("""CREATE TRIGGER reject_test_second_source BEFORE INSERT ON source_file
WHEN NEW.display_name='queue-b.csv' BEGIN SELECT RAISE(ABORT,'AT-02 test failure on second file'); END""")
db.commit()`);
  await save(evaluate);
  await contains(evaluate,"Не удалось сохранить импорт в проект. Черновик сохранён. Проверьте проект и повторите сохранение.");
  assert.equal(await evaluate(()=>!!document.querySelector(".global-message.success")),false);
  await screenshot("AT-03-queue-rollback");
  rolledBack=snapshot();
  assert.ok(Object.values(rolledBack.counts).every(count=>count===0));
  const sources=await readdir(join(evidence,"sources")).catch(error=>error.code==="ENOENT"?[]:Promise.reject(error));
  assert.deepEqual(sources,[]);
  sqlite(`import sqlite3,sys
db=sqlite3.connect(sys.argv[1])
db.execute("DROP TRIGGER reject_test_second_source")
db.commit()`);
  await save(evaluate);
  await contains(evaluate,"Импорт сохранён: 4 Analysis, 8 Measurement.");
  await screenshot("AT-03-queue-saved");
});
const committed=snapshot();
assert.deepEqual(committed.counts,{source_file:2,analysis:4,measurement:8,import_batch:2,source_cell_provenance:8});
assert.equal(committed.integrity,"ok");
assert.equal(committed.foreign_keys.length,0);
assert.equal(committed.commits.length,2);
assert.equal(new Set(committed.commits).size,1);
assert.deepEqual(committed.rows.map(r=>[r[0],r[1],r[2],r[4]]),[
  ["queue-a.csv",2,"FeO","<DL"],["queue-a.csv",2,"SiO2","41"],["queue-a.csv",3,"FeO","5"],["queue-a.csv",3,"SiO2","42"],
  ["queue-b.csv",2,"FeO","6"],["queue-b.csv",2,"SiO2","45"],["queue-b.csv",3,"FeO","7"],["queue-b.csv",3,"SiO2","46"]]);
assert.equal(committed.rows[0][5],"below_detection_limit");
assert.deepEqual(await readFile(source),original);
assert.deepEqual(await readFile(second),secondOriginal);
await withWindow(async(evaluate,screenshot,command,pid)=>{
  await click(evaluate,"Анализы");
  await contains(evaluate,"анализов: 4");
  await screenshot("AT-03-queue-reopened");
});
await writeFile(join(evidence,"acceptance.json"),JSON.stringify({rolledBack,committed,restoredSkipDecision:true,sourcesVerified:[sha256(original),sha256(secondOriginal)]},null,2)+"\n");





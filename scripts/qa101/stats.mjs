// Exercise AT-12 through the native PetroLab window on an isolated project.
import assert from "node:assert/strict";
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { once } from "node:events";
import { mkdir, mkdtemp, readdir, readFile, writeFile } from "node:fs/promises";
import { get } from "node:http";
import { createServer } from "node:net";
import { dirname, join, resolve } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";

delete process.env.PETROLAB_PYTHON;
delete process.env.PETROLAB_PYTHONPATH;

const [executableArg, evidenceArg, upgradeStatePath] = process.argv.slice(2);
assert(executableArg && evidenceArg, "Usage: node qa_installer_ui.mjs <petrolab-desktop.exe> <new evidence directory> [upgrade state JSON]");
const executable = resolve(executableArg);
const service = join(dirname(executable), "binaries", "petrolab-service.exe");
const evidence = resolve(evidenceArg);
await mkdir(evidence);
const workspace = join(evidence, "workspace");
await mkdir(workspace);
const database = join(workspace, "AT-12-Project.sqlite");
const source = join(workspace, "at14-analyses.csv");
const groupName = "AT-12 рабочая группа";
const layoutName = "AT-12 две диаграммы";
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
  throw new Error(`AT-12 timed out: ${description}`);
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
      console.error("AT-12 WebView startup:", diagnostic);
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

const csv = "Analysis,SiO2 [wt.%]\nA,1\nB,2\nC,3\nD,4\nE,<1\nF,6\n";
await writeFile(source, csv);
const { recipe } = serviceRequest("import.recipe.suggest", { source_path: source });
serviceRequest("import.plan.apply", { source_path: source, recipe });
const ids = Object.fromEntries(serviceRequest("project.analyses.list").analyses.map(({ analysis_id, identity }) => [identity.Analysis, analysis_id]));
const groups = [["Север", "ABE"], ["Юг", "CDF"]].map(([name, labels]) => serviceRequest("work_group.create", {
  name, analysis_ids: Array.from(labels, (label) => ids[label]), created_by: "Иванов",
}));
const outcome = await withWindow(async (evaluate, screenshot, command) => {
  await until("project opened", () => evaluate(() => document.body?.innerText.includes("Импорт «at14-analyses.csv» завершён")));
  await click(evaluate, "Статистика");
  await delay(550); await screenshot("task");
  await click(evaluate, "Сравнить рабочие группы");
  await until("both Work Group options", () => evaluate((groups) => {
    const controls = [...document.querySelectorAll(".statistics-task select")];
    if (controls.length !== 2 || !controls.every((node) => node.options.length >= 3)) return false;
    controls.forEach((select, index) => {
      select.value = groups[index].id;
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    return true;
  }, groups));
  await screenshot("AT-12-select-groups");
  await click(evaluate, "Проверить данные");
  await until("choose exact feature", () => evaluate(() => {
    const control = document.querySelector(".statistics-features input");
    if (!control) return false;
    control.click();
    return true;
  }));
  await click(evaluate, "Проверить состав");
  await until("data review counts", () => evaluate(() => document.body?.innerText.includes("SiO2 · wt.% · метод не указан · 2 из 3 / 3 из 3")));
  await screenshot("AT-12-comparison-input");
  await click(evaluate, "К выбору метода");
  const method = await until("comparison method with histogram", () => evaluate(() => {
    const grid=document.querySelector(".statistics-comparison-method");
    const bars=grid?.querySelectorAll('svg[aria-label^="Предпросмотр распределения"] rect');
    if(!bars?.length)return null;
    const rects=[...grid.children].map(element=>({left:element.getBoundingClientRect().left,right:element.getBoundingClientRect().right}));
    return {text:grid.lastElementChild.innerText, bars:bars.length,rects};
  }));
  assert.equal(method.bars,8);
  assert.match(method.text,/Север · n = 2/);
  assert.match(method.text,/Юг · n = 3/);
  assert.ok(method.rects[0].right < method.rects[1].left && method.rects[1].right < method.rects[2].left);
  assert.deepEqual(serviceRequest("statistics.runs.list",{include_comparisons:true}),[]);
  await screenshot("AT-12-method-preview-1440");
  await command("Emulation.setDeviceMetricsOverride",{width:1280,height:800,deviceScaleFactor:1,mobile:false});
  assert.equal(await evaluate(()=>document.documentElement.scrollWidth <= 1280),true);
  await screenshot("AT-12-method-preview-1280");
  await writeFile(join(evidence,"preview-acceptance.json"),JSON.stringify(method,null,2)+"\n");
  assert(await evaluate(() => [...document.querySelectorAll("button")].find((item) => item.textContent.trim() === "Запустить расчёт")?.disabled));
  await evaluate(() => document.querySelector(".statistics-independence input").click());
  await screenshot("AT-12-comparison-method");
  await click(evaluate, "Запустить расчёт");
  await until("published calculation result", () => evaluate(() => document.body?.innerText.includes("Точное по перестановкам") &&
    document.body?.innerText.includes("Использовано · 2. Исключено · 1.")));
  await screenshot("AT-12-comparison-result");
  await click(evaluate, "Обзор");
  await click(evaluate, "Статистика");
  await until("reopen comparison run", () => evaluate(() => {
    const entry = [...document.querySelectorAll(".statistics-task aside button")]
      .find((button) => !button.disabled && button.textContent.trim().startsWith("Сравнение групп ·"));
    if (!entry) return false;
    entry.click();
    return true;
  }));
  await click(evaluate, "Добавить расчёт в публикацию");
  await until("publication workspace", () => evaluate(() => [...document.querySelectorAll("h2")].some((item) => item.textContent === "Публикации")));
  await screenshot("AT-12-comparison-publication");
  return true;
});
assert(outcome);
const history = serviceRequest("statistics.runs.list", { include_comparisons: true });
const run = serviceRequest("statistics.run.open", { run_id: history[0].id });
assert.equal(run.status, "current");
assert.deepEqual(run.input.groups.map(({ analysis_ids }) => analysis_ids), groups.map(({ analysis_ids }) => analysis_ids));
const feature = run.result_manifest.features[0];
assert.deepEqual([feature.u, feature.cliffs_delta, feature.p_value], [0, -1, 0.2]);
assert.deepEqual(await readFile(source, "utf8"), csv);
await writeFile(join(evidence, "comparison-acceptance.json"), JSON.stringify({
  runId: run.id, groups: run.input.groups, measurementIds: run.input_measurement_ids,
  excluded: run.excluded, feature, sha256: createHash("sha256").update(csv).digest("hex"),
}, null, 2));


// Exercise AT-28 through the native PetroLab window on an isolated project.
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
const database = join(workspace, "AT-28-Project.sqlite");
const source = join(workspace, "at14-analyses.csv");
const groupName = "AT-28 рабочая группа";
const layoutName = "AT-28 две диаграммы";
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
  throw new Error(`AT-28 timed out: ${description}`);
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
      console.error("AT-28 WebView startup:", diagnostic);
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

const csv = "Analysis,SiO2 [wt.%],Al2O3 [wt.%],MgO [wt.%]\nP1,20,30,50\nP2,10,80,10\nP3,55,35,10\n";
await writeFile(source, csv);
const { recipe } = serviceRequest("import.recipe.suggest", { source_path: source });
serviceRequest("import.plan.apply", { source_path: source, recipe });
const original = serviceRequest("project.analyses.list");
const checkpoints = await withWindow(async (evaluate, screenshot, command) => {
  await until("project opened", () => evaluate(() => document.body?.innerText.includes("Импорт «at14-analyses.csv» завершён")));
  await click(evaluate, "Построение");
  await until("plot workspace opens", async () => {
    if (await evaluate(() => Boolean(document.querySelector(".plot-workspace")))) return true;
    await click(evaluate, "Построение");
    return false;
  });
  await until("three project analyses on the diagrams", () => evaluate(() => {
    const labels = ["P1", "P2", "P3"];
    const buttons = labels.map(label => document.querySelector('[aria-label="Выбрать точку ' + label + '"]'));
    if (buttons.some(button => !button)) return false;
    buttons.forEach(button => button.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })));
    return true;
  }));
  assert.equal(await evaluate(() => document.querySelector(".plot-layers").open), false);
  assert.equal(await evaluate(() => document.querySelector("#plot-export-field-count")), null);
  await evaluate(() => document.querySelector(".plot-layers summary").click());
  await click(evaluate, "Только облако выделения · 3");
  await click(evaluate, "Только облако выделения · 3");
  const readStatus = () => evaluate(() => {
    const status = document.querySelector("#plot-export-field-count");
    const button = document.querySelector(".plot-layout-export button");
    if (!status || !button) return null;
    const rect = status.getBoundingClientRect();
    return { text: status.innerText, descriptionLinked: button.getAttribute("aria-describedby") === status.id,
      geometry: document.querySelectorAll(".plot-field").length, width: rect.width,
      inViewport: rect.left >= 0 && rect.right <= innerWidth && rect.top >= 0 && rect.bottom <= innerHeight,
      selection: document.querySelector(".plot-selection-footer b")?.textContent };
  });
  const state = (count, geometry) => until("field count " + count + " and geometry " + geometry, async () => {
    const status = await readStatus();
    return status?.text === "Полей включено · " + count && status.geometry === geometry && status;
  });
  await command("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
  const shown = await state(2, 4);
  await screenshot("AT-28-fields-included-1440");
  await click(evaluate, "Скрыть все поля");
  const hidden = await state(0, 0);
  await screenshot("AT-28-fields-hidden-1440");
  await click(evaluate, "Показать все поля");
  await command("Emulation.setDeviceMetricsOverride", { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
  const restored = await state(2, 4);
  await screenshot("AT-28-fields-restored-1280");
  await evaluate((name) => {
    const details = document.querySelector(".plot-saved-layouts");
    details.querySelector("summary").click();
    const input = details.querySelector("form input");
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, name);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }, layoutName);
  await click(evaluate, "Сохранить раскладку");
  await until("layout saved", () => evaluate((name) => document.body?.innerText.includes(`Сохранена раскладка «${name}».`), layoutName));
  await click(evaluate, "Скрыть все поля");
  await state(0, 0);
  await click(evaluate, `Открыть «${layoutName}»`);
  const reopened = await state(2, 4);
  await screenshot("AT-28-saved-layout-reopened-1280");
  await click(evaluate, "Выгрузить раскладку");
  await until("export form", () => evaluate(() => document.querySelector(".plot-export")?.textContent.includes("Вся раскладка · 2")));
  await click(evaluate, "Закрыть экспорт");
  for (const step of [shown, hidden, restored, reopened]) {
    assert.equal(step.selection, "Выбранные анализы · 3");
    assert.ok(step.descriptionLinked && step.inViewport && step.width > 0);
  }
  return { shown, hidden, restored, reopened };
});
const restoredLayout = serviceRequest("plot_spec.list").find(layout => layout.name === layoutName);
assert.ok(restoredLayout);
const spec = serviceRequest("plot_spec.open", { id: restoredLayout.id });
const sourceAnalysisIds = original.analyses.map(({ analysis_id }) => analysis_id).sort();
assert.equal(spec.panels.length, 2);
assert.equal(spec.layers.length, 2);
for (const layer of spec.layers) {
  assert.deepEqual([...layer.analysis_ids].sort(), sourceAnalysisIds);
  assert.equal(layer.field.method, "convex_hull");
  assert.equal(layer.field.visible, true);
  assert.equal(layer.show_points, false);
}
assert.deepEqual(serviceRequest("project.analyses.list"), original);
assert.equal(await readFile(source, "utf8"), csv);
await writeFile(join(evidence, "acceptance.json"), JSON.stringify({ checkpoints, layoutId: spec.id, layers: spec.layers, sourceSha256: createHash("sha256").update(csv).digest("hex") }, null, 2) + "\n");
// Exercise AT-14 through the native PetroLab window on an isolated project.
import { checkFirstExcel } from "./qa_installer_first_excel.mjs";
import { checkInstalledRocks } from "./qa_installer_rocks.mjs";
import { checkInstalledWholeRockReference } from "./qa_installer_whole_rock_reference.mjs";
import { checkInstalledReferenceClipboard } from "./qa_installer_reference_clipboard.mjs";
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

async function withWindow(check, { projectPath = database, editConfirmations = null, nativeViewport = false } = {}) {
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
    // Real UIA click coordinates must follow the actual desktop, not a screenshot viewport.
    if (!nativeViewport) await command("Emulation.setDeviceMetricsOverride", { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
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

// A fresh WebView sees the built bundle, not the source tree. Check that the
// optional detailed tour is present there and that browsing it imports nothing.
async function checkInstalledTour(evaluate, screenshot, parentPid) {
  const before = serviceRequest("project.analyses.list");
  assert.equal(await evaluate(() => !!document.querySelector(".first-run-tour")), false,
    "The installed app must not open the tour automatically");
  await click(evaluate, "Обучение");
  const chapters = await until("installed tour chapters", () => evaluate(() => {
    const select = document.querySelector(".first-run-tour select");
    return select && Array.from(select.options, o => o.textContent);
  }));
  assert.ok(chapters.length >= 9, "Detailed chapters missing from installed bundle");
  assert.ok(chapters.includes("Excel и контроль качества"));
  // Save the bytes from the installed application, not from a network URL or
  // a local checkout. Use a new path in this test's private workspace.
  const target = join(workspace, "AT-02-offline-example.csv");
  await click(evaluate, "Сохранить учебный CSV");
  const helper = fileURLToPath(new URL("./qa_native_import.ps1", import.meta.url));
  let picker;
  try {
    await until("native Save As accepts a new training-file path", () => {
      if (existsSync(target)) return true;
      picker = spawnSync("powershell.exe", ["-NoProfile", "-NonInteractive", "-File", helper,
        "-Action", "File", "-ProcessId", String(parentPid), "-Value", target, "-Name", "ui-clean-table.csv"],
      { windowsHide: true, encoding: "utf8", timeout: 25000 });
      if (picker.status === 0) return true;
      // Only retry discovery. Once the picker closes, further attempts would
      // hide the original error behind "No native file picker found".
      if (picker.error) throw picker.error;
      if (/No native file picker found|File dialog controls are not ready|File-name edit not found/.test(picker.stderr)) return false;
      throw new Error("Native Save As failed");
    });
    await until("training file created by the native dialog", async () => {
      if (existsSync(target)) return true;
      const error = await evaluate(() => document.querySelector(".global-message.error")?.innerText);
      if (error) throw new Error(error);
      return false;
    });
  } catch (error) {
    console.error("Save As", picker?.error, picker?.stdout, picker?.stderr);
    console.error("Files in isolated workspace:", await readdir(workspace));
    console.error("Training export error:", await evaluate(() => document.querySelector(".global-message.error")?.innerText));
    throw error;
  }
  const expectedBytes = await readFile(new URL("../fixtures/import/ui-clean-table.csv", import.meta.url));
  const savedBytes = await until("bundled CSV saved in full", async () => {
    try {
      const bytes = await readFile(target);
      return bytes.length >= expectedBytes.length ? bytes : null;
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
      return null;
    }
  });
  assert.deepEqual(savedBytes, expectedBytes, "Installed app saved different example bytes");
  const sampleSha256 = createHash("sha256").update(savedBytes).digest("hex");
  await evaluate(() => {
    const select = document.querySelector(".first-run-tour select");
    select.value = Array.from(select.options).find(o => o.textContent === "Excel и контроль качества").value;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  const steps = await until("Excel chapter in installed tour", () => evaluate(() => {
    const region = document.querySelector(".first-run-tour");
    if (region?.querySelector("h3")?.textContent !== "Найдите таблицу на листе") return null;
    return region.querySelectorAll("select")[1]?.options.length;
  }));
  assert.ok(steps >= 4);
  await click(evaluate, "Показать шаг: Найдите таблицу на листе");
  await until("tour navigates to import without opening a file", () => evaluate(() =>
    document.querySelector(".topbar h2")?.textContent === "Импорт" &&
    !!document.querySelector('.app-shell[data-tour-step="import-detail"]')));
  await evaluate(() => document.querySelector(".first-run-tour details summary").click());
  await until("detailed Excel tips visible", () => evaluate(() =>
    !!document.querySelector(".first-run-tour details[open] li")?.textContent.trim()));
  await screenshot("AT-02-installed-tour-excel");
  await click(evaluate, "Закрыть тур");
  await until("tour closed and focus returned", () => evaluate(() =>
    !document.querySelector(".first-run-tour") && document.activeElement?.textContent === "Обучение"));
  await click(evaluate, "Обзор");
  await until("unchanged project counts after tour", () => evaluate(() =>
    [...document.querySelectorAll(".overview-navigation aside dd")].map(node => node.textContent).join(",") === "1,7"));
  assert.deepEqual(serviceRequest("project.analyses.list"), before, "Tour changed the fixture analyses");
  assert.equal(await readFile(source, "utf8"), original, "Tour changed the source file");
  return { chapterCount: chapters.length, excelSteps: steps, sampleSha256, unchangedAnalyses: before.total };
}

async function fillWorkPlanTitle(evaluate, title) {
  await until("work plan title field", () => evaluate((title) => {
    const input = document.querySelector(".overview-work-plan form input");
    if (!input || input.disabled) return false;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, title);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    return true;
  }, title));
}

async function expectCompletedTask(evaluate) {
  await until("completed AT-01 work plan task", () => evaluate((title) => {
    const label = document.querySelector(".overview-work-plan li label");
    const checkbox = label?.querySelector("input");
    return label?.textContent.trim() === title && checkbox?.checked && !checkbox.disabled;
  }, completedTaskTitle));
}

const selection = () => [...document.querySelectorAll('tbody input[aria-label^="Выбрать "]:checked')]
  .map((input) => input.getAttribute("aria-label").slice("Выбрать ".length)).sort();
const plotViewBoxes = () => [...document.querySelectorAll(".plot-canvas")]
  .map((canvas) => canvas.getAttribute("viewBox"));

async function checkPlotZoom(evaluate, screenshot, command) {
  const full = await evaluate(plotViewBoxes);
  const selectedByPanel = () => [...document.querySelectorAll(".plot-panel")].map((panel) =>
    [...panel.querySelectorAll('.plot-point[aria-pressed="true"]')].map((point) => point.dataset.analysisId).sort());
  const selected = await evaluate(selectedByPanel);
  const position = await evaluate(() => {
    const { x, y, width, height } = document.querySelector(".plot-canvas").getBoundingClientRect();
    return { x: x + width / 2, y: y + height / 2 };
  });
  const mouse = (type, parameters) => command("Input.dispatchMouseEvent", { type, ...parameters });
  await mouse("mouseWheel", { ...position, deltaY: -120, deltaX: 0, modifiers: 2 });
  const zoomed = await until("AT-17 zoom on the first panel", async () => {
    const views = await evaluate(plotViewBoxes);
    return views[0] !== full[0] ? views : null;
  });
  assert.equal(zoomed[1], full[1]);
  await screenshot("AT-17-zoomed-panel");

  const end = { x: position.x + 25, y: position.y - 15 };
  await mouse("mousePressed", { ...position, button: "middle", buttons: 4, clickCount: 1 });
  await mouse("mouseMoved", { ...end, button: "middle", buttons: 4 });
  await mouse("mouseReleased", { ...end, button: "middle", buttons: 0 });
  const panned = await until("AT-17 pan on the first panel", async () => {
    const views = await evaluate(plotViewBoxes);
    return views[0] !== zoomed[0] ? views : null;
  });
  assert.equal(panned[1], full[1]);

  await click(evaluate, "Автомасштаб");
  await until("AT-17 restoration of the full plot extent", async () =>
    JSON.stringify(await evaluate(plotViewBoxes)) === JSON.stringify(full));
  assert.deepEqual(await evaluate(selectedByPanel), selected);
  await screenshot("AT-17-reset-panels");
  return { full, zoomed, panned, selected };
}
async function checkGroupedPlot(evaluate, screenshot, point, ids) {
  const label = `${point.sample_name} · ${point.point_name}`;
  const name = "AT-20 источники осей точки";
  const choose = (caption, value) => until(`${caption}: ${value}`, () => evaluate(({ caption, value }) => {
    const select = [...document.querySelectorAll("select")].find((item) => item.getAttribute("aria-label") === caption
      || [...(item.closest("label")?.childNodes || [])].filter((node) => node.nodeType === Node.TEXT_NODE)
        .map((node) => node.textContent).join("").trim() === caption);
    const option = [...(select?.options || [])].find((item) => item.value === value || item.textContent === value
      || item.textContent.startsWith(`${value} ·`));
    if (!option || select.disabled) return false;
    select.value = option.value;
    select.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }, { caption, value }));
  const sources = () => until("both assigned sources and marker", () => evaluate(({ label, pointId, ids }) => {
    const selects = [...document.querySelectorAll(".point-bound-panel tbody select")];
    const assigned = [1, 2].map((axis) => selects.find((item) => item.getAttribute("aria-label") === `Источник оси ${axis} · ${label}`)?.value);
    const marker = document.querySelector(`[data-analytical-point-id="${pointId}"] title`);
    return assigned.every((id, index) => id === ids[index]) && marker?.textContent.endsWith(" · 23 / 25");
  }, { label, pointId: point.analytical_point_id, ids }));

  await click(evaluate, "Связи");
  await until("mark the named analytical point", () => evaluate((label) => {
    const input = [...document.querySelectorAll(".point-registry input[type=checkbox]")]
      .find((item) => item.getAttribute("aria-label") === `Отметить точку ${label}`);
    if (!input) return false;
    if (!input.checked) input.click();
    return true;
  }, label));
  await click(evaluate, "Построить по объединённым точкам");
  await choose("Поле оси 1", "SiO2");
  await choose("Поле оси 2", "MgO");
  await choose(`Источник оси 1 · ${label}`, ids[0]);
  await choose(`Источник оси 2 · ${label}`, ids[1]);
  await sources();
  await click(evaluate, "Анализы");
  await click(evaluate, "Построение");
  await sources();
  await evaluate((name) => {
    const input = document.querySelector(".sample-workspace form input");
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, name);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }, name);
  await click(evaluate, "Сохранить раскладку точек");
  await choose("Сохранённая раскладка", name);
  await click(evaluate, "Открыть раскладку");
  await sources();
  await screenshot("AT-20-linked-axis-sources");
  return name;
}

if (upgradeStatePath) {
  const { data, historical_project: historical } = JSON.parse(await readFile(upgradeStatePath, "utf8"));
  if (historical) {
    const expectedLabels = [...new Set(historical.rows.map((row) => JSON.parse(row[1])[0]))].sort();
    const opened = await withWindow(async (evaluate, screenshot) => {
      await click(evaluate, "Анализы");
      const labels = await until("the migrated historical analyses are visible", async () => {
        const displayed = await evaluate(() => [...document.querySelectorAll('tbody input[aria-label^="Выбрать "]')]
          .map((item) => item.getAttribute("aria-label").slice("Выбрать ".length)).sort());
        return JSON.stringify(displayed) === JSON.stringify(expectedLabels) ? displayed : null;
      });
      await evaluate(() => document.querySelector('tbody input[aria-label="Выбрать A3"]').closest("tr").click());
      await until("the migrated analysis shows its original cells and values", () => evaluate(() =>
        [...document.querySelectorAll("aside")].some((aside) => ["A3", "B4", "C4", "42", "23"]
          .every((token) => aside.innerText.includes(token)))));
      await screenshot("AT-13-installed-historical-upgrade");
      return { labels, originalSchema: historical.version };
    }, { projectPath: null });
    await writeFile(join(evidence, "acceptance.json"), JSON.stringify(opened, null, 2));
    process.exit(0);
  }
  const group = data[1].groups.find((item) => item.group.name === "Upgrade QA").group;
  const expectedIds = [...group.analysis_ids].sort();
  const expectedLabels = data[0].analyses.filter((row) => expectedIds.includes(row.analysis_id))
    .map((row) => row.identity.Analysis).sort();
  const opened = await withWindow(async (evaluate, screenshot) => {
    await click(evaluate, "Анализы");
    await click(evaluate, "Рабочие группы");
    await click(evaluate, `Upgrade QA · ${expectedIds.length}`);
    await until("the default upgraded project restores the original work group", async () =>
      JSON.stringify(await evaluate(selection)) === JSON.stringify(expectedLabels));
    await screenshot("AT-14-upgrade-work-group");

    await click(evaluate, "Построение");
    await until("plot layouts are available", () => evaluate(() => {
      const layouts = document.querySelector(".plot-saved-layouts");
      if (!layouts) return false;
      layouts.open = true;
      return true;
    }));
    await click(evaluate, "Открыть «Upgrade QA»");
    const panels = await until("the upgraded saved plots contain the original selected analysis IDs", () =>
      evaluate((expectedIds) => {
        const panels = [...document.querySelectorAll(".plot-grid .plot-panel")].map((panel) => ({
          kind: panel.querySelector('select[aria-label="Тип диаграммы"]').value,
          ids: [...panel.querySelectorAll('.plot-point[aria-pressed="true"]')].map((point) => point.dataset.analysisId).sort(),
        }));
        return panels.length === 2 && panels[0].kind === "binary" && panels[1].kind === "ternary"
          && panels.every(({ids}) => JSON.stringify(ids) === JSON.stringify(expectedIds)) ? panels : null;
      }, expectedIds));
    await screenshot("AT-14-upgrade-saved-plots");
    return { expectedIds, expectedLabels, panels };
  }, { projectPath: null });
  await writeFile(join(evidence, "acceptance.json"), JSON.stringify(opened, null, 2));
  console.log("The installed upgrade opened the original Windows project and restored the saved group and plots.");
  process.exit(0);
}

const firstExcel = process.env.GITHUB_ACTIONS === "true" && process.env.RUNNER_ENVIRONMENT === "github-hosted"
  ? await checkFirstExcel({ workspace, withWindow, serviceRequest, until, click }) : null;
if (firstExcel) console.log("Verified first-launch Excel import:", JSON.stringify(firstExcel));
const rocksFixture = JSON.parse(execFileSync("python", [
  fileURLToPath(new URL("./qa_installer_rocks_fixture.py", import.meta.url)), join(workspace, "synthetic-rocks"),
], {encoding: "utf8", windowsHide: true, timeout: 90000}));
const installedRocks = await checkInstalledRocks({fixture: rocksFixture, withWindow, serviceRequest, until, click});
await writeFile(join(evidence, "AT-rocks-native.json"), JSON.stringify(installedRocks, null, 2));
const installedReferenceClipboard=process.env.PETROLAB_QA_REFERENCE_CLIPBOARD==="1"?await checkInstalledReferenceClipboard({workspace,withWindow,serviceRequest,until,click}):null;
if(installedReferenceClipboard)await writeFile(join(evidence,"AT-reference-clipboard-native.json"),JSON.stringify(installedReferenceClipboard,null,2));
const installedWholeRockReference=await checkInstalledWholeRockReference({workspace,evidence,withWindow,serviceRequest,until,click});
await writeFile(join(evidence,"AT-rock-reference-native.json"),JSON.stringify(installedWholeRockReference,null,2));

const original = "Analysis,SiO2 [wt.%],Al2O3 [wt.%],MgO [wt.%]\n"
  + "P1,11,22,67\nP2,23,41,36\nP3,25,35,40\nP4,29,35,36\nP5,31,12,57\nP6,44,31,25\nP7,35,14,51\n";
await writeFile(source, original);
const { recipe } = serviceRequest("import.recipe.suggest", { source_path: source });
serviceRequest("import.plan.apply", { source_path: source, recipe });
const analyses = serviceRequest("project.analyses.list").analyses;
assert.equal(analyses.length, 7);
const expectedIds = chosenLabels.map((label) => analyses.find(({ identity }) => identity.Analysis === label).analysis_id);
const expectedLabels = [...chosenLabels].sort();
const point = serviceRequest("analytical_point.create", {
  sample_name: "AT-37 Sample", point_name: "AT-37 Point", analysis_ids: expectedIds.slice(0, 2), link_type: "same_point",
});

let plotZoom, installedTour;
await withWindow(async (evaluate, screenshot, command, parentPid) => {
  await until("project name, status and recent import", () => evaluate(() =>
    document.querySelector(".overview-navigation .project-name b")?.textContent === "AT 14 Project"
    && document.querySelector(".overview-navigation .overview-event")?.textContent.includes("at14-analyses.csv")
    && [...document.querySelectorAll(".overview-navigation aside dd")].map((value) => value.textContent).join(",") === "1,7"));
  await screenshot("AT-01-overview");
  installedTour = await checkInstalledTour(evaluate, screenshot, parentPid);
  await click(evaluate, "Добавить задачу");
  await fillWorkPlanTitle(evaluate, initialTaskTitle);
  await click(evaluate, "Сохранить задачу");
  await click(evaluate, "Редактировать план работы");
  await click(evaluate, `Изменить задачу: ${initialTaskTitle}`);
  await fillWorkPlanTitle(evaluate, completedTaskTitle);
  await click(evaluate, "Сохранить задачу");
  await until("renamed AT-01 task", () => evaluate((title) => {
    const label = document.querySelector(".overview-work-plan li label");
    const checkbox = label?.querySelector("input");
    if (label?.textContent.trim() !== title || !checkbox || checkbox.disabled) return false;
    if (!checkbox.checked) checkbox.click();
    return true;
  }, completedTaskTitle));
  await expectCompletedTask(evaluate);
  await screenshot("AT-01-completed-work-plan");
  await click(evaluate, "Открыть источник at14-analyses.csv");
  await until("the source opens its seven search results", () => evaluate(() => document.body.innerText.includes("Найдено анализов: 7")));
  await click(evaluate, "Анализы");
  for (const label of chosenLabels) {
    await until(`table checkbox ${label}`, () => evaluate((label) => {
      const input = document.querySelector(`tbody input[aria-label="Выбрать ${label}"]`);
      if (!input) return false;
      if (!input.checked) input.click();
      return true;
    }, label));
  }
  assert.deepEqual(await evaluate(selection), expectedLabels);
  await screenshot("AT-06-five-analyses");

  await click(evaluate, "Диаграммы отбора");
  const panels = await until("both plots show the five selected analyses", () => evaluate(() => {
    const plots = [...document.querySelectorAll(".plot-workspace .plot-panel")];
    if (plots.length !== 2) return null;
    const points = plots.map((panel) => ({ kind: panel.querySelector('select[aria-label="Тип диаграммы"]').value,
      analysisIds: [...panel.querySelectorAll('.plot-point')].map((point) => point.dataset.analysisId),
      selectedCount: panel.querySelectorAll('.plot-point[aria-pressed="true"]').length }));
    return points.every(({ analysisIds, selectedCount }) => analysisIds.length === 5 && selectedCount === 5) ? points : null;
  }));
  assert.deepEqual(panels.map(({ kind }) => kind), ["binary", "ternary"]);
  for (const panel of panels) assert.deepEqual([...panel.analysisIds].sort(), [...expectedIds].sort());
  await screenshot("AT-07-binary", ".plot-panel:nth-child(1)");
  await screenshot("AT-07-ternary", ".plot-panel:nth-child(2)");
  plotZoom = await checkPlotZoom(evaluate, screenshot, command);

  await click(evaluate, "Скрыть отбор на графиках");
  await until("the selected analyses are hidden on both panels", () => evaluate(() =>
    document.body.innerText.includes("Вернуть скрытые точки · 5") && !document.querySelector(".plot-point")));
  await screenshot("AT-37-hidden");
  await click(evaluate, "Отменить изменение видимости");
  await until("visibility inverse restores both selected series", () => evaluate(() =>
    document.querySelectorAll('.plot-point[aria-pressed="true"]').length === 10
    && !document.body.innerText.includes("Вернуть скрытые точки")));
  await screenshot("AT-37-visibility-restored");

  await evaluate((name) => {
    const details = document.querySelector(".plot-saved-layouts");
    details.open = true;
    const input = details.querySelector("input");
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, name);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }, layoutName);
  await click(evaluate, "Сохранить раскладку");
  await until("saved plot layout", () => evaluate((name) => document.body.innerText.includes(`Сохранена раскладка «${name}»`), layoutName));
  await click(evaluate, "Открыть в анализах");
  await click(evaluate, "Назначить Generation");
  await until("new Generation field", () => evaluate(() => Boolean(document.querySelector(".generation-assignment input"))));
  await evaluate(() => {
    const input = document.querySelector(".generation-assignment input");
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, "AT-37 Rim");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click(evaluate, "Назначить");
  await until("exact Generation assignment in table", () => evaluate(() =>
    [...document.querySelectorAll("tbody tr")].filter((row) => row.textContent.includes("AT-37 Rim")).length === 5));
  await evaluate(() => [...document.querySelectorAll("th")].find((cell) => cell.textContent.includes("Generation"))
    .scrollIntoView({ block: "nearest", inline: "center" }));
  await screenshot("AT-37-generation");
  await click(evaluate, "Отменить назначение Generation");
  await until("the Generation assignment was undone", () => evaluate(() =>
    !document.querySelector("tbody")?.textContent.includes("AT-37 Rim")
    && !document.body.innerText.includes("Отменить назначение Generation")));
  assert.deepEqual(await evaluate(selection), expectedLabels);
  await click(evaluate, "Сохранить как рабочую группу");
  await evaluate((name) => {
    const form = document.querySelector('form[aria-label="Новая рабочая группа"]');
    form.elements.name.value = name;
    form.elements.created_by.value = "QA";
  }, groupName);
  await click(evaluate, "Сохранить группу");
  await until("saved work group", () => evaluate((name) => document.body.innerText.includes(`Сохранена группа «${name}»`), groupName));
});

function savedGroup() {
  const { groups } = serviceRequest("work_group.list");
  return groups.find(({ group }) => group.name === groupName).group;
}

const before = savedGroup();
const [workPlanTask, ...unexpectedTasks] = serviceRequest("project.overview").work_plan;
assert.deepEqual(unexpectedTasks, []);
assert.deepEqual(workPlanTask && { title: workPlanTask.title, completed: workPlanTask.completed, revision: workPlanTask.revision },
  { title: completedTaskTitle, completed: true, revision: 3 });
assert.deepEqual(before.analysis_ids, expectedIds);
const [saved] = serviceRequest("plot_spec.list");
const layout = serviceRequest("plot_spec.open", { id: saved.id });
assert.equal(layout.name, layoutName);
assert.deepEqual(layout.input.analysis_ids, expectedIds);
assert.deepEqual(layout.panels.map(({ kind }) => kind), ["binary", "ternary"]);

const calculatedName = "AT-07 расчётные оси";
const measured = Object.fromEntries(serviceRequest("plot_data.catalog", { analysis_ids: expectedIds }).axes.map((axis) => [axis.field, axis]));
const sum = { ...measured.SiO2, field: "SiO2 + Al2O3", calculation: {
  version: 1, operation: "sum", operands: [measured.SiO2, measured.Al2O3],
} };
const boundAnalysis = analyses.find(({ analysis_id }) => analysis_id === expectedIds[0]);
const formulaInput = { analysis_id: boundAnalysis.analysis_id, method_id: "formula.pyroxene.6o",
  measurement_ids: boundAnalysis.measurement_list.map(({ measurement_id }) => measurement_id) };
const reviewedFormula = serviceRequest("formula.review", formulaInput);
const formulaRun = serviceRequest("formula.run", { ...formulaInput, input_fingerprint: reviewedFormula.input_fingerprint,
  method_definition_fingerprint: reviewedFormula.method_definition_fingerprint });
const formula = { version: 1, method_id: formulaRun.method_id, method_version: formulaRun.method_version,
  method_definition_fingerprint: formulaRun.method_definition_fingerprint, run_ids: [formulaRun.id] };
const apfu = ["Si", "Mg", "Al"].map((element) => ({ field: `apfu.${element}`, unit: "APFU", method: null, measurement_set: null, formula }));
const calculatedPanels = [
  { id: randomUUID(), kind: "binary", axes: [sum, measured.MgO] },
  { id: randomUUID(), kind: "ternary", axes: apfu },
];
const calculatedLayout = serviceRequest("plot_spec.save", { name: calculatedName, panels: calculatedPanels, analysis_ids: expectedIds, colors: {} });
const checkpointName = "AT-33 раскладка и отбор";

await withWindow(async (evaluate, screenshot) => {
  await expectCompletedTask(evaluate);
  await screenshot("AT-01-restored-work-plan");
  await click(evaluate, "Анализы");
  await until("all seven analyses after restarting", () => evaluate(() => document.querySelectorAll("tbody tr").length === 7));
  assert.deepEqual(await evaluate(selection), []);
  await click(evaluate, "Рабочие группы");
  await click(evaluate, `${groupName} · 5`);
  await until("work group reinstated", () => evaluate((name) => document.body.innerText.includes(`Открыта группа «${name}»`), groupName));
  assert.deepEqual(await evaluate(selection), expectedLabels);
  await screenshot("AT-09-restored-work-group");
  await click(evaluate, "Связи");
  await click(evaluate, point.point_name);
  await until("two original point links", () => evaluate(() => document.querySelectorAll(".point-analysis-items li").length === 2));
  await evaluate((label) => [...document.querySelectorAll(".point-analysis-items li")]
    .find((row) => row.querySelector("b")?.textContent === label).querySelector("button:last-child").click(), chosenLabels[0]);
  await until("one link was removed", () => evaluate(() => document.querySelectorAll(".point-analysis-items li").length === 1
    && document.body.innerText.includes("Связь снята.")));
  await click(evaluate, "Восстановить снятую связь");
  await until("the original point link was restored", () => evaluate(() => document.querySelectorAll(".point-analysis-items li").length === 2
    && document.body.innerText.includes("Связь восстановлена.")));
  await screenshot("AT-37-link-restored");
  await click(evaluate, "Построение");
  await until("the saved layouts are available", () => evaluate(() => {
    const details = document.querySelector(".plot-saved-layouts");
    if (!details) return false;
    details.open = true;
    return true;
  }));
  await click(evaluate, `Открыть «${calculatedName}»`);
  const displayed = await until("the restored APFU and sum projections", () => evaluate((ids) => {
    const panels = ids.map((id) => document.getElementById(`plot-${id}`));
    if (!panels[1]?.textContent.includes("нет выбранной формулы (4)")) return null;
    return panels.map((panel) => [...panel.querySelectorAll(".plot-point")].map((point) => point.dataset.analysisId).sort());
  }, calculatedPanels.map(({ id }) => id)));
  assert.deepEqual(displayed, [[...expectedIds].sort(), [boundAnalysis.analysis_id]]);
  await screenshot("AT-07-calculated-layout");
  await click(evaluate, "Рабочие состояния");
  await until("workspace checkpoint form is ready", () => evaluate(({ name, layoutId }) => {
    const form = document.querySelector(".checkpoint-form");
    if (!form) return false;
    const input = form.querySelector('input:not([type="checkbox"])');
    const [, plot] = form.querySelectorAll("select");
    if (![...plot.options].some((option) => option.value === layoutId)) return false;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, name);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    plot.value = layoutId;
    plot.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }, { name: checkpointName, layoutId: calculatedLayout.id }));
  await until("plotting is available as the checkpoint destination", () => evaluate(() => {
    const surface = document.querySelectorAll(".checkpoint-form select")[2];
    const plotting = surface?.querySelector('option[value="plotting"]');
    if (!plotting || plotting.disabled) return false;
    surface.value = "plotting";
    surface.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }));
  await click(evaluate, "Сохранить рабочее состояние");
  await until("workspace checkpoint was saved", () => evaluate(() =>
    document.querySelector(".workspace-checkpoints")?.textContent.includes("Рабочее состояние сохранено в проекте.")));
});

await withWindow(async (evaluate, screenshot) => {
  await click(evaluate, "Рабочие состояния");
  await click(evaluate, `Открыть «${checkpointName}»`);
  const selected = await until("workspace checkpoint reinstated the exact plot selection", () => evaluate((ids) => {
    const [sum, apfu] = ids.map((id) => document.getElementById(`plot-${id}`));
    if (!sum || !apfu?.textContent.includes("нет выбранной формулы (4)")) return null;
    const points = (panel) => [...panel.querySelectorAll('.plot-point[aria-pressed="true"]')]
      .map((point) => point.dataset.analysisId).sort();
    const selected = [points(sum), points(apfu)];
    return selected[0].length === 5 && selected[1].length === 1 ? selected : null;
  }, calculatedPanels.map(({ id }) => id)));
  assert.deepEqual(selected, [[...expectedIds].sort(), [boundAnalysis.analysis_id]]);
  assert.equal(await evaluate(() => {
    const sidebar = document.querySelector(".plot-workspace > aside");
    const limit = sidebar.getBoundingClientRect().right;
    const controls = [...sidebar.querySelectorAll('section[aria-label="Окрашивание точек"] > :is(select, button)')];
    return controls.length >= 3 && controls.every((control) => control.getBoundingClientRect().right <= limit);
  }), true, "Plot color controls must fit within the sidebar.");
  await screenshot("AT-33-restored-checkpoint");
});
const checkpoints = serviceRequest("workspace.snapshot.list");
const checkpoint = checkpoints.find(({ name }) => name === checkpointName);
assert.ok(checkpoint);
const { snapshot } = serviceRequest("workspace.snapshot.open", { id: checkpoint.id });
assert.deepEqual(snapshot.plot_specification_ids, [calculatedLayout.id]);
assert.deepEqual([...snapshot.selection_analysis_ids].sort(), [...expectedIds].sort());
assert.deepEqual(serviceRequest("project.overview").work_plan, [workPlanTask]);

const operations = serviceRequest("operation_journal.list").entries;
const journal = Object.fromEntries(["assign_generation", "hide_plot_points", "unlink_analytical_point"].map((action) => {
  const summary = operations.find((item) => item.action === action);
  const entry = serviceRequest("operation_journal.open", { operation_id: summary.id });
  assert.equal(entry.state, "undone");
  return [action, entry];
}));
assert.deepEqual([...journal.assign_generation.parameters.analysis_ids].sort(), [...expectedIds].sort());
assert.deepEqual([...journal.hide_plot_points.parameters.analysis_ids].sort(), [...expectedIds].sort());
assert.equal(journal.hide_plot_points.category, "view_only");
assert.deepEqual(journal.unlink_analytical_point.parameters.analysis_ids, expectedIds.slice(0, 1));
assert.equal(journal.unlink_analytical_point.parameters.analytical_point_id, point.analytical_point_id);
assert.deepEqual(savedGroup(), before);
assert.deepEqual(serviceRequest("plot_spec.open", { id: saved.id }), layout);
assert.deepEqual(serviceRequest("plot_spec.open", { id: calculatedLayout.id }), calculatedLayout);
assert.deepEqual(serviceRequest("project.analyses.list").analyses, analyses);
const finalSource = await readFile(source);
assert.equal(finalSource.toString("utf8"), original);

const editDatabase = join(workspace, "AT-32-Project.sqlite");
const editProject = { project_database_path: editDatabase };
const conflictBook = join(workspace, "external-change.xlsx");
const editableBook = join(workspace, "confirmed-write.xlsx");
const python = (script, ...args) => execFileSync("python", ["-X", "utf8", "-c", script, ...args],
  { encoding: "utf8", windowsHide: true, timeout: 30000 });
python(`
import sys
from openpyxl import Workbook
for path, fields, row in (
    (sys.argv[1], ["Analysis", "F (wt.%)"], ["Conflict", 4.5]),
    (sys.argv[2], ["Analysis", "MgO (wt.%)", "SiO2 (wt.%)", "FeO (wt.%)", "TiO2 (wt.%)", "Al2O3 (wt.%)",
                   "Cr2O3 (wt.%)", "MnO (wt.%)", "NiO (wt.%)", "CaO (wt.%)", "Na2O (wt.%)"],
     ["Writable", 47.971, 40.536, 10.998, 0.009, 0.019, 0.046, 0.174, 0.292, 0.123, 0.009]),
):
    book = Workbook()
    book.active.append(fields)
    book.active.append(row)
    book.save(path)
    book.close()
`, conflictBook, editableBook);
const [originalConflict, originalEditable] = await Promise.all([readFile(conflictBook), readFile(editableBook)]);
for (const source_path of [conflictBook, editableBook]) {
  const { recipe: editRecipe } = serviceRequest("import.recipe.suggest", { source_path });
  const linkedRecipe = JSON.parse(python(`
import json, sys
from petrolab.import_preview import semantic_fingerprint
recipe = json.loads(sys.argv[1])
recipe["ownership_mode"] = "linked_external"
recipe["semantic_fingerprint"] = semantic_fingerprint(recipe)
print(json.dumps(recipe))
`, JSON.stringify(editRecipe)));
  serviceRequest("import.plan.apply", { ...editProject, source_path, recipe: linkedRecipe });
}
const editBefore = serviceRequest("project.analyses.list", editProject).analyses;
const byLabel = Object.fromEntries(editBefore.map((row) => [row.identity.Analysis, row]));
// Published olivine benchmark (Gündüz and Asan, Table 1, column 1).
const olivine = byLabel.Writable;
const magnesium = olivine.measurement_list.find((measurement) => measurement.field === "MgO");
const olivineInput = { ...editProject, method_id: "formula.olivine.4o", analysis_id: olivine.analysis_id,
  measurement_ids: olivine.measurement_list.map(({ measurement_id }) => measurement_id) };
const calculateOlivine = () => {
  const { input_fingerprint, method_definition_fingerprint } = serviceRequest("formula.review", olivineInput);
  return serviceRequest("formula.run", { ...olivineInput, input_fingerprint, method_definition_fingerprint });
};
const firstOlivine = calculateOlivine();
assert.ok(Math.abs(firstOlivine.result_manifest.apfu.Mg - 1.761) < 0.001);

async function focusAnalysis(evaluate, label) {
  await until(`analysis ${label}`, () => evaluate((name) => {
    const checkbox = [...document.querySelectorAll("tbody input[type=checkbox]")]
      .find((item) => item.getAttribute("aria-label") === `Выбрать ${name}`);
    if (!checkbox) return false;
    checkbox.closest("tr").click();
    return true;
  }, label));
}

async function openEditDrafts(evaluate, label) {
  await focusAnalysis(evaluate, label);
  await until(`draft panel ${label}`, () => evaluate((name) => {
    const detail = document.querySelector(".analysis-detail");
    const summary = detail?.querySelector(".analysis-edit-drafts summary");
    if (!summary || detail.querySelector("h2")?.textContent !== name) return false;
    if (!summary.parentElement.open) summary.click();
    return true;
  }, label));
}

async function saveDraft(evaluate, nextValue, expectedLine, measurementId) {
  await until("draft input ready", () => evaluate(() => {
    const input = document.querySelector(".analysis-edit-drafts input[name=new_value]");
    return input && !input.disabled;
  }));
  await evaluate(({ value, id }) => {
    const form = document.querySelector(".analysis-edit-drafts form");
    if (id) form.elements.measurement_id.value = id;
    form.elements.new_value.value = value;
  }, { value: nextValue, id: measurementId });
  await click(evaluate, "Сохранить черновик");
  await until(expectedLine, () => evaluate((line) => document.body.innerText.includes(line), expectedLine));
}

await withWindow(async (evaluate, screenshot) => {
  await click(evaluate, "Анализы");
  await openEditDrafts(evaluate, "Conflict");
  await saveDraft(evaluate, "6.5", "Было 4.5 → предлагается 6.5 wt.%");
  await screenshot("AT-32-saved-draft");
}, { projectPath: editDatabase });

python(`
import sys
from openpyxl import load_workbook
book = load_workbook(sys.argv[1])
book.active["B2"] = 99
book.save(sys.argv[1])
book.close()
`, conflictBook);
const modifiedConflict = await readFile(conflictBook);
assert.notDeepEqual(modifiedConflict, originalConflict);

async function confirmEdit(evaluate) {
  await until("edit confirmation form ready", () => evaluate(() => {
    const form = document.querySelector('.analysis-edit-draft form[aria-label^="Запись ячейки"]');
    const submit = form?.querySelector("button");
    if (!submit || submit.disabled) return false;
    form.elements.actor.value = "QA";
    form.elements.reason.value = "AT-32 verification";
    setTimeout(() => submit.click(), 0);
    return true;
  }));
}

const editConfirmations = [];
await withWindow(async (evaluate, screenshot) => {
  await click(evaluate, "Анализы");
  await openEditDrafts(evaluate, "Conflict");
  await until("draft restored after restart", () => evaluate(() =>
    document.body.innerText.includes("Было 4.5 → предлагается 6.5 wt.%")));
  await confirmEdit(evaluate);
  await until("external edit conflict", () => evaluate(() =>
    document.body.innerText.includes("Исходный файл изменился") && document.body.innerText.includes("Сейчас в файле: 99")));
  await evaluate(() => {
    const hashes = document.querySelector(".analysis-edit-draft details");
    hashes.open = true;
    hashes.scrollIntoView({ block: "end" });
  });
  await screenshot("AT-32-conflict");
  await openEditDrafts(evaluate, "Writable");
  await saveDraft(evaluate, "46.5", "Было 47.971 → предлагается 46.5 wt.%", magnesium.measurement_id);
  assert.equal(serviceRequest("formula.run.open", { ...editProject, run_id: firstOlivine.id }).status, "current");
  await confirmEdit(evaluate);
  await until("confirmed write and backup visible", () => evaluate(() =>
    document.body.innerText.includes("Записано в XLSX") && document.body.innerText.includes("Резервная копия")));
  await screenshot("AT-32-backup");
}, { projectPath: editDatabase, editConfirmations });

assert.deepEqual(editConfirmations, [true, true]);
const sha256 = (content) => createHash("sha256").update(content).digest("hex");
const draftFor = (label) => serviceRequest("edit_draft.list", { ...editProject, analysis_id: byLabel[label].analysis_id }).drafts[0];
const blocked = draftFor("Conflict");
const storedEdit = draftFor("Writable");
assert.equal(blocked.draft.conflict.kind, "source_changed");
assert.equal(blocked.draft.source_fingerprint_at_start, sha256(originalConflict));
assert.equal(blocked.draft.conflict.current_source_fingerprint, sha256(modifiedConflict));
assert.equal(blocked.draft.changes[0].old_value, "4.5");
assert.deepEqual(await readFile(conflictBook), modifiedConflict);
assert.ok(!(await readdir(workspace)).some((name) => name.startsWith("external-change.xlsx.before-edit-")));
assert.equal(storedEdit.draft.status, "committed");
assert.deepEqual(await readFile(storedEdit.operation.parameters.backup_path), originalEditable);
assert.equal(storedEdit.operation.parameters.before_sha256, sha256(originalEditable));
assert.equal(storedEdit.operation.parameters.after_sha256, sha256(await readFile(editableBook)));
assert.equal(python(`
import sys
from openpyxl import load_workbook
with open(sys.argv[1], "rb") as stream:
    book = load_workbook(stream, read_only=True)
    print(book.active["B2"].value)
    book.close()
`, editableBook).trim(), "46.5");
const staleOlivine = serviceRequest("formula.run.open", { ...editProject, run_id: firstOlivine.id });
assert.deepEqual(staleOlivine.stale_reasons, ["inputs_changed"]);
assert.deepEqual(staleOlivine.result_manifest, firstOlivine.result_manifest);
const secondOlivine = calculateOlivine();
assert.notEqual(secondOlivine.input_fingerprint, firstOlivine.input_fingerprint);
assert.ok(Math.abs(secondOlivine.result_manifest.apfu.Mg - 1.73068) < 0.00001);
assert.equal(serviceRequest("formula.run.open", { ...editProject, run_id: secondOlivine.id }).status, "current");
assert.deepEqual(serviceRequest("formula.runs.list", { ...editProject, analysis_id: olivine.analysis_id })
  .map(({ id }) => id), [secondOlivine.id, firstOlivine.id]);
assert.equal(magnesium.raw_token, "47.971");
assert.deepEqual(serviceRequest("project.analyses.list", editProject).analyses, editBefore);
const correctionExports = {};
for (const format of ["csv", "xlsx"]) {
  const output = join(workspace, "confirmed-selection." + format);
  serviceRequest("analysis.selection.export_" + format, {
    ...editProject, analysis_ids: [olivine.analysis_id], output_path: output,
  });
  const row = JSON.parse(python(`
import csv, json, sys
from openpyxl import load_workbook
if sys.argv[1].endswith(".csv"):
    with open(sys.argv[1], encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
else:
    book = load_workbook(sys.argv[1], read_only=True)
    values = iter(book["Measurements"].values)
    header = next(values)
    rows = [dict(zip(header, row)) for row in values]
    book.close()
corrected, = [r for r in rows if r["correction_operation_id"]]
print(json.dumps(corrected))
`, output));
  assert.equal(row.measurement_id, magnesium.measurement_id);
  assert.equal(row.raw_token, "47.971");
  assert.equal(row.corrected_token, "46.5");
  assert.equal(row.corrected_value_status, "numeric");
  assert.equal(row.corrected_source_sha256, sha256(await readFile(editableBook)));
  correctionExports[format] = { operationId: row.correction_operation_id, sha256: sha256(await readFile(output)) };
}
assert.equal(correctionExports.csv.operationId, correctionExports.xlsx.operationId);
const olivineEvidence = { correctionExports, oldRunId: firstOlivine.id, newRunId: secondOlivine.id, measurementId: magnesium.measurement_id,
  staleReasons: staleOlivine.stale_reasons, oldMgApfu: firstOlivine.result_manifest.apfu.Mg, newMgApfu: secondOlivine.result_manifest.apfu.Mg,
  oldInputFingerprint: firstOlivine.input_fingerprint, newInputFingerprint: secondOlivine.input_fingerprint };
const editDraft = {
  conflict: { draft: blocked.draft, external_file_unchanged: true },
  confirmed_write: { draft: storedEdit.draft, backup_sha256: sha256(originalEditable), value: 46.5 },
  imported_measurements_unchanged: true,
};

const importDatabase = join(workspace, "AT-02-Project.sqlite");
const importProject = { project_database_path: importDatabase };
const importBook = join(workspace, "two-sheets.xlsx");
python(`
import sys
from openpyxl import Workbook
book = Workbook()
book.active.title = "FirstSheet"
second = book.create_sheet("SecondSheet")
for sheet in (book.active, second):
    sheet.append(["Analysis", "F (wt.%)", "Fe (wt.%)"])
book.active.append(["A1", 0, 8.125])
second.append(["A1", "<DL", 9.25])
second.append(["B1", None, 10.5])
book.save(sys.argv[1])
book.close()
`, importBook);
const importedBytes = await readFile(importBook);
const importDraft = serviceRequest("import.workspace.create", {
  ...importProject, sources: [{ staged_path: importBook }],
});
assert.equal(importDraft.session.readiness.planned_analysis_count, 3);
assert.ok(importDraft.session.readiness.blocking_reason_codes.includes("DUPLICATE_REVIEW_REQUIRED"));
await withWindow(async (evaluate, screenshot) => {
  const expectSheet = (sheet, cells) => until(`physical preview ${sheet}`, () => evaluate(({ sheet, cells }) => {
    const preview = document.querySelector(`.raw-preview-wrap[aria-label="Исходная таблица ${sheet}"]`);
    return cells.every((text) => [...(preview?.querySelectorAll("td") ?? [])].some((cell) => cell.textContent.trim() === text));
  }, { sheet, cells }));
  await expectSheet("FirstSheet", ["A1", "0"]);
  await screenshot("AT-02-first-sheet");
  await until("SecondSheet is selectable", () => evaluate(() => {
    const button = [...document.querySelectorAll(".import-sheet-row")]
      .find((row) => !row.disabled && row.querySelector("b")?.textContent === "SecondSheet");
    if (!button) return false;
    button.click();
    return true;
  }));
  await expectSheet("SecondSheet", ["A1", "<DL", "B1"]);
  await until("ambiguous iron warning is displayed", () => evaluate(() =>
    [...document.querySelectorAll(".import-issue-row")]
      .some((row) => row.textContent.includes("Форма Fe не определена"))));
  await screenshot("AT-02-second-sheet");
  await until("duplicate comparison shows original values and requires confirmation", () => evaluate(() => {
    const review = document.querySelector(".duplicate-review");
    const blocked = document.querySelector(".import-footer-actions .primary-button")?.disabled;
    if (!blocked || !review?.textContent.includes("Fe: 8.125 wt.%") || !review.textContent.includes("Fe: 9.25 wt.%")) return false;
    if ([...review.querySelectorAll(".duplicate-record")].some((record) => record.scrollWidth > record.clientWidth + 1)) return false;
    const confirm = review.querySelector("button");
    if (!confirm || confirm.disabled) return false;
    confirm.scrollIntoView({ block: "nearest" });
    const bounds = confirm.getBoundingClientRect();
    return confirm.contains(document.elementFromPoint(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2));
  }));
  await screenshot("AT-02-duplicate-comparison");
  await click(evaluate, "Проверено: оставить все записи");
  await click(evaluate, "Сохранить импорт в проект");
  await until("all three imported analyses in the table", () => evaluate(() =>
    document.querySelectorAll('tbody input[aria-label="Выбрать A1"]').length === 2
    && Boolean(document.querySelector('tbody input[aria-label="Выбрать B1"]'))));
  await screenshot("AT-02-imported-analyses");
}, { projectPath: importDatabase });
const imported = serviceRequest("project.analyses.list", importProject).analyses;
assert.equal(new Set(imported.map(({ analysis_id }) => analysis_id)).size, 3);
const importMeasurements = imported.map(({ identity, sheet_name, source_row_number, measurement_list }) => ({
  label: identity.Analysis, sheet_name, source_row_number,
  measurements: Object.fromEntries(measurement_list.map(({ field, raw_token, unit, source_cell, numeric_value, reported_fe_form, fe_handling }) => {
    assert.equal(unit, "wt.%");
    return [field, { raw_token, source_cell, numeric_value, reported_fe_form, fe_handling }];
  })),
})).sort((a, b) => a.sheet_name.localeCompare(b.sheet_name) || a.source_row_number - b.source_row_number);
assert.deepEqual(importMeasurements.map(({ label, sheet_name, source_row_number }) => [label, sheet_name, source_row_number]), [
  ["A1", "FirstSheet", 2], ["A1", "SecondSheet", 2], ["B1", "SecondSheet", 3],
]);
assert.deepEqual(importMeasurements.map(({ measurements: { F } }) => [F.raw_token, F.source_cell, F.numeric_value]), [
  ["0", "B2", 0], ["<DL", "B2", null], [null, "B3", null],
]);
assert.deepEqual(importMeasurements.map(({ measurements }) => measurements.Fe), [
  ["8.125", "C2", 8.125], ["9.25", "C2", 9.25], ["10.5", "C3", 10.5],
].map(([raw_token, source_cell, numeric_value]) => ({ raw_token, source_cell, numeric_value,
  reported_fe_form: "unresolved", fe_handling: "strictly_as_reported_no_conversion" })));
assert.deepEqual(await readFile(importBook), importedBytes);
assert.equal(serviceRequest("import.workspace.restore", importProject).workspace, null);

// Build axes in the installed UI as well as reopening a prebuilt layout.
const editedAxisEvidence = await withWindow(async (evaluate, screenshot) => {
  await expectCompletedTask(evaluate);
  await click(evaluate, "Построение");
  await until("the saved layouts for the axis editor", () => evaluate(() => {
    const list = document.querySelector(".plot-saved-layouts");
    if (!list) return false;
    list.open = true;
    return true;
  }));
  await click(evaluate, `Открыть «${calculatedName}»`);
  const panelId = `plot-${calculatedPanels[0].id}`;
  const openEditor = () => until("the calculation editor", () => evaluate((id) => {
    const editor = document.getElementById(id)?.querySelector(".plot-calculated-axis");
    if (!editor) return false;
    editor.open = true;
    editor.scrollIntoView({ block: "center" });
    return true;
  }, panelId));
  const choose = (caption, option, byValue = false) => until(`${caption}: ${option}`, () => evaluate(({ id, caption, option, byValue }) => {
    const labels = document.getElementById(id)?.querySelectorAll(".plot-calculated-axis label");
    const select = [...(labels || [])].find((label) => [...label.childNodes]
      .filter((node) => node.nodeType === Node.TEXT_NODE).map((node) => node.textContent).join("").trim() === caption)
      ?.querySelector("select");
    const item = [...(select?.options || [])].find((entry) => byValue ? entry.value === option
      : entry.textContent === option || entry.textContent.startsWith(`${option} ·`));
    if (!item || select.disabled || item.disabled) return false;
    select.value = item.value;
    select.dispatchEvent(new Event("change", { bubbles: true }));
    return select.selectedOptions[0]?.textContent;
  }, { id: panelId, caption, option, byValue }));
  const projectedIds = (field, count) => until(`the projection for ${field}`, () => evaluate(({ id, field, count }) => {
    const panel = document.getElementById(id);
    const points = [...(panel?.querySelectorAll(".plot-point") || [])];
    const axis = panel?.querySelector('select[aria-label="Ось 1"]');
    return axis?.selectedOptions[0]?.textContent.startsWith(`${field} ·`) && points.length === count
      ? points.map((point) => point.dataset.analysisId).sort()
      : null;
  }, { id: panelId, field, count }));

  await openEditor();
  await choose("Компонент 1", "SiO2");
  await choose("Компонент 2", "Al2O3");
  await screenshot("AT-07-axis-editor-ratio");
  await click(evaluate, "Применить расчётную ось");
  const ratioIds = await projectedIds("SiO2 / Al2O3", expectedIds.length);
  assert.deepEqual(ratioIds, [...expectedIds].sort());
  const ratioForP1 = 0.5;
  await until("P1 is plotted at 11 divided by 22", () => evaluate(({ id, analysisId, ratio }) => {
    const point = document.getElementById(id)?.querySelector(`[data-analysis-id="${analysisId}"] title`);
    return point?.textContent.endsWith(` · ${ratio} / 67`);
  }, { id: panelId, analysisId: expectedIds[chosenLabels.indexOf("P1")], ratio: ratioForP1 }));

  await openEditor();
  assert.equal(await choose("Расчёт", "apfu", true), "APFU / атомные отношения из сохранённых расчётов");
  const { formula_series: series } = serviceRequest("plot_data.catalog", { analysis_ids: expectedIds, include_formula: true });
  const method = series.find(({ runs }) => runs.some(({ run_id }) => run_id === formulaRun.id));
  assert.ok(method);
  await choose("Метод формулы", method.name);
  await choose("Компонент APFU", "apfu.Si");
  await click(evaluate, "Выбрать однозначные расчёты");
  await screenshot("AT-07-axis-editor-apfu");
  await click(evaluate, "Применить расчётную ось");
  const apfuIds = await projectedIds("apfu.Si", 1);
  assert.deepEqual(apfuIds, [boundAnalysis.analysis_id]);
  const groupedName = await checkGroupedPlot(evaluate, screenshot, point, expectedIds.slice(0, 2));
  return { ratioIds, ratioForP1, apfuIds, formulaRunId: formulaRun.id, groupedName };
});
assert.deepEqual(serviceRequest("plot_spec.open", { id: calculatedLayout.id }), calculatedLayout);
const groupedRecord = serviceRequest("plot_spec.list").find(({ name }) => name === editedAxisEvidence.groupedName);
assert.ok(groupedRecord);
const groupedLayout = serviceRequest("plot_spec.open", { id: groupedRecord.id });
assert.equal(groupedLayout.input.kind, "analytical_point_snapshot");
assert.deepEqual(groupedLayout.panels[0].point_bindings, [{ analytical_point_id: point.analytical_point_id,
  axis_analysis_ids: expectedIds.slice(0, 2) }]);
assert.deepEqual(serviceRequest("project.analyses.list").analyses, analyses);
assert.deepEqual(await readFile(source), finalSource);

const launchProject = { project_database_path: join(workspace, "AT-01-Empty.sqlite") };
const invalidProject = join(workspace, "AT-01-Not-a-project.sqlite");
await writeFile(invalidProject, "");
const emptyOverview = serviceRequest("project.overview", launchProject);
const targetOverview = serviceRequest("project.overview", { existing_only: true });
assert.notEqual(emptyOverview.project_id, targetOverview.project_id);
const nativeProject = await withWindow(async (evaluate, screenshot, _command, parentPid) => {
  const helper = fileURLToPath(new URL("./qa_native_import.ps1", import.meta.url));
  const action = "Открыть существующий проект";
  const native = (pid, operation, ...args) =>
    spawnSync("powershell.exe", ["-NoProfile", "-NonInteractive", "-File", helper,
      "-Action", operation, "-ProcessId", String(pid), ...args],
    { windowsHide: true, encoding: "utf8", timeout: 8000 });
  const chooseProject = async (path) => {
    await click(evaluate, action);
    await until("the native project picker accepts the requested file",
      () => native(parentPid, "File", "-Value", path).status === 0);
  };
  await chooseProject(invalidProject);
  await until("an empty SQLite is refused", () => evaluate(() =>
    document.body.innerText.includes("В выбранном файле нет проекта PetroLab.")));
  await screenshot("AT-01-invalid-project");
  await chooseProject(database);
  const targetPid = await until("the selected project starts a separate process", () => {
    const process = spawnSync("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command",
      `(Get-CimInstance Win32_Process -Filter "ParentProcessId = ${parentPid} AND Name = 'petrolab-desktop.exe'").ProcessId`],
    { windowsHide: true, encoding: "utf8", timeout: 8000 });
    const result = Number(process.stdout?.trim());
    return process.status === 0 && result > 0 ? result : null;
  });
  try {
    await until("the existing project's saved group is available", () =>
      native(targetPid, "Click", "-Name", `Открыть группу ${groupName}`).status === 0);
    const snapshot = join(workspace, "opened-project-ui.json");
    const visibleLabels = await until("the restored group has selected rows in the new window", async () => {
      if (native(targetPid, "Inspect", "-OutputPath", snapshot).status !== 0) return null;
      const state = JSON.parse((await readFile(snapshot, "utf8")).replace(/^\uFEFF/, ""));
      const checked = state.filter(({ Checked, Name, Type }) =>
        Checked && Type === "ControlType.CheckBox" && Name.startsWith("Выбрать "))
        .map(({ Name }) => Name.slice("Выбрать ".length)).sort();
      return JSON.stringify(checked) === JSON.stringify(expectedLabels) ? checked : null;
    }, 35000);
    const capture = native(targetPid, "Capture", "-OutputPath", join(evidence, "AT-01-opened-existing-project.png"));
    assert.equal(capture.status, 0, capture.stderr);
    const overviewStillEmpty = await evaluate(() =>
      document.body.innerText.includes("Импортируйте таблицу, чтобы начать работу с анализами."));
    assert.equal(overviewStillEmpty, true);
    return { currentProjectId: emptyOverview.project_id, openedProjectId: targetOverview.project_id,
      selected: visibleLabels, analysisIds: before.analysis_ids, workGroupId: before.id,
      originalWindowStillEmpty: overviewStillEmpty };
  } finally {
    const closed = native(targetPid, "Close");
    assert.equal(closed.status, 0, closed.stderr);
  }
}, { projectPath: launchProject.project_database_path });
assert.equal((await readFile(invalidProject)).length, 0);
assert.deepEqual(serviceRequest("project.analyses.list", launchProject).analyses, []);
assert.deepEqual(serviceRequest("project.analyses.list").analyses, analyses);
assert.deepEqual(await readFile(source), finalSource);

const comparisonProject = { project_database_path: join(workspace, "AT-12-Comparison.sqlite") };
const comparisonSource = join(workspace, "at12-comparison.csv");
const comparisonCsv = "Analysis,SiO2 [wt.%]\nA,1\nB,2\nC,3\nD,4\nE,<1\nF,6\n";
await writeFile(comparisonSource, comparisonCsv);
const { recipe: comparisonRecipe } = serviceRequest("import.recipe.suggest", { source_path: comparisonSource });
serviceRequest("import.plan.apply", { ...comparisonProject, source_path: comparisonSource, recipe: comparisonRecipe });
const comparisonIds = Object.fromEntries(serviceRequest("project.analyses.list", comparisonProject).analyses
  .map(({ analysis_id, identity }) => [identity.Analysis, analysis_id]));
const comparisonGroups = [["Север", "ABE"], ["Юг", "CDF"]].map(([name, labels]) =>
  serviceRequest("work_group.create", { ...comparisonProject, name,
    analysis_ids: Array.from(labels, (label) => comparisonIds[label]), created_by: "Иванов" }));
await withWindow(async (evaluate, screenshot) => {
  await click(evaluate, "Статистика");
  await click(evaluate, "Сравнить рабочие группы");
  await until("both Work Group options", () => evaluate((groups) => {
    const controls = [...document.querySelectorAll(".statistics-task select")];
    if (controls.length !== 2 || !controls.every((node) => node.options.length >= 3)) return false;
    controls.forEach((select, index) => {
      select.value = groups[index].id;
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    return true;
  }, comparisonGroups));
  await click(evaluate, "Проверить данные");
  await until("choose exact feature", () => evaluate(() => {
    const control = document.querySelector(".statistics-features input");
    if (!control) return false;
    control.click();
    return true;
  }));
  await click(evaluate, "Проверить состав");
  await until("included measurements counted separately", () => evaluate(() =>
    document.body.innerText.includes("SiO2 · wt.% · метод не указан · 2 из 3 / 3 из 3")));
  await screenshot("AT-12-comparison-input");
  await click(evaluate, "К выбору метода");
  assert(await evaluate(() => [...document.querySelectorAll("button")]
    .find((button) => button.textContent.trim() === "Запустить расчёт")?.disabled));
  await evaluate(() => document.querySelector(".statistics-independence input").click());
  await click(evaluate, "Запустить расчёт");
  await until("saved comparison and excluded observation", () => evaluate(() =>
    document.body.innerText.includes("Точное по перестановкам") && document.body.innerText.includes("Использовано · 2. Исключено · 1.")));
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
  await until("comparison in publication contents", () => evaluate(() =>
    document.querySelector(".publication-items b")?.textContent === "Сравнение групп"));
  await screenshot("AT-12-comparison-publication");
}, { projectPath: comparisonProject.project_database_path });
const [comparisonHistory] = serviceRequest("statistics.runs.list", { ...comparisonProject, include_comparisons: true });
assert(comparisonHistory);
const comparisonRun = serviceRequest("statistics.run.open", { ...comparisonProject, run_id: comparisonHistory.id });
const [comparedFeature] = comparisonRun.result_manifest.features;
assert.equal(comparisonRun.status, "current");
assert.deepEqual(comparisonRun.input.groups.map(({ analysis_ids }) => analysis_ids),
  comparisonGroups.map(({ analysis_ids }) => analysis_ids));
assert.deepEqual([comparedFeature.u, comparedFeature.cliffs_delta, comparedFeature.p_value], [0, -1, 0.2]);
assert.equal(comparisonRun.excluded[0].analysis_id, comparisonIds.E);
assert.equal(comparisonRun.excluded[0].raw_token, "<1");
assert.equal(await readFile(comparisonSource, "utf8"), comparisonCsv);
const comparisonItems = [{ kind: "calculation_run", id: comparisonRun.id, caption: "" }];
const comparisonPublication = { ...comparisonProject, name: "Сравнение групп", items: comparisonItems };
const comparisonCheck = serviceRequest("publication.prepare", comparisonPublication);
const comparisonExport = serviceRequest("publication.export", { ...comparisonPublication,
  expected_fingerprint: comparisonCheck.fingerprint, output_path: join(evidence, "AT-12-comparison.zip") });
assert.deepEqual(comparisonExport.manifest.items[0].analysis_ids, comparisonRun.input.analysis_ids);

const outlineInput = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40"><g id="panel-a">'
  + '<text x="10" y="20" font-size="12">А · SiO₂</text><circle cx="60" cy="20" r="3" /></g></svg>';
const outlinePath = join(evidence, "AT-27-text-curves.svg");
const outlineReceipt = serviceRequest("plot.export", {
  svg: outlineInput, format: "svg", outline_text: true, output_path: outlinePath,
});
const outlinedSvg = await readFile(outlinePath, "utf8");
assert.match(outlinedSvg, /<g id="panel-a"><path\b/);
assert.match(outlinedSvg, /<circle cx="60" cy="20" r="3"/);
assert.doesNotMatch(outlinedSvg, /<(text|clipPath|mask|foreignObject|image)\b/);
assert.equal(outlineReceipt.sha256, sha256(Buffer.from(outlinedSvg, "utf8")));

const compositionProject = { project_database_path: join(workspace, "AT-02-Composition.sqlite") };
const compositionSource = join(workspace, "at02-composition.csv");
const originalComposition = "Analysis,SiO2 (wt.%),MgO (wt.%),F (wt.%),Cl (at.%),Total (wt.%)\n"
  + "Composition,40,45,<0.01,2,86\nTotalOnly,,,,,91\n";
await writeFile(compositionSource, originalComposition);
const { recipe: compositionRecipe } = serviceRequest("import.recipe.suggest", { source_path: compositionSource });
serviceRequest("import.plan.apply", { ...compositionProject, source_path: compositionSource, recipe: compositionRecipe });
const compositionBefore = serviceRequest("project.analyses.list", compositionProject).analyses;
const measuredCondition = "Cl > 1 ат.%";
const compositionPhrase = `анализ: Composition, ${measuredCondition}`;
const compositionFilters = serviceRequest("analysis.query.interpret", { phrase: compositionPhrase });
assert.deepEqual(compositionFilters, { query: "Composition", composition: measuredCondition });
const compositionSearchIds = serviceRequest("analysis.query.ids", {
  ...compositionProject, ...compositionFilters,
}).analysis_ids;
assert.deepEqual(compositionSearchIds, [
  compositionBefore.find(({ identity }) => identity.Analysis === "Composition").analysis_id,
]);
const { compositionCard, compositionSearch } = await withWindow(async (evaluate, screenshot) => {
  await click(evaluate, "Анализы");
  const states = [];
  for (const [label, expectedSum, rawTotal, cell] of [
    ["Composition", "85.00", "86", "F2"], ["TotalOnly", null, "91", "F3"],
  ]) {
    await focusAnalysis(evaluate, label);
    const state = await until(`the composition card for ${label}`, () => evaluate(({ label, cell }) => {
      const card = document.querySelector(".analysis-detail");
      if (card?.querySelector("h2")?.textContent !== label) return null;
      const summary = card.querySelector(".analysis-composition-summary");
      const total = card.querySelector(`[data-measurement-field="Total"][data-source-cell="${cell}"]`);
      if (!summary || !total) return null;
      summary.scrollIntoView({ block: "nearest" });
      return { label, sum: summary.querySelector("p b")?.textContent ?? null,
        weightPercentCount: Number(summary.querySelector(".analysis-composition-grid > div:nth-child(2) b")?.textContent),
        publishedTotal: total.children[1]?.querySelector("b")?.textContent, reportedTotalCell: total.dataset.sourceCell };
    }, { label, cell }));
    assert.deepEqual(state, { label, sum: expectedSum, weightPercentCount: expectedSum === null ? 0 : 2,
      publishedTotal: rawTotal, reportedTotalCell: cell });
    await screenshot(`AT-02-composition-${label}`);
    await evaluate((cell) => {
      document.querySelector(`.analysis-detail [data-measurement-field="Total"][data-source-cell="${cell}"]`)
        .scrollIntoView({ block: "center" });
    }, cell);
    await screenshot(`AT-02-composition-${label}-source-cell`);
    states.push(state);
  }
  await click(evaluate, "Поиск");
  await until("both analyses in project search", () => evaluate(() =>
    document.querySelector(".search-navigation [role=status]")?.textContent.includes("Найдено анализов: 2.")));
  async function searchComposition(condition) {
    await evaluate((condition) => {
      const input = document.querySelector(".project-search-form input[placeholder='F > 2 мас.%']");
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, condition);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    }, condition);
    await click(evaluate, "Найти");
  }
  await evaluate((phrase) => {
    const input = document.querySelector(".project-search-phrase input");
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, phrase);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }, compositionPhrase);
  await click(evaluate, "Найти по запросу");
  await until("the explicitly measured atomic percentage", () => evaluate(() =>
    document.querySelector(".search-navigation [role=status]")?.textContent.includes("Найдено анализов: 1.")));
  const chips = await evaluate(() => [...document.querySelectorAll(".project-search-chips[aria-label='Условия поиска'] button")]
    .map((button) => button.textContent.trim()));
  assert.deepEqual(chips, ["Анализ или образец: Composition", `Условие по составу: ${measuredCondition}`]);
  const measurementEvidence = await evaluate(() => ({
    value: document.querySelector(".project-search-table .search-composition-values")?.textContent.trim(),
    source: document.querySelector(".search-navigation section[aria-label='Совпавшие измерения'] dd")?.textContent.trim(),
  }));
  assert.deepEqual(measurementEvidence, { value: "Cl = 2 at.%", source: "2 at.% · ячейка E2" });
  await evaluate(() => document.querySelector(".search-navigation details.search-marking summary").click());
  await click(evaluate, "Выбрать весь результат · 1");
  await until("one result marked with selection unchanged", () => evaluate(() =>
    document.querySelector(".search-navigation [role=status]")?.textContent.includes("Отмечено: 1. В отборе: 0")));
  const marked = await evaluate(() => [...document.querySelectorAll(".project-search-table input:checked")]
    .map((input) => input.getAttribute("aria-label")));
  assert.deepEqual(marked, ["Отметить Composition"]);
  await evaluate(() => document.querySelector(".search-navigation details.search-marking[open] summary").click());
  await screenshot("AT-04-26-measured-composition-filter");

  await click(evaluate, "Анализ или образец: Composition");
  await click(evaluate, `Условие по составу: ${measuredCondition}`);
  await until("removing both chips restores both results", () => evaluate(() =>
    document.querySelector(".search-navigation [role=status]")?.textContent.includes("Найдено анализов: 2. Отмечено: 0. В отборе: 0")));

  for (const condition of ["Cl > 1 мас.%", "F < 1 мас.%"]) {
    await searchComposition(condition);
    await until(`no results for ${condition}`, () => evaluate((condition) =>
      document.querySelector(".search-navigation [role=status]")?.textContent.includes("Найдено анализов: 0.")
      && [...document.querySelectorAll(".project-search-chips button")]
        .some((button) => button.textContent.trim() === `Условие по составу: ${condition}`), condition));
  }
  await searchComposition("Cl > 1");
  await until("the missing unit is reported", () => evaluate(() =>
    document.querySelector(".search-navigation [role=alert]")?.textContent.includes("Укажите компонент, знак сравнения, число и единицу")
    && !document.querySelector(".search-navigation [role=status]")));
  await screenshot("AT-04-composition-unit-required");
  return { compositionCard: states,
    compositionSearch: { phrase: compositionPhrase, filters: compositionFilters, chips, measurementEvidence,
      marked, analysisIds: compositionSearchIds } };
}, { projectPath: compositionProject.project_database_path });
assert.deepEqual(serviceRequest("project.analyses.list", compositionProject).analyses, compositionBefore);
assert.equal(await readFile(compositionSource, "utf8"), originalComposition);

await writeFile(join(evidence, "acceptance.json"), JSON.stringify({
  scenarios: ["AT-01", "AT-01 (open an existing project)", "AT-02 (two sheets, ambiguous Fe, censoring, blank and duplicates)",
    "AT-02 (composition summary)", "AT-03", "AT-04/26 (search phrase and measured composition)", "AT-06", "AT-07", "AT-09",
    "AT-12 (independent groups and publication)", "AT-17 (zoom, pan and reset)",
    "AT-20 (linked axis sources and layout)", "AT-27 (SVG text outlines)",
    "AT-31 (formula after a confirmed measurement correction)", "AT-32",
    "AT-33 (restore plot and selection)", "AT-37 (domain and visibility actions)", "Native whole-rock reference XY/REE, export and mineral search pins"],
  selected: chosenLabels.map((label, index) => ({ label, analysisId: expectedIds[index] })),
  firstExcel, installedRocks, installedReferenceClipboard, installedWholeRockReference, installedTour, workPlanTask, workGroup: before, nativeProject, plotSpecification: layout, plotZoom, journal, editDraft,
  calculatedLayout, groupedLayout, formulaRunId: formulaRun.id, editedAxisEvidence, olivineEvidence,
  outlinedSvgSha256: outlineReceipt.sha256,
  checkpoint: { id: checkpoint.id, layoutId: calculatedLayout.id, selectionIds: snapshot.selection_analysis_ids },
  workbookImport: { measurements: importMeasurements, sourceSha256: sha256(importedBytes) },
  comparison: { run: comparisonRun, publicationFingerprint: comparisonExport.fingerprint, sourceSha256: sha256(comparisonCsv) },
  compositionCard: { states: compositionCard, sourceSha256: sha256(originalComposition) },
  compositionSearch,
  sourceSha256: sha256(finalSource),
}, null, 2));
console.log("Native project, workbook import, selection, plots, restart, AT-17 zoom, AT-31 recalculation, AT-32 edit and AT-37 journal checks passed.");

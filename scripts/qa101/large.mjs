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
const evidence = resolve(process.argv[2]);
const workspace = evidence;
const database = join(evidence, "AT-02.sqlite");
const source = join(evidence, "synthetic-10000-4sheets.xlsx");
const upgradeStatePath = null;
const original = await readFile(resolve("build/import-multisheet/fixtures/synthetic-10000-4sheets.xlsx"));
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
    const button = [...document.querySelectorAll("button")].find((button) => !button.disabled
      && (button.textContent.trim() === label || button.getAttribute("aria-label") === label));
    if (!button) return false;
    button.click();
    return true;
  }, label));
}


const before = sha256(await readFile(database));
const results = await withWindow(async (evaluate, screenshot) => {
  await until("project opened", () => evaluate(() => document.body?.innerText.includes("анализов: 10000")), 90000);
  await click(evaluate,"Анализы");
  const visible = (count) => until("both populated plot previews", () => evaluate(count => {
    const table = document.querySelector(".analyses-data-table");
    const expression = "Точек: " + count + " из " + count;
    if (!table || document.body.innerText.split(expression).length !== 3) return null;
    const scroll = document.querySelector(".analyses-table-scroll");
    const loadMore = document.querySelector(".analyses-load-more");
    const previews = [...document.querySelectorAll(".plot-panel")];
    return { points: count, renderedRows: table.querySelectorAll("tbody tr").length,
      width: innerWidth, height: innerHeight, docWidth: document.documentElement.scrollWidth,
      previewCount: previews.length, scrollHeight: scroll.clientHeight, loadMoreBottom:loadMore?.getBoundingClientRect().bottom };
  }, count), 90000);
  const first = await visible(500);
  assert.ok(first.docWidth <= first.width);
  await screenshot("AT-03-large-project-500");
  assert.ok(first.renderedRows < first.points && first.loadMoreBottom <= first.height, JSON.stringify(first));
  const horizontal = await evaluate(() => {
    const pane = document.querySelector(".analyses-table-scroll");
    const checkbox = pane.querySelector("tbody input");
    const preview = document.querySelector(".plot-panel");
    const checkboxBefore = checkbox.getBoundingClientRect().left;
    const previewBefore = preview.getBoundingClientRect().left;
    pane.scrollLeft = 10000;
    return {
      delta: pane.scrollLeft,
      checkboxOffset: checkbox.getBoundingClientRect().left - checkboxBefore,
      previewOffset: preview.getBoundingClientRect().left - previewBefore,
    };
  });
  assert.ok(horizontal.delta > 0);
  assert.equal(horizontal.checkboxOffset, 0);
  assert.equal(horizontal.previewOffset, 0);
  await screenshot("AT-03-horizontal-scroll");
  await evaluate(() => { document.querySelector(".analyses-table-scroll").scrollLeft = 0; });
  const firstLabel = await evaluate(() => document.querySelector(".analyses-data-table tbody input").ariaLabel);
  const pageTop = await evaluate(() => {
    document.querySelector(".analyses-table-scroll").scrollTop = 1680;
    return window.scrollY;
  });
  const scrolled = await until("virtual rows change inside the table", () => evaluate(firstLabel => {
    const label = document.querySelector(".analyses-data-table tbody input")?.ariaLabel;
    return label && label !== firstLabel ? {label, pageTop:window.scrollY} : null;
  }, firstLabel));
  assert.equal(scrolled.pageTop, pageTop);
  await evaluate(() => {
    const scroll = document.querySelector(".analyses-table-scroll");
    const visibleRow = [...scroll.querySelectorAll("tbody input")].find(input => {
      const box = input.getBoundingClientRect();
      const table = scroll.getBoundingClientRect();
      return box.top >= table.top + 77 && box.bottom <= table.bottom;
    });
    visibleRow.click();
  });
  const selectedBefore = await until("one point selected in each preview", () => evaluate(() => {
    const selected = [...document.querySelectorAll('.plot-panel .plot-point[aria-pressed="true"]')];
    return selected.length === 2 ? selected.map(point=>point.dataset.analysisId) : null;
  }));
  assert.equal(selectedBefore[0], selectedBefore[1]);
  const pagination = await evaluate(() => {
    const button = document.querySelector(".analyses-load-more");
    const {x,y,width,height} = button.getBoundingClientRect();
    return {visible:button.contains(document.elementFromPoint(x+width/2,y+height/2)), bottom:y+height};
  });
  await screenshot("AT-03-large-project-selection");
  assert.ok(pagination.visible, JSON.stringify(pagination));
  await click(evaluate,"Загрузить ещё анализы");
  const next = await visible(1000);
  assert.ok(next.docWidth <= next.width);
  assert.ok(next.renderedRows < next.points && next.loadMoreBottom <= next.height, JSON.stringify(next));
  await screenshot("AT-03-large-project-1000");
  const selectedAfter = await until("selection survives pagination", () => evaluate(() => {
    const selected = [...document.querySelectorAll('.plot-panel .plot-point[aria-pressed="true"]')];
    return selected.length === 2 ? selected.map(point=>point.dataset.analysisId) : null;
  }));
  assert.deepEqual(selectedAfter, selectedBefore);
  const sourceActions = await evaluate(() => {
    const retract = document.querySelector(".analysis-retract-link");
    const note = document.querySelector(".analyses-source-note");
    retract.closest(".analyses-sources").scrollTop = 10000;
    const box = retract.getBoundingClientRect();
    return {
      noOverlap: note.getBoundingClientRect().bottom <= box.top,
      clickable: retract.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2)),
    };
  });
  assert.deepEqual(sourceActions, {noOverlap:true, clickable:true});
  await screenshot("AT-03-source-actions");
  const allPages = [];
  if (process.env.PETROLAB_QA_ALL_PAGES === "1") {
    for (let count = 1500; count <= 10000; count += 500) {
      const started = Date.now();
      await until("pagination enabled", () => evaluate(() => {
        const button = document.querySelector(".analyses-load-more");
        return button && !button.disabled;
      }));
      await click(evaluate,"Загрузить ещё анализы");
      const page = await visible(count);
      assert.ok(page.renderedRows < 100 && page.docWidth <= page.width, JSON.stringify(page));
      const dialogFreeSelection = await evaluate(() =>
        [...document.querySelectorAll('.plot-panel .plot-point[aria-pressed="true"]')].map(point=>point.dataset.analysisId)
      );
      assert.deepEqual(dialogFreeSelection, selectedBefore);
      allPages.push({...page, elapsedMs: Date.now() - started});
      console.log(count, allPages.at(-1).elapsedMs);
    }
    assert.equal(await evaluate(() => document.querySelector(".analyses-load-more") === null), true);
    await screenshot("AT-03-large-project-10000");
  }
  return {first,next,scrolled,horizontal,pagination,selectedAfter,sourceActions,allPages};
});
assert.equal(sha256(await readFile(database)),before);
assert.deepEqual(await readFile(source),original);
await writeFile(join(evidence,"native-large-project.json"),JSON.stringify({
  candidate: process.env.PETROLAB_QA_DEV ? {build:"native development"} : JSON.parse(await readFile(resolve(process.env.PETROLAB_QA_BUILD_INFO),"utf8")),
  results, projectSha256:before, sourceSha256:sha256(original)
},null,2)+"\n");

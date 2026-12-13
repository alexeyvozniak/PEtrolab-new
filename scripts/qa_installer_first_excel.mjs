// AT-01/02/03: the first launch must create its own database before Excel is
// picked. No service-created project or import draft may prime this path.
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

export async function checkFirstExcel({ workspace, withWindow, serviceRequest, until, click }) {
  // Never run the default-path test against a developer's personal profile.
  assert.equal(process.platform, "win32");
  assert.equal(process.env.GITHUB_ACTIONS, "true");
  assert.equal(process.env.RUNNER_ENVIRONMENT, "github-hosted");
  assert.ok(process.env.RUNNER_TEMP && !process.env.PETROLAB_PROJECT_DATABASE);
  const candidates = [process.env.APPDATA, process.env.LOCALAPPDATA]
    .map(root => join(root, "org.petrolab.desktop", "petrolab-v2.sqlite"));
  assert.deepEqual(candidates.filter(existsSync), [], "Unexpected existing default project");

  const book = join(workspace, "first launch.xlsx");
  const incompatible = join(workspace, "legacy-11.sqlite");
  execFileSync("python", ["-X", "utf8", "-c", `
from openpyxl import Workbook
import sqlite3, sys
w = Workbook()
s = w.active
s.title = 'Startup'
s.append(['Analysis', 'SiO2 [wt.%]', 'F [wt.%]'])
s.append(['Launch1', 41.25, 0])
s.append(['Launch2', 42.75, '<DL'])
w.save(sys.argv[1])
w.close()
db = sqlite3.connect(sys.argv[2])
db.execute('CREATE TABLE schema_migration (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)')
db.executemany('INSERT INTO schema_migration VALUES (?,?)', [(n,'old') for n in range(1,12)])
db.execute('CREATE TABLE mineral_decision (id TEXT)')
db.commit()
db.close()
`, book, incompatible], { windowsHide: true });
  const original = await readFile(book);
  const legacyBytes = await readFile(incompatible);
  const helper = fileURLToPath(new URL("./qa_native_import.ps1", import.meta.url));

  const expectRows = evaluate => until("first XLSX records in Analyses", () => evaluate(() =>
    ["Launch1", "Launch2"].every(id => document.querySelector('tbody input[aria-label="Выбрать ' + id + '"]'))));
  const { projectPath, projectId } = await withWindow(async (evaluate, screenshot, _command, parentPid) => {
    await until("first launch: empty, validated Overview", () => evaluate(() =>
      document.querySelector(".overview-empty-actions .primary-button:enabled") &&
      Boolean(document.querySelector(".overview-work-plan")) && !document.querySelector('[role="alert"],.global-message.error')));
    const found = candidates.filter(existsSync);
    assert.equal(found.length, 1, "The installed app must create exactly one default project");
    const projectPath = found[0];
    const initial = serviceRequest("project.overview", { project_database_path: projectPath, existing_only: true });
    assert.ok(initial.project_id);
    assert.deepEqual(initial.recent_imports, []);
    await screenshot("AT-01-first-launch-empty");

    // Let WebView return from CDP before the synchronous native Open dialog.
    await evaluate(() => {
      const button = document.querySelector(".overview-empty-actions .primary-button:enabled");
      setTimeout(() => button.click(), 0);
    });
    let diagnostic = "";
    try {
      await until("native Open dialog accepts a fresh Excel source", () => {
        const picked = spawnSync("powershell.exe", ["-NoProfile", "-NonInteractive", "-File", helper,
          "-Action", "File", "-ProcessId", String(parentPid), "-Value", book],
        { windowsHide: true, encoding: "utf8", timeout: 8000 });
        diagnostic = picked.error?.message || picked.stderr;
        return picked.status === 0;
      });
    } catch (error) {
      throw new Error(error.message + "; " + diagnostic);
    }
    await click(evaluate, "Предпросмотр результата");
    await until("source name, two records, measured zero and censored F in preview", () => evaluate(() => {
      const dialog = document.querySelector(".import-result-dialog");
      return ["first launch.xlsx", "Launch1", "Launch2", "41.25", "42.75", "<DL"]
        .every(value => dialog?.textContent.includes(value))
        && dialog.querySelector("tbody tr")?.textContent.includes("=0 wt.%");
    }));
    await screenshot("AT-02-first-launch-xlsx-preview");
    await click(evaluate, "Закрыть предпросмотр");
    await until("commit first workbook", () => evaluate(() => {
      const button = document.querySelector(".import-footer-actions .primary-button:enabled");
      if (!button || !["Импортировать таблицу","Сохранить импорт в проект"].includes(button.textContent.trim())) return false;
      button.click();
      return true;
    }));
    await expectRows(evaluate);
    return { projectPath, projectId: initial.project_id };
  }, { projectPath: null });

  const project = { project_database_path: projectPath };
  const rows = serviceRequest("project.analyses.list", project).analyses;
  assert.equal(rows.length, 2);
  const ids = rows.map(row => row.analysis_id).sort();
  assert.equal(new Set(ids).size, 2);
  assert.deepEqual(rows.map(row => {
    const f = row.measurement_list.find(m => m.field === "F");
    return [row.identity.Analysis, row.sheet_name, f.raw_token, f.numeric_value, f.source_cell, f.unit];
  }).sort(), [["Launch1","Startup","0",0,"C2","wt.%"], ["Launch2","Startup","<DL",null,"C3","wt.%"]]);
  await withWindow(async (evaluate, screenshot) => {
    await click(evaluate, "Анализы");
    await expectRows(evaluate);
    await screenshot("AT-02-first-launch-reopened");
  }, { projectPath: null });
  assert.equal(serviceRequest("project.overview", { ...project, existing_only: true }).project_id, projectId);
  assert.deepEqual(serviceRequest("project.analyses.list", project).analyses.map(row => row.analysis_id).sort(), ids);
  assert.equal(serviceRequest("import.workspace.restore", project).workspace, null);
  assert.deepEqual(await readFile(book), original);

  // The negative fixture is a separate disposable DB, never the default database.
  await withWindow(async (evaluate, screenshot) => {
    await until("migration 11 rejects import but allows project recovery", () => evaluate(() =>
      document.querySelector('.overview-navigation [role="alert"]')?.textContent.includes("(11)")
      && document.querySelector('[data-tour-screen="Импорт"]')?.disabled
      && [...document.querySelectorAll(".top-actions button")].some(b => b.disabled && b.textContent.includes("Добавить данные"))
      && [...document.querySelectorAll(".overview-navigation button")].some(b => !b.disabled && b.textContent.includes("Открыть существующий проект"))));
    await screenshot("AT-01-incompatible-11");
  }, { projectPath: incompatible });
  assert.deepEqual(await readFile(incompatible), legacyBytes);
  return { projectId, ids, picker: true, projectOverride: false, legacy11Unchanged: true,
    sourceSha256: createHash("sha256").update(original).digest("hex") };
}

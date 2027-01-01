import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { createFilter, normalizePath } from "vite";
import viteConfig from "../vite.config.mjs";

test("Windows watcher excludes native artifacts but retains source changes", () => {
  const ignored = createFilter(viteConfig.server.watch.ignored, undefined, { resolve: false });
  for (const path of [
    "src-tauri/target/debug/petrolab-desktop.exe",
    "src-tauri/target/debug/deps/example.dll",
    "src-tauri/binaries/petrolab-service.exe",
    "src-tauri/binaries/example.dll",
  ]) {
    assert.equal(ignored(normalizePath(`C:\\project\\desktop\\${path.replaceAll("/", "\\")}`)), true, path);
  }
  for (const path of ["src/App.jsx", "src-tauri/src/lib.rs"]) {
    assert.equal(ignored(normalizePath(`C:/project/desktop/${path}`)), false, path);
  }
});

const root = new URL("..", import.meta.url);
const read = (path) => readFile(new URL(path, root), "utf8");

test("Tauri shell owns one local Python service rather than a localhost API", async () => {
  const shell = await read("src-tauri/src/lib.rs");
  assert.match(shell, /python.*-m.*petrolab\.ndjson_service/s);
  assert.match(shell, /struct PythonService/);
  assert.match(shell, /async fn petrolab_command/);
  assert.match(shell, /petrolab-service\.exe/);
  assert.match(shell, /Arc<Mutex<PythonService>>/);
  assert.doesNotMatch(shell, /TcpListener|reqwest|localhost API/);
});

test("blocking scientific and file I/O stays off the Tauri UI thread", async () => {
  const shell = await read("src-tauri/src/lib.rs");
  assert.match(shell, /spawn_blocking/);
  assert.match(shell, /async fn stage_import_file/);
  assert.match(shell, /async fn clear_import_staging/);
  assert.match(shell, /read_until\(b'\\n'/);
  assert.match(shell, /PYTHONUTF8/);
  assert.match(shell, /PYTHONIOENCODING/);
});

test("clipboard snapshot uses an explicit paste event and new immutable staging file", async () => {
  const shell = await read("src-tauri/src/lib.rs");
  const api = await read("src/desktopApi.js");
  const paste = await read("src/ClipboardPasteDialog.jsx");
  assert.match(shell, /async fn stage_clipboard_import/);
  assert.match(shell, /stage_clipboard_import,\s+clear_import_staging/);
  assert.match(shell, /create_new\(true\)\.open\(&staged\)/);
  assert.match(shell, /file\.write_all\(text\.as_bytes\(\)\)/);
  assert.match(api, /desktopInvoke\("stage_clipboard_import", \{ text \}\)/);
  assert.match(paste, /event\.clipboardData\?\.getData\("text\/plain"\)/);
  assert.doesNotMatch(paste, /navigator\.clipboard|readText\(/);
});

test("desktop stages selected files locally before the scientific service reads them", async () => {
  const shell = await read("src-tauri/src/lib.rs");
  const api = await read("src/desktopApi.js");
  const app = await read("src/App.jsx");
  const workspace = await read("src/ImportWorkspace.jsx");
  assert.match(shell, /import-staging/);
  assert.match(shell, /fs::copy\(&source, &staged\)/);
  assert.match(shell, /fn pick_import_file/);
  assert.match(shell, /\["xls", "xlsx", "csv", "tsv"\]/);
  assert.match(shell, /async fn stage_import_file/);
  assert.match(api, /stage_import_file/);
  assert.match(api, /clear_import_staging/);
  assert.match(app, /stageImportFile\(selectedPath\)/);
  assert.match(app, /selected\.local_path/);
  assert.match(workspace, /Отменить/);
});

test("adding import is transactional and keeps the existing queue on failure", async () => {
  const app = await read("src/App.jsx");
  assert.match(app, /newlyStaged && !accepted/);
  assert.match(app, /addWorkspaceSources/);
  const chooseFile = app.match(/const chooseFile = async \(\) => \{[\s\S]*?\n  \};/)?.[0] ?? "";
  assert.doesNotMatch(chooseFile, /catch[\s\S]*resetImportState\(\)/);
  assert.match(app, /Копирую файл в рабочую область PetroLab/);
  assert.match(app, /3\/4 · Распознаю таблицу и проверяю план импорта/);
});

test("Clean Table fast path is classified by Python and skips raw review by default", async () => {
  const api = await read("src/desktopApi.js");
  const app = await read("src/App.jsx");
  const workspace = await read("src/ImportWorkspace.jsx");
  assert.match(api, /import\.clean_table\.classify/);
  assert.match(app, /createImportWorkspace/);
  assert.match(app, /active\.classification\.mode !== "clean_table_fast"/);
  assert.match(workspace, /Таблица готова к импорту/);
  assert.match(workspace, /Импортировать таблицу/);
  assert.match(workspace, /Открыть подробную проверку/);
  assert.match(workspace, /требует внимания/);
  assert.match(workspace, /Clean Table v/);
});

test("approved import workspace keeps source list, physical table, issue inspector and fixed commit bar together", async () => {
  const app = await read("src/App.jsx");
  const workspace = await read("src/ImportWorkspace.jsx");
  const review = await read("src/ImportBlockReview.jsx");
  const styles = await read("src/importWorkspace.css");
  assert.match(app, /<ImportWorkspace/);
  assert.match(workspace, /Файл и листы/);
  assert.match(workspace, /Вопросы · \{issueGroups\.length\} типов/);
  assert.match(workspace, /Исходный файл не изменится/);
  assert.match(workspace, /activeBlockId/);
  assert.match(workspace, /focusedIssue=\{mineralFocus \|\| selectedIssue\}/);
  assert.match(workspace, /ImportMappingEditor/);
  assert.match(review, /Исходная таблица/);
  assert.match(review, /Таблица не отображается/);
  assert.match(styles, /grid-template-columns: 210px minmax\(520px, 1fr\) 330px/);
  assert.match(styles, /import-workspace-footer/);
});

test("raw block review precedes field mapping and supports transposed orientation", async () => {
  const api = await read("src/desktopApi.js");
  const app = await read("src/App.jsx");
  const workspace = await read("src/ImportWorkspace.jsx");
  const review = await read("src/ImportBlockReview.jsx");
  assert.match(api, /import\.preview\.window/);
  assert.match(api, /import\.recipe\.revise_sections/);
  assert.match(app, /previewWorkspaceWindow/);
  assert.match(app, /kind: "sections", decisions/);
  assert.match(workspace, /ImportBlockReview/);
  assert.match(app, /blockDraftDirty/);
  assert.match(workspace, /activeBlockId/);
  assert.match(workspace, /ImportMappingEditor/);
  assert.match(workspace, /анализы по столбцам/);
  assert.match(workspace, /исходная таблица всегда должна быть видна в центре/);
  assert.match(review, /По столбцам \(инвертировано\)/);
  assert.match(review, /STRUCTURE_DEBOUNCE_MS/);
  assert.match(review, /Изменения структуры применяются автоматически/);
  assert.doesNotMatch(review, />\s*Применить структуру/);
  assert.match(review, /Единица из источника/);
  assert.match(review, /raw-preview-table/);
  assert.match(review, /placeholder="до конца"/);
  assert.match(review, /invalidState/);
});

test("mapping review exposes physical fields including blank headers", async () => {
  const editor = await read("src/ImportMappingEditor.jsx");
  assert.match(editor, /Здесь показаны все физические поля выбранного блока/);
  assert.match(editor, /Без заголовка/);
  assert.match(editor, /columnLetters/);
  assert.match(editor, /колонка \$\{index \+ 1\}/);
  assert.match(editor, /Не импортировать/);
});

test("mapping edits are applied once in bulk per logical block", async () => {
  const api = await read("src/desktopApi.js");
  const app = await read("src/App.jsx");
  const editor = await read("src/ImportMappingEditor.jsx");
  assert.match(api, /import\.recipe\.revise_mappings/);
  assert.match(app, /applyWorkspaceDecision/);
  assert.match(app, /mappingDraftDirty/);
  assert.match(app, /kind: "mappings", decisions/);
  assert.match(editor, /Применить сопоставление/);
  assert.match(editor, /Назначить полям без единицы/);
  assert.match(editor, /block_id/);
  assert.match(editor, /source_axis/);
  assert.match(editor, /source_index/);
  assert.match(editor, /at\.%/);
  assert.match(editor, /UNIT_REQUIRES_REVIEW/);
  assert.match(editor, /Mineral/);
  assert.match(editor, /Generation/);
  assert.match(editor, /measurement_set/);
  assert.match(editor, /method/);
  assert.match(editor, /Метод/);
  assert.match(editor, /Набор/);
  assert.match(editor, /Не импортировать нераспознанные поля/);
  assert.doesNotMatch(editor, />Применить<\/button>/);
});

test("raw review groups repetitive issues and gets server-issued bulk unit scopes", async () => {
  const api = await read("src/desktopApi.js");
  const app = await read("src/App.jsx");
  const workspace = await read("src/ImportWorkspace.jsx");
  assert.match(api, /import\.recipe\.bulk_scopes/);
  assert.match(api, /import\.recipe\.apply_bulk_unit/);
  assert.match(api, /import\.recipe\.bulk_ignore_scopes/);
  assert.match(api, /import\.recipe\.apply_bulk_ignore/);
  assert.match(app, /active.bulk_unit_scopes/);
  assert.match(app, /kind: "unit", bulk_scope_id/);
  assert.match(app, /kind: "ignore", bulk_scope_id/);
  assert.match(workspace, /Групповые решения/);
  assert.match(workspace, /REPEATABLE_ISSUE_CODES/);
  assert.match(workspace, /groupIssues/);
  assert.match(workspace, /Одинаковая физическая структура не доказывает единицу/);
  assert.match(workspace, /Полный состав/);
  assert.match(workspace, /scope\.targets\.map/);
  assert.match(workspace, /Не импортировать все нераспознанные поля/);
});

test("analyses view exposes source metadata, method context and truthful physical origin", async () => {
  const app = await read("src/App.jsx");
  const workspace = await read("src/AnalysesWorkspace.jsx");
  assert.match(app, /<AnalysesWorkspace/);
  assert.match(workspace, /metadataFields/);
  assert.match(workspace, /source_metadata/);
  assert.match(workspace, /Исходные сведения/);
  assert.match(workspace, /Все измерения/);
  assert.match(workspace, /measurement\.method/);
  assert.match(workspace, /measurement\.measurement_set/);
  assert.match(workspace, /originLabel/);
  assert.match(workspace, /source_orientation === "columns_are_analyses"/);
  assert.match(workspace, /source_column_number/);
  assert.match(workspace, /В файле/);
  assert.match(workspace, /Выбранные строки закреплены сверху/);
  assert.match(workspace, /Поиск работает по всем полям/);
});

test("analyses view exposes mineral identification status and evidence", async () => {
  const workspace = await read("src/AnalysesWorkspace.jsx");
  const styles = await read("src/analysesWorkspace.css");
  assert.match(workspace, /Идентификация минерала/);
  assert.match(workspace, /Статус идентификации минерала/);
  assert.match(workspace, /Кандидаты/);
  assert.match(workspace, /ruleset_version/);
  assert.match(workspace, /mineralStatusFilter/);
  assert.match(styles, /analysis-mineral-review/);
});

test("duplicate candidates require explicit keep-all review before save", async () => {
  const api = await read("src/desktopApi.js");
  const app = await read("src/App.jsx");
  const workspace = await read("src/ImportWorkspace.jsx");
  const review = await read("src/ImportDuplicateReview.jsx");
  assert.match(api, /import\.recipe\.review_duplicates/);
  assert.match(app, /kind: "duplicates"/);
  assert.match(app, /duplicateReviewRequired/);
  assert.match(app, /!duplicateReviewRequired/);
  assert.match(workspace, /ImportDuplicateReview/);
  assert.match(review, /ничего не объединяет автоматически/);
  assert.match(review, /Проверено: оставить все записи/);
});

test("save stays blocked while automatic structure validation or mapping drafts are pending", async () => {
  const app = await read("src/App.jsx");
  const workspace = await read("src/ImportWorkspace.jsx");
  assert.match(app, /!blockDraftDirty/);
  assert.match(app, /!mappingDraftDirty/);
  assert.match(workspace, /Импортировать после проверки/);
  assert.match(workspace, /blockDraftDirty/);
  assert.match(workspace, /mappingDraftDirty/);
});

test("mistaken saved import can be retracted without deleting audit history", async () => {
  const api = await read("src/desktopApi.js");
  const app = await read("src/App.jsx");
  assert.match(api, /project\.last_import\.retract/);
  assert.match(app, /Отменить последний импорт/);
  assert.match(app, /история импорта сохранится/);
  assert.match(app, /retractLastImport/);
});

test("frontend sends the versioned envelope through the one Tauri command", async () => {
  const api = await read("src/desktopApi.js");
  assert.match(api, /protocol_version: PROTOCOL_VERSION/);
  assert.match(api, /request_id: crypto\.randomUUID\(\)/);
  assert.match(api, /desktopInvoke\("petrolab_command", \{ envelope \}\)/);
  assert.match(api, /window\.__TAURI_INTERNALS__/);
  assert.match(api, /isPetrolabDesktop/);
  assert.match(api, /preview предназначен только для проверки интерфейса/);
  assert.match(api, /media\.inspect_sources/);
  assert.match(api, /project\.mineral_identification\.list/);
  assert.match(api, /media\.import\.plan/);
  assert.match(api, /media\.import\.apply/);
  assert.match(api, /analytical_point\.create/);
});

test("Windows release gate installs and launches the packaged application", async () => {
  const workflow = await read("../.github/workflows/windows-test-build.yml");
  const smoke = await read("../scripts/smoke_windows_installer.ps1");
  const nativeSmoke = await read("../scripts/qa_installer_ui.mjs");
  const uiSmoke = await read("tests/import-ui.e2e.test.jsx");
  assert.match(workflow, /Install and launch packaged Windows app/);
  assert.match(workflow, /smoke_windows_installer\.ps1 -UiEvidence/);
  assert.match(workflow, /petrolab-at14\/acceptance\.json/);
  assert.match(smoke, /qa_installer_ui\.mjs"\) \$appExecutable\.FullName \$UiEvidence/);
  assert.match(workflow, /smoke_windows_installer\.ps1/);
  assert.match(workflow, /upgrade:\s+name: Verify upgrade with the clean-tested MSI\s+needs: build/);
  assert.match(workflow, /smoke_windows_installer\.ps1 -BundleRoot .* -BaselineMsi/);
  assert.match(workflow, /The downloaded MSI differs from the clean-tested installer/);
  assert.match(workflow, /verified-msi:\s+name: Collect verified Windows MSI\s+needs: \[build, upgrade\]/);
  assert.match(workflow, /SHA256SUMS\.txt/);
  assert.match(smoke, /qa_installer_project\.py"\) verify/);
  assert.match(workflow, /-HistoricalSource historical-source/);
  assert.match(smoke, /qa_installer_project\.py"\) historical/);
  assert.match(workflow, /-LaunchEvidence .*petrolab-upgrade-launch/);
  assert.match(workflow, /Upload upgrade launch evidence\r?\n\s+if: always\(\)/);
  assert.match(smoke, /qa_installer_ui\.mjs"\) \$appExecutable\.FullName \$LaunchEvidence \$upgradeState/);
  assert.match(nativeSmoke, /\{ projectPath: null \}/);
  assert.match(nativeSmoke, /AT-14-upgrade-saved-plots/);
  assert.match(nativeSmoke, /installedTour = await checkInstalledTour\(evaluate, screenshot, parentPid\)/);
  assert.ok(workflow.includes('$env:PR_HEAD -eq "codex/rocks-on-current-main-20261213"'));
  assert.ok(workflow.includes('AT-rocks-native.json'));
  assert.match(nativeSmoke, /await checkFirstExcel\(/);
  assert.match(nativeSmoke, /await checkInstalledRocks\(/);
  assert.match(workflow, /historical_upgrade:/);
  assert.match(workflow, /GITHUB_EVENT_NAME -eq "push" -and \$env:GITHUB_REF -eq "refs\/heads\/main"/);
  assert.match(workflow, /\$historical = \[version\]\$current -gt \[version\]\$previous/);
  assert.ok(workflow.includes('git log -1 --format="%(trailers:key=PetroLab-Historical-Upgrade,valueonly)" HEAD'));
  assert.match(workflow, /if \(\$requested -contains "true"\) \{ \$historical = \$true \}/);
  assert.match(workflow, /baseline: .*fromJSON\(needs\.build\.outputs\.upgrade_baselines\)/);
  assert.match(workflow, /UPGRADE_BASELINES: .*needs\.build\.outputs\.upgrade_baselines/);
  assert.match(workflow, /upgrade_baselines = ConvertFrom-Json -InputObject \$env:UPGRADE_BASELINES -NoEnumerate/);
  assert.match(workflow, /Rebuild historical 0\.1\.6 MSI from its source/);
  assert.match(smoke, /\$HistoricalBaseline\) \{ "seed-historical" \}/);
  assert.match(nativeSmoke, /AT-13-installed-historical-upgrade/);
  assert.match(smoke, /RedirectStandardError.*app-stderr\.txt/);
  assert.match(smoke, /Uninstall removed persistent project data/);
  assert.match(workflow, /npm run test:ui/);
  assert.match(smoke, /msiexec\.exe/);
  assert.match(smoke, /MainWindowHandle/);
  assert.match(smoke, /petrolab-service/);
  assert.match(smoke, /petrolab-v2\.sqlite/);
  assert.match(smoke, /Installed PetroLab smoke test passed/);
  assert.match(uiSmoke, /user clicks through Clean Table import/);
  assert.match(uiSmoke, /complex import always shows the source table/);
  assert.match(uiSmoke, /Выбрать файл/);
  assert.match(uiSmoke, /Импортировать таблицу/);
  assert.match(uiSmoke, /UI-1/);
  assert.match(uiSmoke, /Windows UI smoke/);
  assert.match(uiSmoke, /commitImportWorkspace/);
});

test("Windows release steps stop after a failed tool command", async () => {
  const workflow = await read("../.github/workflows/windows-test-build.yml");
  const steps = workflow.split(/^      - name: /m);
  for (const name of ["Choose upgrade baselines", "Enable Rust stable", "Validate Python contracts and import core", "Build Windows scientific service",
    "Build and test frontend", "Prepare baseline build dependencies", "Build baseline MSI for upgrade rehearsal"]) {
    const step = steps.find((item) => item.startsWith(`${name}\n`) || item.startsWith(`${name}\r\n`));
    assert.match(step, /run: \|\r?\n\s*\$PSNativeCommandUseErrorActionPreference = \$true/, name);
  }
});

test("Tauri config fits the startup window to the work area and keeps version alignment", async () => {
  const config = JSON.parse(await read("src-tauri/tauri.conf.json"));
  const cargo = await read("src-tauri/Cargo.toml");
  const lock = await read("src-tauri/Cargo.lock");
  assert.match(config.version, /^\d+\.\d+\.\d+$/);
  assert.equal(cargo.match(/^\[package\]\r?\n[^\[]*?^version = "([^"]+)"/m)?.[1], config.version);
  assert.equal(lock.match(/^name = "petrolab-desktop"\r?\nversion = "([^"]+)"/m)?.[1], config.version);
  assert.equal(config.app.windows[0].width, 1440);
  assert.equal(config.app.windows[0].height, 1024);
  assert.equal(config.app.windows[0].minWidth, 1180);
  assert.equal(config.app.windows[0].minHeight, 620);
  assert.equal(config.app.windows[0].center, true);
  assert.deepEqual(config.app.windows[0].preventOverflow, { width: 24, height: 24 });
  assert.deepEqual(config.bundle.resources, ["binaries/petrolab-service.exe"]);
  assert.deepEqual(config.bundle.icon, ["icons/icon.ico"]);
  assert.match(config.build.beforeBuildCommand, /generate_tauri_icon\.py/);
});

test("compact import reserves space for physical rows and accessible range actions", async () => {
  const styles = await read("src/importBlockReview.css");
  const workspace = await read("src/importWorkspace.css");
  const app = await read("src/App.jsx");
  assert.match(styles, /\.raw-preview-wrap\s*\{[^}]*min-height: 180px/s);
  assert.match(styles, /\.semantic-tool-panel\s*\{[^}]*min-height: 64px/s);
  assert.match(styles, /@media \(max-height: 850px\)/);
  assert.match(workspace, /\.import-bulk-scope > div\s*\{[^}]*flex-wrap: wrap/s);
  assert.match(app, /section\.sheet_name, Math\.max\(1, section\.header_row\), 12/);
});

test("reference library ZIP or folder picker is native and guarded by the same scientific service", async()=>{
  const shell=await read("src-tauri/src/lib.rs"),api=await read("src/desktopApi.js");
  assert.match(shell,/async fn pick_reference_bundle\(folder: bool\)/);
  assert.match(shell,/pick_reference_bundle,[\s\S]*pick_media_export_path/);
  assert.match(shell,/add_filter\("ZIP справочников", &\["zip"\]\)/);
  assert.match(api,/reference\.install_bundle.*preview_sha256/s);
});


test("isolated CI native reference/clipboard harness uses hosted-runner guard, actual picker and paste, not clipboard mock", async()=>{
 const harness=await readFile(new URL("../../scripts/qa_installer_reference_clipboard.mjs",import.meta.url),"utf8");
 const native=await readFile(new URL("../../scripts/qa_native_import.ps1",import.meta.url),"utf8");
 assert.match(harness,/RUNNER_ENVIRONMENT.*github-hosted/);assert.match(harness,/captured\.trusted,true/);assert.match(harness,/CLIPBOARD_LITERAL_FORMULA/);
 assert.match(native,/PasteFixture[\s\S]*GITHUB_ACTIONS[\s\S]*GetForegroundWindow[\s\S]*Automation\]::Compare[\s\S]*Clipboard\]::SetText[\s\S]*PasteToForeground/);
 assert.match(native,/SendInput\(4,inputs,[\s\S]*sent!=4/);
 assert.match(native,/GetAncestor\(WindowFromPoint\(pt\),2\)!=expected[\s\S]*SendInput\(2,inputs/);
 assert.match(harness,/nativeAction\("PasteFocus"\)[\s\S]*window\.__qaPointer && document\.hasFocus\(\)[\s\S]*nativeAction\("PasteFixture"\)/);
 const host=await readFile(new URL("../../scripts/qa_installer_ui.mjs",import.meta.url),"utf8");
 assert.match(host,/nativeViewport = false/);
 assert.match(host,/if \(!nativeViewport\) await command\("Emulation.setDeviceMetricsOverride"/);
 const callbacks=harness.split("await withWindow(");
 assert.equal(callbacks.length,3);
 assert.match(callbacks[1],/nativePaste\(evaluate,_command,pid,pastePath\)[\s\S]*nativePaste\(evaluate,_command,pid,badPath\)[\s\S]*assert.deepEqual\(committedSnapshot\(\),baseline\)[\s\S]*nativeViewport:true/);
 assert.doesNotMatch(callbacks[2],/nativePaste\(/);
 assert.match(callbacks[2],/verifyBlocked\(evaluate,restored,literalText\),blockedIdentity[\s\S]*assert.deepEqual\(committedSnapshot\(\),baseline\)/);
 assert.doesNotMatch(harness,/new ClipboardEvent|navigator\.clipboard\.read/);
});

test("installed native acceptance mandates synthetic whole-rock comparison, native Save As and domain-pinned mineral search", async () => {
  const workflow = await read("../.github/workflows/windows-test-build.yml");
  const host = await read("../scripts/qa_installer_ui.mjs");
  const harness = await read("../scripts/qa_installer_whole_rock_reference.mjs");
  const fixture = await read("../scripts/qa_native_whole_rock_reference_fixture.py");
  assert.match(host, /const installedWholeRockReference=await checkInstalledWholeRockReference\(/);
  assert.match(host, /installedReferenceClipboard, installedWholeRockReference, installedTour/);
  assert.ok(workflow.includes("AT-rock-reference-native*.json"));
  assert.match(harness, /assert.equal\(process.platform,"win32"\)/);
  assert.match(harness, /qa_native_whole_rock_reference_fixture\.py/);
  assert.match(harness, /qa_native_import\.ps1/);
  assert.match(harness, /"-Action","File","-ProcessId",String\(pid\),"-Value",target/);
  assert.match(harness, /await withWindow\(\(evaluate,screenshot,_command,pid\)=>runReferenceComparisons/);
  assert.match(harness, /reference\.install_bundle[\s\S]*preview_sha256/);
  assert.match(harness, /assert.deepEqual\(projection.datasets,\[bulkPin\]\)/);
  assert.match(harness, /assert.deepEqual\(ordinary.filters,\{domain:"mineral",observation_kind:"measured"\}\)/);
  assert.match(harness, /Native comparison changed project DB/);
  assert.match(fixture, /Synthetic acceptance data; not a publication/);
  assert.doesNotMatch(fixture, /requests\.|urllib\.|urlopen\(/);
});

// Real packaged Windows app: native ZIP picker and a trusted OS paste event.
// This is an isolated CI fixture (no Microsoft Excel installation is assumed).
import assert from "node:assert/strict";
import {execFileSync,spawnSync} from "node:child_process";
import {createHash} from "node:crypto";
import {mkdir,readFile,writeFile} from "node:fs/promises";
import {join,resolve,relative} from "node:path";
import {fileURLToPath} from "node:url";
const checksum=bytes=>createHash("sha256").update(bytes).digest("hex");
export async function checkInstalledReferenceClipboard({workspace,withWindow,serviceRequest,until,click}) {
  assert.equal(process.platform,"win32");assert.equal(process.env.GITHUB_ACTIONS,"true");assert.equal(process.env.RUNNER_ENVIRONMENT,"github-hosted");assert.ok(process.env.RUNNER_TEMP);
  const root=join(workspace,"native-reference-and-clipboard");await mkdir(root);assert(!relative(resolve(process.env.RUNNER_TEMP),resolve(root)).startsWith(".."));
  const projectPath=join(root,"clipboard-native.sqlite"),library=join(root,"installed-reference-library");
  const fixture=JSON.parse(execFileSync("python",["-X","utf8",fileURLToPath(new URL("./qa_native_reference_fixture.py",import.meta.url)),root],{encoding:"utf8",windowsHide:true}));
  const helper=fileURLToPath(new URL("./qa_native_import.ps1",import.meta.url));
  const pastePath=join(root,"displayed-excel-fixture.tsv");
  const displayed="Analysis\tSiO2 (wt.%)\tF (wt.%)\r\nClip-A\t40,25\t<0,1\r\nClip-B\t0\t\r\n";
  const formula="Analysis\tSiO2 (wt.%)\tF (wt.%)\r\nBlocked\t=1+2\t4\r\n";
  await writeFile(pastePath,displayed,"utf8");const badPath=join(root,"formula-fixture.tsv");await writeFile(badPath,formula,"utf8");
  const previous=process.env.PETROLAB_REFERENCE_LIBRARY_DIR;process.env.PETROLAB_REFERENCE_LIBRARY_DIR=library;
  const global=(command,payload={})=>serviceRequest(command,{project_database_path:undefined,...payload});const local=(command,payload={})=>serviceRequest(command,{project_database_path:projectPath,...payload});
  const nativePaste = async (evaluate, command, pid, file) => {
    await command("Page.bringToFront");
    await evaluate(()=>{const box=document.querySelector('.clipboard-import-dialog[open] textarea');
      if(!box)throw new Error("Missing clipboard dialog"); box.focus();
      window.__qaPaste=null;window.__qaKeys=[];window.__qaPointer=false;
      box.addEventListener("pointerdown",event=>{window.__qaPointer=event.isTrusted&&event.pointerType==="mouse";},{capture:true});
      box.addEventListener("keydown",event=>{if(["Control","v","V"].includes(event.key))window.__qaKeys.push({key:event.key,ctrl:event.ctrlKey,trusted:event.isTrusted});},{capture:true});
      box.addEventListener("paste",event=>{window.__qaPaste={trusted:event.isTrusted,text:event.clipboardData.getData('text/plain')};},{once:true,capture:true});
    });
    let last="no attempt";
    try {
      const nativeAction=action=>{
        const p=spawnSync("powershell.exe",["-NoProfile","-NonInteractive","-STA","-File",helper,"-Action",action,"-ProcessId",String(pid),"-Name","Скопированный диапазон Excel","-Value",file],{windowsHide:true,encoding:"utf8",timeout:8000});
        last=p.status===0?action+" accepted by OS":String(p.error?.message||p.stderr).trim().slice(0,600);
        return p.status===0;
      };
      await until("physical pointer reaches the foreground WebView textarea",async()=>{
        if(!nativeAction("PasteFocus"))return false;
        return evaluate(()=>window.__qaPointer && document.hasFocus() && document.activeElement?.matches(".clipboard-import-dialog textarea"));
      });
      await until("foreground Windows Ctrl+V",()=>nativeAction("PasteFixture"));
      const result=await until("trusted native paste event",()=>evaluate(()=>window.__qaPaste));
      assert.equal(result.trusted,true);return result;
    } catch(error) {
      const state=await evaluate(()=>({documentFocused:document.hasFocus(),textareaFocused:document.activeElement?.matches(".clipboard-import-dialog textarea"),trustedPointer:window.__qaPointer,keys:window.__qaKeys}));
      await writeFile(join(workspace,"..","clipboard-input-blocked.json"), JSON.stringify({status:"UNVERIFIED",reason:"native input acceptance failed",...state}));
      throw new Error(error.message+"; "+last+"; "+JSON.stringify(state));
    }
  };
  const committedSnapshot=()=>({
    rows:local("project.analyses.list").analyses,
    batches:local("project.overview").recent_imports,
  });
  const blockedDraft=()=>{
    const draft=local("import.workspace.restore").workspace;
    return draft?.session.readiness.blocking_reason_codes.includes("CLIPBOARD_LITERAL_FORMULA") ? draft : false;
  };
  const verifyBlocked=async(evaluate,draft,rawText)=>{
    assert.equal(draft.session.readiness.ready_to_commit,false);
    assert.equal(draft.session.sources.length,1);
    const source=draft.session.sources[0];
    assert.equal(source.source_kind,"clipboard_tsv");
    assert.ok(source.staged_path.endsWith(".cliptsv"));
    const bytes=await readFile(source.staged_path);
    assert.deepEqual(bytes,Buffer.from(rawText,"utf8"));
    assert.equal(source.sha256,checksum(bytes));
    await until("literal formula cannot be committed in the UI",()=>evaluate(()=>
      document.querySelector('.import-workspace-footer button[data-tour-target="review"]')?.disabled===true));
    return {workspaceId:draft.session.workspace_id,sourceId:source.source_id,sha256:source.sha256};
  };
  let sourceSha256,baseline,literalText,blockedIdentity;
  try {
    assert.equal(global("reference.list").datasets.length,0,"QA library must be private and empty");
    // Tauri deliberately refuses a nonexistent explicit project path. Provision this
    // isolated empty project via the packaged service before opening its WebView.
    const empty = local("project.overview");
    assert.ok(empty.project_id);
    assert.deepEqual(empty.recent_imports, []);
    assert.equal(local("project.overview", {existing_only:true}).project_id, empty.project_id);
    await withWindow(async(evaluate,screenshot,_command,pid)=>{
      await until("isolated empty project opens with import enabled",()=>evaluate(()=>
        Boolean(document.querySelector(".overview-empty-actions .primary-button:enabled"))));
      await click(evaluate,"Минералы");
      await evaluate(()=>{const button=[...document.querySelectorAll('button')].find(b=>!b.disabled&&b.textContent.trim()==="Подключить ZIP-библиотеку");if(!button)throw new Error("ZIP picker is unavailable");setTimeout(()=>button.click(),0);});
      await until("native ZIP dialog selects synthetic fixture",()=>{const p=spawnSync("powershell.exe",["-NoProfile","-NonInteractive","-STA","-File",helper,"-Action","File","-ProcessId",String(pid),"-Value",fixture.zip],{windowsHide:true,encoding:"utf8",timeout:8000});return p.status===0;});
      await until("actual ZIP preview",()=>evaluate(()=>document.querySelector('[aria-label="Предпросмотр библиотеки"]')?.textContent.includes("Проверено наборов: 1 · записей 1")));
      assert.equal(global("reference.list").datasets.length,0,"Preview may not install data");await screenshot("AT-reference-native-preview");await click(evaluate,"Установить · 1");
      await until("actual catalog coverage",()=>evaluate(()=>document.querySelector('[aria-label="Покрытие библиотеки"]')?.textContent.includes("1Записей")));
      const datasets=global("reference.list").datasets;assert.equal(datasets.length,1);assert.equal(datasets[0].dataset_id,"native-acceptance-synthetic");await screenshot("AT-reference-native-installed");
      await click(evaluate,"Обзор");await click(evaluate,"Вставить таблицу из Excel");
      await until("native clipboard dialog",()=>evaluate(()=>!!document.querySelector('.clipboard-import-dialog[open] textarea')));
      assert(await evaluate(()=>document.querySelector('.clipboard-import-dialog .primary-button').disabled));
      assert.equal(local("project.analyses.list").total,0);
      // Observe only our synthetic, explicit paste event; do not mock clipboardData or
      // use clipboard-reading permissions. The event records Windows/WebView behavior.
      const captured=await nativePaste(evaluate,_command,pid,pastePath);assert.equal(captured.trusted,true);assert.equal(captured.text.replace(/\r\n/g,"\n"),displayed.replace(/\r\n/g,"\n"));
      await click(evaluate,"Добавить к проверке");await until("explicit review gate",()=>evaluate(()=>[...document.querySelectorAll('button')].some(b=>!b.disabled&&b.textContent.includes("Подтверждаю: выбранные поля — исходные измерения"))));
      assert.equal(local("project.analyses.list").total,0);const draft=local("import.workspace.restore").workspace;assert.equal(draft.session.sources[0].source_kind,"clipboard_tsv");assert.equal(draft.session.readiness.ready_to_commit,false);
      const staged=draft.session.sources[0].staged_path;assert.ok(staged.endsWith(".cliptsv"));const stagedBytes=await readFile(staged);assert.deepEqual(stagedBytes,Buffer.from(captured.text,"utf8"));sourceSha256=checksum(stagedBytes);assert.equal(draft.session.sources[0].sha256,sourceSha256);await screenshot("AT-clipboard-native-review");
      await click(evaluate,"Подтверждаю: выбранные поля — исходные измерения, не формулы");await click(evaluate,"Сохранить импорт в проект");await until("clipboard committed using packaged service",()=>evaluate(()=>["Clip-A","Clip-B"].every(id=>document.querySelector(`tbody input[aria-label="Выбрать ${id}"]`))));
      assert.equal(local("import.workspace.restore").workspace,null);
      baseline=committedSnapshot();
      assert.equal(baseline.batches.length,1);assert.equal(baseline.batches[0].analysis_count,2);
      assert.equal(baseline.rows.length,2);
      const first=baseline.rows.find(r=>r.identity.Analysis==="Clip-A"),second=baseline.rows.find(r=>r.identity.Analysis==="Clip-B");
      assert.equal(first.measurements.SiO2.raw_token,"40,25");assert.equal(first.measurements.F.raw_token,"<0,1");
      assert.equal(second.measurements.SiO2.numeric_value,0);assert.equal(second.measurements.F.value_status,"missing");
      assert.equal(checksum(await readFile(fixture.zip)),fixture.sha256);

      // Both OS pastes use the very same foreground native window. A fresh event
      // observer, trusted physical click and guarded Ctrl+V are required each time.
      await click(evaluate,"Импорт");await click(evaluate,"Вставить таблицу из Excel");
      await until("second explicit paste dialog",()=>evaluate(()=>!!document.querySelector('.clipboard-import-dialog[open] textarea')));
      const literal=await nativePaste(evaluate,_command,pid,badPath);
      assert.equal(literal.trusted,true);literalText=literal.text;
      assert.equal(literalText.replace(/\r\n/g,"\n"),formula.replace(/\r\n/g,"\n"));
      await click(evaluate,"Добавить к проверке");
      const blocked=await until("literal formula blocked in persisted review",blockedDraft);
      blockedIdentity=await verifyBlocked(evaluate,blocked,literalText);
      assert.deepEqual(committedSnapshot(),baseline);await screenshot("AT-clipboard-native-literal-blocked");
    },{projectPath,nativeViewport:true});

    // A genuinely new installed-app process/profile reopens the same database.
    // No OS interaction is outsourced to this background/restarted window.
    await withWindow(async(evaluate,screenshot)=>{
      await until("restored clipboard review is visible",()=>evaluate(()=>
        document.querySelector(".import-workspace") && document.body.textContent.includes("Черновик импорта восстановлен.")));
      const restored=await until("blocked clipboard draft survives restart",blockedDraft);
      assert.deepEqual(await verifyBlocked(evaluate,restored,literalText),blockedIdentity);
      assert.deepEqual(committedSnapshot(),baseline);
      await screenshot("AT-clipboard-native-literal-reopened");
      await click(evaluate,"Анализы");await until("clipboard data reopens",()=>evaluate(()=>["Clip-A","Clip-B"].every(id=>document.querySelector(`tbody input[aria-label="Выбрать ${id}"]`))));await screenshot("AT-clipboard-native-reopened");
    },{projectPath,nativeViewport:true});
    return {nativeZipPicker:true,syntheticZipSha256:fixture.sha256,realTrustedWindowsPaste:true,sourceSha256,reviewRequired:true,literalFormulaBlocked:true,literalSourceSha256:blockedIdentity.sha256,restarted:true,actualMicrosoftExcel:false};
  } finally {if(previous===undefined)delete process.env.PETROLAB_REFERENCE_LIBRARY_DIR;else process.env.PETROLAB_REFERENCE_LIBRARY_DIR=previous;}
}

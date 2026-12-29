import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { openProjectWindow, pickArchivePath, pickMediaFolder } from "./desktopApi";
import "./projectArchive.css";

const levels = {
  project: "Проект · база и история",
  project_sources: "Проект и источники · с таблицами",
  full: "Полный проект · с таблицами и изображениями",
};
const statuses = { ready: "Готов", unavailable: "Недоступен", changed: "Изменён" };
const bytes = value => value.toLocaleString("ru") + " байт";

export function ProjectArchive({ name, command, disabled }) {
  const [open, setOpen] = useState(false);
  return <>
    <button type="button" className="outline-button archive-trigger" data-tour-target="project-portable" disabled={disabled}
      onClick={() => setOpen(true)}>Перенос проекта</button>
    {open && createPortal(<ArchiveDialog name={name} command={command} close={() => setOpen(false)} />, document.body)}
  </>;
}

function ArchiveDialog({ name, command, close }) {
  const dialog = useRef(null);
  const [saving, setSaving] = useState(true);
  const [level, setLevel] = useState("full");
  const [report, setReport] = useState(null);
  const [archive, setArchive] = useState("");
  const [destination, setDestination] = useState("");
  const [replace, setReplace] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const node = dialog.current;
    if (node.showModal) node.showModal();
    else node.open = true;
    return () => node.close?.();
  }, []);

  function reset() {
    setReport(null);
    setResult(null);
    setArchive("");
    setDestination("");
    setConfirmed(false);
    setReplace(false);
    setError("");
  }
  async function perform(task) {
    setPending(true);
    setError("");
    try { await task(); }
    catch (e) { setError(e.message || String(e)); }
    finally { setPending(false); }
  }
  function inspect() {
    reset();
    perform(async () => {
      if (saving) {
        setReport(await command("check_export", { level }));
      } else {
        const path = await pickArchivePath(false);
        if (!path) return;
        setArchive(path);
        setReport(await command("inspect", { archive_path: path }));
      }
    });
  }
  function chooseFolder(existing) {
    setConfirmed(false);
    setDestination("");
    perform(async () => {
      const folder = await pickMediaFolder();
      if (!folder) return;
      setReplace(existing);
      const separator = folder.includes("\\") ? "\\" : "/";
      setDestination(existing ? folder : folder + (folder.endsWith(separator) ? "" : separator) + "PetroLab-restored");
    });
  }
  function restore() {
    setConfirmed(false);
    perform(async () => setResult(await command("restore_reviewed", {
      archive_path: archive, destination_path: destination, manifest: report.manifest, replace_confirmed: replace,
    })));
  }

  const manifest = result?.manifest || report?.manifest;
  return <dialog ref={dialog} aria-label="Перенос проекта" className="project-archive"
    onKeyDown={e => e.stopPropagation()} onCancel={e => { e.preventDefault(); if (!pending) close(); }}>
    <header><h2>Перенос проекта</h2>
      <button className="outline-button" disabled={pending} onClick={close}>Закрыть</button></header>
    <fieldset disabled={pending}>
      <div className="archive-actions">
        {[true, false].map(mode => <button key={String(mode)} className={saving === mode ? "primary-button" : "outline-button"}
          aria-pressed={saving === mode} onClick={() => {reset(); setSaving(mode);}}>
          {mode ? "Создать архив" : "Открыть архив"}</button>)}
      </div>
      {saving && <><h3>{name}</h3>
        <label>Состав архива<select value={level} onChange={e => {reset(); setLevel(e.target.value);}}>
          {Object.entries(levels).map(([id,title]) => <option value={id} key={id}>{title}</option>)}
        </select></label></>}
      {!result && <button className="outline-button" onClick={inspect}>
        {saving ? "Проверить состав" : "Выбрать файл .petrolab"}</button>}
      {archive && <p>{archive}</p>}
      {saving && report && !result && <>
        <p>Проект {report.project_id} · {bytes(report.known_unpacked_size)}</p>
        <p>База и история включены. Внешних файлов · {report.assets.length}</p>
        <ul>{report.assets.map(asset => <li key={asset.kind + asset.id}>
          {asset.name} · {statuses[asset.status]} {asset.message}</li>)}</ul>
        {report.ready ? <div className="archive-actions">
          <button className="outline-button" onClick={() => perform(async () => setArchive(await pickArchivePath(true) || ""))}>
            Выбрать путь архива</button>
          {archive && <button className="primary-button" onClick={() => perform(async () =>
            setResult(await command("export", { output_path: archive, level })))}>Сохранить архив</button>}
        </div> : <p role="alert">{report.known_unpacked_size > report.size_limit
          ? "Превышен допустимый размер архива." : "Проверьте недоступные и изменённые файлы или выберите другой состав."}</p>}
      </>}
      {result && <h3 role="status">{saving ? "Архив сохранён" : "Проект восстановлен"}</h3>}
      {manifest && <>
        <p>{levels[manifest.level]} · схема {manifest.project_schema_version}</p>
        <p>Проект {manifest.project_id}</p>
        {!saving && <p>Проверены база и SHA-256 файлов · после распаковки {bytes(report.unpacked_size)}</p>}
        <details><summary>Файлы · {manifest.files.length}</summary>
          {manifest.files.map(file => <p key={file.path}>{file.path} · {bytes(file.size)}<small>SHA-256 · {file.sha256}</small></p>)}
        </details>
      </>}
      {!saving && report && !result && <>
        <p>В выбранной папке появится новый каталог PetroLab-restored.</p>
        <div className="archive-actions">
          <button className="outline-button" onClick={() => chooseFolder(false)}>Выбрать папку для копии</button>
          <button className="outline-button" onClick={() => chooseFolder(true)}>Заменить закрытый проект…</button>
        </div>
        {destination && <>
          <p>Каталог назначения · {destination}</p>
          {replace && <label className="archive-confirm"><input type="checkbox" checked={confirmed}
            onChange={e => setConfirmed(e.target.checked)} /> Проект закрыт во всех окнах. Подтверждаю замену всего каталога.
            Прежний каталог сохранится рядом как резервная копия.</label>}
          <button className="primary-button" disabled={replace && !confirmed} onClick={restore}>
            {replace ? "Заменить с резервной копией" : "Восстановить в новый каталог"}</button>
        </>}
      </>}
      {result?.project_database_path && <>
        <p>{result.project_database_path}</p>
        {result.backup_path && <p>Резервная копия · {result.backup_path}</p>}
        <button className="primary-button" onClick={() => perform(() => openProjectWindow(result.project_database_path))}>
          Открыть восстановленный проект</button>
      </>}
    </fieldset>
    {pending && <p role="status">Выполняется операция…</p>}
    {error && <p role="alert">{error}</p>}
  </dialog>;
}

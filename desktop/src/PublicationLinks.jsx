import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

const labels = { authors: "Авторы", year: "Год публикации", title: "Название статьи", journal: "Журнал", doi: "DOI", url: "Ссылка" };
export function citation(item) {
  return [item.authors, item.year, item.title, item.journal, item.doi, item.url].filter(Boolean).join(" · ");
}

export function PublicationLinks({ ids, unlink, journal, command, close, saved }) {
  const dialog = useRef(null);
  const [query, setQuery] = useState("");
  const [papers, setPapers] = useState([]);
  const [draft, setDraft] = useState(null);
  const [report, setReport] = useState(null);
  const [page, setPage] = useState(null);
  const [operation, setOperation] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const actor = "Локальный пользователь";
  const title = journal ? "Журнал связей" : unlink ? "Снять связь" : "Привязать публикацию";

  async function perform(task) {
    setError("");
    setBusy(true);
    try { await task(); }
    catch (e) { setError(e.message || String(e)); }
    finally { setBusy(false); }
  }
  function review(source_id) {
    const input = { analysis_ids: ids, linked: !unlink, ...(source_id ? {source_id} : {description: draft}) };
    setReport(null);
    perform(async () => setReport({ ...await command("publication.links.review", input), input }));
  }
  function search() {
    setReport(null);
    setDraft(null);
    perform(async () => setPapers(await command("publication.sources", { query })));
  }
  function history(before_id) {
    setOperation(null);
    perform(async () => setPage(await command("operation_journal.list", {category: "domain", before_id})));
  }
  useEffect(() => {
    const node = dialog.current;
    if (node.showModal) node.showModal();
    else node.open = true;
    if (journal) {
      history();
      command("publication.sources", {}).then(setPapers).catch(e => setError(e.message));
    } else if (unlink) review(unlink.source_id);
    else search();
    return () => node.close?.();
  }, []);
  const entries = page?.entries.filter(e => ["link_publication","unlink_publication"].includes(e.action)) || [];
  const paper = papers.find(p => p.source_id === operation?.parameters.source_id);

  return createPortal(<dialog className="publication-links" aria-label={title} ref={dialog}
    onKeyDown={e => e.stopPropagation()} onCancel={e => { e.preventDefault(); if (!busy) close(); }}>
    <header><h2>{title}</h2><button className="outline-button" disabled={busy} onClick={close}>Отмена</button></header>
    <fieldset disabled={busy}>
      {ids && <b>Отмечено анализов · {ids.length}</b>}
      {journal && <>
        {!busy && !entries.length && <p>На этой странице нет операций с публикациями.</p>}
        {entries.map(entry => <button key={entry.id} className="outline-button"
          onClick={() => perform(async () => setOperation(await command("operation_journal.open", { operation_id: entry.id })))}>
          {entry.action === "link_publication" ? "Привязка" : "Снятие связи"} · {entry.scope_count} · {new Date(entry.created_at).toLocaleString("ru")}
          {entry.state === "undone" && " · отменено"}</button>)}
        {page?.next_before_id && <button className="outline-button" onClick={() => history(page.next_before_id)}>Старые записи</button>}
        {operation && <>
          <b>{paper ? citation(paper) : operation.parameters.source_id}</b>
          <p>{operation.actor} · {operation.id}</p>
          <details><summary>Анализы · {operation.scope.length}</summary>
            {operation.scope.map(m => <p key={m.entity_id}>{m.entity_id}</p>)}</details>
          {operation.reversible && operation.state === "applied" && <button className="primary-button"
            onClick={() => perform(async () => {
              await command("operation_journal.undo", {operation_id: operation.id, actor});
              saved();
            })}>Отменить операцию</button>}
        </>}
      </>}
      {!journal && !unlink && <>
        <form onSubmit={e => {e.preventDefault(); search();}}>
          <label>DOI, название или авторы<input value={query} onChange={e => {setQuery(e.target.value); setReport(null);}} /></label>
          <button className="outline-button">Найти публикацию</button>
          <button className="outline-button" type="button" onClick={() => {setDraft({}); setReport(null); setError("");}}>Новая запись</button>
        </form>
        {draft ? <form onSubmit={e => {e.preventDefault(); review();}}>
          <p>Достаточно описания, DOI или ссылки.</p>
          {Object.entries(labels).map(([field,label]) => <label key={field}>{label}
            <input maxLength={field === "year" ? 4 : 2000} value={draft[field] || ""}
              onChange={e => {setReport(null); setDraft({...draft,[field]:e.target.value});}} /></label>)}
          <button className="outline-button">Проверить привязку</button>
        </form> : <div className="paper-list">
          {papers.map(item => <button key={item.source_id} className="outline-button"
            onClick={() => review(item.source_id)}>{citation(item)}</button>)}
          {!busy && !papers.length && <p>Записей не найдено. Можно создать новую.</p>}
        </div>}
      </>}
      {report && <>
        {report.conflict && <p role="alert">У этого DOI уже есть другое описание. Введено · {citation(report.conflict)}</p>}
        <b>{report.source_id ? "Сохранённая публикация" : "Новая публикация"} · {citation(report.description)}</b>
        {report.conflict ? <button className="outline-button" onClick={() => {
          setDraft(null); review(report.source_id);
        }}>Выбрать существующую запись</button> : <>
          <p>{unlink ? "Будет снято связей" : "Новых связей"} · {report.change_count}
            {!unlink && <> · Уже связано · {ids.length - report.change_count}</>}</p>
          <details open><summary>Состав набора · {ids.length}</summary>
            {report.members.map(row => <p key={row.analysis_id}>{[row.identity,row.sample,row.source_name].filter(Boolean).join(" · ")}
              <small>{row.analysis_id}</small></p>)}</details>
          {report.change_count > 0 && <button className="primary-button" onClick={() => perform(async () => {
            setReport(null);
            await command("publication.links.apply", {...report.input, fingerprint:report.fingerprint, actor});
            saved();
          })}>{unlink ? "Подтвердить снятие" : "Привязать"}</button>}
        </>}
      </>}
    </fieldset>
    {busy && <p role="status">Проверяю…</p>}
    {error && <p role="alert">{error}</p>}
  </dialog>, document.body);
}

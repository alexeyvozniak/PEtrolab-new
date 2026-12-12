import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

const statuses = { compatible: "Рецепт совместим", review_required: "Требуется повторная проверка",
  incompatible: "Рецепт несовместим" };
const iron = { not_present: "В рецепте нет железа", separate_fe2_fe3: "Раздельно Fe²⁺ и Fe³⁺",
  preserve_reported_form_for_review: "Сохранить указанную форму железа для проверки" };
const changes = { source_file_sha256: "Привязка к проверенной копии новой книги",
  schema_version: "Переход к текущей схеме", "global_decisions.duplicate_review": "Проверить дубликаты" };
const issues = { RECIPE_SCHEMA_INCOMPATIBLE: "Различаются формат или структура листов.",
  RECIPE_SOURCE_BOUND_DECISIONS: "Решения относятся только к исходной книге.",
  DUPLICATE_REVIEW_REQUIRED: "Проверить дубликаты", SOURCE_FINGERPRINT_MISMATCH: "Исходная книга изменилась." };

export function RecipeReuse({ disabled, ...props }) {
  const [open, setOpen] = useState(false);
  return <>
    <button className="outline-button recipe-trigger" type="button" disabled={disabled}
      onClick={() => setOpen(true)}>Сохранённые рецепты</button>
    {open && createPortal(<RecipeDialog {...props} close={() => setOpen(false)} />, document.body)}
  </>;
}

function RecipeDialog({ target, review, apply, close }) {
  const dialog = useRef(null);
  const [list, setList] = useState([]);
  const [pending, setPending] = useState(true);
  const [report, setReport] = useState(null);
  const [error, setError] = useState("");
  const [id, setId] = useState("");
  useEffect(() => {
    const node = dialog.current;
    if (node.showModal) node.showModal();
    else node.open = true;
    review().then(setList).catch(e => setError(e.message)).finally(() => setPending(false));
    return () => node.close?.();
  }, []);
  async function select(value) {
    setId(value);
    setError("");
    setReport(null);
    if (!value) return;
    setPending(true);
    try { setReport(await review(value)); }
    catch (e) { setError(e.message); }
    finally { setPending(false); }
  }
  const migration = report?.migration_report;
  const recipe = report?.recipe;
  const issue = report?.issue;
  return <dialog ref={dialog} className="recipe-reuse" aria-label="Сохранённые рецепты"
    onKeyDown={e => e.stopPropagation()} onCancel={close}>
    <header><h2>Сохранённые рецепты</h2><button className="outline-button" onClick={close}>Отмена</button></header>
    <section>
      <p>Текущая книга · <b>{target}</b></p>
      {list.length > 0 && <label>Исходная книга и ревизия
        <select value={id} disabled={pending} onChange={e => select(e.target.value)}>
          <option value="">Выберите рецепт</option>
          {list.map(item => <option value={item.recipe_revision_id} key={item.recipe_revision_id}>
            {item.display_name} · №{item.revision} · {new Date(item.created_at).toLocaleString("ru")}
          </option>)}
        </select></label>}
      {pending && <p role="status">Проверяю…</p>}
      {!list.length && !pending && !error && <p>Пока нет сохранённых рецептов. Завершите первый импорт в этот проект.</p>}
      {error && <p role="alert">{error}</p>}
      {report && <>
        <h3>{statuses[report.status]}</h3>
        <p>Схема {migration.from_schema_version} → {migration.to_schema_version}</p>
        <small>Смысловой отпечаток · {report.semantic_fingerprint}</small>
        {issue && <p role="alert">{issues[issue.code] || issue.message} {issue.details?.sheets?.join(", ")}
          {issue.details?.blocked_fields?.join(", ")}</p>}
        {recipe && <>
          <p>Fe · {iron[recipe.global_decisions.fe_semantics] || recipe.global_decisions.fe_semantics}</p>
          {recipe.sections.map(section => <details key={section.block_id} open>
            <summary>{section.sheet_name} · строка заголовков {section.header_row}
              {section.enabled === false && " · исключён"}</summary>
            {section.mappings.map((m,i) => <div key={i}>{m.source_header} → {m.canonical_field || m.target_role} {m.unit}</div>)}
          </details>)}
        </>}
        <h4>Изменения при переносе · {migration.changes.length}</h4>
        {migration.changes.map((m,i) => <p key={i}>{changes[m.field] || m.reason}</p>)}
        <p>Отброшено полей · {migration.dropped_fields.length} {migration.dropped_fields.join(", ")}</p>
        {recipe && <p>Рецепт заменит текущее сопоставление в черновике. До импорта можно проверить все решения.</p>}
      </>}
    </section>
    {recipe && <footer><button className="primary-button" onClick={() => {close(); apply(report);}}>
      Применить к черновику</button></footer>}
  </dialog>;
}

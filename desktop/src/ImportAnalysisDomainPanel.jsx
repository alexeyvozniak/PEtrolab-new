import { useEffect, useMemo, useState } from "react";
import "./importAnalysisDomain.css";

const NAMES = { "whole-rock": "Валовая порода", mineral: "Минерал", other: "Другой материал", unknown: "Не определено" };
const PAGE = 15;

function position(row) {
  return row.orientation === "columns_are_analyses" ? `столбец ${row.source_column_number}` : `строка ${row.row_number}`;
}

export function ImportAnalysisDomainPanel({ plan, section, sourceName, revision, disabled, onDecision, onDraftChange }) {
  const block = plan?.block_summaries?.find(item => item.block_id === section?.block_id);
  if (!onDecision || !section || !block?.enabled || !block.domain_scope_fingerprint || !plan.summary?.analysis_domain_counts) return null;
  const stale = (plan.issues || []).some(i => i.code === "STALE_ANALYSIS_DOMAIN_REVIEW" && i.block_id === section.block_id);
  return <Editor key={JSON.stringify([sourceName, section.block_id, block.domain_scope_fingerprint])}
    {...{ plan, section, block, sourceName, revision, disabled, onDecision, onDraftChange, stale }} />;
}

function Editor({ plan, section, block, sourceName, revision, disabled, onDecision, onDraftChange, stale }) {
  const [expanded, setExpanded] = useState(stale);
  const [ids, setIds] = useState(new Set());
  const [page, setPage] = useState(0);
  const [domain, setDomain] = useState("");
  const [author, setAuthor] = useState("");
  const [basis, setBasis] = useState("");
  useEffect(() => { setIds(new Set()); setDomain(""); setBasis(""); }, [revision]);
  useEffect(() => { if (stale) setExpanded(true); }, [stale]);
  const rows = useMemo(() => plan.planned_records.filter(r => r.block_id === block.block_id), [plan.planned_records, block.block_id]);
  const selected = useMemo(() => rows.filter(r => ids.has(r.preview_id)), [rows, ids]);
  const recategorized = selected.filter(r => r.analysis_domain !== "unknown" && r.analysis_domain !== domain).length;
  const counts = plan.summary.analysis_domain_counts;
  const confirmed = Object.entries(counts).reduce((sum, [k,n]) => sum + (k === "unknown" ? 0 : n), 0);
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const shown = rows.slice(page * PAGE, (page + 1) * PAGE);
  const choose = more => setIds(old => new Set([...old,...more.map(r => r.preview_id)]));
  const toggle = id => setIds(old => { const next = new Set(old); if (next.has(id)) next.delete(id); else next.add(id); return next; });
  const dirty = Boolean(ids.size || domain || basis.trim());
  useEffect(() => {
    onDraftChange?.(dirty);
    return () => onDraftChange?.(false);
  }, [dirty, onDraftChange]);
  const clearDraft = () => { setIds(new Set()); setDomain(""); setBasis(""); };
  const canApply = !disabled && Boolean(domain && author.trim() && basis.trim()) &&
    (selected.length > 0 || (stale && !rows.length && domain === "unknown")) && (!stale || selected.length === rows.length);
  const apply = () => {
    if (!canApply) return;
    onDecision({ kind: "analysis_domain", block_id: block.block_id, scope_fingerprint: block.domain_scope_fingerprint,
      preview_ids: selected.map(r => r.preview_id), domain, author: author.trim(), basis: basis.trim() });
  };
  return <section className="import-domain" aria-label="Материал анализов">
    <button className="import-domain-heading" type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
      <span>{expanded ? "▾" : "▸"} Что измерено: порода или минерал?</span>
      <small>В файле подтверждено: {confirmed} · Не определено: {counts.unknown}</small>
    </button>
    {expanded && <div className="import-domain-body">
      <p>Укажи материал по лабораторному протоколу. Метод и название породы сами по себе его не определяют. Можно продолжить импорт без отметки: такие записи не попадут в подборку валовой химии. Для сравнения валовых анализов нужна ещё привязка к конкретной пробе: отметка материала её не создаёт.</p>
      <strong>{sourceName} · {section.sheet_name} · блок {block.block_id}</strong>
      <p>В этом блоке: валовых {block.analysis_domain_counts?.["whole-rock"] ?? 0}, минеральных {block.analysis_domain_counts?.mineral ?? 0}, других {block.analysis_domain_counts?.other ?? 0}, без отметки {block.analysis_domain_counts?.unknown ?? 0}.</p>
      {stale && <p role="alert">Состав блока изменился. Проверь весь блок заново. Если материалы разные, сначала сними подтверждение со всего блока, затем отметь нужные строки отдельно.</p>}
      <fieldset disabled={disabled}>
        <legend>Какие анализы отметить?</legend>
        <div className="import-domain-actions">
          <button type="button" onClick={() => choose(shown)} disabled={!shown.length}>Выбрать страницу ({shown.length})</button>
          <button type="button" onClick={() => choose(rows)} disabled={!rows.length}>Выбрать весь блок ({rows.length})</button>
          <button type="button" onClick={() => setIds(new Set())} disabled={!ids.size}>Снять выделение</button>
        </div>
        <div className="import-domain-table"><table>
          <thead><tr><th>Отметить</th><th>В файле</th><th>Анализ</th><th>Метод</th><th>Сейчас</th></tr></thead>
          <tbody>{shown.map(row => {
            const id = (row.identity || []).filter(Boolean).join(" / ") || row.preview_id;
            return <tr key={row.preview_id}><td><input type="checkbox" checked={ids.has(row.preview_id)} onChange={() => toggle(row.preview_id)}
               aria-label={`Выбрать анализ ${id}, ${position(row)}`} /></td><td>{position(row)}</td>
               <td title={row.preview_id}>{id}
                 <small className="import-domain-sample" title={row.sample_association?.sample_id || undefined}>
                   {row.sample_association?.sample_id
                     ? `Проба: ${row.sample_association.assignment?.sample_name || row.sample_association.sample_id}`
                     : `Проба не привязана${row.sample_association?.reported?.value ? `: ${row.sample_association.reported.value}` : ""}`}
                 </small></td><td>{row.analytical_method?.value || "Не указан"}</td>
               <td>{NAMES[row.analysis_domain] || NAMES.unknown}
                 {row.analysis_domain_review && <details><summary>Основание отметки</summary>
                   {row.analysis_domain_review.author}: {row.analysis_domain_review.basis}
                 </details>}</td></tr>;
          })}</tbody></table></div>
        {pages > 1 && <div className="import-domain-actions">
          <button type="button" onClick={() => setPage(v => v - 1)} disabled={!page}>Предыдущая страница</button>
          <span>Страница {page + 1} из {pages}</span>
          <button type="button" onClick={() => setPage(v => v + 1)} disabled={page + 1 >= pages}>Следующая страница</button>
        </div>}
        <div className="import-domain-fields">
          <label>Измеренный материал<select value={domain} onChange={e => setDomain(e.target.value)}>
            <option value="">Выбери материал</option>
            {Object.entries(NAMES).map(([v,n]) => <option value={v} key={v}>{v === "unknown" ? "Снять подтверждение" : n}</option>)}
          </select></label>
          <label>Кто подтвердил<input value={author} onChange={e => setAuthor(e.target.value)} maxLength={120} /></label>
          <label>Основание<input value={basis} onChange={e => setBasis(e.target.value)} maxLength={2000}
            placeholder="Например, валовая навеска по протоколу №…" /></label>
        </div>
        <p aria-live="polite">Выбрано анализов: {selected.length} из {rows.length}.{recategorized > 0 && domain && ` Изменится прежних подтверждений: ${recategorized}.`}</p>
        <button type="button" className="outline-button" disabled={!canApply} onClick={apply}>
          {domain === "unknown" ? "Снять отметку с выбранных" : "Подтвердить материал выбранных"}
        </button>
        {dirty && <button type="button" onClick={clearDraft}>Отменить неподтверждённый выбор</button>}
      </fieldset>
    </div>}
  </section>;
}

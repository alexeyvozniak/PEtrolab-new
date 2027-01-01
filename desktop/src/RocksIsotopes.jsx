import React, { useEffect, useRef, useState } from "react";
import { invokePetrolab } from "./desktopApi";
import "./rocksIsotopes.css";
import RocksIsotopeAge from "./RocksIsotopeAge";
import RocksIsotopeScatter from "./RocksIsotopeScatter";

const command = "project.rocks.isotopes.preview";
const bases = { measured_ratio: "Измеренное отношение", reported_initial_ratio: "Начальное отношение из источника", reported_epsilon: "ε, сообщённое источником" };
const messages = {
  analysis_not_confirmed_whole_rock: "Для анализа не подтверждён валовый материал",
  unlinked_sample: "Нет подтверждённой связи с образцом", inactive_or_missing_analysis: "Анализ недоступен или импорт отозван",
  no_supported_isotope_series: "Нет поддерживаемых отношений или ε", incompatible_isotope_unit: "Единица не соответствует серии",
  below_detection_limit: "Ниже предела обнаружения", missing: "Пропуск", nonpositive_isotope_ratio: "Изотопное отношение должно быть больше нуля",
  different_time_basis_or_reference_age: "Разный возраст или временная основа", different_reference_for_same_isotope_series: "У одной серии разные референсы",
  different_basis_age_or_reference: "Форма, возраст или референс не совпадают с осью", axis_not_in_analysis: "Этой серии, единицы, метода или набора в анализе нет",
  axis_not_confirmed: "Нет двух подтверждённых осей", basis_age_reference_and_material_unconfirmed: "Не подтверждены форма, возраст, референс и материал",
  exact_source_cell_missing: "Не установлена точная ячейка источника", non_numeric_or_not_representable: "Нет пригодного численного значения",
  not_a_ratio_or_epsilon_token: "Исходная запись не является отношением или ε", measurement_method_not_reported: "Не указан метод измерения",
  same_measurement_or_different_material: "Одна ячейка используется дважды или не совпадает навеска",
  multiple_confirmed_measurements: "На одну ось претендует несколько подтверждённых ячеек",
  cell_or_domain_revision_changed: "Изменилась ячейка или ревизия домена",
  source_or_sample_evidence_missing_or_changed: "Изменилось или отсутствует основание",
  isotope_basis: "Выберите форму значения", isotope_axis_field_unit_basis_mismatch: "Форма не соответствует полю или единице оси",
  reported_age_and_reference_required: "Нужны численный возраст и конкретный референс из источника",
  specific_material_id_required: "Укажите реальную навеску или материал вместо «неизвестно»",
  distinct_isotope_axes_required: "Выберите две разные серии или условия",
  decorated_ratio_not_a_measured_axis: "Отношение с индексом нельзя использовать как измеренное",
  zero_age_epsilon_field_conflicts_with_requested_age: "Возраст не соответствует обозначению ε(0)",
};
function explain(token) { return String(token ?? "").split(",").map(key => messages[key] || key).join("; "); }
const notGiven = "не указано";
const short = id => String(id || "").slice(0, 8);
const source = row => [row.source_name, row.sheet_name, row.source_cell].filter(Boolean).join(" / ");
const axisFrom = (row, review) => ({
  field: row.field, unit: row.unit, method: row.method, measurement_set: row.measurement_set,
  basis: review.basis, age_ma: review.age_ma, reference: review.reference,
});
function emptyForm() { return { basis: "", age: "", reference: "", material: "", author: "", evidence: "" }; }
async function request(invoke, name, payload) {
  const response = await invoke(name, payload);
  if (!response?.result) {
    const err = response?.error;
    throw new Error((err?.details?.parameter && explain(err.details.parameter)) || err?.message || "Сервис не вернул результат.");
  }
  return response.result;
}

function Reasons({ excluded }) {
  if (!excluded?.length) return null;
  return <details className="ri-excluded"><summary>Исключённые анализы: {excluded.length}</summary><ul>
    {excluded.map(row => <li key={row.analysis_id}><code>{row.analysis_id}</code>: {explain(row.reason)}
      {Object.entries(row.axis_issues || {}).filter(([,issue]) => issue).map(([axis,issue]) => <span key={axis}> · {axis.toUpperCase()}: {explain(issue)}</span>)}
    </li>)}
  </ul></details>;
}

function Details({ row }) {
  return <dl className="ri-info">
    <dt>Анализ / образец</dt><dd><code>{row.analysis_id}</code> / <code>{row.sample_id}</code></dd>
    <dt>Измерение</dt><dd><code>{row.measurement_id}</code></dd>
    <dt>Файл, лист, ячейка</dt><dd>{source(row)} · блок {row.block_id || notGiven}</dd>
    <dt>Исходная колонка</dt><dd>{row.source_header ?? notGiven}</dd>
    <dt>Исходная запись</dt><dd>{row.raw_token ?? "пустая ячейка"} [{row.unit}]</dd>
    <dt>Метод / аналитический набор</dt><dd>{row.method || notGiven} / {row.measurement_set || notGiven}</dd>
    <dt>Домен анализа</dt><dd>Валовая порода, ревизия {row.domain_revision}</dd>
    <dt>Файл / запись ячейки</dt><dd><code>{row.source_id}</code> / <code>{row.source_cell_provenance_id || notGiven}</code></dd>
    <dt>SHA-256 файла</dt><dd><code>{row.source_fingerprint_sha256}</code></dd>
    <dt>Точность и коррекция</dt><dd>В этом представлении отдельные значения 2σ и констант не переданы. Сверьте источник.</dd>
  </dl>;
}

function IsotopePanel({ projectDatabasePath, analysisIds, cohortLabels, sampleLabels, invoke }) {
  const [catalog, setCatalog] = useState(null), [error,setError] = useState("");
  const [active,setActive] = useState(""), [form,setForm] = useState(emptyForm);
  const [dirty,setDirty] = useState(false);
  const [reviews,setReviews] = useState({}), [axisIds,setAxes] = useState({x:"",y:""});
  const [notes,setNotes] = useState({}), [notesBusy,setNotesBusy] = useState(false);
  const [result,setResult] = useState(null), [busy,setBusy] = useState(false), [feedback,setFeedback] = useState("");
  const generation=useRef(0), noteGeneration=useRef(0), editor=useRef(null);
  const groupOf = id => ['A','B'].includes(cohortLabels?.[id]) ? cohortLabels[id] : null;
  const showGroups = analysisIds.some(id=>groupOf(id));
  const payload = {project_database_path:projectDatabasePath,analysis_ids:analysisIds};
  useEffect(() => {
    let mounted=true;
    if (projectDatabasePath && analysisIds.length) request(invoke,command,{...payload, include_evidence_options:true})
      .then(data => {if(mounted) setCatalog(data);}).catch(e => {if(mounted) setError(e.message);});
    return () => {mounted=false; generation.current++; noteGeneration.current++;};
  }, [invoke, projectDatabasePath, analysisIds]); // parent wrapper remounts for a different exact selection
  const cells=catalog?.cells ?? [], row=cells.find(c => c.measurement_id===active);
  const options = row ? [
    ...(catalog.metadata_evidence_options || []).filter(m => m.analysis_id===row.analysis_id).map(m => ({
      kind:"metadata",id:m.id,expected_text:m.expected_text,label:`${m.field}, ${m.source_cell}`
    })),
    ...(notes[row.sample_id] || []).map(n => ({kind:"sample_note",id:n.note_id,expected_text:n.body,label:`Заметка: ${n.author}`}))
  ] : [];
  function invalidate() { generation.current++; setResult(null); setBusy(false); setError(""); setFeedback(""); }
  function select(cell) {
    noteGeneration.current++; setNotesBusy(false); setError(""); setFeedback("");
    setDirty(false); setActive(cell.measurement_id); const r=reviews[cell.measurement_id];
    setForm(r ? {basis:r.basis,age:r.age_ma==null?"":String(r.age_ma),reference:r.reference??"",material:r.material_id,
      author:r.author,evidence:`${r.evidence.kind}:${r.evidence.id}`} : emptyForm());
    requestAnimationFrame(() => editor.current?.focus());
  }
  function put(k,v) { invalidate(); setDirty(true); setForm(f=>({...f,[k]:v})); }
  async function loadNotes() {
    const token=++noteGeneration.current; setNotesBusy(true); setError("");
    try { const r=await request(invoke,command,{project_database_path:projectDatabasePath,analysis_ids:[row.analysis_id],include_sample_notes:true});
      if(token===noteGeneration.current) {setNotes(n=>({...n,[row.sample_id]:r.sample_notes || []})); if(!r.sample_notes?.length)setFeedback("В паспорте этого образца нет заметок.");}
    } catch(e) {if(token===noteGeneration.current)setError(e.message);}
    finally {if(token===noteGeneration.current)setNotesBusy(false);}
  }
  function save(slot) {
    invalidate();
    const evidence=options.find(o => `${o.kind}:${o.id}`===form.evidence);
    const aged = form.basis!=="measured_ratio";
    if(!row || !form.basis || !form.material.trim() || !form.author.trim() || !evidence ||
       (aged && (!form.age.trim() || !Number.isFinite(Number(form.age.replace(",","."))) || !form.reference.trim()))) {
      setError("Укажите форму, навеску, автора и основание. Для начального отношения или ε нужны также возраст и референс."); return;
    }
    const proof={measurement_id:active,cell_fingerprint:row.cell_fingerprint,basis:form.basis,
      age_ma:aged?Number(form.age.replace(",",".")):null,reference:aged?form.reference.trim():null,
      material_id:form.material.trim(),author:form.author.trim(),evidence:{kind:evidence.kind,id:evidence.id,expected_text:evidence.expected_text}};
    setDirty(false); setReviews(r=>({...r,[active]:proof})); if(slot) setAxes(a=>({...a,[slot]:active}));
    setFeedback(`Ячейка ${row.source_cell} добавлена в текущую проверку${slot ? ' для оси '+slot.toUpperCase() : ''}. В проект ничего не записано.`);
  }
  function forget() {
    invalidate(); setDirty(false); setReviews(r=>{const n={...r}; delete n[active];return n;});
    setAxes(a=>({x:a.x===active?"":a.x,y:a.y===active?"":a.y})); setForm(emptyForm());
  }
  async function compare() {
    invalidate(); const token=generation.current; setBusy(true);
    try {
      const axes=Object.fromEntries(["x","y"].map(slot=>{const id=axisIds[slot];return [slot,axisFrom(cells.find(c=>c.measurement_id===id),reviews[id])];}));
      const r=await request(invoke,command,{...payload,axes,confirmations:Object.values(reviews)});
      if(token===generation.current)setResult(r);
    } catch(e) {if(token===generation.current)setError(e.message);}
    finally {if(token===generation.current)setBusy(false);}
  }

  return <section className="rocks-isotopes" aria-label="Изотопия пород">
    <h3>Изотопия</h3><p>В сравнении используются только числа из исходных ячеек. Укажите, какие отношения измерены, а какие приведены к возрасту. Для отдельного расчёта есть калькулятор.</p>
    <RocksIsotopeAge invoke={invoke}/>
    {!projectDatabasePath || !analysisIds.length ? <p>Выберите конкретные анализы пород в рабочей таблице.</p> :
      !catalog && !error ? <p role="status">Загружаю исходные измерения…</p> : null}
    {error && <p role="alert" className="ri-error">{error}</p>}
    {catalog && <>
      {!cells.length ? <p>В выбранных анализах нет доступных изотопных ячеек. Причины указаны ниже.</p> :
      <><h4>Исходные значения</h4><div className="ri-scroll" tabIndex={0} aria-label="Исходные изотопные ячейки">
        <table><thead><tr>{showGroups && <th>Выборка</th>}<th>Источник / ячейка</th><th>Анализ</th><th>Показатель</th><th>Как в источнике</th><th>Форма по отметке автора</th></tr></thead>
          <tbody>{cells.map(c=><tr key={c.measurement_id} data-active={active===c.measurement_id}>
            {showGroups && <td>{groupOf(c.analysis_id) || "Не указана"}</td>}
            <td><button type="button" onClick={()=>select(c)} aria-label={`Открыть ${c.field}: ${source(c)}, анализ ${c.analysis_id}`}>{source(c)}</button></td>
            <td><code title={c.analysis_id}>{short(c.analysis_id)}</code></td><td>{c.field}</td>
            <td>{c.raw_token ?? "пусто"} [{c.unit}]{c.reason && <small>{explain(c.reason)}</small>}</td>
            <td>{bases[reviews[c.measurement_id]?.basis] || "Не подтверждена"}</td></tr>)}</tbody></table>
      </div></>}
      <Reasons excluded={catalog.excluded}/>
      {row && <section className="ri-card" ref={editor} tabIndex={-1} aria-label="Проверка ячейки">
        <h4>{row.field} · {source(row)}{groupOf(row.analysis_id) && ` · выборка ${groupOf(row.analysis_id)}`}</h4><details><summary>Паспорт исходного измерения</summary><Details row={row}/></details>
        {row.reason ? <p>Не используется для пары: {explain(row.reason)}.</p> : <>
          <div className="ri-grid"><label>Форма значения<select value={form.basis} onChange={e=>put("basis",e.target.value)}>
            <option value="">Не выбрана</option>{Object.entries(bases).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
          <label>Навеска или материал<input value={form.material} onChange={e=>put("material",e.target.value)}/></label>
          {form.basis && form.basis!=="measured_ratio" && <>
            <label>Возраст из источника, млн лет<input inputMode="decimal" value={form.age} onChange={e=>put("age",e.target.value)}/></label>
            <label>Референс или методика из источника<input value={form.reference} onChange={e=>put("reference",e.target.value)}/></label></>}
          <label>Кто сверил<input value={form.author} onChange={e=>put("author",e.target.value)}/></label>
          <label>Основание из проекта<select value={form.evidence} onChange={e=>put("evidence",e.target.value)}>
            <option value="">Выберите запись</option>{options.map(o=><option key={o.kind+o.id} value={`${o.kind}:${o.id}`}>{o.label} · {o.expected_text}</option>)}</select></label></div>
          {form.evidence && <blockquote>{options.find(o=>`${o.kind}:${o.id}`===form.evidence)?.expected_text}</blockquote>}
          <button type="button" disabled={notesBusy} onClick={loadNotes}>{notesBusy?"Загрузка…":"Показать заметки образца"}</button>
          <p>Выбирайте запись, в которой действительно указаны нужные условия. Совпадение текста не доказывает правильность расчёта.</p>
          {dirty && <small>Правки ещё не включены. Добавьте ячейку или выберите её для оси. Если открыть другую ячейку, эти правки не сохранятся.</small>}
          <div className="ri-actions"><button type="button" onClick={()=>save("x")}>Выбрать для X</button>
            <button type="button" onClick={()=>save("y")}>Выбрать для Y</button><button type="button" onClick={()=>save(null)}>Добавить ячейку без смены осей</button>
            {reviews[active] && <button type="button" onClick={forget}>Снять подтверждение ячейки</button>}</div>
          </>}
      </section>}
      {feedback && <p role="status">{feedback}</p>}
      {cells.length>0 && <section className="ri-pairs"><h4>Сопоставление</h4><p>Выберите по одной ячейке как образец оси X и Y. Для остальных анализов подтвердите значения отдельно. Навески из разных строк не объединяются.</p>
        <dl>{["x","y"].map(slot=>{const c=cells.find(i=>i.measurement_id===axisIds[slot]),r=reviews[axisIds[slot]];return <React.Fragment key={slot}>
          <dt>Ось {slot.toUpperCase()}</dt><dd>{c && r ? `${c.field} · ${bases[r.basis]} · ${source(c)}${r.age_ma==null?"":` · ${r.age_ma} млн лет · ${r.reference}`}` : "Не выбрана"}</dd></React.Fragment>;})}</dl>
        <button type="button" disabled={!axisIds.x || !axisIds.y || dirty || busy} onClick={compare}>{busy?"Проверяю…":"Проверить сопоставимость"}</button>
      </section>}
      {result && <section className="ri-card" aria-label="Результат проверки"><h4>{result.pairs.length?"Сопоставимые значения":"Нет сопоставимых пар"}</h4>
        <p>Выбрано анализов: {result.summary.selected_analyses}. Сопоставлено: {result.summary.aligned_analyses}. Уникальных образцов: {result.summary.aligned_samples}.</p>
        {result.pairs.length>0 && <RocksIsotopeScatter key={result.fingerprint} result={result} cohortLabels={cohortLabels} sampleLabels={sampleLabels} onInspect={select}/>}
        {result.pairs.length>0 && <div className="ri-scroll"><table><thead><tr>{showGroups && <th>Выборка</th>}<th>Анализ / образец</th><th>Навеска</th><th>X</th><th>Y</th></tr></thead>
          <tbody>{result.pairs.map(q=><tr key={q.analysis_id}>{showGroups && <td>{groupOf(q.analysis_id) || "Не указана"}</td>}<td><code>{q.analysis_id}</code><small>{q.sample_id}</small></td><td>{q.material_id}</td>
            {["x","y"].map(k=><td key={k}><button type="button" onClick={()=>select(cells.find(c=>c.measurement_id===q[k+"_measurement_id"]))}>{q[k]}</button></td>)}</tr>)}</tbody></table></div>}
        <Reasons excluded={result.excluded}/><small>Сравнение исходных чисел по подтверждению автора, без нового расчёта. {result.protocol}</small></section>}
    </>}
  </section>;
}

// Keying a project/selection avoids carrying attestations or old async responses to another specimen.
export function RocksIsotopes({projectDatabasePath, analysisIds=[], cohortLabels, sampleLabels, invoke=invokePetrolab}) {
  const idsKey=JSON.stringify(analysisIds);
  const stableIds=React.useMemo(()=>JSON.parse(idsKey),[idsKey]);
  return <IsotopePanel key={JSON.stringify([projectDatabasePath,idsKey])} projectDatabasePath={projectDatabasePath} analysisIds={stableIds} cohortLabels={cohortLabels} sampleLabels={sampleLabels} invoke={invoke}/>;
}
export default RocksIsotopes;

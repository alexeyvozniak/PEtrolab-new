import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { openExternalUrl } from "./desktopApi";
import { formulaDiagnosticLabel, droopDiagnosticLabels } from "./MineralVerificationPanel";
import "./analysisFormula.css";

const reasons = {
  method_changed: "Изменилась версия метода", inputs_changed: "Изменились входные данные",
  inputs_unavailable: "Входные измерения недоступны", method_unavailable: "Метод недоступен",
};
const series = {
  element_ratio: "Атомы на 1 измеренный P (atom/P)", apfu: "APFU", site_occupancy_apfu: "Позиции, APFU", site_sum_apfu: "Суммы по позициям, APFU",
  iron_partition_apfu: "Оценка Fe, APFU", estimated_oxides_wt_pct: "Оценка оксидов Fe, мас.%",
  droop_diagnostics_apfu: "Диагностика Droop, APFU", indices: "Индексы",
  end_member_mol_percent: "Доли, мол.%", feldspar_quaternary_mol_percent: "Проекция An–Ab–Or–Cn, мол.%",
  divalent_component_mol_percent: "Доли катионов, мол.%",
  quadrilateral_apfu: "Четырёхугольник, APFU", estimated_anions_apfu: "Оценка анионов, APFU",
  anion_balance_apfu: "Баланс анионов, APFU", charge_per_formula: "Заряд на формулу", cation_fraction: "Доли катионов",
};
const format = new Intl.NumberFormat("ru", { maximumSignificantDigits: 7 });

function Result({ data, method }) {
  return <>
    {Object.entries(series).map(([key, title]) => data[key] && Object.keys(data[key]).length > 0 &&
      <div key={key}><h4>{key === "end_member_mol_percent" && method === "formula.feldspar.8o"
        ? ("Cn" in data[key] ? "Устаревшая смешанная нормировка, мол.%" : "Проекция An–Ab–Or, мол.%")
        : key === "apfu" && method === "formula.sphalerite.1s" ? "Атомы на 1 измеренный S" : key === "element_ratio" && data.sulfur_basis ? "Атомы на 1 измеренную S (atom/S)" : title}</h4><dl>{Object.entries(data[key]).map(([field, value]) =>
        <div key={field}><dt>{droopDiagnosticLabels[field] || field}</dt><dd>{value == null ? "—" : format.format(value)}</dd></div>)}</dl></div>)}
    {data.warnings?.map((warning, index) => <p className="formula-warning" key={index}>
      {warning.kind === "model_estimate_not_measured" && "Модельная оценка · "}
      {warning.message || formulaDiagnosticLabel(method,warning.field) || warning.field} {warning.missing_species?.join(", ")}
      {warning.range && <> · {format.format(warning.value)} (диапазон {warning.range.join("–")})</>}</p>)}
    {!!data.unmodelled_optional_oxides?.length && <p>Вне расчёта · {data.unmodelled_optional_oxides.join(", ")}</p>}
    {!!data.unmodelled_optional_elements?.length && <p>Не рассчитаны (не подставлены нули) · {data.unmodelled_optional_elements.join(", ")}</p>}
  </>;
}

function IronContext({ evidence }) {
  if (!evidence?.length) return null;
  return <section><h4>Сверка суммарного Fe (не входит в сумму повторно)</h4>
    {evidence.map(row => <p key={row.measurement_id}>{row.field} · {row.source_raw_token} {row.unit}
      {row.correction && <> → {row.raw_token}</>} · {row.decision === "explicit_zero_total" ? "явно указан ноль" : "согласуется с раздельными формами"}</p>)}
  </section>;
}

function Saved({ run, recalculate }) {
  return <article>
    <h4>{run.method_definition.name} · v{run.method_version}</h4>
    <small>{new Date(run.created_at).toLocaleString("ru")} · {run.id}</small>
    <p>{run.status === "stale" ? "Устарел" : "Актуален"} {run.stale_reasons.map(r => reasons[r] || r).join(" · ")}</p>
    <Result data={run.result_manifest} method={run.method_id} />
    <IronContext evidence={run.iron_context} />
    <h4>Входные значения</h4>
    {run.measurements.map(m => <div key={m.measurement_id}>{m.canonical_field} · {m.raw_token} {m.unit}
      {m.correction && <> → {m.correction.raw_token} {m.unit} <small>{m.correction.operation_id}</small></>}</div>)}
    <button type="button" className="outline-button" onClick={() => recalculate(run)}>Пересчитать</button>
  </article>;
}

export function AnalysisFormula({ analysis, label, command, disabled }) {
  const [open, setOpen] = useState(false);
  return <>
    <button className="outline-button" type="button" disabled={disabled} onClick={() => setOpen(true)}>Рассчитать формулу</button>
    {open && createPortal(<Workbench analysis={analysis} label={label} command={command} close={() => setOpen(false)} />, document.body)}
  </>;
}

function Workbench({ analysis, label, command, close }) {
  const dialog = useRef(null);
  const [methods, setMethods] = useState([]);
  const [method, setMethod] = useState(null);
  const [groups, setGroups] = useState([]);
  const [group, setGroup] = useState(null);
  const [ids, setIds] = useState([]);
  const [review, setReview] = useState(null);
  const [history, setHistory] = useState([]);
  const [compare, setCompare] = useState([]);
  const [pending, setPending] = useState(true);
  const [error, setError] = useState("");
  const analysis_id = analysis.analysis_id;

  async function perform(task) {
    setPending(true);
    setError("");
    try { await task(); } catch (e) { setError(e.message); }
    finally { setPending(false); }
  }

  useEffect(() => {
    const node = dialog.current;
    if (node.showModal) node.showModal();
    else node.open = true;
    let active = true;
    perform(async () => {
      const available = await command("formula.methods.list", {});
      const runs = await command("formula.runs.list", { analysis_id });
      const saved = [];
      for (const run of runs) {
        if (!active) return;
        saved.push(await command("formula.run.open", { run_id: run.id }));
      }
      if (active) {
        setMethods(available);
        setHistory(saved);
        setCompare(saved.slice(0, 1));
      }
    });
    return () => { active = false; node.close?.(); };
  }, []);

  function selectGroup(next, previous) {
    setError("");
    setReview(null);
    setGroup(next);
    const rows = next?.measurements || [];
    const usable = rows.filter(m => !m.reason);
    setIds(previous ? usable.filter(m => previous.includes(m.measurement_id)).map(m => m.measurement_id)
      : usable.filter(m => rows.filter(other => other.field === m.field).length === 1).map(m => m.measurement_id));
  }

  function choose(id, previous) {
    setReview(null);
    setGroups([]);
    selectGroup(null);
    const definition = methods.find(m => m.method_id === id);
    setMethod(definition);
    setError("");
    if (!definition) {
      if (id) setError("Метод больше недоступен.");
      return;
    }
    perform(async () => {
      const list = await command("formula.inputs", { analysis_id, method_id: id });
      setGroups(list);
      const initial = previous ? list.find(g => g.measurements.some(m => previous.includes(m.measurement_id)))
        : list.length === 1 ? list[0] : null;
      selectGroup(initial, previous);
      dialog.current?.scrollTo?.(0, 0);
    });
  }

  const rows = group?.measurements || [];
  const selectedFields = rows.filter(m => ids.includes(m.measurement_id)).map(m => m.field);
  const ambiguous = new Set(selectedFields).size !== selectedFields.length;
  const missing = (method?.required_components || []).filter(field => !selectedFields.includes(field));
  const input = { analysis_id, method_id: method?.method_id, measurement_ids: ids };
  function check() {
    setReview(null);
    perform(async () => {
      const result = await command("formula.review", input);
      if (result.measurements.some(m => m.correction?.operation_id !==
        rows.find(row => row.measurement_id === m.measurement_id)?.correction?.operation_id)) {
        const fresh = await command("formula.inputs", { analysis_id, method_id: input.method_id });
        setGroups(fresh);
        selectGroup(fresh.find(g => g.measurements.some(m => ids.includes(m.measurement_id))), ids);
        throw new Error("Поправки изменились. Проверьте обновлённые значения.");
      }
      setReview(result);
      dialog.current?.querySelector(".formula-results")?.scrollIntoView?.({ block: "start" });
    });
  }
  function save() {
    perform(async () => {
      setReview(null);
      const saved = await command("formula.run", { ...input, input_fingerprint: review.input_fingerprint,
        method_definition_fingerprint: review.method_definition_fingerprint });
      setHistory([saved, ...history]);
      setCompare([saved, ...compare.slice(0, 1)]);
    });
  }

  return <dialog ref={dialog} className="analysis-formula" aria-label="Формулы минералов"
    onKeyDown={event => event.stopPropagation()} onCancel={e => { e.preventDefault(); if (!pending) close(); }}>
    <header><div><h2>Формулы минералов · {label}</h2>
      <small>{analysis.source_name} · {analysis.sheet_name} · {analysis_id}</small></div>
      <button type="button" className="outline-button" onClick={close} disabled={pending}>Закрыть формулу</button></header>
    {pending && <p role="status">Обработка…</p>}
    <fieldset disabled={pending}>
      <section>
        <h3>Входные измерения</h3>
        <label>Метод пересчёта<select value={method?.method_id || ""} onChange={e => choose(e.target.value)}>
          <option value="">Выберите метод</option>
          {methods.map(m => <option value={m.method_id} key={m.method_id}>{m.name}</option>)}
        </select></label>
        {method && <>
          <p>Версия {method.version} · {method.phosphorus_basis ? "1 P (atom/P, не APFU)" : method.formula_axis_unit==="atom/S" ? "1 S (atom/S, не APFU)" : method.oxygen_basis ? method.oxygen_basis + " O" : method.cation_basis ? method.cation_basis + " кат." : method.sulfur_basis ? method.sulfur_basis + " S (элементные отношения)" : "PCR"} · {method.input_unit}</p>
          <p>{method.iron_policy}</p>
          <p>{method.oh_basis}</p>
          {method.droop_ideal_cations != null && <p>Оценка Fe³⁺ по Droop · целевая сумма катионов {method.droop_ideal_cations}</p>}
          <details><summary>Компоненты и источники метода</summary>
            <p>{Object.keys(method.components).join(" · ")}</p>
            {method.references?.map(url => <p key={url}>{/^https?:\/\//.test(url)
              ? <a href={url} onClick={e => {e.preventDefault(); perform(() => openExternalUrl(url));}}>{url}</a> : url}</p>)}
          </details>
          <label>Аналитический набор<select value={group ? groups.indexOf(group) : ""} onChange={e => selectGroup(groups[e.target.value])}>
            <option value="">Выберите набор</option>
            {groups.map((g,i) => <option key={i} value={i}>{[g.method, g.measurement_set].filter(Boolean).join(" · ") || "Без обозначения"}</option>)}
          </select></label>
          {group && <table><thead><tr><th>Компонент</th><th>Источник</th><th>Поправка</th></tr></thead>
          <tbody>{rows.map(m => {
            const duplicate = rows.some(other => other !== m && other.field === m.field);
            return <tr key={m.measurement_id}><td>
              <label><input type="checkbox" checked={ids.includes(m.measurement_id)} disabled={!!m.reason}
                aria-label={m.field + " " + m.source_cell}
                onChange={e => {
                  setReview(null); setError("");
                  setIds(e.target.checked ? [...ids, m.measurement_id] : ids.filter(id => id !== m.measurement_id));
                }}/>{m.field} · {m.source_cell}</label>
              <small>{m.measurement_id}</small>
              {(m.reason || duplicate) && <small className="formula-warning">{m.reason || "Выберите одно измерение"}</small>}
            </td><td>{m.raw_token ?? "—"} {m.unit}</td><td>{m.correction ? <>{m.correction.raw_token}<small>{m.correction.operation_id}</small></> : "—"}</td></tr>;
          })}</tbody></table>}
          {group && missing.length > 0 && <p className="formula-warning">Не выбраны обязательные компоненты · {missing.join(", ")}</p>}
          <button type="button" className="primary-button" disabled={!ids.length || ambiguous || !!missing.length} onClick={check}>Проверить вход</button>
        </>}
      </section>
      <section className="formula-results">
        <h3>Результат расчёта</h3>
        {review ? <><Result data={review.preview} method={review.method_definition.method_id}/>
          <IronContext evidence={review.iron_context} />
          <button type="button" className="primary-button" onClick={save}>Сохранить расчёт</button></>
          : <p>Для нового результата выберите метод и проверьте входные измерения.</p>}
        <h3>История расчётов</h3>
        {!history.length && !pending && <p>Сохранённых расчётов пока нет.</p>}
        {history.map(run => <label key={run.id}><input type="checkbox" checked={compare.includes(run)}
          onChange={e => setCompare(e.target.checked ? [run, ...compare.slice(0, 1)] : compare.filter(item => item !== run))}/>
          {run.method_definition.name} · v{run.method_version} · {new Date(run.created_at).toLocaleString("ru")} · {run.status === "stale" ? "Устарел" : "Актуален"}
        </label>)}
        {history.length > 1 && <p>Отметьте два расчёта для сравнения.</p>}
        <div className="formula-compare">{compare.map(run =>
          <Saved key={run.id} run={run} recalculate={r => choose(r.method_id, r.input_measurement_ids)}/>)}</div>
      </section>
    </fieldset>
    {error && <p role="alert">{error}</p>}
  </dialog>;
}

import { useEffect, useRef, useState } from "react";
import "./rocksIsotopeAge.css";

const systemLabels = {
  Sr87: "Sr · 87Sr/86Sr", Nd143: "Nd · 143Nd/144Nd и εNd(t)",
  Pb206: "Pb · 206Pb/204Pb", Pb207: "Pb · 207Pb/204Pb", Pb208: "Pb · 208Pb/204Pb",
};
const warningLabels = {
  conditional_on_closed_system_since_selected_age: "Результат условен: система должна оставаться замкнутой с выбранного возраста.",
  uncertainty_not_propagated: "Неопределённости не рассчитаны. Количество цифр не означает аналитическую точность.",
  manual_input_not_matched_to_project_measurements: "Введённые числа не привязаны к измерениям проекта; ничего не записано.",
};
const modelLabels = {
  iugs_iupac_2022_v1: "IUGS–IUPAC (2022), согласованные значения",
  legacy_1977_2017_v1: "Исторические значения (1977/2017)",
};
const decimal = new Intl.NumberFormat("ru", { maximumSignificantDigits: 10, useGrouping: false });
const initialForm = () => ({ system: "", model: "", chur: "", age: "", daughter: "", parent: "", confirmed: false });
const formatValue = n => Number.isFinite(n) ? decimal.format(n) : "—";

function numeric(text) {
  const clean = text.trim().replace(",", ".");
  if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(clean)) return null;
  const number = Number(clean);
  // A nonzero ratio must not become an explicit zero by underflow.
  if (!Number.isFinite(number) || (number === 0 && /[1-9]/.test(clean.split(/[eE]/)[0]))) return null;
  return number;
}

async function request(invoke, command, payload) {
  const answer = await invoke(command, payload);
  if (!answer?.result) {
    throw new Error(answer?.error?.message || "Сервис не вернул результат.");
  }
  return answer.result;
}

function Result({ result, catalog }) {
  const system = catalog.systems[result.input.system];
  const model = result.decay_model;
  const age = result.input.age.value;
  const chur = result.chur_reference;
  return <section className="ria-result" aria-label="Результат изотопного расчёта">
    <h4>Расчётное значение · {formatValue(age)} млн лет назад</h4>
    <dl className="ria-metrics">
      {Object.entries(result.results).map(([field, item]) =>
        <div key={field}>
          <dt>{field}</dt><dd><output>{formatValue(item.value)}</output><small>{item.unit === "epsilon" ? "ε, единиц 10⁻⁴" : "атомное отношение"}</small></dd>
        </div>)}
    </dl>
    <div className="ria-warnings">{result.warnings.map(w => <p key={w}>{warningLabels[w] || w}</p>)}</div>
    <details className="ria-provenance">
      <summary>Параметры, допущения и источники расчёта</summary>
      <dl>
        <dt>Вход (современный)</dt><dd>{system.daughter_ratio} = {formatValue(result.input.ratios[system.daughter_ratio].value)}; {system.parent_ratio} = {formatValue(result.input.ratios[system.parent_ratio].value)}</dd>
        <dt>Версия метода</dt><dd><code>{result.method_id} · {result.method_version}</code></dd>
        <dt>Константы</dt><dd>{modelLabels[model.id] || catalog.decay_models[model.id]?.label} · <code>{model.id}</code></dd>
        <dt>λ ({model.parent}), год⁻¹</dt><dd>{model.lambda_per_year.toExponential()}</dd>
        <dt>Источник λ</dt><dd><code>{model.source}</code></dd>
        {chur && <>
          <dt>CHUR</dt><dd>{chur.label} · <code>{chur.id}</code></dd>
          <dt>CHUR сегодня</dt><dd>143Nd/144Nd = {formatValue(chur["143Nd/144Nd"])}; 147Sm/144Nd = {formatValue(chur["147Sm/144Nd"])}</dd>
          <dt>CHUR на возраст</dt><dd>{formatValue(result.chur_at_age)}</dd>
          <dt>Источник CHUR</dt><dd><code>{chur.source}</code></dd>
        </>}
        <dt>Формулы</dt><dd>{result.equations.map(eq => <div key={eq}><code>{eq}</code></div>)}</dd>
        <dt>Источник формулы</dt><dd><code>{result.source}</code></dd>
      </dl>
    </details>
  </section>;
}

function Calculator({ invoke, close }) {
  const [catalog, setCatalog] = useState(null);
  const [catalogError, setCatalogError] = useState("");
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [form, setForm] = useState(initialForm);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const generation = useRef(0);

  useEffect(() => {
    let active = true;
    setCatalogLoading(true);
    request(invoke, "isotope.age.methods.list", {}).then(c => {
      if (active) { setCatalog(c); setCatalogLoading(false); }
    }).catch(e => {
      if (active) { setCatalogError(e.message); setCatalogLoading(false); }
    });
    return () => { active = false; generation.current++; };
  }, [invoke]);

  const series = catalog?.systems[form.system];
  const models = catalog && series ? Object.entries(catalog.decay_models)
    .filter(([, m]) => Object.hasOwn(m.constants_per_year, series.parent)) : [];
  const face = form.system === "Nd143";
  const age = numeric(form.age), daughter = numeric(form.daughter), parent = numeric(form.parent);
  const missing = [];
  if (!series) missing.push("изотопную систему");
  if (!form.model || !models.some(([id]) => id === form.model)) missing.push("набор констант");
  if (face && !form.chur) missing.push("CHUR или расчёт без ε");
  if (age === null || age < 0 || age > 4600) missing.push("возраст 0–4600 млн лет");
  if (daughter === null || daughter <= 0) missing.push("положительное дочернее отношение");
  if (parent === null || parent < 0) missing.push("неотрицательное родительское отношение");
  if (!form.confirmed) missing.push("подтверждение исходных условий");

  function setField(key, value) {
    generation.current++;
    setPending(false);
    setResult(null);
    setError("");
    setForm(previous => key === "system" ? { ...previous, system: value, model: "", chur: "", daughter: "", parent: "", confirmed: false }
      : { ...previous, [key]: value, ...(key !== "confirmed" ? { confirmed: false } : {}) });
  }
  async function calculate(event) {
    event.preventDefault();
    if (missing.length || pending) return;
    const token = ++generation.current;
    setPending(true); setError(""); setResult(null);
    const payload = {
      system: form.system, decay_model_id: form.model,
      chur_reference_id: face && form.chur !== "none" ? form.chur : null,
      age: { value: age, unit: "Ma" }, input_basis: "present_day_atomic_ratios",
      closed_system_confirmed: form.confirmed,
      ratios: {
        [series.daughter_ratio]: { value: daughter, unit: "ratio" },
        [series.parent_ratio]: { value: parent, unit: "ratio" },
      },
    };
    try {
      const calculated = await request(invoke, "isotope.age.calculate", payload);
      if (token === generation.current) setResult(calculated);
    } catch (e) {
      if (token === generation.current) setError(e.message);
    } finally {
      if (token === generation.current) setPending(false);
    }
  }

  return <section className="ri-card rocks-isotope-age" aria-label="Калькулятор изотопных отношений">
    <header className="ria-header"><h4>Начальные изотопные отношения</h4>
      <button type="button" className="outline-button" onClick={close}>Закрыть калькулятор</button>
    </header>
    <p>Ручной расчёт по современным атомным изотопным отношениям. Rb/Sr, Sm/Nd, U/Pb из концентраций здесь не подходят. Передайте числа для одного материала.</p>
    {catalogLoading && <p role="status">Загружаю проверенные константы…</p>}
    {catalogError && <p role="alert" className="ri-error">{catalogError}</p>}
    {catalog && <form aria-label="Входные данные изотопного расчёта" onSubmit={calculate}>
      <div className="ri-grid">
        <label>Изотопная система<select value={form.system} onChange={e => setField("system", e.target.value)}>
          <option value="">Выберите систему</option>
          {Object.keys(catalog.systems).map(id => <option key={id} value={id}>{systemLabels[id] || id}</option>)}
        </select></label>
        <label>Модель констант распада<select disabled={!series} value={form.model} onChange={e => setField("model", e.target.value)}>
          <option value="">Выберите модель</option>
          {models.map(([id, m]) => <option key={id} value={id}>{modelLabels[id] || m.label}</option>)}
        </select></label>
        {face && <label>Эталон для εNd(t)<select value={form.chur} onChange={e => setField("chur", e.target.value)}>
          <option value="">Выберите эталон</option><option value="none">Не рассчитывать ε</option>
          {Object.entries(catalog.chur_references).map(([id, m]) => <option key={id} value={id}>{m.label}</option>)}
        </select></label>}
        <label>Возраст расчёта, млн лет<input value={form.age} inputMode="decimal" onChange={e => setField("age",e.target.value)} placeholder="например, 375" autoComplete="off"/></label>
        {series && <>
          <label>{series.daughter_ratio} сегодня<input value={form.daughter} inputMode="decimal" onChange={e => setField("daughter",e.target.value)} autoComplete="off"/></label>
          <label>{series.parent_ratio} сегодня<input value={form.parent} inputMode="decimal" onChange={e => setField("parent",e.target.value)} autoComplete="off"/></label>
        </>}
      </div>
      {series && form.model && <small className="ria-model-note">{form.model === "legacy_1977_2017_v1"
        ? "Исторические константы нужны для воспроизведения опубликованных расчётов; набор не является современным консенсусом."
        : "В этом наборе только согласованные значения обзора 2022 года."}</small>}
      <label className="ria-check"><input type="checkbox" checked={form.confirmed} onChange={e => setField("confirmed",e.target.checked)}/>
        <span>Я сверил современные атомные отношения для одного материала и принимаю допущение о замкнутости системы с указанного возраста.</span>
      </label>
      <p className="ria-note">Неопределённости и возраст образования по этим данным не оцениваются. Результат не считается измерением и не меняет проект.</p>
      <div className="ri-actions ria-actions"><button type="submit" className="primary-button" disabled={!!missing.length || pending}>
        {pending ? "Расчёт…" : "Рассчитать начальное отношение"}
      </button>{missing.length > 0 && <small>Укажите: {missing.join("; ")}.</small>}</div>
      {error && <p role="alert" className="ri-error">{error}</p>}
      {result && <Result result={result} catalog={catalog}/>}
    </form>}
  </section>;
}

export default function RocksIsotopeAge({ invoke }) {
  const [open, setOpen] = useState(false);
  return open ? <Calculator invoke={invoke} close={() => setOpen(false)}/> :
    <button className="outline-button" type="button" onClick={() => setOpen(true)}>
      Рассчитать начальные отношения и εNd(t)
    </button>;
}

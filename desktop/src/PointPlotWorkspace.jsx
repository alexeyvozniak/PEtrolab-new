import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CalculatedAxisEditor } from "./CalculatedAxisEditor";
import { axisKey, compatibleTernaryAxes, initialPlotExport, PlotCanvas, PlotExport, plotExportPanels } from "./PlotWorkspace";
import { buildPlotSvg } from "./plotSvg";

const axisLabel = axis => [axis.field, axis.unit, axis.measurement_set, axis.method].filter(Boolean).join(" · ");
const firstAxes = (catalog, kind) => kind === "binary" ? catalog.slice(0, 2) : compatibleTernaryAxes(catalog);
const blankBindings = (points, count) => points.map(point => ({
  analytical_point_id: point.analytical_point_id, axis_analysis_ids: Array(count).fill(null),
}));
const reasons = {
  unassigned_axis: "Выберите источник оси", source_unavailable: "Сохранённый источник недоступен",
  hidden_input: "Источник скрыт на графиках", point_unavailable: "Точка недоступна", missing: "Нет измерения",
  duplicate_measurements: "Несколько измерений с одинаковыми полями", below_detection_limit: "Ниже предела обнаружения",
  formula_run_missing: "Для анализа не выбран расчёт формулы", formula_component_missing: "Компонента нет в формуле",
  formula_run_stale: "Вход сохранённой формулы изменился", calculation_out_of_range: "Значение вне диапазона",
  incompatible_iron_form: "Другая форма железа", negative_operand: "Отрицательный операнд",
  zero_denominator: "Знаменатель равен нулю", negative_component: "Компонент тройной диаграммы отрицательный",
  zero_component_sum: "Сумма компонентов равна нулю",
};

function BoundPanel({ panel, points, catalog, loadCatalog, loadProjection, update, selectedIds, setSelectedIds, openExport, exportBusy }) {
  const [response, setResponse] = useState(null);
  const current = response?.panel === panel && response.load === loadProjection ? response : null;
  useEffect(() => {
    let active = true;
    loadProjection(panel).then(data => {
      if (active) setResponse({ panel, load: loadProjection, data });
    }, error => {
      if (active) setResponse({ panel, load: loadProjection, error: error.message });
    });
    return () => { active = false; };
  }, [loadProjection, panel]);
  const data = current?.data;
  const pointNames = useMemo(() => new Map((data?.point_inputs || []).map(point =>
    [point.analytical_point_id, point])), [data]);
  const markers = useMemo(() => (data?.points || []).map(point => ({
    ...point, label: `${point.sample_name} · ${point.point_name}`, source_name: "Аналитическая точка", opacity: 1,
  })), [data]);
  const selected = new Set(markers.filter(point => point.analysis_ids.every(id => selectedIds.includes(id)))
    .map(point => point.analytical_point_id));
  const select = (ids, mode) => {
    const incoming = new Set(markers.filter(point => ids.includes(point.analytical_point_id)).flatMap(point => point.analysis_ids));
    setSelectedIds(previous => {
      if (mode === "replace") return [...incoming];
      if (mode === "subtract") return previous.filter(id => !incoming.has(id));
      if (mode === "toggle") {
        const current = new Set(previous);
        const remove = [...incoming].every(id => current.has(id));
        return remove ? previous.filter(id => !incoming.has(id)) : [...new Set([...previous, ...incoming])];
      }
      return [...new Set([...previous, ...incoming])];
    });
  };
  const updateAxis = (index, axis) => update({ ...panel,
    axes: panel.axes.map((item, slot) => slot === index ? axis : item),
    point_bindings: panel.point_bindings.map(binding => ({ ...binding,
      axis_analysis_ids: binding.axis_analysis_ids.map((id, slot) => slot === index ? null : id),
    })),
  });
  const labelFor = (point, index) => [point.sample_name, point.point_name].filter(Boolean).join(" · ") || `Точка ${index + 1}`;
  return <article className="plot-panel point-bound-panel">
    <header className="point-plot-panel-header">
      <h3>{panel.axes.map(axis => axis.field).join(" / ")}</h3>
      <button type="button" className="outline-button" disabled={exportBusy || !markers.length}
        data-tour-target="export" onClick={() => openExport(panel.id)}>Выгрузить панель</button>
    </header>
    <div className="point-registry-filters">
      <label>Тип диаграммы<select value={panel.kind} onChange={event => {
        const kind = event.target.value;
        const axes = firstAxes(catalog, kind);
        update({ ...panel, kind, axes, point_bindings: blankBindings(points, axes.length) });
      }}><option value="binary">Бинарная</option><option value="ternary" disabled={!firstAxes(catalog, "ternary").length}>Тройная</option></select></label>
      {panel.axes.map((axis, index) => {
        const key = axis.calculation || axis.formula ? "" : axisKey(axis);
        return <label key={index}>Поле оси {index + 1}
        <select value={key} onChange={event => {
          const field = catalog.find(item => axisKey(item) === event.target.value);
          if (field) updateAxis(index, field);
        }}>
          {!catalog.some(item => axisKey(item) === key) && <option value={key}>{axisLabel(axis)}</option>}
          {catalog.map(item => <option key={axisKey(item)} value={axisKey(item)}>{axisLabel(item)}</option>)}
        </select></label>;
      })}
    </div>
    <CalculatedAxisEditor key={panel.kind} axes={catalog} loadCatalog={loadCatalog} panel={panel} apply={updateAxis} />
    <div className="point-registry-table"><table><thead><tr><th>Аналитическая точка</th>
      {panel.axes.map((axis, index) => <th key={index}>{axisLabel(axis)}</th>)}<th>Результат</th>
    </tr></thead><tbody>{panel.point_bindings.map((binding, row) => {
      const point = { ...points[row], ...pointNames.get(binding.analytical_point_id) };
      const exclusion = data?.exclusions.find(item => item.analytical_point_id === binding.analytical_point_id);
      return <tr key={binding.analytical_point_id}><th scope="row">{labelFor(point,row)}</th>
        {binding.axis_analysis_ids.map((id, index) => <td key={index}>
          <select aria-label={`Источник оси ${index + 1} · ${labelFor(point,row)}`} value={id || ""} onChange={event => {
            const source = event.target.value || null;
            update({ ...panel, point_bindings: panel.point_bindings.map((item, slot) => slot === row
              ? { ...item, axis_analysis_ids: item.axis_analysis_ids.map((value, column) => column === index ? source : value) } : item) });
          }}><option value="">Выберите анализ</option>
            {id && !point.analyses.some(item => item.analysis_id === id && item.active) &&
              <option value={id}>Недоступный анализ · {id.slice(0, 8)}</option>}
            {point.analyses.filter(item => item.active).map(item => <option value={item.analysis_id} key={item.analysis_id}>
              {[item.identity, item.method, item.source_name, `строка ${item.source_row_number}`].filter(Boolean).join(" · ")}
            </option>)}
          </select>
        </td>)}
        <td>{exclusion ? (reasons[exclusion.reason] || `Исключено · ${exclusion.reason}`) : data ? "На диаграмме" : "Проверяю…"}</td>
      </tr>;
    })}</tbody></table></div>
    {current?.error && <p role="alert">{current.error}</p>}
    {markers.length > 0 && <PlotCanvas key={data.projection_sha256} data={data} points={markers} selected={selected}
      onSelect={select} shape="rectangle" colorFor={() => "#527eac"} />}
  </article>;
}

export function PointPlotWorkspace({ input, updateDraft, loadPoint, loadCatalog, loadProjection, saveLayout, openLayout, loadLayouts, onExport, onAddPublication,
  selectedIds, setSelectedIds, hiddenAnalysisIds, hiddenSourceIds, onBack }) {
  const [catalog, setCatalog] = useState([]);
  const [points, setPoints] = useState(null);
  const analysisIds = useMemo(() => [...new Set((points || []).flatMap(point =>
    point.analyses.filter(item => item.active).map(item => item.analysis_id)))], [points]);
  const loadCalculationCatalog = useCallback((includeCategories, includeFormula) =>
    loadCatalog(analysisIds, includeCategories, includeFormula), [analysisIds, loadCatalog]);
  const { panels, name, points: inputPoints } = input;
  const [layouts, setLayouts] = useState([]);
  const [layoutId, setLayoutId] = useState("");
  const [status, setStatus] = useState(null);
  const [saving, setSaving] = useState(false);
  const [exportOptions, setExportOptions] = useState(null);
  const [exportBusy, setExportBusy] = useState(false);
  const grid = useRef(null);
  useEffect(() => {
    let active = true;
    Promise.all(inputPoints.map(async point => ({ ...point, analyses: await loadPoint(point.analytical_point_id) })))
      .then(async loaded => {
        const ids = [...new Set(loaded.flatMap(point => point.analyses.filter(item => item.active).map(item => item.analysis_id)))];
        const available = ids.length ? (await loadCatalog(ids)).axes : [];
        if (!active) return;
        setPoints(loaded);
        setCatalog(available);
        const axes = firstAxes(available, "binary");
        if (axes.length === 2) {
          const panel = { id: crypto.randomUUID(), kind: "binary", axes, point_bindings: blankBindings(loaded, 2) };
          updateDraft(current => current.panels.length ? current : { ...current, panels: [panel] });
        }
      }).catch(error => { if (active) setStatus({error: error.message}); });
    loadLayouts().then(items => { if (active) setLayouts(items); }).catch(error => { if (active) setStatus({error: error.message}); });
    return () => { active = false; };
  }, [inputPoints, loadPoint, loadCatalog, loadLayouts, updateDraft]);
  const save = async event => {
    event.preventDefault();
    if (saving || !name.trim() || !panels.length) return;
    setSaving(true);
    try {
      const saved = await saveLayout({ name, panels, colors: {},
        hidden_analysis_ids: hiddenAnalysisIds, hidden_source_ids: hiddenSourceIds });
      setLayouts(items => [...items, { id: saved.id, name: saved.name }]);
      setStatus({ note: `Сохранена раскладка «${saved.name}».` });
    } catch (error) { setStatus({ error: error.message }); }
    finally { setSaving(false); }
  };
  const openExport = panelId => {
    setStatus(null);
    setExportOptions(initialPlotExport(panelId, grid.current, panels, "PetroLab-linked-points"));
  };
  const submitExport = async event => {
    event.preventDefault();
    if (exportBusy) return;
    const requested = plotExportPanels(grid.current, panels, exportOptions);
    if (!requested.length || requested.some(({ svg }) => !svg)) {
      setStatus({ error: "Для выгрузки на каждой выбранной панели нужна хотя бы одна построенная точка." });
      return;
    }
    const { format, name, width, dpi, labels, showLabel, labelPosition, includeCsv, caption } = exportOptions;
    setExportBusy(true);
    setStatus(null);
    try {
      const svg = buildPlotSvg(requested, { showLabel: requested.length > 1 || showLabel,
        alphabet: labels.split("-")[0], uppercase: labels.endsWith("-upper"), labelPosition });
      const base = name.trim().replace(/\.(svg|pdf|png|tiff?)$/i, "") || "PetroLab-linked-points";
      if (event.nativeEvent.submitter?.value === "package") {
        await onAddPublication({ name: base, format, svg, width_mm: width, dpi, include_csv: includeCsv,
          analysis_ids: null, colors: {}, layers: [], hidden_analysis_ids: hiddenAnalysisIds, hidden_source_ids: hiddenSourceIds,
          panels: requested.map(({ panelIndex, svg: canvas }) => ({
            ...panels[panelIndex], projection_sha256: canvas.dataset.plotProjection,
          })),
        }, caption);
        setExportOptions(null);
        setStatus({ note: "Фигура добавлена в пакет." });
        return;
      }
      const file = await onExport(svg, { format, width, dpi, name: `${base}.${format}` });
      if (file) {
        setExportOptions(null);
        setStatus({ note: `Сохранено: ${file}` });
      }
    } catch (error) { setStatus({ error: error.message }); }
    finally { setExportBusy(false); }
  };
  return <section className="sample-workspace">
    <button type="button" className="outline-button" onClick={onBack}>Назад к связям</button>
    <h2>Одна точка — одно наблюдение</h2>
    <p>Для каждой оси выберите связанный анализ. Нажмите маркер, чтобы добавить связанные анализы в отбор.</p>
    <form className="point-registry-filters" onSubmit={save}>
      <label>Название раскладки<input value={name} maxLength={120} onChange={event => {
        const value = event.target.value;
        updateDraft(current => ({ ...current, name: value }));
      }}/></label>
      <button type="submit" className="primary-button" disabled={saving || !points || !panels.length || !name.trim()}>Сохранить раскладку точек</button>
      <label>Сохранённая раскладка<select value={layoutId} onChange={event => setLayoutId(event.target.value)}>
        <option value="">Выберите раскладку</option>
        {layouts.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
      <button type="button" className="outline-button" disabled={!layoutId} onClick={() =>
        openLayout(layoutId).catch(error => setStatus({error: error.message}))}>Открыть раскладку</button>
      <button type="button" className="outline-button" disabled={exportBusy || !points || !panels.length}
        onClick={() => openExport(null)}>Выгрузить раскладку</button>
    </form>
    {status && <p role={status.error ? "alert" : "status"}>{status.error || status.note}</p>}
    {!points && !status?.error && <p role="status">Загружаю источники осей…</p>}
    {points && !panels.length && <p>Для первой панели нужны два доступных поля.</p>}
    <div className={exportOptions ? "plot-content-export" : undefined}>
      <div ref={grid} className="point-plot-panels">
        {points && panels.map(panel => <BoundPanel key={panel.id} panel={panel} points={points} catalog={catalog}
          loadCatalog={loadCalculationCatalog} loadProjection={loadProjection} selectedIds={selectedIds} setSelectedIds={setSelectedIds}
          openExport={openExport} exportBusy={exportBusy}
          update={next => updateDraft(current => ({ ...current,
            panels: current.panels.map(item => item.id === next.id ? next : item) }))} />)}
      </div>
      {exportOptions && <PlotExport options={exportOptions} panels={panels} pending={exportBusy} submit={submitExport} canAddPublication={Boolean(onAddPublication)}
        close={() => setExportOptions(null)} onChange={values => setExportOptions(current => ({ ...current, ...values }))} />}
    </div>
    <button type="button" className="outline-button" disabled={!points || catalog.length < 2 || panels.length >= 32} onClick={() => {
      const axes = firstAxes(catalog, "binary");
      const panel = { id: crypto.randomUUID(), kind: "binary", axes, point_bindings: blankBindings(points, 2) };
      updateDraft(current => ({ ...current, panels: [...current.panels, panel] }));
    }}>Добавить панель</button>
  </section>;
}

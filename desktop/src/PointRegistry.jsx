import { useEffect, useState } from "react";
import { LINK_TYPES } from "./PointLinks";

const PAGE_SIZE = 50;
const emptyFilters = { query: "", sample_id: "", method: "", has_image: "", min_analyses: "" };

export function PointRegistry({ load, samples, revision, focusedId, onOpenPoint, onAddSelection, onPlotAnalyses, onPlotPoints, busy }) {
  const [draft, setDraft] = useState(emptyFilters);
  const [request, setRequest] = useState({ query: "", offset: 0 });
  const [response, setResponse] = useState(null);
  const [marked, setMarked] = useState([]);
  const current = response?.request === request && response.revision === revision ? response : null;
  const points = current?.data?.points || [];
  const markedPoints = points.filter(point => marked.includes(point.analytical_point_id));
  const analysisIds = [...new Set(markedPoints.flatMap(point => point.analyses
    .filter(analysis => analysis.active).map(analysis => analysis.analysis_id)))];

  useEffect(() => {
    let active = true;
    load({ ...request, limit: PAGE_SIZE }).then(data => {
      if (active) setResponse({ request, revision, data });
    }).catch(error => {
      if (active) setResponse({ request, revision, error: error.message });
    });
    return () => { active = false; };
  }, [load, request, revision]);

  const update = event => setDraft(value => ({ ...value, [event.target.name]: event.target.value }));
  const page = offset => {
    setMarked([]);
    setRequest(value => ({ ...value, offset }));
  };
  const submit = event => {
    event.preventDefault();
    setMarked([]);
    setRequest({
      query: draft.query.trim(),
      sample_id: draft.sample_id || null,
      method: draft.method.trim() || null,
      has_image: draft.has_image ? draft.has_image === "yes" : null,
      min_analyses: draft.min_analyses === "" ? null : Number(draft.min_analyses),
      offset: 0,
    });
  };

  return <section className="sample-card point-registry" aria-label="Реестр аналитических точек">
    <h3>Реестр аналитических точек</h3>
    <form className="point-registry-filters" onSubmit={submit}>
      <label>Точка, образец или анализ<input name="query" value={draft.query} maxLength={120} onChange={update} /></label>
      <label>Образец в реестре<select name="sample_id" value={draft.sample_id} onChange={update}>
        <option value="">Все образцы</option>
        {samples?.map(sample => <option key={sample.sample_id} value={sample.sample_id}>{sample.sample_name}</option>)}
      </select></label>
      <label>Метод в реестре<input name="method" value={draft.method} maxLength={120} placeholder="Например, EPMA" onChange={update} /></label>
      <label>Изображение<select name="has_image" value={draft.has_image} onChange={update}>
        <option value="">Все точки</option><option value="yes">С изображением</option><option value="no">Без изображения</option>
      </select></label>
      <label>Минимум анализов<input name="min_analyses" type="number" min="0" max="1000000" value={draft.min_analyses} onChange={update}/></label>
      <button className="outline-button" type="submit">Применить фильтры реестра</button>
      <button className="outline-button" type="button" onClick={() => {
        setDraft(emptyFilters);
        setMarked([]);
        setRequest({ query: "", offset: 0 });
      }}>Сбросить фильтры реестра</button>
    </form>
    {!current && <p role="status">Загружаю реестр…</p>}
    {current?.error && <p role="alert">{current.error}</p>}
    {current?.data && !points.length && <p>По этим условиям точки не найдены.</p>}
    {points.length > 0 && <div className="point-registry-table"><table>
      <thead><tr><th>Отметить</th><th>Образец</th><th>Точка</th><th>Методы и типы связи</th><th>Исходные анализы</th><th>Изображение</th><th>Создано</th><th>Статус</th></tr></thead>
      <tbody>{points.map(point => {
        const id = point.analytical_point_id;
        const activeCount = point.analyses.filter(analysis => analysis.active).length;
        const methods = [...new Set(point.analyses.map(analysis => analysis.method).filter(Boolean))];
        const types = [...new Set(point.analyses.map(analysis => LINK_TYPES[analysis.link_type]).filter(Boolean))];
        return <tr key={id} data-focused={focusedId === id || undefined}>
          <td><input type="checkbox" aria-label={`Отметить точку ${point.sample_name} · ${point.point_name}`}
            checked={marked.includes(id)} onChange={event => setMarked(event.target.checked ? [...marked, id] : marked.filter(item => item !== id))} /></td>
          <td>{point.sample_name}</td>
          <td><button type="button" className="outline-button" disabled={busy} title={id}
            onClick={() => onOpenPoint(point)}>Открыть точку {point.point_name}</button></td>
          <td>{methods.join(", ") || "—"}{types.length > 0 && <small>{types.join(", ")}</small>}</td>
          <td>{point.analysis_count} <small title={point.analyses.map(analysis => analysis.analysis_id).join("\n")}>
            {point.analyses.map(analysis => analysis.identity || analysis.analysis_id).join(", ")}
          </small></td>
          <td>{point.locations.map(location => <small key={location.spatial_annotation_id}>
            {location.display_name} · {location.x_px}, {location.y_px} px
          </small>)}{!point.locations.length && "—"}</td>
          <td><time dateTime={point.created_at}>{point.created_at.replace("T", " ").slice(0, 16)}</time></td>
          <td>{!point.analysis_count ? "Без анализов" : activeCount === point.analysis_count ? "Доступна" : `Доступно ${activeCount} из ${point.analysis_count}`}</td>
        </tr>;
      })}</tbody>
    </table></div>}
    <div className="point-registry-footer">
      <span>Отмечено точек {markedPoints.length} · доступных анализов {analysisIds.length}</span>
      <button type="button" className="outline-button" disabled={busy || !analysisIds.length}
        onClick={() => onAddSelection(analysisIds)}>Добавить анализы отмеченных точек в отбор</button>
      <button type="button" className="outline-button" disabled={busy || !analysisIds.length}
        onClick={() => onPlotAnalyses(analysisIds)}>Построить по отдельным анализам</button>
      <button type="button" className="outline-button" disabled={busy || !analysisIds.length}
        onClick={() => onPlotPoints(markedPoints.map(({ analytical_point_id, point_name, sample_name }) =>
          ({ analytical_point_id, point_name, sample_name })))}>Построить по объединённым точкам</button>
      <button type="button" className="outline-button" disabled={!current || !request.offset}
        onClick={() => page(Math.max(0, request.offset - PAGE_SIZE))}>Предыдущая страница точек</button>
      <button type="button" className="outline-button" disabled={!current?.data?.has_more}
        onClick={() => page(request.offset + PAGE_SIZE)}>Следующая страница точек</button>
    </div>
  </section>;
}

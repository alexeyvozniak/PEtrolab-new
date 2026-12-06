import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ThinSectionLinks } from "./ThinSectionLinks";
import { MediaAttachment } from "./MediaAttachment";
import "./mediaWorkspace.css";

export function MediaViewer({ image, annotations, onPlace, onFocusAnnotation, loadRegion, focus, shape = "point", alt = "Изображение шлифа" }) {
  const [zoom, setZoom] = useState(100);
  const [start, setStart] = useState(null);
  const [preview, setPreview] = useState(null);
  const [tile, setTile] = useState(null);
  const [tileError, setTileError] = useState("");
  const viewer = useRef(null);
  const scene = useRef(null);
  const anchor = useRef(null);
  const regionLoader = useRef(loadRegion);
  regionLoader.current = loadRegion;
  const precision = zoom > 400 && Boolean(loadRegion);
  const maximumFocusZoom = loadRegion ? 2000 : 400;
  const changeZoom = (value) => {
    const viewport = viewer.current;
    const bounds = scene.current.getBoundingClientRect();
    if (bounds.width && bounds.height) {
      anchor.current = { zoom: value, x: (viewport.scrollLeft + viewport.clientWidth / 2) / bounds.width,
        y: (viewport.scrollTop + viewport.clientHeight / 2) / bounds.height };
    }
    setZoom(value);
  };
  useLayoutEffect(() => {
    if (!focus) return;
    const width = focus.width_px ?? 0;
    const height = focus.height_px ?? 0;
    const viewport = viewer.current;
    let targetZoom = maximumFocusZoom;
    if (width > 0 && height > 0 && viewport.clientWidth && viewport.clientHeight) {
      const fitWidth = 80 * image.width_px / width;
      const fitHeight = 80 * image.width_px * viewport.clientHeight / (height * viewport.clientWidth);
      targetZoom = Math.max(50, 25 * Math.floor(Math.min(maximumFocusZoom, fitWidth, fitHeight) / 25));
    }
    anchor.current = { zoom: targetZoom, x: (focus.x_px + width / 2) / image.width_px,
      y: (focus.y_px + height / 2) / image.height_px };
    setZoom(targetZoom);
  }, [focus, image, maximumFocusZoom]);
  useLayoutEffect(() => {
    if (anchor.current?.zoom !== zoom) return;
    const viewport = viewer.current;
    const bounds = scene.current.getBoundingClientRect();
    viewport.scrollLeft = anchor.current.x * bounds.width - viewport.clientWidth / 2;
    viewport.scrollTop = anchor.current.y * bounds.height - viewport.clientHeight / 2;
    anchor.current = null;
  }, [zoom, focus]);
  useEffect(() => {
    setTile(null);
    setTileError("");
    if (!precision) return;
    const viewport = viewer.current;
    let sequence = 0;
    let timer;
    const update = () => {
      const current = ++sequence;
      clearTimeout(timer);
      timer = setTimeout(async () => {
        if (!scene.current) return;
        const { width: displayedWidth, height: displayedHeight } = scene.current.getBoundingClientRect();
        if (!displayedWidth || !displayedHeight) return;
        const px = image.width_px / displayedWidth;
        const py = image.height_px / displayedHeight;
        const width = Math.min(1400, image.width_px, Math.ceil(viewport.clientWidth * px) + 2);
        const height = Math.min(1400, image.height_px, Math.ceil(viewport.clientHeight * py) + 2);
        const left = Math.max(0, Math.min(image.width_px - width,
          Math.floor((viewport.scrollLeft + viewport.clientWidth / 2) * px - width / 2)));
        const top = Math.max(0, Math.min(image.height_px - height,
          Math.floor((viewport.scrollTop + viewport.clientHeight / 2) * py - height / 2)));
        try {
          const result = await regionLoader.current({ left, top, width, height });
          if (current === sequence) { setTile(result); setTileError(""); }
        } catch (caught) {
          if (current === sequence) { setTile(null); setTileError(caught.message); }
        }
      }, 120);
    };
    update();
    viewport.addEventListener("scroll", update);
    const resize = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(update);
    resize?.observe(viewport);
    return () => {
      sequence += 1;
      clearTimeout(timer);
      resize?.disconnect();
      viewport.removeEventListener("scroll", update);
    };
  }, [zoom, precision, image, focus]);
  const position = (event) => {
    const bounds = event.currentTarget.getBoundingClientRect();
    return {
      x_px: Math.max(0, Math.min(image.width_px - 0.01, (event.clientX - bounds.left) * image.width_px / bounds.width)),
      y_px: Math.max(0, Math.min(image.height_px - 0.01, (event.clientY - bounds.top) * image.height_px / bounds.height)),
    };
  };
  const region = (a, b) => {
    const width = Math.abs(a.x_px - b.x_px);
    const height = Math.abs(a.y_px - b.y_px);
    const edge = Math.min(width, height);
    const width_px = shape === "square" ? edge : width;
    const height_px = shape === "square" ? edge : height;
    return { kind: shape, x_px: b.x_px < a.x_px ? a.x_px - width_px : a.x_px,
      y_px: b.y_px < a.y_px ? a.y_px - height_px : a.y_px, width_px, height_px };
  };
  const reset = () => { setStart(null); setPreview(null); };
  const length = Math.max(image.width_px, image.height_px) * 100 / zoom;
  return <>
    <label className="media-zoom">Масштаб {zoom}% <input aria-label="Масштаб изображения" type="range" min="50" max={maximumFocusZoom} step="25" value={zoom}
      onChange={(event) => changeZoom(Number(event.target.value))} /></label>
    {precision && tileError && <p role="alert">{tileError}</p>}
    <div className="media-viewer" ref={viewer}>
      <div className="media-scene" ref={scene} style={{ width: `${zoom}%`, aspectRatio: `${image.width_px} / ${image.height_px}` }}>
        <img src={image.preview_url} alt={alt} draggable={false} />
        {precision && tile && <img className="media-precision-region" src={tile.preview_url} alt="" draggable={false} style={{
          left: `${tile.region.left * 100 / image.width_px}%`, top: `${tile.region.top * 100 / image.height_px}%`,
          width: `${tile.region.width * 100 / image.width_px}%`, height: `${tile.region.height * 100 / image.height_px}%`,
        }} />}
        <svg viewBox={`0 0 ${image.width_px} ${image.height_px}`} preserveAspectRatio="none" aria-label="Аннотации изображения"
          className={onPlace ? "editable" : undefined}
          onPointerDown={onPlace ? (event) => {
            if (event.button !== 0) return;
            const location = position(event);
            if (precision && (!tile || location.x_px < tile.region.left || location.y_px < tile.region.top
                || location.x_px >= tile.region.left + tile.region.width || location.y_px >= tile.region.top + tile.region.height)) return;
            if (shape === "point") { onPlace({ kind: "point", ...location }); return; }
            setStart(location);
            event.currentTarget.setPointerCapture(event.pointerId);
          } : undefined}
          onPointerMove={start ? (event) => setPreview(region(start, position(event))) : undefined}
          onPointerUp={start ? (event) => {
            const geometry = region(start, position(event));
            if (geometry.width_px > 0 && geometry.height_px > 0) onPlace(geometry);
            reset();
          } : undefined}
          onPointerCancel={reset} onLostPointerCapture={reset}>
          {[...annotations, ...(preview ? [{ ...preview, id: "draft" }] : [])].map((item) =>
            <g key={item.id} className={item.highlighted?"media-highlighted":item.provisional ? "media-provisional" : onFocusAnnotation&&!onPlace?"media-clickable":undefined}
              role={onFocusAnnotation&&!onPlace&&item.id!=="draft"?"button":undefined} tabIndex={onFocusAnnotation&&!onPlace&&item.id!=="draft"?0:undefined}
              aria-label={onFocusAnnotation&&!onPlace?"Открыть точку "+(item.label||item.id):undefined}
              onClick={onFocusAnnotation&&!onPlace?()=>onFocusAnnotation(item):undefined}
              onKeyDown={onFocusAnnotation&&!onPlace?e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();onFocusAnnotation(item);}}:undefined}>
              {item.kind === "point"
                ? <circle cx={item.x_px} cy={item.y_px} r={length / 95} />
                : <rect x={item.x_px} y={item.y_px} width={item.width_px} height={item.height_px} />}
              {item.label && <text x={item.x_px + length / 70} y={item.y_px} fontSize={length / 55}>{item.label}</text>}
            </g>)}
        </svg>
      </div>
    </div>
  </>;
}

const MEDIA_EXPORT_LAYERS = { points: "Точки", regions: "Области", labels: "Подписи", scale_bar: "Масштабная линейка", legend: "Легенда" };
const DEFAULT_MEDIA_EXPORT_LAYERS = { points: true, regions: true, labels: true, scale_bar: false, legend: false };
const SAMPLE_PHOTO_TYPES = ["Полевое фото", "Ручной образец"];

export function MediaGallery({ images, visibleImages = images, openFirst = false, previewMedia, exportOriginal, exportRendered, exportBatch, addPublication, showPoints = false, pointLinks, mediaLinks, reloadSample }) {
  const [openId, setOpenId] = useState("");
  const openedAutomatically = useRef(false);
  const [image, setImage] = useState(null);
  const [status, setStatus] = useState(null);
  const [pending, setPending] = useState(false);
  const [focus, setFocus] = useState(null);
  const [attachment, setAttachment] = useState(false);
  const [drawing, setDrawing] = useState(false);
  const [shape, setShape] = useState("rectangle");
  const inspectPoint = Boolean(pointLinks && focus?.analytical_point_id);
  const showAnnotationList = showPoints && image?.annotations.length > 0;
  const [renderOptions, setRenderOptions] = useState(DEFAULT_MEDIA_EXPORT_LAYERS);
  const [batchIds, setBatchIds] = useState([]);
  const [batchMode, setBatchMode] = useState("original");
  const [batchOptions, setBatchOptions] = useState(DEFAULT_MEDIA_EXPORT_LAYERS);
  const selectedBatch = images.filter(({ media_asset_id }) => batchIds.includes(media_asset_id));
  const [scaleUnit, setScaleUnit] = useState("px");
  const [referencePixels, setReferencePixels] = useState("");
  const [referenceLength, setReferenceLength] = useState("");
  const [excludedAnnotations, setExcludedAnnotations] = useState([]);
  const calibrated = renderOptions.scale_bar && scaleUnit !== "px";
  const calibrationReady = Number(referencePixels) > 0 && Number(referencePixels) <= image?.width_px
    && Number.isFinite(Number(referenceLength)) && Number(referenceLength) > 0;
  const open = useCallback(async (id) => {
    setOpenId(id);
    setImage(null);
    setFocus(null);
    setDrawing(false);
    setAttachment(false);
    if (id !== openId) {
      setScaleUnit("px");
      setReferencePixels("");
      setReferenceLength("");
      setExcludedAnnotations([]);
    }
    setStatus(null);
    setPending(true);
    try { setImage(await previewMedia(id)); }
    catch (error) { setStatus({ error: error.message }); }
    finally { setPending(false); }
  }, [openId, previewMedia]);
  const firstVisibleId = openFirst ? visibleImages[0]?.media_asset_id : undefined;
  useEffect(() => {
    if (!previewMedia || !firstVisibleId || openId || openedAutomatically.current) return;
    openedAutomatically.current = true;
    open(firstVisibleId);
  }, [firstVisibleId, openId, open, previewMedia]);
  const saveRegion = async (geometry) => {
    setPending(true);
    setStatus(null);
    try {
      const region = await mediaLinks.createRegion(openId, geometry);
      setImage((current) => ({ ...current, annotations: [...current.annotations, region] }));
      setFocus(region);
      setDrawing(false);
      setAttachment(true);
    } catch (error) { setStatus({ error: error.message }); }
    finally { setPending(false); }
  };
  const save = async (exporter, item, options) => {
    setStatus(null);
    setPending(true);
    try {
      const result = await exporter(item, options);
      if (result) setStatus({ notice: result.image_count
        ? `Снимков в архиве: ${result.image_count}. Сохранено: ${result.output_path}`
        : `Сохранено: ${result.output_path}` });
    } catch (error) { setStatus({ error: error.message }); }
    finally { setPending(false); }
  };
  const annotatedOptions = () => ({
    ...renderOptions,
    annotation_ids: image.annotations.map(({ spatial_annotation_id }) => spatial_annotation_id)
      .filter((id) => !excludedAnnotations.includes(id)),
    ...(calibrated ? { calibration: { reference_length: Number(referenceLength), reference_pixels: Number(referencePixels), unit: scaleUnit } } : {}),
  });
  if (!images.length) return <p>У образца нет связанных изображений.</p>;
  return <>
    <ul className="sample-items media-items">
      {visibleImages.map((item) => <li key={item.media_asset_id}>
        <div className="media-item-name">
          {exportBatch && visibleImages.length > 1 && <input type="checkbox" aria-label={`Выбрать снимок ${item.display_name}`}
            checked={batchIds.includes(item.media_asset_id)} disabled={pending}
            onChange={(event) => {
              const checked = event.target.checked;
              setBatchIds((current) => checked ? [...current, item.media_asset_id] : current.filter((id) => id !== item.media_asset_id));
            }} />}
          <div><b>{item.display_name}</b><p>{item.media_type} · {item.width_px} × {item.height_px}</p></div>
        </div>
        <div className="point-row-actions">
          {previewMedia && <button className="outline-button" type="button" disabled={pending}
            onClick={() => open(item.media_asset_id)}>Открыть</button>}
          {exportOriginal && <button className="outline-button" type="button" disabled={pending}
            onClick={() => save(exportOriginal, item)}>Выгрузить оригинал</button>}
          {addPublication && <button className="outline-button" type="button" disabled={pending}
            onClick={() => save(addPublication, item)}>Добавить оригинал в пакет</button>}
        </div>
      </li>)}
    </ul>
    {exportBatch && selectedBatch.length > 0 && <fieldset className="media-batch-export sample-form" disabled={pending}>
      <legend>Пакетный экспорт · {selectedBatch.length}</legend>
      <label>Режим пакета<select value={batchMode} onChange={(event) => setBatchMode(event.target.value)}>
        <option value="original">Без меток (оригиналы)</option>
        <option value="annotated">С метками и подписями</option>
      </select></label>
      {batchMode === "annotated" && <div className="media-batch-layers">
        {Object.entries({ ...MEDIA_EXPORT_LAYERS, scale_bar: "Линейка в пикселях" }).map(([key, label]) =>
          <label key={key}><input type="checkbox" checked={batchOptions[key]}
            onChange={(event) => setBatchOptions({ ...batchOptions, [key]: event.target.checked })} /> {label}</label>)}
      </div>}
      <button className="primary-button" type="button" onClick={() => save(exportBatch,
        selectedBatch.map(({ media_asset_id }) => media_asset_id), batchMode === "annotated" ? batchOptions : null)}>
        Выгрузить выбранные
      </button>
    </fieldset>}
    {pending && !image && openId && <p role="status">Загружаю снимок…</p>}
    {status && <p role={status.error ? "alert" : "status"}>{status.error || status.notice}</p>}
    {image && <>
      {mediaLinks && <div className="point-row-actions media-attachment-tools">
        <button type="button" className="outline-button" aria-pressed={attachment} disabled={pending || drawing}
          onClick={() => setAttachment(!attachment)}>Медиа и привязка</button>
        <button type="button" className="outline-button" disabled={pending} onClick={() => { setDrawing(!drawing); setAttachment(true); }}>
          {drawing ? "Отменить выделение" : "Выделить область"}
        </button>
        {drawing && <label>Форма области <select value={shape} disabled={pending} onChange={(event) => setShape(event.target.value)}>
          <option value="rectangle">Прямоугольник</option><option value="square">Квадрат</option>
        </select></label>}
      </div>}
      {drawing && <p role="status">Протяните область на изображении.</p>}
      <div className={showAnnotationList ? `media-with-points${inspectPoint || attachment ? " media-with-inspector" : ""}` : undefined}>
        {showAnnotationList && <section aria-label="Точки снимка">
          <ul className="sample-items">{image.annotations.map((item) => <li key={item.spatial_annotation_id}>
            <button className="outline-button" type="button" aria-pressed={focus?.spatial_annotation_id === item.spatial_annotation_id}
              disabled={pending} onClick={() => { setDrawing(false); setFocus({ ...item }); }}>{item.point_name || item.label || (item.geometry_kind === "point" ? "Точка" : "Область")}</button>
          </li>)}</ul>
        </section>}
        <div>
          <MediaViewer key={openId} image={image} alt={images.find(({ media_asset_id }) => media_asset_id === openId)?.thin_section_id === null
            ? "Снимок образца" : undefined} loadRegion={(region) => previewMedia(openId, region)} focus={focus}
            onFocusAnnotation={showPoints&&!drawing&&!pending?item=>{setFocus({...item});}:undefined}
            onPlace={drawing && !pending ? saveRegion : undefined} shape={shape} annotations={image.annotations.filter((item) => !exportRendered ||
              (renderOptions[item.geometry_kind === "point" ? "points" : "regions"] && !excludedAnnotations.includes(item.spatial_annotation_id))).map((item) => ({
            ...item, id: item.spatial_annotation_id, kind: item.geometry_kind, highlighted:focus?.spatial_annotation_id===item.spatial_annotation_id, label: !exportRendered || renderOptions.labels ? item.point_name || item.label : null,
          }))} />
        </div>
        {attachment && focus && !drawing && <MediaAttachment key={focus.spatial_annotation_id} target={focus}
          images={images.filter((item) => item.media_asset_id !== openId)} actions={mediaLinks} previewMedia={previewMedia} reloadSample={reloadSample} />}
        {attachment && (!focus || drawing) && <p className="media-attachment">Выберите точку или выделите область на снимке.</p>}
        {!attachment && inspectPoint && <ThinSectionLinks key={focus.analytical_point_id} point={focus} actions={pointLinks} />}
      </div>
      {showPoints && !showAnnotationList && <p>На снимке нет сохранённых точек или областей.</p>}
      {(exportRendered || addPublication) && <fieldset className="media-export-options">
        <legend>PNG с метками и подписями</legend>
        {Object.entries(MEDIA_EXPORT_LAYERS).map(([key, label]) =>
          <label key={key}><input type="checkbox" checked={renderOptions[key]} disabled={pending}
            onChange={(event) => setRenderOptions({ ...renderOptions, [key]: event.target.checked })} /> {label}</label>)}
        {image.annotations.length > 0 && <details className="media-export-annotations">
          <summary>Выбрать метки</summary>
          {image.annotations.map((item) => <label key={item.spatial_annotation_id}>
            <input type="checkbox" disabled={pending || !renderOptions[item.geometry_kind === "point" ? "points" : "regions"]}
              checked={!excludedAnnotations.includes(item.spatial_annotation_id)} onChange={(event) => setExcludedAnnotations((previous) =>
                event.target.checked ? previous.filter((id) => id !== item.spatial_annotation_id) : [...previous, item.spatial_annotation_id])} />
            {item.point_name || item.label || "Метка"}
          </label>)}
        </details>}
        {renderOptions.scale_bar && <div className="media-export-scale sample-form">
          <label>Единица линейки<select value={scaleUnit} disabled={pending} onChange={(event) => setScaleUnit(event.target.value)}>
            <option value="px">Пиксели оригинала</option><option value="µm">мкм</option><option value="mm">мм</option><option value="cm">см</option>
          </select></label>
          {calibrated && <>
            <label>Известная горизонтальная длина<input type="number" step="any" min="0" value={referenceLength} disabled={pending}
              onChange={(event) => setReferenceLength(event.target.value)} /></label>
            <label>Длина этого отрезка в пикселях оригинала<input type="number" step="any" min="0" max={image.width_px} value={referencePixels} disabled={pending}
              onChange={(event) => setReferencePixels(event.target.value)} /></label>
          </>}
        </div>}
        <div className="point-row-actions">
          {exportRendered && <button className="outline-button" type="button" disabled={pending || (calibrated && !calibrationReady)}
            onClick={() => save(exportRendered, images.find(({ media_asset_id }) => media_asset_id === openId), annotatedOptions())}>
            Выгрузить с разметкой
          </button>}
          {addPublication && <button className="outline-button" type="button" disabled={pending || (calibrated && !calibrationReady)}
            onClick={() => save(addPublication, images.find(({ media_asset_id }) => media_asset_id === openId), annotatedOptions())}>
            Добавить снимок с разметкой в пакет
          </button>}
        </div>
      </fieldset>}
    </>}
  </>;
}

function MediaImportReview({ plan, initialPath, preview, onBack, onSaveDraft, onCommit, pending }) {
  const [selectedId, setSelectedId] = useState(() =>
    plan.items.find((item) => item.source_path === initialPath)?.media_asset_id ?? plan.items[0].media_asset_id);
  const selected = plan.items.find((item) => item.media_asset_id === selectedId);
  const [loaded, setLoaded] = useState(null);
  useEffect(() => {
    let current = true;
    preview(selected.source_path, undefined, selected.source_fingerprint)
      .then((image) => {
        if (image.source_fingerprint !== selected.source_fingerprint) throw new Error("Изображение изменилось. Добавьте файл заново.");
        if (current) setLoaded({ selected, image });
      })
      .catch((error) => { if (current) setLoaded({ selected, error: error.message }); });
    return () => { current = false; };
  }, [selected, preview]);

  const previewState = loaded?.selected === selected ? loaded : null;
  const groups = new Map();
  let placementCount = 0;
  let exceptionCount = 0;
  for (const item of plan.items) {
    const key = JSON.stringify([item.sample_name, item.thin_section_name]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(item);
    placementCount += item.placements.length;
    exceptionCount += item.placements.filter((point) => point.cross_sample_exception_reason).length;
  }
  const unplaced = plan.unplaced_points || [];
  const mediaLinks = plan.media_links || [];
  const assets = new Map(plan.items.map((item) => [item.media_asset_id, item]));
  const placements = new Map(plan.items.flatMap((item) => item.placements.map((point) => [point.spatial_annotation_id, { item, point }])));
  const selectedLinks = mediaLinks.filter((link) => link.media_asset_id === selectedId || placements.get(link.spatial_annotation_id).item === selected);
  return <>
    <h3>Проверка перед импортом</h3>
    <div className="media-review">
      <aside className="sample-card media-review-files" aria-label="Файлы пакета">
        <h4>Файлы пакета</h4>
        {[...groups].map(([key, items]) => <section key={key}>
          <h5>{[items[0].sample_name, items[0].thin_section_name].filter(Boolean).join(" · ")}</h5>
          <ul className="media-review-list">{items.map((item) => <li key={item.media_asset_id}>
            <button className="outline-button" type="button" aria-label={`Показать снимок ${item.display_name}`}
              aria-pressed={selected === item} onClick={() => setSelectedId(item.media_asset_id)}>
              <span>{item.display_name}</span><small>{item.media_type}</small>
            </button>
          </li>)}</ul>
        </section>)}
      </aside>
      <div className="project-search-table media-review-table"><table>
        <thead><tr><th>Файл</th><th>Образец</th><th>Шлиф</th><th>Тип</th><th>Размещено точек</th><th>Связи фото</th><th>Исключения</th></tr></thead>
        <tbody>{plan.items.map((item) => <tr key={item.media_asset_id} className={selected === item ? "marked" : undefined}>
          <td><button className="outline-button" type="button" aria-pressed={selected === item}
            onClick={() => setSelectedId(item.media_asset_id)}>{item.display_name}</button></td>
          <td>{item.sample_name}</td><td>{item.thin_section_name ?? "Без шлифа"}</td><td>{item.media_type}</td>
          <td>{item.placements.length}</td><td>{mediaLinks.filter((link) => link.media_asset_id === item.media_asset_id).length}</td>
          <td>{item.placements.filter((point) => point.cross_sample_exception_reason).length}</td>
        </tr>)}</tbody>
      </table>
        {plan.items.some((item) => item.thin_section_name && !item.placements.length) && <p>В пакете есть изображения без размещённых точек.</p>}
      </div>
      <aside className="media-review-inspector" aria-label="Выбранный снимок">
        <section className="sample-card">
          <h4>{selected.display_name}</h4>
          {previewState?.error && <p role="alert">{previewState.error}</p>}
          {!previewState && <p role="status">Загружается предпросмотр…</p>}
          {previewState?.image && <MediaViewer key={selectedId} image={previewState.image}
            alt={selected.thin_section_name === null ? "Снимок образца" : undefined}
            annotations={selected.placements.map((point) => ({ ...point.geometry, id: point.spatial_annotation_id, label: point.point_name }))} />}
          {selected.thin_section_name && <h5>Размещённые точки ({selected.placements.length})</h5>}
          {selected.thin_section_name && (selected.placements.length === 0 ? <p>На снимке нет размещённых точек.</p> :
            <ul className="media-review-list">{selected.placements.map((point) => <li key={point.spatial_annotation_id}>
              {point.point_name} · {point.point_sample_name}
            </li>)}</ul>)}
          {selected.placements.filter((point) => point.cross_sample_exception_reason).map((point) =>
            <p className="media-review-exception" key={point.spatial_annotation_id}>
              {selected.display_name} · {point.point_sample_name} / {point.point_name} · {point.cross_sample_exception_reason}
            </p>)}
          {selectedLinks.length > 0 && <>
            <h5>Связи детальных фото ({selectedLinks.length})</h5>
            <ul className="media-review-list">{selectedLinks.map((link) => {
              const { item, point } = placements.get(link.spatial_annotation_id);
              const photo = assets.get(link.media_asset_id);
              return <li key={`${link.media_asset_id}:${link.spatial_annotation_id}`}>
                {photo.display_name} → {item.display_name} · {point.point_name}
              </li>;
            })}</ul>
          </>}
        </section>
        {unplaced.length > 0 && <section className="sample-card media-import-warning">
          <h4>Неразмещённые точки ({unplaced.length})</h4>
          <ul className="media-review-list">{unplaced.map((point) => <li key={`${point.analytical_point_id}-${point.thin_section_name}`}>
            {point.sample_name} · {point.thin_section_name} · {point.point_name}
          </li>)}</ul>
          <p>Эти точки сохранят существующие связи с анализами.</p>
        </section>}
      </aside>
    </div>
    <footer className="sample-card media-review-footer">
      <dl aria-label="Сводка пакета">
        <div><dt>Снимки</dt><dd>{plan.items.length}</dd></div>
        <div><dt>Размещения</dt><dd>{placementCount}</dd></div>
        <div><dt>Связи фото</dt><dd>{mediaLinks.length}</dd></div>
        <div><dt>Исключения</dt><dd>{exceptionCount}</dd></div>
        <div><dt>Неразмещённые точки</dt><dd>{unplaced.length}</dd></div>
      </dl>
      <div className="point-row-actions">
        <button className="outline-button" type="button" disabled={pending} onClick={onBack}>Назад к назначению</button>
        {onSaveDraft && <button className="outline-button" type="button" disabled={pending} onClick={onSaveDraft}>Сохранить черновик</button>}
        <button className="primary-button" type="button" disabled={pending} onClick={onCommit}>
          {unplaced.length > 0 ? "Завершить без неразмещённых точек" : "Импортировать изображения"}
        </button>
      </div>
    </footer>
  </>;
}

export function MediaImport({ actions, onCancel, onDone }) {
  const [files, setFiles] = useState([]);
  const [photoLinks, setPhotoLinks] = useState([]);
  const [samples, setSamples] = useState([]);
  const [sampleId, setSampleId] = useState("");
  const [newSample, setNewSample] = useState("");
  const [section, setSection] = useState("");
  const [context, setContext] = useState(null);
  const [activePath, setActivePath] = useState("");
  const [image, setImage] = useState(null);
  const [pointId, setPointId] = useState("");
  const [pointSampleId, setPointSampleId] = useState("");
  const [pointContext, setPointContext] = useState(null);
  const [exceptionReason, setExceptionReason] = useState("");
  const [exceptionNote, setExceptionNote] = useState("");
  const [exceptionPreview, setExceptionPreview] = useState(null);
  const [shape, setShape] = useState("point");
  const [plan, setPlan] = useState(null);
  const [draft, setDraft] = useState(null);
  const [activeDraftFingerprint, setActiveDraftFingerprint] = useState(null);
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const pickedSample = samples.find(({ sample_id }) => sample_id === sampleId);
  const sampleName = pickedSample?.sample_name || newSample.trim();
  const active = files.find(({ source_path }) => source_path === activePath);
  const needsSection = files.some((item) => !item.withoutSection);
  const linkTargets = files.filter((item) => item !== active).flatMap((item) =>
    item.placements.map((placement) => ({
      source_fingerprint: item.source_fingerprint,
      analytical_point_id: placement.analytical_point_id,
      name: `${item.display_name} · ${placement.pointLabel}`,
    })));
  const points = pointSampleId ? (pointContext?.sample_id === pointSampleId ? pointContext.points : [])
    : context?.sample_id === sampleId ? context.points : [];
  const assignedPoints = new Set(files.flatMap((item) => item.placements.map((placement) => placement.analytical_point_id)));
  const orderedPoints = [...points].sort((a, b) => Number(Boolean(a.placed || assignedPoints.has(a.analytical_point_id))) -
    Number(Boolean(b.placed || assignedPoints.has(b.analytical_point_id))));
  const clearException = () => { setExceptionPreview(null); setExceptionReason(""); setExceptionNote(""); };
  useEffect(() => {
    if (!actions.loadDraft) return;
    let alive = true;
    actions.loadDraft().then((saved) => { if (alive) setDraft(saved); })
      .catch((caught) => { if (alive) setError(caught.message); });
    return () => { alive = false; };
  }, [actions.loadDraft]);
  useEffect(() => {
    let alive = true;
    actions.samples().then((items) => { if (alive) setSamples(items); })
      .catch((caught) => { if (alive) setError(caught.message); });
    return () => { alive = false; };
  }, [actions.samples]);
  useEffect(() => {
    if (!sampleId || sampleId === "new") return;
    let alive = true;
    actions.sample(sampleId).then((item) => { if (alive) setContext(item); })
      .catch((caught) => { if (alive) setError(caught.message); });
    return () => { alive = false; };
  }, [actions.sample, sampleId]);
  useEffect(() => {
    if (!pointSampleId) return;
    let alive = true;
    actions.sample(pointSampleId).then((item) => { if (alive) setPointContext(item); })
      .catch((caught) => { if (alive) setError(caught.message); });
    return () => { alive = false; };
  }, [actions.sample, pointSampleId]);
  const perform = async (task) => {
    setPending(true);
    setError("");
    setNotice("");
    try { await task(); }
    catch (caught) { setError(caught.message); }
    finally { setPending(false); }
  };
  const addImages = (inspection) => {
    setFiles((current) => {
      const seen = new Set(current.map(({ source_fingerprint }) => source_fingerprint));
      const added = inspection.items.flatMap((item) => {
        if (seen.has(item.source_fingerprint)) return [];
        seen.add(item.source_fingerprint);
        return [{ ...item, media_type: "BSE", placements: [] }];
      });
      return [...current, ...added];
    });
  };
  const pick = () => perform(async () => {
    const paths = await actions.pick();
    if (paths.length) addImages(await actions.inspect(paths));
  });
  const pickFolder = () => perform(async () => {
    const path = await actions.pickFolder();
    if (!path) return;
    const inspection = await actions.inspectFolder(path);
    if (inspection.items.length) addImages(inspection);
    else setNotice("В выбранной папке нет поддерживаемых изображений.");
  });
  const restoreDraft = () => {
    const saved = draft.plan;
    const first = saved.items[0];
    const target = first.sample_target;
    setSampleId(target?.mode === "new" ? "new" : target?.sample_id || samples.find((sample) => sample.sample_name === first.sample_name)?.sample_id || "new");
    setNewSample(first.sample_name);
    setSection(saved.items.find((item) => item.thin_section_name)?.thin_section_name ?? "");
    setFiles(saved.items.map((item) => ({ ...item, withoutSection: item.thin_section_name === null,
      placements: item.placements.map((placement) => ({ ...placement, pointLabel: placement.point_name })) })));
    const placements = new Map(saved.items.flatMap((item) => item.placements.map((point) => [point.spatial_annotation_id, { item, point }])));
    const assets = new Map(saved.items.map((item) => [item.media_asset_id, item]));
    setPhotoLinks((saved.media_links || []).map((link) => {
      const { item, point } = placements.get(link.spatial_annotation_id);
      return { photo_fingerprint: assets.get(link.media_asset_id).source_fingerprint,
        source_fingerprint: item.source_fingerprint, analytical_point_id: point.analytical_point_id };
    }));
    setActiveDraftFingerprint(draft.fingerprint);
    setPlan(saved);
    setNotice("Черновик восстановлен.");
  };
  const pickPreview = (item) => perform(async () => {
    setImage(null);
    setActivePath(item.source_path);
    const preview = await actions.preview(item.source_path);
    if (preview.source_fingerprint !== item.source_fingerprint) throw new Error("Изображение изменилось. Добавьте файл заново.");
    setImage(preview);
  });
  const changeFile = (path, changes) => setFiles((current) => current.map((item) => item.source_path === path ? { ...item, ...changes } : item));
  const changeSample = (value) => {
    setSampleId(value);
    setPointId("");
    setPointSampleId("");
    clearException();
  };
  const place = (geometry, reason = null) => {
    const placements = active.placements.filter((item) => item.analytical_point_id !== pointId);
    changeFile(activePath, { placements: [...placements, { analytical_point_id: pointId, geometry,
      pointLabel: points.find(({ analytical_point_id }) => analytical_point_id === pointId)?.point_name,
      cross_sample_exception_reason: reason }] });
  };
  const review = () => perform(async () => {
    setPlan(await actions.plan(files.map((item) => ({
      source_path: item.source_path, expected_source_fingerprint: item.source_fingerprint, ownership_mode: "managed_copy",
      media_type: item.media_type, sample_name: sampleName, thin_section_name: item.withoutSection ? null : section.trim(),
      placements: item.placements.map(({ analytical_point_id, geometry, cross_sample_exception_reason }) =>
        ({ analytical_point_id, geometry, cross_sample_exception_reason })),
      attach_to_placements: photoLinks.filter((link) => link.photo_fingerprint === item.source_fingerprint)
        .map(({ source_fingerprint, analytical_point_id }) => ({ source_fingerprint, analytical_point_id })),
      sample_target: { mode: sampleId === "new" ? "new" : "existing", sample_id: sampleId === "new" ? null : sampleId },
    }))));
  });
  return <section className="sample-workspace media-import">
    <div className="sample-header"><h2>Импорт снимков образцов и шлифов</h2>
      <button className="outline-button" type="button" disabled={pending} onClick={onCancel}>К изображениям</button></div>
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {!plan && !files.length && draft?.plan && <button type="button" className="outline-button" disabled={pending} onClick={restoreDraft}>Восстановить черновик</button>}
    {!plan && !files.length && draft?.issue && <p role="alert">{draft.issue}</p>}
    {plan ? <MediaImportReview plan={plan} initialPath={activePath} preview={actions.preview} pending={pending}
        onBack={() => setPlan(null)}
        onSaveDraft={actions.saveDraft && (() => perform(async () => {
          const saved = await actions.saveDraft(plan, draft?.fingerprint ?? null);
          setDraft({ ...saved, plan });
          setActiveDraftFingerprint(saved.fingerprint);
          setNotice("Черновик сохранён.");
        }))}
        onCommit={() => perform(async () => onDone(await actions.commit(plan, activeDraftFingerprint)))} />
    : <div className="sample-overview">
      <section className="sample-card">
        <h3>Файлы, образец и шлиф</h3>
        <div className="point-row-actions">
          <button className="outline-button" type="button" disabled={pending} onClick={pick}>Выбрать изображения</button>
          {actions.pickFolder && <button className="outline-button" type="button" disabled={pending} onClick={pickFolder}>Добавить папку</button>}
        </div>
        <div className="sample-form">
          <label>Физический образец <select value={sampleId} disabled={pending || assignedPoints.size > 0 || Boolean(exceptionPreview)} onChange={(event) => changeSample(event.target.value)}>
            <option value="">Выберите образец</option>
            {samples.map((item) => <option value={item.sample_id} key={item.sample_id}>{item.sample_name}</option>)}
            <option value="new">Новый образец</option>
          </select></label>
          {assignedPoints.size > 0 && <p>Для смены образца сначала снимите предварительные привязки.</p>}
          {sampleId === "new" && <label>Имя нового образца<input value={newSample} disabled={pending || assignedPoints.size > 0 || Boolean(exceptionPreview)} maxLength={200} onChange={(event) => setNewSample(event.target.value)} /></label>}
          {needsSection && <label>Имя шлифа<input list="sample-thin-sections" value={section} maxLength={200} disabled={pending}
            onChange={(event) => setSection(event.target.value)} /></label>}
          <datalist id="sample-thin-sections">{(context?.sample_id === sampleId ? context.thin_sections : []).map((item) =>
            <option key={item.thin_section_id} value={item.thin_section_name} />)}</datalist>
        </div>
        <ul className="sample-items media-items">{files.map((item) => <li key={item.source_path}>
          <button className="outline-button" type="button" aria-pressed={activePath === item.source_path} disabled={pending || Boolean(exceptionPreview)}
            onClick={() => pickPreview(item)}>{item.display_name}</button>
          <label>Тип <select value={item.media_type} disabled={pending} onChange={(event) => {
            const media_type = event.target.value;
            changeFile(item.source_path, { media_type, withoutSection: SAMPLE_PHOTO_TYPES.includes(media_type) && item.withoutSection });
          }}>
            {["BSE", "PPL", "XPL", "Полевое фото", "Ручной образец", "Аналитические точки", "Другое"].map((type) => <option key={type}>{type}</option>)}
          </select></label>
          {SAMPLE_PHOTO_TYPES.includes(item.media_type) && <label className="media-without-section">
            <input type="checkbox" checked={Boolean(item.withoutSection)}
              disabled={pending || Boolean(exceptionPreview) || item.placements.length > 0 || photoLinks.some((link) => link.photo_fingerprint === item.source_fingerprint)}
              onChange={(event) => changeFile(item.source_path, { withoutSection: event.target.checked })} /> Без шлифа
          </label>}
          <button className="outline-button" type="button" disabled={pending || Boolean(exceptionPreview)} onClick={() => {
            if (item.source_path === activePath) { setActivePath(""); setImage(null); }
            setFiles((current) => current.filter(({ source_path }) => source_path !== item.source_path));
            setPhotoLinks((current) => current.filter((link) =>
              link.photo_fingerprint !== item.source_fingerprint && link.source_fingerprint !== item.source_fingerprint));
          }}>Убрать</button>
        </li>)}</ul>
        <button className="primary-button" type="button" disabled={pending || !sampleId || !sampleName || (needsSection && !section.trim()) || !files.length || Boolean(exceptionPreview)}
          onClick={review}>Проверить импорт изображений</button>
      </section>
      <section className="sample-card">
        <h3>{active?.withoutSection ? "Предпросмотр снимка" : "Точки на изображении"}</h3>
        {!image && <p>Выберите файл для предпросмотра.</p>}
        {image && active?.withoutSection && <MediaViewer key={activePath} image={image} annotations={[]} alt="Снимок образца" />}
        {image && active && !active.withoutSection && <>
          <div className="sample-form">
            <label>Образец аналитической точки<select value={pointSampleId} disabled={pending}
              onChange={(event) => { setPointSampleId(event.target.value); setPointId(""); clearException(); }}>
              <option value="">Текущий образец</option>
              {samples.filter((item) => item.sample_id !== sampleId).map((item) =>
                <option value={item.sample_id} key={item.sample_id}>{item.sample_name}</option>)}
            </select></label>
            <label>Аналитическая точка<select value={pointId} disabled={pending} onChange={(event) => { setPointId(event.target.value); clearException(); }}>
              <option value="">Без привязки</option>
              {orderedPoints.map((point) => <option key={point.analytical_point_id} value={point.analytical_point_id}>{point.point_name}</option>)}
            </select></label>
            <label>Геометрия<select value={shape} disabled={Boolean(exceptionPreview)} onChange={(event) => setShape(event.target.value)}>
              <option value="point">Точка</option><option value="rectangle">Прямоугольник</option><option value="square">Квадрат</option>
            </select></label>
          </div>
          {pointId && <p>Щёлкните на изображении для точки или протяните область.</p>}
          <MediaViewer key={activePath} image={image} shape={shape}
            loadRegion={(region) => actions.preview(activePath, region, image.source_fingerprint)}
            onPlace={pointId && !pending ? (geometry) => { if (pointSampleId) setExceptionPreview(geometry); else place(geometry); } : undefined}
            annotations={[...active.placements.map((item) => ({ ...item.geometry, id: item.analytical_point_id, label: item.pointLabel })),
              ...(exceptionPreview ? [{ ...exceptionPreview, id: "cross-sample-preview", label: "Предпросмотр", provisional: true }] : [])]} />
          {pointSampleId && pointId && <fieldset className="sample-form media-import-warning">
            <legend>Выбор точки другого образца</legend>
            <p>Образец изображения: {sampleName}. Образец точки: {samples.find((sample) => sample.sample_id === pointSampleId)?.sample_name}.</p>
            <label>Причина исключения<select value={exceptionReason} disabled={pending} onChange={(event) => setExceptionReason(event.target.value)}>
              <option value="">Выберите причину</option><option>Изображение охватывает другой образец</option>
              <option>Ошибка атрибуции образца</option><option>Другая причина</option>
            </select></label>
            <label>Комментарий к исключению<textarea value={exceptionNote} maxLength={500} disabled={pending}
              onChange={(event) => setExceptionNote(event.target.value)} /></label>
            <div><button className="primary-button" type="button" disabled={pending || !exceptionPreview || !exceptionReason || (exceptionReason === "Другая причина" && !exceptionNote.trim())}
              onClick={() => { place(exceptionPreview, [exceptionReason, exceptionNote.trim()].filter(Boolean).join(": ")); clearException(); }}>
              Подтвердить исключение и сохранить связь
            </button><button className="outline-button" type="button" onClick={() => { setPointSampleId(""); setPointId(""); clearException(); }}>
              Вернуться к точкам образца
            </button></div>
          </fieldset>}
          <ul className="sample-items">{active.placements.map(({ analytical_point_id: id, pointLabel }) => <li key={id}>
            <span>{pointLabel}</span>
            <button className="outline-button" type="button" disabled={pending} onClick={() => {
              changeFile(activePath, { placements: active.placements.filter((item) => item.analytical_point_id !== id) });
              setPhotoLinks((current) => current.filter((link) =>
                link.source_fingerprint !== active.source_fingerprint || link.analytical_point_id !== id));
            }}>Снять предварительную привязку</button>
          </li>)}</ul>
          {linkTargets.length > 0 && <fieldset className="sample-form media-import-links" disabled={pending || Boolean(exceptionPreview)}>
            <legend>Привязать этот снимок к размещениям</legend>
            {linkTargets.map(({ source_fingerprint, analytical_point_id, name }) => {
              const photo_fingerprint = active.source_fingerprint;
              const matches = (link) => link.photo_fingerprint === photo_fingerprint
                && link.source_fingerprint === source_fingerprint && link.analytical_point_id === analytical_point_id;
              return <label key={`${source_fingerprint}:${analytical_point_id}`}>
                <input type="checkbox" checked={photoLinks.some(matches)} onChange={(event) => {
                  const checked = event.target.checked;
                  setPhotoLinks((current) => checked ? [...current, { photo_fingerprint, source_fingerprint, analytical_point_id }]
                    : current.filter((link) => !matches(link)));
                }} /> {name}
              </label>;
            })}
          </fieldset>}
        </>}
      </section>
    </div>}
  </section>;
}

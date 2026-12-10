import { useEffect, useState } from "react";
import { PointLinks } from "./PointLinks";
import { PointRegistry } from "./PointRegistry";
import { MediaGallery } from "./MediaWorkspace";
import "./sampleWorkspace.css";

const TABS = ["Обзор", "Полевые данные", "Источники", "Точки", "Шлифы", "Изображения", "Заметки"];
const FIELDS = {
  locality: "Местонахождение или обнажение",
  storage: "Хранение",
  collection_position: "Положение отбора",
  collector: "Собрал",
  collection_date: "Дата отбора",
};

export function SampleWorkspace({ viewMemory, loadSamples, loadSample, saveContext, addNote, onOpenAnalyses, busy, pointLinks,
  initialTab = "Обзор", onImportMedia, previewMedia, exportOriginal, exportRendered, exportBatch, addPublication, mediaLinks,
  pointLinkScope, onClearPointLinkScope, initialSampleId = "", loadPointRegistry, onAddPointSelection, onPlotPointAnalyses, onPlotPoints }) {
  const [samples, setSamples] = useState(null);
  const [sampleId, setSampleId] = useState(initialSampleId || viewMemory?.sampleId || "");
  const [sample, setSample] = useState(null);
  const [registryRevision, setRegistryRevision] = useState(0);
  const [registryPointId, setRegistryPointId] = useState("");
  // A cached card is only a loading aid; actions remain unavailable until
  // the live project read finishes. No cached scientific counts are applied.
  const [cachedCard, setCachedCard] = useState(null);
  const rememberCard = (item) => {
    if (!viewMemory || !item) return;
    const cards = viewMemory.cards || (viewMemory.cards = new Map());
    cards.delete(item.sample_id);
    cards.set(item.sample_id, {sample_id:item.sample_id, sample_name:item.sample_name});
    while (cards.size > 12) cards.delete(cards.keys().next().value);
  };
  const [tab, setTab] = useState(() => initialSampleId || initialTab !== "Обзор" ? initialTab : viewMemory?.tab || initialTab);
  const [preferredImageGroup, setPreferredImageGroup] = useState("");
  const [thinSectionId, setThinSectionId] = useState("");
  const [thinSectionQuery, setThinSectionQuery] = useState("");
  const showThinSectionList = initialTab === "Изображения";
  useEffect(() => {
    if (viewMemory) Object.assign(viewMemory, { sampleId, tab });
  }, [viewMemory, sampleId, tab]);
  const [error, setError] = useState("");
  const [draft, setDraft] = useState(null);
  const [name, setName] = useState("");
  const [body, setBody] = useState("");
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    let active = true;
    loadSamples(showThinSectionList).then((items) => {
      if (!active) return;
      setSamples(items);
      setSampleId((currentId) => currentId || items[0]?.sample_id || "");
    }).catch((caught) => { if (active) setError(caught.message); });
    return () => { active = false; };
  }, [loadSamples, showThinSectionList]);
  useEffect(() => {
    if (!sampleId) return;
    let active = true;
    setCachedCard(viewMemory?.cards?.get(sampleId) || null);
    loadSample(sampleId).then((item) => {
      if (active) { setSample(item); rememberCard(item); setCachedCard(null); }
    }).catch((caught) => { if (active) { setError(caught.message); setCachedCard(null); } });
    return () => { active = false; };
  }, [loadSample, sampleId]);
  const current = sample?.sample_id === sampleId ? sample : null;
  const reloadSample = async () => {
    const refreshed = await loadSample(sampleId);
    setSample((item) => item?.sample_id === refreshed.sample_id ? refreshed : item);
    setRegistryRevision(revision => revision + 1);
  };
  const chooseSample = (id) => {
    onClearPointLinkScope?.();
    setDraft(null);
    setName("");
    setBody("");
    setPreferredImageGroup("");
    setSampleId(id);
    setThinSectionId("");
    setRegistryPointId("");
    setTab(initialTab);
    setError("");
  };
  const openRegistryPoint = point => {
    setRegistryPointId(point.analytical_point_id);
    setSampleId(point.sample_id);
    setTab("Точки");
    setError("");
  };
  const save = async (event) => {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      const context = await saveContext(current.sample_id, draft, current.context.revision);
      setSample((item) => ({ ...item, context }));
      setDraft(null);
    } catch (caught) {
      setError(caught.message);
    } finally {
      setSaving(false);
    }
  };
  const saveNote = async (event) => {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      const note = await addNote(current.sample_id, name, body);
      setSample((item) => ({ ...item, notes: [note, ...item.notes] }));
      setBody("");
    } catch (caught) {
      setError(caught.message);
    } finally {
      setSaving(false);
    }
  };
  const passport = current && <section className="sample-card">
    <header><h3>Паспорт образца</h3>
      {!draft && saveContext && <button className="outline-button" type="button" disabled={saving || busy}
        onClick={() => setDraft(Object.fromEntries(Object.keys(FIELDS).map((field) => [field, current.context[field]])))}>Редактировать паспорт</button>}
    </header>
    {draft ? <form className="sample-form" onSubmit={save}>
      {Object.entries(FIELDS).map(([field, label]) => <label key={field}>{label}
        <input type={field === "collection_date" ? "date" : "text"} maxLength={2000} value={draft[field]} disabled={saving}
          onChange={(event) => setDraft({ ...draft, [field]: event.target.value })} />
      </label>)}
      <div><button className="primary-button" type="submit" disabled={saving}>Сохранить паспорт</button>
        <button className="outline-button" type="button" disabled={saving} onClick={() => setDraft(null)}>Отмена</button></div>
    </form> : <dl>
      {Object.entries(FIELDS).map(([field, label]) => <div key={field}><dt>{label}</dt><dd>{current.context[field] || "—"}</dd></div>)}
      <div><dt>Sample ID</dt><dd>{current.sample_id}</dd></div>
    </dl>}
  </section>;
  const notes = current && <section className="sample-card">
    <h3>Заметки</h3>
    {current.notes.length ? <ul className="sample-notes">{current.notes.map((note) =>
      <li key={note.note_id}><p>{note.body}</p><small>{note.author} · <time dateTime={note.created_at}>{new Date(note.created_at).toLocaleString("ru-RU")}</time></small></li>)}
    </ul> : <p>У образца нет заметок.</p>}
    {addNote && <form className="sample-form" onSubmit={saveNote}>
      <label>Автор заметки<input value={name} maxLength={120} disabled={saving} onChange={(event) => setName(event.target.value)} /></label>
      <label>Текст заметки<textarea value={body} maxLength={10000} disabled={saving} onChange={(event) => setBody(event.target.value)} /></label>
      <div><button className="outline-button" disabled={saving || busy || !name.trim() || !body.trim()}>Добавить заметку</button></div>
    </form>}
  </section>;
  const sources = current && <ul className="sample-items">{current.sources.map((source) => <li key={source.source_id}>
    <span>{source.source_name} · {source.analysis_count}</span>
    <button className="outline-button" type="button" disabled={busy} onClick={() => onOpenAnalyses(current, source)}>Открыть анализы источника</button>
  </li>)}</ul>;
  const photoGroups = { "Полевые фото": [], "Шлифы": [], "Другие": [] };
  if (tab === "Обзор") {
    for (const image of current?.images || []) {
      const group = image.media_type === "Полевое фото" ? "Полевые фото" : image.thin_section_id ? "Шлифы" : "Другие";
      photoGroups[group].push(image);
    }
  }
  const imageGroup = photoGroups[preferredImageGroup]?.length ? preferredImageGroup
    : Object.keys(photoGroups).find(group => photoGroups[group].length);
  const activeSection = tab === "Изображения" && current?.thin_sections.find(item => item.thin_section_id === thinSectionId);
  const sectionFilter = thinSectionQuery.trim().toLowerCase();
  const sections = showThinSectionList && tab === "Изображения" ? (samples || []).flatMap(sample =>
    (sample.thin_sections || []).filter(item =>
      `${sample.sample_name} ${item.thin_section_name}`.toLowerCase().includes(sectionFilter))
      .map(item => ({ ...item, sample_id: sample.sample_id, sample_name: sample.sample_name }))) : [];
  const galleryImages = activeSection
    ? current.images.filter(image => image.thin_section_id === activeSection.thin_section_id) : current?.images;
  const gallery = current && <MediaGallery key={`${sampleId}:${imageGroup || activeSection?.thin_section_id || ""}`} images={galleryImages}
    visibleImages={imageGroup ? photoGroups[imageGroup] : galleryImages}
    openFirst={Boolean(imageGroup || activeSection)} previewMedia={previewMedia}
    showPoints pointLinks={pointLinks} mediaLinks={mediaLinks} reloadSample={reloadSample}
    exportOriginal={exportOriginal} exportRendered={exportRendered} exportBatch={exportBatch} addPublication={addPublication} />;
  return <section className="sample-workspace">
    <div className="sample-header">
      <div>
        <h2>{current ? `Образец ${current.sample_name}` : cachedCard?.sample_id === sampleId ? `Образец ${cachedCard.sample_name} · загрузка` : "Образцы"}</h2>
        {current && <p>Минералы: {current.minerals.length ? current.minerals.join(", ") : "не указаны"}</p>}
      </div>
      {samples?.length > 0 && <label>Образец <select value={sampleId} disabled={saving} onChange={event => chooseSample(event.target.value)}>
        {samples.map((item) => <option key={item.sample_id} value={item.sample_id}>{item.sample_name} · {item.analysis_count}</option>)}
      </select></label>}
      {initialTab === "Изображения" && onImportMedia && <button className="primary-button" type="button" disabled={busy}
        data-tour-target="image-import" onClick={onImportMedia}>Импорт изображений</button>}
    </div>
    {error && <p role="alert">{error}</p>}
    {!error && (!samples || (sampleId && !current)) && <p role="status">Загружаю образцы…</p>}
    {samples?.length === 0 && <p>В проекте ещё нет физических образцов. Назначьте образец выбранным анализам при подготовке импорта.</p>}
    {loadPointRegistry && tab === "Точки" && !pointLinkScope && <PointRegistry
      load={loadPointRegistry} samples={samples} revision={registryRevision} focusedId={registryPointId}
      onOpenPoint={openRegistryPoint} onAddSelection={onAddPointSelection} onPlotAnalyses={onPlotPointAnalyses}
      onPlotPoints={onPlotPoints} busy={busy} />}
    {current && <>
      <nav aria-label="Разделы образца" className="sample-tabs">
        {TABS.map((item) => <button type="button" key={item} data-tour-target={item === "Источники" || item === "Шлифы" || item === "Точки" ? "sample-tabs" : undefined} aria-current={tab === item ? "page" : undefined} onClick={() => setTab(item)}>{item}</button>)}
        <button type="button" disabled={busy || !current.analysis_count} onClick={() => onOpenAnalyses(current)}>Анализы · {current.analysis_count}</button>
      </nav>
      {tab === "Обзор" && <div className="sample-overview">
        <div>
          {passport}
          <section className="sample-card">
            <h3>Связанные данные</h3>
            <ul className="sample-items">
              <li><span>Анализы · {current.analysis_count}</span><button type="button" className="outline-button"
                disabled={busy || !current.analysis_count} onClick={() => onOpenAnalyses(current)}>Открыть анализы</button></li>
              {[["Точки", current.points.length], ["Шлифы", current.thin_sections.length], ["Источники", current.sources.length]].map(([label, count]) =>
                <li key={label}><span>{label} · {count}</span><button type="button" className="outline-button" onClick={() => setTab(label)}>Открыть {label.toLowerCase()}</button></li>)}
            </ul>
          </section>
          {notes}
        </div>
        <section className="sample-card"><h3>Изображения</h3>
          {imageGroup && <div className="sample-image-groups" role="group" aria-label="Категории изображений">
            {Object.entries(photoGroups).map(([group, images]) => <button type="button" key={group} className="outline-button"
              aria-pressed={group === imageGroup} disabled={!images.length} onClick={() => setPreferredImageGroup(group)}>
              {group} · {images.length}
            </button>)}
          </div>}
          {gallery}
        </section>
      </div>}
      {tab === "Полевые данные" && passport}
      {tab === "Заметки" && notes}
      {tab === "Источники" && <section className="sample-card"><h3>Источники</h3>{current.sources.length ? sources : <p>У образца нет связанных источников анализов.</p>}</section>}
      {tab === "Точки" && pointLinks && <PointLinks key={sampleId + registryPointId} sample={current} busy={busy} {...pointLinks}
        initialPointId={registryPointId}
        reloadSample={reloadSample} markedIds={pointLinkScope?.sampleId === sampleId ? pointLinkScope.analysisIds : null}
        onClearMarked={onClearPointLinkScope} />}
      {tab === "Шлифы" && <section className="sample-card"><h3>Шлифы</h3>{current.thin_sections.length ?
        current.thin_sections.map((item) => <details key={item.thin_section_id}>
          <summary>{item.thin_section_name}</summary>
          <MediaGallery images={current.images.filter((image) => image.thin_section_id === item.thin_section_id)}
            previewMedia={previewMedia} pointLinks={pointLinks} mediaLinks={mediaLinks} reloadSample={reloadSample}
            exportOriginal={exportOriginal} exportRendered={exportRendered} exportBatch={exportBatch} addPublication={addPublication} showPoints />
        </details>) : <p>У образца нет связанных шлифов.</p>}</section>}
      {tab === "Изображения" && <div className={showThinSectionList ? "thin-section-browser" : undefined}>
        {showThinSectionList && <aside className="sample-card thin-section-list" aria-label="Шлифы проекта">
          <h3>Шлифы проекта</h3>
          <label>Найти образец или шлиф
            <input type="search" value={thinSectionQuery} onChange={event => setThinSectionQuery(event.target.value)} />
          </label>
          {sections.length > 0 ? <ul className="sample-items">
            {sections.map(item => <li key={item.thin_section_id}>
                <button type="button" className="outline-button" disabled={saving}
                  aria-pressed={item.thin_section_id === thinSectionId} onClick={() => {
                    if (item.sample_id !== sampleId) chooseSample(item.sample_id);
                    setThinSectionId(item.thin_section_id);
                  }}>
                  <strong>{item.thin_section_name}</strong>
                  <span>{item.sample_name} · точек: {item.point_count}</span>
                </button>
              </li>)}
          </ul> : <p>{sectionFilter ? "Шлифы по этому запросу не найдены." : "В проекте пока нет шлифов."}</p>}
        </aside>}
        <section className="sample-card">
          <h3>{activeSection?.thin_section_name || "Изображения образца"}</h3>
          {activeSection && <button type="button" className="outline-button"
            onClick={() => setThinSectionId("")}>Все изображения образца</button>}
          {gallery}
        </section>
      </div>}
    </>}
  </section>;
}

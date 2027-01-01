import { useEffect, useRef, useState } from "react";

import { FILTERS, datasetKey, referenceKey, referencePreferences, referenceDisplayLabel, referenceColor } from "./referencePreferences";
import { compatibleWithPinned, conflictingSelectedVersion, versionGroups } from "./referenceVersions";
import { ReferenceVersionEvidence } from "./ReferenceVersionEvidence";
const message = error => error.message || String(error);
const EXCLUSION_LABELS={zero_denominator:"Нулевой знаменатель",negative_operand:"Отрицательная концентрация",calculation_out_of_range:"Число вне допустимой точности",oxide_basis_mismatch:"Исходный заголовок не подтверждает измеренный оксид",reference_formula_unmodelled_component:"Есть компоненты вне формульной модели; кислородный базис неполный",project_formula_unmodelled_component:"В проекте присутствуют положительные компоненты вне выбранной формулы или её входа; сравнение запрещено",reference_formula_element_basis_mismatch:"Нужны элементные массовые доли, не оксиды",below_detection_limit:"Ниже предела обнаружения",missing:"Нет измерения",iron_basis_mismatch:"Другая форма железа",unit_mismatch:"Несовместимые единицы",duplicate_measurements:"Неоднозначные измерения",reference_calculation_requires_individual_measurement:"Расчёт только по индивидуальному измерению",reference_formula_requires_mineral:"Формула только для минерала",reference_formula_component_basis_mismatch:"Другой набор исходных компонентов формулы",project_formula_component_basis_mismatch:"Различные наборы компонентов в расчётах проекта",project_formula_not_confirmed:"Нет подтверждённого актуального расчёта проекта",project_formula_outside_model:"Расчёт проекта вне области модели",reference_formula_outside_model:"Расчёт справочного состава вне области модели",reference_context_unconfirmed:"Не подтверждён аналитический контекст",analytical_context_mismatch:"Различные аналитические контексты",reference_value_not_measured:"Значение не является измерением",incompatible_iron_form:"Несовместимая форма Fe",outside_composition_domain:"Вне области состава",reference_calculation_unsupported:"Расчётная ось не поддержана",reference_phase_unverified:"Фаза источника не подтверждена",reference_phase_metadata_conflict:"Имена или группа фазы источника противоречат друг другу",reference_phase_model_mismatch:"Фаза источника несовместима с формульной моделью",reference_phase_model_unreviewed:"Формульная модель для этой фазы не проверена",project_phase_unconfirmed:"Подтвердите минерал при импорте (назначьте фазу или примите проверенное определение)",project_phase_metadata_conflict:"Назначение минерала противоречит исходной маркировке",project_phase_model_mismatch:"Подтверждённая фаза проекта несовместима с формулой",project_phase_model_unreviewed:"Эта версия формульной модели не проверена для сравнения"};
const BASIS_LABELS={"molar_Mg_over_Mg_plus_Fe2+":"Mg/(Mg+Fe²⁺), измеренное FeO",molar_Mg_over_Mg_plus_total_Fe:"Mg/(Mg+ΣFe), суммарное Fe как FeO"};
const reasonLabel=reason=>EXCLUSION_LABELS[reason]||reason;
export function referenceErrorMessage(error){const axes=error?.details?.axes;return `${error?.message||"Научный сервис не вернул результат."}${Array.isArray(axes)?": "+axes.map(axis=>`${axis.field}: ${reasonLabel(axis.reason)}`).join("; "):""}`;}
const supportedReferenceAxis=axis=>axis.field&&axis.unit&&(!axis.calculation&&!axis.formula||["mg_number","molar_cation_ratio"].includes(axis.calculation?.operation)||Boolean(axis.formula?.method_id&&axis.formula?.run_ids?.length));
const WARNING_LABELS = {
  shared_raw_source:"У выбранных наборов общий исходный файл.",
  cross_dataset_overlap_not_verified:"Совпадения анализов между наборами не проверены; не считайте их независимыми.",
  project_domain_unverified:"Для части анализов проекта материал не подтверждён; проверьте, что это минералы.",
  analytical_method_equivalence_not_established:"Эквивалентность аналитических методов не установлена.",
  explicit_origin_overlap:"Есть совпадающие исходные записи в разных наборах.",
  reference_observation_granularity_unknown:"Источник не уточняет, являются ли опубликованные составы отдельными точками или средними. Не считайте их независимыми измерениями.",
};

export function referenceRequest(config, data) {
  return { datasets:config.datasets, filters:{domain:"mineral",observation_kind:"measured",...config.filters}, axes:data.axes.map(({field,unit})=>({field,unit})),
    project_projection:data, project_query:data.projectQuery };
}

export function useReferenceProjection(api, config, data, permitted, panelId) {
  const [result, setResult] = useState(null);
  const signature = JSON.stringify([config, data?.projection_sha256]);
  const enabled = Boolean(api && config?.enabled && config.datasets.length);
  const unsupportedKind=Boolean(data?.axes?.some(axis=>axis.formula||axis.calculation)&&config?.filters?.observation_kind&&config.filters.observation_kind!=="measured");
  const needsPhase = Boolean(data?.axes?.some(axis=>axis.formula) && !config?.filters?.phase && !config?.filters?.phase_group);
  const supported = Boolean(!needsPhase && !unsupportedKind && permitted && data?.projectQuery && ["binary", "ternary", "ree_pattern", "spider"].includes(data.kind) &&
    data.axes.every(supportedReferenceAxis) &&
    !data.fields?.length);
  useEffect(() => {
    if (!enabled || !supported) return;
    let alive = true;
    api.project(referenceRequest(config,data)).then(response => {
      if (!alive) return;
      if (response.project_projection_sha256 !== data.projection_sha256 || !response.reference_projection_sha256 ||
          response.project_points?.length !== data.points.length || response.project_points.some((point, index) => point.analysis_id !== data.points[index].analysis_id) ||
          !Array.isArray(response.rows) || response.rows.length !== response.plottable_total) {
        throw new Error("Научный сервис вернул несовместимую проекцию справочных данных.");
      }
      const expected = config.expected?.[panelId];
      if (expected && (expected.project_projection_sha256 !== response.project_projection_sha256 || expected.reference_projection_sha256 !== response.reference_projection_sha256)) {
        throw new Error("Справочная проекция сохранённой раскладки изменилась. Скройте слой и снова включите для новой проверки.");
      }
      setResult({ signature, api, data, response });
    }).catch(error => { if (alive) setResult({ signature, api, data, error: message(error), code:error?.code, details:error?.details }); });
    return () => { alive = false; };
  }, [enabled, supported, signature, api, data, panelId]);
  if (!enabled) return { state: "off" };
  if (!data) return { state: "loading", note: "Ожидаю проекцию проекта…" };
  if (unsupportedKind) return {state:"blocked",note:"Расчётные оси требуют индивидуальных измерений. Для составов неизвестной гранулярности и средних используйте исходные оси."};
  if (needsPhase) return { state: "blocked", note: data.axes.some(axis=>axis.unit==="atom/S")?"Для atom/S явно выберите подтверждённую фазу сульфида. Это атомные отношения, не структурные APFU.":data.axes.some(axis=>axis.unit==="atom/P")?"Для atom/P явно выберите подтверждённый монацит или ксенотим. Это отношения на измеренный P, не структурные APFU.":"Для APFU явно выберите минерал или группу, к которым применима закреплённая формула проекта. Подтвердите минерал при импорте: совпадение компонентов и баланса не подтверждает идентичность фазы." };
  if (!supported) return { state: "blocked", note: "Литературное сравнение поддерживает измеренные оси, Mg# с явно выбранной формой Fe, молярные Al/Si и Mg/Si, подтверждённые формулы APFU, atom/P, atom/S, РЗЭ и спайдеры. Геометрические поля и неподдержанные расчёты исключаются." };
  const current = result?.signature === signature && result.api === api && result.data === data ? result : null;
  if (!current) return { state: "loading", note: "Сопоставляю опубликованные анализы…" };
  if (current.error) return { state: "blocked", note: current.error, code:current.code,
    densityAvailable:current.code==="REFERENCE_OVERLAY_LIMIT"&&Boolean(api?.density&&api?.densityRows&&data.kind==="binary"&&!data.fields?.length&&!config.expected?.[panelId]&&data.axes.every(axis=>!axis.calculation&&!axis.formula)&&["measured","aggregate"].includes(config.filters?.observation_kind||"measured")),
    details:current.details };
  return { state: "ready", projection: current.response };
}

export function ReferenceControl({ api, config, setConfig, onDatasets, disabled, scopePanels = [], presets = [], setPresets, onOpenLibrary }) {
  const block=useRef(null);
  useEffect(()=>{if(config.enabled && block.current)block.current.open=true;},[config.enabled]);
  const [catalog, setCatalog] = useState(null);
  const [status, setStatus] = useState("");
  const [pending, setPending] = useState(false);
  const [bundle, setBundle] = useState(null);
  const [draft, setDraft] = useState(config.filters || {});
  const [scopeId,setScopeId]=useState("");
  const [facetState,setFacetState]=useState(null);
  const [catalogSearch,setCatalogSearch]=useState("");
  const [presetName,setPresetName]=useState("");
  const scope=scopePanels.find(panel=>panel.id===scopeId)||scopePanels[0];
  const rawAxes=scope&&["binary","ternary"].includes(scope.kind)&&scope.axes.every(axis=>axis.field&&axis.unit&&!axis.calculation&&!axis.formula) ? scope.axes.map(({field,unit})=>({field,unit})) : null;
  const filters=referencePreferences({filters:draft}).filters;
  // Refresh actionable counts from the real catalog; never derive chemical compatibility in React.
  const facetSignature=JSON.stringify([catalog?.map(datasetKey),rawAxes,filters]);
  useEffect(()=>{
    if(!api.facets||!catalog)return;
    let live=true;
    const query=kind=>api.facets({filters:{...filters,domain:"mineral",observation_kind:kind},...(rawAxes?{axes:rawAxes}:{})});
    const timer=setTimeout(()=>Promise.all([query("measured"),query("aggregate"),query("unknown")]).then(([measured,aggregate,unknown])=>{
      if(live)setFacetState({signature:facetSignature,measured,aggregate,unknown});
    }).catch(error=>{if(live)setFacetState({signature:facetSignature,error:message(error)});}),220);
    return()=>{live=false;clearTimeout(timer);};
  },[api,facetSignature]);
  const facetsNow=facetState?.signature===facetSignature?facetState:null;
  const kind=filters.observation_kind||"measured";
  const applicable=facetsNow?.[kind];
  const currentCounts=new Map((applicable?.datasets||[]).map(item=>[datasetKey(item),item]));
  const measuredCounts=new Map((facetsNow?.measured?.datasets||[]).map(item=>[datasetKey(item),item]));
  const aggregateCounts=new Map((facetsNow?.aggregate?.datasets||[]).map(item=>[datasetKey(item),item]));
  const unknownCounts=new Map((facetsNow?.unknown?.datasets||[]).map(item=>[datasetKey(item),item]));
  const revisions=versionGroups(catalog||[]);
  const multiRelease=[...revisions.values()].some(items=>items.length>1);
  const compatible=compatibleWithPinned(applicable?.compatible_datasets||[],config.datasets,catalog||[],currentCounts,Boolean(rawAxes));
  const sumCount=(result,field)=>(result?.datasets||[]).reduce((sum,item)=>sum+(item[field]||0),0);
  useEffect(() => { setDraft(config.filters || {}); }, [config.filters]);
  useEffect(() => {
    let active = true;
    api.list().then(response => {
      if (active) { setCatalog(response.datasets); onDatasets(response.datasets); }
    }).catch(error => { if (active) setStatus(message(error)); });
    return () => { active = false; };
  }, [api, onDatasets]);
  const refresh = async install => {
    setStatus(""); setPending(true);
    try {
      if (install) {
        const path = await api.pick();
        if (!path) return;
        await api.install(path);
      }
      const response = await api.list(); setCatalog(response.datasets); onDatasets(response.datasets);
      setStatus(install ? "Справочный пакет проверен. Выберите его версию." : "Список обновлён.");
    } catch (error) { setStatus(message(error)); }
    finally { setPending(false); }
  };
  const chooseBundle=async folder=>{
    setPending(true);setStatus("");setBundle(null);
    try {const path=await api.pickBundle(folder);if(!path)return;
      const preview=await api.previewBundle(path);setBundle({path,preview});
    }catch(error){setStatus(message(error));}finally{setPending(false);}
  };
  const installBundle=async()=>{
    if(!bundle?.preview?.can_install||!bundle.preview.preview_sha256)return;
    setPending(true);setStatus("");
    try {const result=await api.installBundle(bundle.path,bundle.preview.preview_sha256);
      const response=await api.list();setCatalog(response.datasets);onDatasets(response.datasets);setBundle(null);
      setStatus(`Библиотека установлена: новых пакетов ${result.installed_count||0}.`);
    }catch(error){setStatus(message(error));}finally{setPending(false);}
  };
  const selected = new Set(config.datasets.map(datasetKey));
  const missing = config.datasets.filter(item => catalog && !catalog.some(d => datasetKey(d) === datasetKey(item)));
  const duplicateSelected=config.datasets.some(item=>{const data=(catalog||[]).find(d=>datasetKey(d)===datasetKey(item));return data&&conflictingSelectedVersion(data,config.datasets,catalog);});
  const changed = JSON.stringify(filters) !== JSON.stringify(config.filters);
  const lower=value=>String(value??"").toLocaleLowerCase("ru");
  const searchTerm=lower(catalogSearch.trim());
  const filteredCatalog=(catalog||[]).filter(dataset=>!searchTerm||lower(`${dataset.title} ${dataset.dataset_id} ${dataset.version}`).includes(searchTerm));
  const visibleIds=new Set(filteredCatalog.map(datasetKey));
  const inSearch=compatible.filter(item=>visibleIds.has(datasetKey(item)));
  // Intersect only after the backend's compatibility, whole-catalog duplicate and version checks.
  // Never replace a hidden pin or silently truncate an over-limit union.
  const append=inSearch.filter(item=>!config.datasets.some(held=>held.dataset_id===item.dataset_id)
    &&!conflictingSelectedVersion((catalog||[]).find(d=>datasetKey(d)===datasetKey(item)),config.datasets,catalog));
  const exceedsLimit=config.datasets.length+append.length>20;
  const canAppend=Boolean(searchTerm&&applicable&&!pending&&!disabled&&!changed&&!missing.length&&!duplicateSelected&&append.length&&!exceedsLimit);
  const addSearch=()=>{
    if(!canAppend)return;
    const datasets=[...config.datasets,...append.map(({dataset_id,version})=>({dataset_id,version}))];
    setConfig(current=>({...current,datasets,enabled:false}));
    setStatus(`Добавлено версий: ${append.length}. Всего выбрано: ${datasets.length}. Проверьте выбор и включите литературный слой.`);
  };
  const chooseCompatible=()=>{
    const datasets=compatible.slice(0,20).map(({dataset_id,version})=>({dataset_id,version}));
    setConfig(current=>({...current,datasets,filters,enabled:datasets.length>0&&current.enabled}));
  };
  const savePreset=()=>{
    const name=presetName.trim();if(!setPresets||!name||selected.size===0||changed)return;
    setPresets(items=>[...items.filter(item=>item.name!==name),{name,datasets:config.datasets,filters:config.filters}].slice(-20));setPresetName("");
  };
  return <details className="plot-layers reference-control" ref={block}>
    <summary>Опубликованные анализы{config.enabled ? " · включены" : ""}</summary>
    <small>Минеральный класс и общая группа — фильтры поиска, не научная идентификация. Независимый слой минералов. Контур ромба — литература, центр совпавшей точки — собственный анализ. Валовые расчётные составы не выдаются за измерения.</small>
    {onOpenLibrary&&<button type="button" className="outline-button" onClick={onOpenLibrary} disabled={disabled}>Открыть каталог минералов</button>}
    {api.pickBundle&&<><button className="primary-button" type="button" disabled={pending||disabled} onClick={()=>chooseBundle(false)}>Подключить библиотеку (ZIP)</button>
      <button className="outline-button" type="button" disabled={pending||disabled} onClick={()=>chooseBundle(true)}>Подключить папку библиотеки</button></>}
    <button className="outline-button" type="button" disabled={pending || disabled} onClick={() => refresh(true)}>Подключить один пакет</button>
    {bundle&&<section aria-label="Проверка библиотеки" className="reference-bundle-preview"><b>Проверено наборов: {bundle.preview.datasets.length}</b>
      <small>Новых: {bundle.preview.new_count} · уже установлено: {bundle.preview.already_installed_count} · конфликтов: {bundle.preview.conflict_count}</small>
      <small>Анализов в архиве: {bundle.preview.analysis_count}</small>
      <div className="reference-bundle-list">{bundle.preview.datasets.map(item=><div key={datasetKey(item)}><small>{item.title||item.dataset_id} · {item.version} · {({new:"новый",already_installed:"уже установлен",conflict:"конфликт"})[item.status]||item.status}</small><ReferenceVersionEvidence data={item} catalog={catalog} open={api.open}/></div>)}</div>
      <button className="primary-button" type="button" disabled={pending||disabled||!bundle.preview.can_install} onClick={installBundle}>Установить библиотеку · {bundle.preview.new_count}</button>
      <button className="outline-button" type="button" disabled={pending} onClick={()=>setBundle(null)}>Отмена</button></section>}
    <button className="outline-button" type="button" disabled={pending || disabled} onClick={() => refresh(false)}>Обновить список</button>
    {catalog === null && !status && <small role="status">Читаю каталог…</small>}
    {catalog?.length === 0 && <small>Нет установленных пакетов. Подключите ZIP или выберите папку с manifest.json и analyses.ndjson.</small>}
    {status && <small role="status">{status}</small>}
    {scopePanels.length>0&&api.facets&&<label>Сопоставить с осями<select aria-label="Панель для совместимости" value={scope?.id||""} onChange={event=>setScopeId(event.target.value)}>{scopePanels.map(panel=><option key={panel.id} value={panel.id}>{panel.axes.map(axis=>axis.field).join(" / ")}</option>)}</select></label>}
    {api.facets&&catalog?.length>0&&<div className="reference-coverage" aria-live="polite">{facetsNow?.error?<small role="alert">{facetsNow.error}</small>:!facetsNow?<small>Проверяю совместимость…</small>:<>
      <small>{rawAxes?`Точные оси: ${rawAxes.map(axis=>`${axis.field} (${axis.unit})`).join(" / ")}`:"Расчётные оси / РЗЭ: предварительные числа записей; точную совместимость проверяет сервис"}</small>
      {scope?.axes?.some(axis=>axis.formula)&&!filters.phase&&!filters.phase_group&&<small role="status">{scope?.axes?.some(axis=>axis.unit==="atom/S")?"Для atom/S сначала выберите подтверждённую фазу сульфида.":scope?.axes?.some(axis=>axis.unit==="atom/P")?"Для atom/P сначала выберите фазу или группу, применимую к подтверждённой модели.":"Для APFU сначала выберите фазу или группу, применимую к подтверждённой модели."}</small>}
      {multiRelease?<small>Установлены разные редакции. Общий подсчёт по всем редакциям не показан; точные числа приведены отдельно у каждой версии.</small>:<>
        <small>Записей по фильтрам: {sumCount(applicable,"total")}{rawAxes?` · числовые оси ${sumCount(applicable,"plottable_total")}`:""}. Версии считаются отдельно.</small>
        <small>Измерения: {sumCount(facetsNow.measured,"total")} · агрегаты: {sumCount(facetsNow.aggregate,"total")} · гранулярность не указана: {sumCount(facetsNow.unknown,"total")}</small>
      </>}
      <small>{rawAxes ? "Наборов с совместимыми версиями: " : "Версий по фильтрам: "}{compatible.length}{compatible.length>20?" (ограничение 20; сузьте фильтры)":""}</small>
      {applicable?.ambiguous_dataset_ids?.length>0&&<small>Выберите версии вручную для {applicable.ambiguous_dataset_ids.length} наборов.</small>}
      {multiRelease&&<small>Редакции одного набора выбираются вручную; «Все подходящие» сохраняет уже выбранную совместимую редакцию, не подставляет другую.</small>}
      {applicable?.duplicate_content_dataset_ids?.length>0&&<small>Автоматический выбор не включает {applicable.duplicate_content_dataset_ids.length} наборов с совпадающими исходными данными.</small>}
      {applicable?.facet_truncated_fields?.length>0&&<small>Часть вариантов не показана — сузьте фильтры.</small>}
    </>}</div>}
    {api.facets&&!searchTerm&&<button className="primary-button" type="button" disabled={disabled||pending||!compatible.length||compatible.length>20||!applicable} title={rawAxes?"Выбирает совместимые версии по точным осям и фильтрам во всей библиотеке":"Предварительный выбор по фильтрам. Совместимость расчётов проверяет сервис после включения слоя."} onClick={chooseCompatible}>{rawAxes?"Все подходящие":"Все по фильтрам (предв.)"} · {compatible.length}</button>}
    <form onSubmit={event => { event.preventDefault(); setConfig(current => ({ ...current, ...referencePreferences({ ...current, filters: draft }) })); }}>
      <label>Тип анализа<select aria-label="Литература: Тип анализа" value={draft.observation_kind || "measured"} disabled={disabled || pending}
        onChange={event=>setDraft(current=>({...current,observation_kind:event.target.value}))}><option value="measured">Индивидуальные измерения</option><option value="aggregate">Средние и агрегаты (отдельно)</option><option value="unknown">Гранулярность не указана (литературные данные)</option></select></label>
      <details className="reference-filter-details"><summary>Фильтры по составам и происхождению</summary>
      {Object.entries(FILTERS).filter(([field])=>field!=="observation_kind").map(([field,label])=>{
        const raw=draft[field]||"";const values=applicable?.facets?.[field]||[];
        const suggestions=values.filter(item=>!raw||lower(referenceDisplayLabel(item.value)).includes(lower(raw))||raw===item.value);
        return <div key={field} className="reference-filter"><label>{label}<input aria-label={`Литература: ${label}`} value={raw} maxLength={200} disabled={disabled || pending} onChange={event=>setDraft(current=>({...current,[field]:event.target.value}))}/></label>
          {values.length>0&&<select aria-label={`Выбрать: ${label}`} value={values.some(item=>item.value===raw)?raw:""} onChange={event=>setDraft(current=>({...current,[field]:event.target.value}))} disabled={disabled||pending}>
            <option value="">{suggestions.length?"Выбрать точное значение…":"Нет совпадений; уточните поиск"}</option>{suggestions.map(item=><option key={item.value} value={item.value}>{referenceDisplayLabel(item.value)}{multiRelease?"":` · ${item.count}`}</option>)}</select>}
          {raw&&values.length>0&&!values.some(item=>item.value===raw)&&<small>Введите часть названия и выберите точное значение ниже; иначе фильтр ищет буквальное совпадение.</small>}</div>;
      })}
      </details>
      <button className="outline-button" type="submit" disabled={!changed || disabled || pending}>Применить фильтры</button>
      <button className="outline-button" type="button" disabled={disabled||pending||(!Object.keys(filters).length&&!Object.keys(config.filters||{}).length)} onClick={()=>{setDraft({});setConfig(current=>({...current,filters:{}}));}}>Очистить фильтры</button>
      {changed && <small>Фильтры ещё не применены.</small>}
    </form>
    <button className="outline-button" type="button" disabled={disabled||pending||!selected.size} onClick={()=>setConfig(current=>({...current,datasets:[],enabled:false}))}>Снять все · {selected.size}</button>
    {config.datasets.length>0&&<div className="reference-active-sources" aria-label="Выбранные литературные источники">
      <b>Выбранные источники</b>{config.datasets.map(item=><div key={datasetKey(item)}><i className="reference-swatch" style={{borderColor:referenceColor(item)}}/><small>{item.dataset_id} · {item.version}</small><button type="button" className="outline-button" aria-label={`Скрыть источник ${item.dataset_id}`} disabled={disabled||pending} onClick={()=>setConfig(current=>({...current,datasets:current.datasets.filter(d=>datasetKey(d)!==datasetKey(item)),enabled:current.enabled&&current.datasets.length>1}))}>×</button></div>)}
    </div>}
    <fieldset disabled={disabled || pending}>
      <legend>Наборы · {selected.size} выбрано</legend>
      <input aria-label="Поиск набора" placeholder="Поиск набора" value={catalogSearch} onChange={e=>setCatalogSearch(e.target.value)}/>
      {searchTerm&&api.facets&&<div className="reference-search-actions" aria-label="Выбор по поиску">
        <small>Найдено версий: {filteredCatalog.length}.{applicable&&` ${rawAxes?"Подходят по осям":"По фильтрам (предварительно)"}: ${inSearch.length}.`} Уже выбранные источники останутся, даже если их не видно в поиске.</small>
        <button className="outline-button" type="button" disabled={!canAppend} onClick={addSearch}>{rawAxes?"Добавить из найденных":"Добавить из найденных (предв.)"} · {append.length}</button>
        {exceedsLimit&&<small>Получится {config.datasets.length+append.length} из допустимых 20. Уточните поиск или снимите лишние источники.</small>}
        {changed&&<small>Сначала примените фильтры.</small>}
      </div>}
      <div className="reference-dataset-list">{filteredCatalog.map(dataset=>{
        const key=datasetKey(dataset), count=currentCounts.get(key), measured=measuredCounts.get(key), aggregate=aggregateCounts.get(key),unknown=unknownCounts.get(key);
        const replacing=config.datasets.some(item=>item.dataset_id===dataset.dataset_id&&datasetKey(item)!==key);
        const conflict=conflictingSelectedVersion(dataset,config.datasets,catalog);
        const several=(revisions.get(dataset.dataset_id)||[]).length>1;
        return <div key={key} className="reference-dataset-entry"><label className="reference-dataset" title={`${dataset.title||dataset.dataset_id} · ${dataset.version}`}>
          <input type="checkbox" checked={selected.has(key)} disabled={!selected.has(key)&&((selected.size>=20&&!replacing)||Boolean(conflict))} onChange={event=>{
            const checked=event.target.checked;
            if(checked&&replacing)setStatus(`Выбрана редакция ${dataset.version}. Включите литературный слой после проверки.`);
            setConfig(current=>{const switched=checked&&current.datasets.some(item=>item.dataset_id===dataset.dataset_id&&datasetKey(item)!==key);const next=current.datasets.filter(item=>item.dataset_id!==dataset.dataset_id);
              if(checked)next.push({dataset_id:dataset.dataset_id,version:dataset.version});return {...current,datasets:next,enabled:current.enabled&&next.length>0&&!switched};});}}/>
          <i className="reference-swatch" style={{borderColor:referenceColor(dataset)}}/>
          <span><b className="reference-dataset-title">{dataset.title||dataset.dataset_id}</b><small>{dataset.dataset_id} · {dataset.version} · всего {dataset.analysis_count}</small>
            {several&&<small>{selected.has(key)?"Выбрана эта редакция":replacing?"Выбор заменит другую редакцию этого набора":"Требуется выбор одной редакции"}</small>}
            {conflict&&!selected.has(key)&&<small>Точное содержимое уже выбрано в другом наборе: {conflict.dataset_id}</small>}
            {count&&<small>{rawAxes?`По осям ${count.plottable_total}/${count.total}`:`По фильтрам ${count.total}`}</small>}
            {measured&&aggregate&&<small>Измерения {measured.total} · агрегаты {aggregate.total} · гранулярность не указана {unknown?.total??0}</small>}</span>
        </label><ReferenceVersionEvidence data={dataset} catalog={catalog} open={api.open}/></div>;
      })}</div>
      {missing.map(item => <button className="outline-button" type="button" key={datasetKey(item)} onClick={() => setConfig(current => ({ ...current, enabled: false, datasets: current.datasets.filter(d => datasetKey(d) !== datasetKey(item)) }))}>Недоступен: {item.dataset_id} · {item.version}. Снять выбор</button>)}
    </fieldset>
    {duplicateSelected&&<small role="alert">Выбраны наборы с одинаковым содержимым. Снимите один из них перед сравнением.</small>}
    <button className={config.enabled ? "outline-button" : "primary-button"} type="button"
      disabled={disabled || pending || (!config.enabled && (!catalog || !selected.size || missing.length > 0 || changed || duplicateSelected))}
      onClick={() => setConfig(current => ({ ...current, enabled: !current.enabled }))}>{config.enabled ? "Скрыть литературу" : "Показать литературу"}</button>
    {setPresets&&<details className="reference-presets"><summary>Мои наборы сравнения</summary>
      {presets.map(item=><div key={item.name} className="reference-preset"><button className="outline-button" type="button" onClick={()=>setConfig(current=>({...current,datasets:item.datasets,filters:item.filters,enabled:false}))}>{item.name} · {item.datasets.length}</button><button type="button" className="outline-button" aria-label={`Удалить набор сравнения ${item.name}`} onClick={()=>setPresets(items=>items.filter(p=>p.name!==item.name))}>×</button></div>)}
      <label>Имя набора<input aria-label="Имя набора сравнения" value={presetName} maxLength={80} onChange={event=>setPresetName(event.target.value)}/></label>
      <button type="button" className="outline-button" disabled={!presetName.trim()||!selected.size||changed||presets.some(item=>item.name===presetName.trim())} onClick={savePreset}>Сохранить набор сравнения</button>
      <small>Сохраняются конкретные версии и фильтры. Новая версия не подставляется автоматически.</small></details>}
    {config.filters.observation_kind === "aggregate" && <small role="status">Сейчас выбран слой средних составов; это не независимые измерения.</small>}{config.filters.observation_kind === "unknown" && <small role="status">Гранулярность не указана. Эти литературные составы могут быть точками, средними или другими контекстами. Они не входят в слой индивидуальных измерений.</small>}
    <small>Сохраненная раскладка закрепляет проекции; справочные пакеты устанавливаются отдельно. Совпадение осей не подтверждает эквивалентность методов.</small>
  </details>;
}

function doiLink(value) {
  return typeof value === "string" && /^10\.\d{4,9}\/\S+$/.test(value) ? `https://doi.org/${value}` : null;
}
function validUrl(value) {
  try { const url = new URL(value); return ["https:", "http:"].includes(url.protocol) && !url.username && !url.password ? url.href : null; }
  catch { return null; }
}
function SourceLink({ label, url, open }) {
  const [error, setError] = useState("");
  if (!url || !open) return <>{label}</>;
  return <><a href={url} onClick={event => { event.preventDefault(); open(url).catch(error => setError(message(error))); }}>{label}</a>{error && <small role="alert">{error}</small>}</>;
}

function AxisEvidence({axes}) {
  if(!axes.some(axis=>axis.value_kind==="petrolab_calculated"))return null;
  return <section className="reference-axis-evidence" aria-label="Происхождение расчётных осей"><b>Происхождение значений осей</b>{axes.map((axis,index)=>{
    const proof=axis.calculation_provenance||{}, calculated=axis.value_kind==="petrolab_calculated";
    return <div key={index}><b>{axis.field}: {axis.value===null?"—":Number.isFinite(axis.value)?axis.value.toPrecision(7):String(axis.value)} {axis.unit}</b>
      <small>{calculated?"Рассчитано PetroLab из опубликованных измерений":"Измерение из источника"}</small>
      {proof.basis&&<small>Основа: {proof.basis==="measured_oxide_molar_ratio"?"Молярное отношение измеренных оксидов":BASIS_LABELS[proof.basis]||proof.basis}</small>}
      {proof.molar_cation_ratio_basis&&<small>{proof.molar_cation_ratio_basis.numerator.oxide}/{proof.molar_cation_ratio_basis.denominator.oxide}: пересчёт с числами катионов {proof.molar_cation_ratio_basis.numerator.cations_per_oxide}/{proof.molar_cation_ratio_basis.denominator.cations_per_oxide} и молярными массами {proof.molar_cation_ratio_basis.numerator.molar_mass_g_mol}/{proof.molar_cation_ratio_basis.denominator.molar_mass_g_mol} г/моль. Моль/моль, не структурные APFU и не нормировка к 100%.</small>}
      {calculated&&<small>Метод: {proof.calculation_method||proof.method_id||"—"} · версия {proof.method_version||proof.projection_version||"—"}</small>}
      {proof.sulfur_basis!=null&&<small>Атомные отношения к {proof.sulfur_basis} измеренной S · {axis.unit==="atom/S"?"не структурные APFU":"не структурная формула"}, не валентность.</small>}{proof.phosphorus_basis!=null&&<small>Атомные отношения на {proof.phosphorus_basis} измеренный P · не структурные APFU, не валентность.</small>}{proof.unused_reference_element_context?.length>0&&<details><summary>Дополнительные элементы источника · {proof.unused_reference_element_context.length} (не использованы)</summary><small>Сохранены в исходной записи; не входят в выбранные отношения и не подменены нулями.</small><small>{proof.unused_reference_element_context.map(m=>`${m.field} (${m.raw_token ?? "—"} ${m.unit})`).join("; ")}</small></details>}{proof.oxygen_basis!=null&&<small>Кислородная основа: {proof.oxygen_basis}</small>}{proof.cation_basis!=null&&<small>Катионная основа: {proof.cation_basis}</small>}
      {proof.reference_phase_evidence&&<small>Фаза источника: {referenceDisplayLabel(proof.reference_phase_evidence.phase_identity)} · {proof.reference_phase_evidence.phase_family}</small>}{proof.project_phase_evidence?.length>0&&<small>Подтверждённых фаз расчётов проекта: {proof.project_phase_evidence.length} · {proof.project_phase_evidence.map(item=>item.kind==="user_assigned_phase"?"назначение при импорте":"принятое определение").join("; ")}</small>}
      {proof.reference_phase_evidence?.source_alias_proof&&<small>Исходное обозначение фазы: {proof.reference_phase_evidence.source_alias_proof.literal_source_phase} · проверено по закреплённой версии источника {proof.reference_phase_evidence.source_alias_proof.version}. Это не измерение валентности Fe.</small>}
      {proof.droop_trial_diagnostic_review?.final_charge_and_cation_balance_verified&&<small>Droop: конечный заряд и сумма катионов проверены; пробная сумма {proof.droop_trial_diagnostic_review.initial_cation_sum.toPrecision(5)}, конечная {proof.droop_trial_diagnostic_review.final_cation_sum.toPrecision(5)}. Модельное распределение Fe²⁺/Fe³⁺, не измерение валентности.</small>}
      {proof.iron_policy&&<small>Правило Fe: {proof.iron_policy}</small>}{proof.method_definition_fingerprint&&<small>Определение метода: {proof.method_definition_fingerprint}</small>}
      {axis.status!=="numeric"&&<small>{reasonLabel(axis.status)}</small>}
      {(axis.measurements||[]).map((m,i)=><small key={i}>{m.field}: {m.raw_token ?? "—"} {m.unit} · {m.source_cell||m.source_header||""}{m.reported_fe_form?` · Fe: ${m.reported_fe_form}`:""}</small>)}
    </div>;
  })}</section>;
}
function CalculatedExclusions({projection,open}) {
  const [offset,setOffset]=useState(0);const entries=projection.exclusions||[];
  useEffect(()=>setOffset(0),[projection.reference_projection_sha256]);
  if(!projection.calculated_axes)return null;
  return <section className="reference-calculated-summary"><strong>Часть литературных осей рассчитана, не измерена.</strong>
    {Object.entries(projection.exclusion_reasons||{}).map(([reason,n])=><small key={reason}>{reasonLabel(reason)}: {n}</small>)}
    {!!entries.length&&<details><summary>Исключённые записи литературы · {entries.length}</summary>
      <div className="reference-exclusions-list">{entries.slice(offset,offset+15).map(row=><article key={referenceKey(row)}><b>{row.source_record_id} · {row.phase_original||row.phase}</b>
        <small>{reasonLabel(row.reason)} · {row.source_locator||""}</small>{row.reference_doi&&<small><SourceLink label={`DOI: ${row.reference_doi}`} url={doiLink(row.reference_doi)} open={open}/></small>}
        {(row.matched_axes||[]).map((axis,i)=><small key={i}>{axis.field}: {reasonLabel(axis.status)}{axis.measurements?.length?` · ${axis.measurements.map(m=>`${m.raw_token} ${m.unit}`).join("; ")}`:""}</small>)}
      </article>)}</div><div className="reference-exclusions-pages"><button className="outline-button" type="button" disabled={offset===0} onClick={()=>setOffset(n=>Math.max(0,n-15))}>Назад</button><small>{offset+1}–{Math.min(entries.length,offset+15)} из {entries.length}</small><button className="outline-button" type="button" disabled={offset+15>=entries.length} onClick={()=>setOffset(n=>n+15)}>Далее</button></div>
    </details>}
  </section>;
}
// Only present source-provided values here. Never infer uncertainty from
// decimal places, bounds, other axes or a parenthetic token in the client.
function SourceMeasurementValue({item}) {
  const meta=item.source_metadata||{};
  const hasUncertainty=Number.isFinite(item.uncertainty)&&item.uncertainty>=0;
  const uncertaintyKind=item.uncertainty_kind==="2SD (parenthetic last digits)"?"2SD (последние цифры в скобках)":typeof item.uncertainty_kind==="string"&&item.uncertainty_kind.trim()?item.uncertainty_kind:"Тип неопределённости не указан";
  const rounded=meta.rounded_zero_2SD===true&&!hasUncertainty;
  const full=typeof meta.full_published_cell==="string"&&meta.full_published_cell!==item.raw_token?meta.full_published_cell:null;
  const showUncertainty=item.unit==="ratio"||hasUncertainty||rounded||Boolean(item.uncertainty_kind);
  return <>{item.raw_token ?? "—"} {item.unit}
    {full&&<div className="reference-source-detail">Ячейка: {full}</div>}
    {showUncertainty&&<div className="reference-source-detail" title={item.uncertainty_kind||undefined}>{rounded?`${uncertaintyKind}: в источнике округлено до 0; точная неопределённость не указана`:hasUncertainty?`±${item.uncertainty} ${item.unit} · ${uncertaintyKind}${item.uncertainty===0?"; точность не установлена":""}`:`${item.uncertainty_kind?uncertaintyKind+": ":"Неопределённость: "}не указана`}</div>}
  </>;
}
function ReportedInitialRatio({row}) {
  const initial=row.source_metadata?.derived_initial_ratio;
  if(initial?.value_kind!=="source_derived"||initial.field!=="87Sr/86Sr(i)"||initial.unit!=="ratio"||typeof initial.raw_token!=="string")return null;
  return <section aria-label="Начальное изотопное отношение (расчёт источника)">
    <b>Начальное отношение: {initial.field} = {initial.raw_token} ratio</b>
    <div>Расчёт авторов источника, не измеренное современное отношение. Не входит в слой измеренных осей.</div>
    {typeof initial.source_cell==="string"&&<small>Место в источнике: {initial.source_cell}</small>}
  </section>;
}
// Raw source rows include independently typed measured isotope axes. The
// rendered markers carry central values only (no error bars).
function isotopeCentralValuesOnly(projection) {
  return projection.rows?.some(row=>(row.matched_axes||[]).some(axis=>axis.status==="numeric"&&axis.unit==="ratio"&&/^\d+[A-Za-z]+\/\d+[A-Za-z]+$/.test(axis.field)&&axis.measurement?.value_kind==="measured"));
}
const isotopeCentralValuesNote="Изотопные оси: литературные точки показаны по центральным значениям, без интервалов неопределённости.";

export function ReferenceInspector({ row, dataset, onClose, open }) {
  if (!row) return null;
  const doi = row.reference_doi || dataset?.doi;
  const citation = row.reference_citation || dataset?.citation;
  const axes = row.matched_axes || [];
  return <section className="reference-inspector" aria-label="Карточка опубликованного анализа">
    <header><b>Опубликованный анализ · {row.source_record_id}</b><button type="button" className="outline-button" onClick={onClose}>Закрыть</button></header>
    <dl><dt>Набор и версия</dt><dd>{dataset?.title || row.dataset_id} · {row.version}</dd>
      <dt>Минерал</dt><dd>{row.phase_original || row.phase || "Не указан"}{row.phase && row.phase !== row.phase_original ? ` (${row.phase})` : ""}</dd>
      {row.discovery?.mineral_class&&<><dt>Класс и общая группа (для поиска)</dt><dd>{referenceDisplayLabel(row.discovery.mineral_class)} · {referenceDisplayLabel(row.discovery.canonical_group)} · {row.discovery.vocabulary_version}</dd></>}<dt>Группа в источнике</dt><dd>{row.phase_group||"Не указана"}</dd>
      <dt>Порода / регион / образец</dt><dd>{[row.rock, row.region, row.sample].filter(Boolean).join(" · ") || "Не указано"}</dd>
      <dt>Тип наблюдения</dt><dd>{({measured:"Индивидуальное измерение",aggregate:"Среднее/агрегат",source_derived:"Расчёт источника",unknown:"Гранулярность не указана"})[row.observation_kind]||"Не указан"}</dd><dt>Метод</dt><dd>{row.method || "Не указан"}</dd>
      <dt>Источник</dt><dd>{citation || "Не указан"}{doi && <div><SourceLink label={`DOI: ${doi}`} url={doiLink(doi)} open={open}/></div>}{dataset?.source_url && <div><SourceLink label="Исходный набор данных" url={validUrl(dataset.source_url)} open={open} /></div>}</dd>
      <dt>Место в источнике</dt><dd>{typeof row.source_locator === "object" ? JSON.stringify(row.source_locator) : row.source_locator || "Не указано"}</dd>
      <dt>Лицензия</dt><dd>{dataset?.license || "Не указана"}</dd></dl>
    <AxisEvidence axes={axes}/>
    <ReportedInitialRatio row={row}/>
    <div className="reference-measurements"><table aria-label="Состав из источника"><thead><tr><th>Поле</th><th>Исходное значение</th><th>Тип значения</th><th>Форма Fe</th><th>Ячейка</th></tr></thead><tbody>
      {(row.measurements || axes.map(axis => axis.measurement).filter(Boolean)).map((item, index) => <tr key={index}><td>{item.field}</td><td><SourceMeasurementValue item={item}/></td><td>{({source_derived:"Расчёт источника",aggregate:"Агрегат",unknown:"Неясно",measured:"Измерение"})[item.value_kind || "measured"] || item.value_kind}{item.qualifier === "below_detection_limit" ? " · ниже предела" : ""}</td><td>{item.reported_fe_form || "—"}</td><td>{item.source_cell || item.source_header || "—"}</td></tr>)}
    </tbody></table></div>
  </section>;
}

export function ReferencePanelStatus({ state, projection, note, localCount, row, catalog, onClose, open }) {
  if (state === "off") return null;
  return <div className="reference-panel-status" aria-live="polite">
    {state === "ready" ? <>
      <strong>Свои: {localCount} · ◇ Литература{projection.filters?.observation_kind === "aggregate" ? " (агрегаты)" : projection.filters?.observation_kind === "unknown" ? " (гранулярность не указана)" : ""}: {projection.plottable_total} из {projection.total}</strong>
      <small>Не построено: {projection.total - projection.plottable_total}. Литература не входит в отбор и статистику проекта. Сравнение не установило эквивалентность методов.</small>
      {isotopeCentralValuesOnly(projection)&&<small>{isotopeCentralValuesNote} Опубликованные погрешности и начальные отношения, если предоставлены, доступны в карточке, а при разрешённом экспорте — в JSON.</small>}
      {projection.domain_scope?.unverified_count>0 && <small>Без подтверждённого материала в проекте: {projection.domain_scope.unverified_count}.</small>}
      <CalculatedExclusions projection={projection} open={open}/>
      {projection.warnings?.map((warning,index)=><small role="status" key={index}>{typeof warning === "string" ? WARNING_LABELS[warning] || warning : warning.message || JSON.stringify(warning)}</small>)}
      {row && <ReferenceInspector row={row} dataset={catalog.find(dataset => datasetKey(dataset) === datasetKey(row))} onClose={onClose} open={open} />}
    </> : <small role={state === "blocked" ? "alert" : "status"}>{note}</small>}
  </div>;
}

export function referenceExportNotes(projection, config, catalog, localCount) {
  // Export uses actual service metadata, independent of sidebar list timing.
  const metadata = Array.isArray(projection.dataset_metadata) ? projection.dataset_metadata : catalog;
  return [
    `Свои: ${localCount} · ◇ Литература: ${projection.plottable_total}/${projection.total} · ${projection.calculated_axes ? "измеренные и расчетные оси PetroLab" : config.filters.observation_kind === "aggregate" ? "агрегаты, не индивидуальные измерения" : config.filters.observation_kind === "unknown" ? "гранулярность записей не указана; не независимые измерения" : "исходные измерения"}`,
    ...(isotopeCentralValuesOnly(projection)?[isotopeCentralValuesNote,"Опубликованные погрешности и начальные отношения, если предоставлены, в отдельной JSON-выгрузке."]:[]),
    ...(projection.normalization ? ["Нормировка: "+projection.normalization.id+" · "+projection.normalization.label] : []),
    ...(projection.calculated_axes ? ["Расчётные оси (PetroLab; не измерения источника): " + projection.calculated_axes.definitions.filter(item=>item.value_kind==="petrolab_calculated").map(item=>`${item.field} (${item.unit}) · ${item.formula_basis?.sulfur_basis?`атомы на ${item.formula_basis.sulfur_basis} измеренную S, не структурная формула`:item.operation==="formula_ratio"?(item.unit==="atom/S"?"атомы на 1 S (не APFU)":"атомы на 1 P (не APFU)"):item.operation==="molar_cation_ratio"?"молярное отношение измеренных оксидов (не APFU)":item.operation||"APFU"}`).join("; "), ...Object.entries(projection.exclusion_reasons||{}).map(([reason,n])=>`${reasonLabel(reason)}: ${n}`)] : []),
    ...config.datasets.map(item => {
      const entry = metadata.find(dataset => datasetKey(dataset) === datasetKey(item));
      return `${item.dataset_id} · версия ${item.version} · ${entry?.doi ? "DOI: " + entry.doi : entry?.source_url || ""} · ${entry?.license || ""} · ${entry?.citation || ""} · SHA-256: ${entry?.data_sha256 || ""}`;
    }),
    ...projection.rows.map(row => row.reference_doi).filter((value, index, list) => value && list.indexOf(value) === index).map(doi => `Источник анализа: DOI ${doi}`),
    ...(Object.keys(config.filters).length ? ["Фильтры: " + Object.entries(config.filters).map(([key, value]) => `${FILTERS[key]}=${value}`).join("; ")] : []),
    `Раскладка сравнения: ${projection.reference_projection_sha256}`,
  ];
}

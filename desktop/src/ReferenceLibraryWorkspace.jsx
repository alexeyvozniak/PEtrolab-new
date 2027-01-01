import { useEffect, useMemo, useState } from "react";
import { ReferenceInspector } from "./ReferenceOverlay";
import { datasetKey, referenceDisplayLabel, referenceKey } from "./referencePreferences";
import { resolveVersionScope, versionChoiceOptions } from "./referenceVersions";
import { ReferenceVersionEvidence } from "./ReferenceVersionEvidence";
import ReferenceImaCatalog from "./ReferenceImaCatalog";
import "./referenceLibraryWorkspace.css";

const KINDS={measured:"Индивидуальные измерения",aggregate:"Средние и агрегаты",source_derived:"Расчёт источника",unknown:"Гранулярность не указана"};
const DOMAINS={mineral:"Минералы","whole-rock":"Валовый состав пород"};
const FIELDS={phase:"Минерал",phase_original:"Название в источнике",phase_group:"Группа в источнике",mineral_class:"Минеральный класс",canonical_group:"Общая группа (справочник)",rock:"Порода",region:"Регион",method:"Метод"};
const label=(field,value)=>field==="domain"?DOMAINS[value]||value:field==="observation_kind"?KINDS[value]||value:referenceDisplayLabel(value);
const msg=error=>error.message||String(error);
const WARNINGS={identical_content_deduplicated_in_totals:"Одинаковое содержимое учтено в итоге один раз.",multiple_versions_require_explicit_selection_for_totals:"Выберите конкретную версию, чтобы получить итог без двойного подсчёта.",cross_dataset_overlap_not_verified:"Совпадение или повторное использование записей разных источников не исключено.",unavailable_installed_datasets:"Не удалось проверить некоторые установленные наборы.",shared_source_doi_not_independent_publications:"Некоторые наборы имеют общий DOI: это не отдельные публикации.",shared_original_source_not_independent_assays:"Несколько наборов основаны на одном исходном файле.",explicit_origin_overlap:"Есть записи с одинаковым идентификатором в первичном источнике.",distinct_count_limit:"Часть подсчётов уникальных меток ограничена."};
const lower=value=>String(value??"").toLocaleLowerCase("ru");
const doiUrl=value=>typeof value==="string"&&/^10\.\d{4,9}\/\S+$/.test(value)?`https://doi.org/${value}`:null;
function selector(item){return {dataset_id:item.dataset_id,version:item.version};}
function count(value,key){return value?.[key]??0;}

const countSuffix=item=>item.count==null?"":` · ${item.count}`;
function FilterChoice({field,title,options,value,set}) {
  const [search,setSearch]=useState("");
  const supplied=options||[];
  const candidates=(value&&!supplied.some(item=>item.value===value)?[...supplied,{value,count:null}]:supplied).filter(item=>typeof item.value==="string"&&item.value&&( !search||lower(label(field,item.value)).includes(lower(search))||item.value===value));
  return <label>{title}<input aria-label={`Найти: ${title}`} placeholder="Часть названия" value={search} onChange={event=>setSearch(event.target.value)}/>
    <select aria-label={`Каталог: ${title}`} value={value||""} onChange={event=>{set(event.target.value);setSearch("");}}><option value="">Все значения</option>
      {candidates.map(item=><option key={item.value} value={item.value}>{label(field,item.value)}{countSuffix(item)}</option>)}</select>
    {search&&!candidates.length&&<small>Не найдено точного варианта. Измените поиск.</small>}</label>;
}
function Source({data,api,catalog}){
 const doi=doiUrl(data?.doi);const [error,setError]=useState("");
 return data?<div className="reference-library-source"><b>{data.title||data.dataset_id}</b><small>{data.dataset_id} · версия {data.version} · {data.license||"Лицензия не указана"}</small><small>{data.citation||""}</small>
   {doi&&<a href={doi} onClick={event=>{event.preventDefault();api.open(doi).catch(error=>setError(msg(error)));}}>DOI {data.doi}</a>}{error&&<small role="alert">{error}</small>}
   <small>Записей в версии: {data.analysis_count} · SHA-256 {data.data_sha256}</small>
   <ReferenceVersionEvidence data={data} catalog={catalog} open={api.open} expanded={Boolean(data.source_metadata?.revision_parent)} /></div>:null;
}

export function ReferenceLibraryWorkspace({api,onCompare,canCompare}) {
 const [inventory,setInventory]=useState(null), [filtered,setFiltered]=useState(null),[error,setError]=useState(""),[status,setStatus]=useState(""),[pending,setPending]=useState(false);
 const [bundle,setBundle]=useState(null),[dataset,setDataset]=useState(""),[draft,setDraft]=useState({}),[filters,setFilters]=useState({}),[offset,setOffset]=useState(0);
 const [versionChoices,setVersionChoices]=useState({});
 const [activeGroup,setActiveGroup]=useState(null),[recordPage,setRecordPage]=useState(null),[recordOffset,setRecordOffset]=useState(0),[record,setRecord]=useState(null),[recordError,setRecordError]=useState("");
 const refresh=async()=>{setError("");setPending(true);try{const result=await api.coverage({limit:1});setInventory(result);setStatus("");}catch(error){setError(msg(error));}finally{setPending(false);}};
 useEffect(()=>{let active=true;api.coverage({limit:1}).then(result=>{if(active)setInventory(result);},error=>{if(active)setError(msg(error));});return()=>{active=false;};},[api]);
 const selectedDataset=inventory?.datasets?.find(item=>datasetKey(item)===dataset);
 const missingVersion=Boolean(dataset&&!selectedDataset);
 const scope=useMemo(()=>resolveVersionScope(inventory?.datasets||[],versionChoices),[inventory,versionChoices]);
 const resolvedScope=!dataset&&scope.review.length&&scope.selectors?scope.selectors:null;
 const scopeSelectors=selectedDataset?[selector(selectedDataset)]:resolvedScope;
 const imaSelectors=scopeSelectors??scope.selectors;
 const inventorySignature=JSON.stringify(inventory?.datasets?.map(item=>[datasetKey(item),item.content_sha256,item.data_sha256]));
 const querySignature=JSON.stringify([dataset,scopeSelectors,filters,offset,inventorySignature]);
 const [queryState,setQueryState]=useState(null),[resolvedOptionState,setResolvedOptionState]=useState(null);
 useEffect(()=>{
  if(!inventory||missingVersion)return;let active=true;
  api.coverage({...(scopeSelectors?{datasets:scopeSelectors}:{}),filters,limit:40,offset}).then(result=>{if(active){setFiltered(result);setQueryState({signature:querySignature});}},error=>{if(active)setQueryState({signature:querySignature,error:msg(error)});});
  return()=>{active=false;};
 },[api,querySignature,missingVersion]);
 const current=!missingVersion&&queryState?.signature===querySignature&&!queryState?.error?filtered:null;
 const optionsSignature=JSON.stringify([resolvedScope,inventorySignature]);
 useEffect(()=>{
   if(!resolvedScope)return;let live=true;
   api.coverage({datasets:resolvedScope,limit:1}).then(result=>{if(live)setResolvedOptionState({signature:optionsSignature,result});}).catch(error=>{if(live)setResolvedOptionState({signature:optionsSignature,error:msg(error)});});
   return()=>{live=false;};
 },[api,optionsSignature]);
 const resolvedInventory=resolvedScope&&resolvedOptionState?.signature===optionsSignature?resolvedOptionState.result:null;
 const allOptions=useMemo(()=>versionChoiceOptions((!dataset&&scope.unresolved.length)||resolvedScope&&!resolvedInventory?{...inventory,totals:null}:inventory,selectedDataset,resolvedInventory),
   [inventory,selectedDataset,resolvedScope,resolvedInventory,dataset,scope.unresolved.length]);
 const chooseBundle=async folder=>{setError("");setPending(true);setBundle(null);try{const path=await api.pickBundle(folder);if(path)setBundle({path,preview:await api.previewBundle(path)});}catch(error){setError(msg(error));}finally{setPending(false);}};
 const installBundle=async()=>{if(!bundle?.preview?.can_install)return;setError("");setPending(true);try{const result=await api.installBundle(bundle.path,bundle.preview.preview_sha256);setBundle(null);setInventory(await api.coverage({limit:1}));setStatus(`Установлено новых пакетов: ${result.installed_count||0}.`);}catch(error){setError(msg(error));}finally{setPending(false);}};
 const groupSignature=JSON.stringify([activeGroup,recordOffset]);
 useEffect(()=>{
   if(!activeGroup)return;let live=true;setRecordPage(null);setRecordError("");setRecord(null);
   const exact={...filters,domain:activeGroup.domain,observation_kind:activeGroup.observation_kind};
   for(const field of ["phase","phase_original","phase_group","method"])if(activeGroup[field])exact[field]=activeGroup[field];
   api.query({datasets:[selector(activeGroup)],filters:exact,limit:12,offset:recordOffset}).then(result=>{if(live){if(result.total!==activeGroup.records)setRecordError("Точный состав этой группы нельзя восстановить выбранными фильтрами. Записи не показаны.");else setRecordPage(result);}},error=>{if(live)setRecordError(msg(error));});return()=>{live=false;};
 },[api,groupSignature]);
 const changeScope=next=>{setFilters(next);setOffset(0);setActiveGroup(null);setRecord(null);setRecordOffset(0);};
 const chooseSingle=value=>{setDataset(value);setOffset(0);setActiveGroup(null);setRecord(null);setRecordOffset(0);};
 const chooseVersion=(id,key)=>{setVersionChoices(current=>{const next={...current};if(key)next[id]=key;else delete next[id];return next;});setOffset(0);setActiveGroup(null);setRecord(null);setRecordOffset(0);};
 const activeSource=inventory?.datasets?.find(item=>activeGroup&&datasetKey(item)===datasetKey(activeGroup));
 const totals=(!dataset&&scope.unresolved.length)?null:current?.totals;
 const eligible=group=>canCompare&&group.domain==="mineral"&&["measured","aggregate","unknown"].includes(group.observation_kind)&&group.phase&&group.phase_original&&group.phase_group&&group.method;
 const openComparison=group=>{if(!eligible(group))return;const exact={...filters,phase:group.phase,observation_kind:group.observation_kind};if(group.phase_original)exact.phase_original=group.phase_original;if(group.phase_group)exact.phase_group=group.phase_group;if(group.method)exact.method=group.method;
   // Only the explicit supported mineral filters are passed to plotting, never a project Analysis ID.
   onCompare({datasets:[selector(group)],filters:exact});};
 return <section className="project-navigation reference-library-workspace">
  <main><h2>Литературные данные минералов</h2><p className="project-name">Глобальная справочная библиотека · не является анализами открытого проекта. Минеральный класс и общая группа помогают искать, но не заменяют исходную фазу или подтверждение формульной модели.</p>
   <div className="reference-library-toolbar"><button className="primary-button" type="button" disabled={pending} onClick={()=>chooseBundle(false)}>Подключить ZIP-библиотеку</button><button type="button" className="outline-button" disabled={pending} onClick={()=>chooseBundle(true)}>Подключить папку</button><button type="button" className="outline-button" disabled={pending} onClick={refresh}>Обновить</button></div>
   {bundle&&<section className="reference-library-box" aria-label="Предпросмотр библиотеки"><b>Проверено наборов: {bundle.preview.datasets.length} · записей {bundle.preview.analysis_count}</b><p>Новых {bundle.preview.new_count} · установлено {bundle.preview.already_installed_count} · конфликтов {bundle.preview.conflict_count}</p><div className="reference-library-bundle-list">{bundle.preview.datasets.map(item=><div key={datasetKey(item)}>{item.title} · {item.version} · {({new:"новый",already_installed:"установлен",conflict:"конфликт"})[item.status]||item.status}<ReferenceVersionEvidence data={item} catalog={inventory?.datasets} open={api.open}/></div>)}</div><button className="primary-button" disabled={pending||!bundle.preview.can_install} onClick={installBundle}>Установить · {bundle.preview.new_count}</button> <button className="outline-button" disabled={pending} onClick={()=>setBundle(null)}>Отмена</button></section>}
   {status&&<p role="status">{status}</p>}{error&&<p role="alert">{error}</p>}{!inventory&&!error&&<p role="status">Читаю каталог…</p>}
   <ReferenceImaCatalog api={api} inventory={inventory} selectors={imaSelectors} blocked={missingVersion||(!dataset&&scope.unresolved.length>0)} incomplete={!dataset&&Boolean(inventory?.unavailable?.length)} onFilter={raw=>{const exact={domain:"mineral",observation_kind:"measured",phase_original:raw};setDraft(exact);changeScope(exact);}}/>
   {inventory?.datasets?.length===0&&<p>Пакеты ещё не подключены. Выберите библиотеку; собственный проект для этого не нужен.</p>}
   {inventory?.datasets?.length>0&&<>
    <form className="reference-library-filters" onSubmit={event=>{event.preventDefault();changeScope(Object.fromEntries(Object.entries(draft).filter(([,value])=>value)));}}>
      <label>Версия набора<select aria-label="Версия справочного набора" value={dataset} onChange={event=>chooseSingle(event.target.value)}><option value="">Общий каталог установленных версий</option>{inventory.datasets.map(item=><option key={datasetKey(item)} value={datasetKey(item)}>{item.dataset_id} · {item.version}</option>)}</select></label>
      <label>Материал<select aria-label="Каталог: Материал" value={draft.domain||""} onChange={event=>setDraft(current=>({...current,domain:event.target.value}))}><option value="">Все материалы</option>{(allOptions.domain||[]).map(item=><option key={item.value} value={item.value}>{label("domain",item.value)}{countSuffix(item)}</option>)}</select></label>
      <label>Тип наблюдения<select aria-label="Каталог: Тип наблюдения" value={draft.observation_kind||""} onChange={event=>setDraft(current=>({...current,observation_kind:event.target.value}))}><option value="">Все типы отдельно</option>{(allOptions.observation_kind||[]).map(item=><option key={item.value} value={item.value}>{label("observation_kind",item.value)}{countSuffix(item)}</option>)}</select></label>
      {Object.entries(FIELDS).map(([field,title])=><FilterChoice key={field} field={field} title={title} options={allOptions[field]} value={draft[field]} set={value=>setDraft(current=>({...current,[field]:value}))}/>)}
      <div className="reference-library-toolbar"><button className="primary-button" type="submit">Применить фильтры</button><button className="outline-button" type="button" onClick={()=>{setDraft({});chooseSingle("");changeScope({});}}>Сбросить</button></div>
    </form>
    {!dataset&&scope.review.length>0&&<section className="reference-version-scope reference-library-box" aria-label="Выбор редакций для общего покрытия">
      <strong>Выберите одну версию каждого пересмотренного набора</strong>
      <p>Редакции одного источника не складываются. Новая версия не подставляется автоматически, а старые раскладки остаются закреплёнными на выбранной версии.</p>
      {scope.review.map(group=><div key={group.id} className="reference-version-choice">
        <label>{group.id}<select aria-label={`Редакция для покрытия: ${group.id}`} value={group.chosen?datasetKey(group.chosen):""}
          onChange={event=>chooseVersion(group.id,event.target.value)}>
          <option value="">Не выбрана</option>{group.versions.map(item=><option key={datasetKey(item)} value={datasetKey(item)}>{item.version} · {item.analysis_count}</option>)}</select></label>
        {group.missing&&<small role="alert">Ранее выбранная версия недоступна. Выберите конкретную версию заново.</small>}
        {group.versions.map(item=><div className="reference-version-entry" key={datasetKey(item)}><b>{item.version}</b><button type="button" className="outline-button" onClick={()=>chooseSingle(datasetKey(item))}>Открыть только эту версию</button>
          <ReferenceVersionEvidence data={item} catalog={inventory.datasets} open={api.open} force/></div>)}
      </div>)}
      <button className="outline-button" type="button" disabled={!Object.keys(versionChoices).length} onClick={()=>{setVersionChoices({});setOffset(0);setActiveGroup(null);setRecord(null);}}>Сбросить выбор редакций</button>
      {scope.unresolved.length?<small role="status">Не выбрано редакций: {scope.unresolved.length}. Общие числа не объединяют разные редакции.</small>:
        <small role="status">Общее покрытие по явно выбранным редакциям; прежние версии доступны отдельно.</small>}
    </section>}
    {missingVersion&&<p role="alert">Выбранная версия недоступна. Выберите установленную версию или вернитесь к общему каталогу; выбор не заменён автоматически.</p>}
    {queryState?.signature===querySignature&&queryState.error&&<p role="alert">{queryState.error}</p>}
    {!current&&!queryState?.error&&!missingVersion&&<p role="status">Проверяю покрытие…</p>}
    {current&&<>
      {totals?<div className="reference-library-summary" role="region" aria-label="Покрытие библиотеки"><div><b>{totals.records}</b><small>Записей (уникальное содержимое выбранных версий)</small></div><div><b>{count(totals.observation_kind_counts,"measured")}</b><small>Индивидуальных</small></div><div><b>{count(totals.observation_kind_counts,"aggregate")}</b><small>Агрегатов</small></div><div><b>{count(totals.observation_kind_counts,"source_derived")}</b><small>Расчётов источника</small></div><div><b>{count(totals.observation_kind_counts,"unknown")}</b><small>Гранулярность не указана</small></div><div><b>{count(totals.qualifier_counts,"below_detection_limit")}</b><small>Ячеек ниже предела</small></div></div>:<p role="status">Совокупный итог не определён для разных версий одного набора. Выберите одну редакцию каждого набора выше или откройте отдельную версию.</p>}
      {!!current.warnings?.length&&<details className="reference-library-warning"><summary>Замечания о версиях и перекрытии источников · {current.warnings.length}</summary><ul>{current.warnings.map((warning,index)=><li key={index}>{typeof warning==="string"?WARNINGS[warning]||warning:JSON.stringify(warning)}</li>)}</ul></details>}
      {totals&&<p className="project-name">Ячеек состава: {totals.measurement_slots} · индивидуальных числовых измерений: {totals.individual_measured_numeric_slots} · расчётных полей источника: {count(totals.measurement_value_kind_counts,"source_derived")} · не разрешено: {count(totals.qualifier_counts,"unresolved")}.</p>}
      <p className="project-name">{current.discovery_vocabulary_version&&`Справочник поиска ${current.discovery_vocabulary_version}. `}Числа обозначают опубликованные записи и контексты измерений, не независимые физические образцы. Группы источников, фаз и методов: {current.groups_total}. Индивидуальные измерения, усреднения, производные и неизвестная гранулярность показаны отдельно.</p>
      {current.groups.length===0?<p>Нет записей по заданным точным фильтрам. Это не означает отсутствия минерала вообще.</p>:<div className="project-search-table"><table aria-label="Покрытие по фазам и источникам"><thead><tr><th>Фаза</th><th>Метод / тип</th><th>Источник и версия</th><th>Записей</th><th>Действие</th></tr></thead><tbody>
        {current.groups.map((group,index)=><tr key={`${datasetKey(group)}:${index}`}><th scope="row">{referenceDisplayLabel(group.phase||group.phase_original||"Не указано")}<small>Группа в источнике: {group.phase_group||"—"}</small>{group.discovery?.mineral_class&&<small>Класс: {referenceDisplayLabel(group.discovery.mineral_class)} · {referenceDisplayLabel(group.discovery.canonical_group)}</small>}</th><td>{group.method||"Метод не указан"}<small>{label("domain",group.domain)} · {label("observation_kind",group.observation_kind)}</small></td><td>{group.dataset_id}<small>{group.version}</small></td><td>{group.records}<small>{group.measurement_slots} ячеек</small></td><td><button className="outline-button" type="button" onClick={()=>{setActiveGroup(group);setRecordOffset(0);setRecord(null);}}>Записи</button>{eligible(group)&&<button className="outline-button" type="button" onClick={()=>openComparison(group)}>Сравнить</button>}</td></tr>)}
      </tbody></table></div>}
      <div className="reference-library-toolbar"><button className="outline-button" disabled={offset===0} onClick={()=>setOffset(n=>Math.max(0,n-40))}>Назад</button><small>{current.groups_total?`${offset+1}–${Math.min(offset+40,current.groups_total)} из ${current.groups_total}`:"0 групп"}</small><button className="outline-button" disabled={offset+40>=current.groups_total} onClick={()=>setOffset(n=>n+40)}>Далее</button></div>
    </>}
   </>}
  </main><aside>
   <h3>Источник и исходная запись</h3>
   {!activeGroup&&(selectedDataset?<Source data={selectedDataset} api={api} catalog={inventory?.datasets}/>:<p>Выберите строку или версию набора: публикация, лицензия и исходные значения будут доступны здесь.</p>)}
   {!canCompare&&<small>Сравнение с собственными анализами доступно после открытия проекта.</small>}
   {activeGroup&&<><Source data={activeSource} api={api} catalog={inventory?.datasets}/>{recordError&&<p role="alert">{recordError}</p>}{!recordPage&&!recordError&&<small>Читаю записи…</small>}
    {recordPage&&<><p>{recordPage.total} записей в группе.</p><div className="reference-library-records">{recordPage.rows.map(row=><button type="button" className="outline-button" key={referenceKey(row)} aria-pressed={record&&referenceKey(record)===referenceKey(row)} onClick={()=>setRecord(row)}>{row.source_record_id} · {row.sample||row.phase_original||row.phase||""}</button>)}</div>
      <div className="reference-library-toolbar"><button className="outline-button" disabled={recordOffset===0} onClick={()=>setRecordOffset(n=>Math.max(0,n-12))}>Назад</button><button className="outline-button" disabled={recordOffset+12>=recordPage.total} onClick={()=>setRecordOffset(n=>n+12)}>Далее</button></div></>}
    {record&&<ReferenceInspector row={record} dataset={activeSource} onClose={()=>setRecord(null)} open={api.open}/>}
   </>}
  </aside>
 </section>;
}

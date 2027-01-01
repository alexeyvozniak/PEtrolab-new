import React,{useEffect,useMemo,useRef,useState} from "react";
import {IMA,measuredFilter,measuredNameIndex,nameAvailability,nameKey,readImaFile,verifiedCoverage} from "./imaCatalog";

const PAGE=32;
const label={unchecked:"Не проверено",exact_label:"Совпало исходное название",canonical_only:"Только метка фазы",incomplete:"Покрытие не подтверждено",no_exact_label:"Точных исходных надписей не найдено"};
export default function ReferenceImaCatalog({api,inventory,selectors,blocked,incomplete,onFilter}){
  const [rows,setRows]=useState(null),[loadError,setLoadError]=useState(""),[loading,setLoading]=useState(false);
  const [search,setSearch]=useState(""),[status,setStatus]=useState(""),[onlyExact,setOnlyExact]=useState(false),[page,setPage]=useState(0),[selected,setSelected]=useState("");
  const [check,setCheck]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState("");
  const [raw,setRaw]=useState(""),[detail,setDetail]=useState(null),[detailBusy,setDetailBusy]=useState(false),[detailError,setDetailError]=useState("");
  const generation=useRef(0),fileGen=useRef(0),detailGen=useRef(0);
  const key=JSON.stringify([selectors,blocked,incomplete,inventory?.datasets?.map(d=>[d.dataset_id,d.version,d.content_sha256,d.data_sha256])]);
  const activeKey=useRef(key);activeKey.current=key;
  useEffect(()=>{generation.current++;detailGen.current++;setCheck(null);setBusy(false);setError("");setDetail(null);setRaw("");setDetailBusy(false);setDetailError("");setOnlyExact(false);setPage(0);},[key]);
  useEffect(()=>()=>{generation.current++;detailGen.current++;fileGen.current++;},[]);
  const index=check?.key===key?check.index:null;
  const matching=useMemo(()=>!rows?[]:rows.filter(r=>(!status||r.status===status)&&(!search.trim()||[r.name,r.display_name,r.search_key].some(n=>nameKey(n).includes(nameKey(search.trim()))))&&
    (!onlyExact||nameAvailability(r,index).state==="exact_label")),[rows,status,search,onlyExact,index]);
  const row=rows?.find(r=>r.name===selected),availability=row?nameAvailability(row,index):null;
  const exact=availability?.original.includes(raw)&&detail?.key===key&&detail.raw===raw?detail.result:null;
  async function load(file){
    if(!file)return;const token=++fileGen.current;setLoading(true);setLoadError("");
    try{const names=await readImaFile(file);if(token===fileGen.current){setRows(names);setSearch("");setStatus("");setOnlyExact(false);setSelected("");setPage(0);}}
    catch(e){if(token===fileGen.current)setLoadError(e.message||String(e));}
    finally{if(token===fileGen.current)setLoading(false);}
  }
  async function inspect(){
    const token=++generation.current;detailGen.current++;setBusy(true);setCheck(null);setDetail(null);setRaw("");setDetailBusy(false);setError("");setOnlyExact(false);setPage(0);
    try{const result=await api.coverage({datasets:selectors,filters:measuredFilter,limit:1});const resultIndex=measuredNameIndex(result,selectors,incomplete,inventory.datasets);
      if(!resultIndex)throw new Error("Редакции или фильтры проверки не совпали с выбранной областью.");
      if(token===generation.current&&activeKey.current===key)setCheck({key,index:resultIndex});}
    catch(e){if(token===generation.current&&activeKey.current===key)setError(e.message||String(e));}
    finally{if(token===generation.current&&activeKey.current===key)setBusy(false);}
  }
  function pick(name){detailGen.current++;setSelected(name);setRaw("");setDetail(null);setDetailError("");setDetailBusy(false);}
  async function exactRows(){
    if(!availability?.original.includes(raw))return;
    const token=++detailGen.current;setDetailBusy(true);setDetail(null);setDetailError("");
    const filters={...measuredFilter,phase_original:raw};
    try{const result=verifiedCoverage(await api.coverage({datasets:selectors,filters,limit:1}),selectors,filters,inventory.datasets);
      if(!result)throw new Error("Точная проверка исходной надписи не совпала с заданными версиями.");
      if(token===detailGen.current&&activeKey.current===key)setDetail({key,raw,result});}
    catch(e){if(token===detailGen.current&&activeKey.current===key)setDetailError(e.message||String(e));}
    finally{if(token===detailGen.current&&activeKey.current===key)setDetailBusy(false);}
  }
  const active=Boolean(!blocked&&Array.isArray(selectors)&&selectors.length&&inventory);
  const open=(url)=>api.open(url).catch(e=>setLoadError(e.message||String(e)));
  return <details className="reference-library-box ima-catalog" aria-label="Справочник названий IMA"><summary>Номенклатура IMA–CNMNC · 6 252 названия (отдельный справочник)</summary>
    <p>Это список названий, не составы минералов. В нём нет измерений; он не изменяет библиотеку составов, проект, формульные модели и сохранённые диаграммы.</p>
    <p className="ima-attribution">{IMA.title}. IMA–CNMNC и авторы, перечисленные в предисловии. <a href={IMA.source} onClick={e=>{e.preventDefault();open(IMA.source);}}>Оригинал PDF</a> · <a href={IMA.licenseUrl} onClick={e=>{e.preventDefault();open(IMA.licenseUrl);}}>{IMA.license}</a>. Извлечены названия, статусы и адреса строк; добавлены поисковые ключи и отображение 11 NH₄. Формулы не переписаны. Лицензия на справочник отдельна от программы и составов.</p>
    <label>Подключить справочник (в текущем сеансе)<input aria-label="Файл номенклатуры IMA" type="file" accept=".ndjson,application/x-ndjson" disabled={loading} onChange={e=>{const file=e.target.files?.[0];e.target.value="";void load(file);}}/></label>
    <small>Из отдельного архива выберите извлечённый файл <code>catalogue/ima_nomenclature.ndjson</code>. Поддержана только проверенная редакция ноября 2026, без загрузки в глобальную базу. SHA-256: <code>{IMA.sha256}</code>.</small>
    {loading&&<p role="status">Проверяю файл…</p>}{loadError&&<p role="alert">{loadError}</p>}
    {rows&&<><p role="status">Проверено названий: {rows.length}. Статусы из источника: {Object.entries(IMA.status).map(([k,v])=>`${k} ${v}`).join(" · ")}.</p>
      <div className="reference-library-toolbar"><button type="button" className="outline-button" disabled={!active||busy} onClick={inspect}>{busy?"Проверяю измерения…":"Проверить исходные названия в выбранных версиях"}</button></div>
      {!active&&<p>Для сопоставления названий подключите библиотеку составов и явно выберите редакции при конфликте версий. Справочник имён доступен отдельно.</p>}
      {index&&<p role="status">Проверены индивидуальные опубликованные измерения: {selectors.length} выбранных версий. Другие фильтры таблицы намеренно не влияют на эту проверку.{index.incomplete&&" Некоторые категории или источники ограничены; отсутствие совпадения не доказывает отсутствие данных."}</p>}
      {error&&<p role="alert">{error}</p>}
      <div className="ima-search"><label>Название IMA<input aria-label="Найти название IMA" maxLength={150} value={search} onChange={e=>{setSearch(e.target.value);setPage(0);}} placeholder="Например, Pyrite"/></label>
        <label>Исходный статус<select aria-label="Статус IMA" value={status} onChange={e=>{setStatus(e.target.value);setPage(0);}}><option value="">Все статусы</option>{Object.keys(IMA.status).map(k=><option key={k}>{k}</option>)}</select></label>
        {index&&<label className="ima-check"><input type="checkbox" checked={onlyExact} onChange={e=>{setOnlyExact(e.target.checked);setPage(0);}}/> Только совпавшие исходные названия</label>}</div>
      <small>Поиск по части названия, без снятия диакритики. Совпадение надписи не удостоверяет вид минерала или наличие совместимых числовых осей.</small>
      <div className="project-search-table"><table aria-label="Названия IMA"><thead><tr><th>Название</th><th>Статус / год или №</th><th>Наличие исходной надписи</th><th>Источник</th></tr></thead><tbody>
        {matching.slice(page*PAGE,(page+1)*PAGE).map(r=>{const state=nameAvailability(r,index).state;return <tr key={r.name}><th scope="row"><button type="button" className="outline-button" aria-pressed={selected===r.name} onClick={()=>pick(r.name)}>{r.display_name}</button></th><td>{r.status}{["Q","A ?"].includes(r.status)&&<small>Требует внимания к статусу</small>}<small>{r.number||"—"}</small></td><td data-ima-availability={state}>{label[state]}</td><td>PDF {r.page}, строка {r.row}</td></tr>;})}</tbody></table></div>
      {!matching.length&&<p>Нет названий по этим условиям.</p>}
      <div className="reference-library-toolbar"><button className="outline-button" disabled={page===0} onClick={()=>setPage(n=>n-1)}>Предыдущие названия</button><small>{matching.length?`${page*PAGE+1}–${Math.min((page+1)*PAGE,matching.length)} из ${matching.length}`:"0 названий"}</small><button className="outline-button" disabled={(page+1)*PAGE>=matching.length} onClick={()=>setPage(n=>n+1)}>Следующие названия</button></div>
      {row&&<section className="reference-library-box" aria-label="Карточка названия IMA"><h4>{row.display_name}</h4><p>Статус {row.status} · № / год {row.number||"—"} · PDF {row.page}, строка {row.row}. {label[availability.state]}.</p>
        {availability.canonical.length>0&&<p>Совпадение метки фазы в библиотеке: {availability.canonical.join(", ")}. Не подменяет исходное название, не является подтверждением вида.</p>}
        {!!availability.original.length&&<><p>Есть записи с таким опубликованным названием. Сверьте определение и метаданные источника: исходная надпись может означать группу или серию.</p>
          <label>Точная исходная надпись<select aria-label="Исходное совпавшее название" value={raw} onChange={e=>{detailGen.current++;setRaw(e.target.value);setDetail(null);setDetailError("");setDetailBusy(false);}}><option value="">Выберите исходную запись</option>{availability.original.map(v=><option key={v}>{v}</option>)}</select></label>
          <button type="button" className="outline-button" disabled={!raw||detailBusy} onClick={exactRows}>Проверить число записей и измерений</button></>}
        {availability.state==="no_exact_label"&&<p>Это не означает, что измерений нет: публикации могут использовать сокращения, другие названия или групповые определения. Ничего автоматически не сопоставляется.</p>}
        {detailError&&<p role="alert">{detailError}</p>}
        {exact&&<div aria-label="Подтверждённое покрытие исходной надписи"><p>Индивидуальных записей: <strong>{exact.totals.records}</strong> · числовых индивидуальных измерений: <strong>{exact.totals.individual_measured_numeric_slots}</strong>. Это не число независимых проб и не совместимость с осями.</p>
          {exact.datasets.filter(d=>d.coverage.records>0).map(d=><div key={`${d.dataset_id}/${d.version}`} className="ima-release"><b>{d.title||d.dataset_id}</b><small>{d.dataset_id} · {d.version} · {d.license} · DOI {d.doi||"не указан"}</small><small>Записей {d.coverage.records}; числовых индивидуальных измерений {d.coverage.individual_measured_numeric_slots} · фазы: {d.coverage.dimensions.phase.map(x=>x.value).join(", ")}</small></div>)}
          <button type="button" className="primary-button" disabled={!exact.totals.records} onClick={()=>onFilter(raw)}>Открыть эти составы в каталоге</button></div>}
      </section>}
      <button type="button" className="outline-button" onClick={()=>{fileGen.current++;setLoading(false);setRows(null);setLoadError("");pick("");}}>Отключить номенклатуру (только этот сеанс)</button>
    </>}
  </details>;
}

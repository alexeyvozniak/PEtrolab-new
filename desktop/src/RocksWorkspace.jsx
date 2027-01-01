import { useEffect, useMemo, useRef, useState } from "react";
import { invokePetrolab } from "./desktopApi";
import "./rocksWorkspace.css";
import PartitionCoefficientCalculator from "./PartitionCoefficientCalculator";
import { RocksReferenceComparison } from "./RocksReferenceComparison";

const VIEWS = { oxides: "Оксиды", trace: "Элементы и РЗЭ", isotope: "Изотопия" };
const DOMAINS = { "whole-rock": "Валовая проба", mineral: "Минерал", other: "Другой материал", unknown: "Объект не подтверждён" };
const PAGE = 6, SAMPLES_PAGE = 30;
const HEADER = "Петрография:\n";
const fieldKey = f => JSON.stringify([f.field, f.unit, f.measurement_set, f.method]);
const show = x => x == null || x === "" ? "не указано" : String(x);
const reasonText = {
  exact_field_missing:"нет показателя в выбранном контексте", below_detection:"ниже предела обнаружения",
  duplicate_measurements:"неоднозначное измерение", method_unconfirmed:"метод не подтверждён",
  censored:"значение ниже предела / цензурировано", unit_method_or_set_mismatch:"другие единицы, метод или набор",
  blank:"пустая ячейка", missing:"пропуск", below_detection_limit:"ниже предела обнаружения", negative_trace_concentration:"отрицательная концентрация", outside_0_100_mass_percent:"вне диапазона 0–100 мас.%",
};
const reason = r => reasonText[r] || r || "не указано";
const ident = a => Array.isArray(a.identity) ? a.identity.filter(v=>v!=null && String(v).trim()).join(" · ") : "";
const unitLabel = u => u==="wt.%" || u==="mass%" ? "мас.% ("+u+")" : show(u);
const origin = a => [a.source_name, a.sheet_name, a.block_id, a.source_row_number != null ? "строка "+a.source_row_number : null].filter(Boolean).join(" · ");
const featureTitle = f => [f.field, f.unit, f.method || "метод не указан", f.measurement_set || "набор не указан"].join(" · ");
function errorText(e){return e instanceof Error ? e.message : String(e);}
async function request(invoke,path,command,params={}){
  const r=await invoke(command,{...params,project_database_path:path});
  if (!r || r.error || !Object.hasOwn(r,"result")) throw Error(r?.error?.message || "Нет ответа от научного сервиса.");
  return r.result;
}
// Never render data from a previous key, even during the first render after a selection change.
function useRead(key,load) {
  const [state,set]=useState(null);
  useEffect(()=>{ if(!key)return; let live=true; Promise.resolve().then(load).then(value=>{if(live)set({key,value});},e=>{if(live)set({key,error:errorText(e)});});return()=>{live=false;};},[key,load]);
  return key && state?.key===key ? state : {loading:!!key};
}
function Message({state}){return state?.error?<p role="alert" className="rk-warning">{state.error}</p>:state?.loading?<p role="status">Загрузка…</p>:null;}
function Overlay({title,children,onClose}) {
  const node=useRef(null),cancel=useRef(onClose);cancel.current=onClose;
  useEffect(()=>{const dialog=node.current,prior=document.activeElement;if(dialog.showModal)dialog.showModal();else dialog.setAttribute("open","");return()=>{if(dialog.open&&dialog.close)dialog.close();if(prior?.isConnected)prior.focus();};},[]);
  return <dialog ref={node} className="rk-dialog" aria-label={title} onCancel={e=>{e.preventDefault();cancel.current();}}>
    <header><h3>{title}</h3><button type="button" aria-label="Закрыть окно" onClick={onClose}>Закрыть</button></header>{children}</dialog>;
}
function CohortPicker({side,selected,other,path,invoke,onApply,onClose}) {
  const [query,setQuery]=useState(""),[place,setPlace]=useState(""),[offset,setOffset]=useState(0),[sampleId,pickSample]=useState("");
  const [draft,setDraft]=useState(()=>new Map(selected.map(a=>[a.analysis_id,a])));
  const params=useMemo(()=>({scheme_id:"project",purpose:"observed",query:query.trim(),locality:place.trim(),limit:SAMPLES_PAGE,offset}),[query,place,offset]);
  const readList=useMemo(()=>()=>request(invoke,path,"project.rocks.list",params),[invoke,path,params]);
  const reg=useRead(JSON.stringify([path,params]),readList);
  const readSample=useMemo(()=>()=>request(invoke,path,"project.rocks.sample",{sample_id:sampleId}),[invoke,path,sampleId]);
  const card=useRead(sampleId?JSON.stringify([path,sampleId]):"",readSample);
  const reset=(fn,value)=>{fn(value);setOffset(0);pickSample("");};
  const sourceCard=card.value?.sample_id===sampleId?card.value:null;
  function toggle(r){setDraft(prev=>{const out=new Map(prev);if(out.has(r.analysis_id))out.delete(r.analysis_id);else out.set(r.analysis_id,{...r,sample_name:sourceCard.sample_name,rockAssignment:sourceCard.assignments?.find(a=>a.purpose==="observed"&&a.scheme_id==="project"&&a.status==="accepted"&&a.rock_type_id)||null});return out;});}
  return <Overlay title={"Выборка "+side} onClose={onClose}><section className="rk-stack">
    <p>Выберите образец, затем конкретную аналитическую запись. Совпадающие шифры не объединяются.</p>
    <div className="rk-fields"><label>Шифр или порода<input value={query} maxLength={240} onChange={e=>reset(setQuery,e.target.value)}/></label>
    <label>Место отбора<input value={place} maxLength={240} onChange={e=>reset(setPlace,e.target.value)}/></label></div>
    <Message state={reg}/>{reg.value&&<div className="rk-choice-list" aria-label="Образцы проекта">
      {!reg.value.samples.length&&<p>Образцы не найдены.</p>}{reg.value.samples.map(s=><button type="button" key={s.sample_id} aria-pressed={sampleId===s.sample_id}
        onClick={()=>pickSample(s.sample_id)}><strong>{s.sample_name}</strong> · {s.name_ru||"без определения"} · валовых: {s.whole_rock_count}<small>{s.locality||"Место не указано"} · {s.sample_id}</small></button>)}
      <div className="rk-pages"><button disabled={offset===0} onClick={()=>{setOffset(offset-SAMPLES_PAGE);pickSample("");}}>Назад</button>
      <span>{offset+Math.min(1,reg.value.total)}–{Math.min(offset+SAMPLES_PAGE,reg.value.total)} из {reg.value.total}</span>
      <button disabled={offset+SAMPLES_PAGE>=reg.value.total} onClick={()=>{setOffset(offset+SAMPLES_PAGE);pickSample("");}}>Далее</button></div></div>}
    <Message state={card}/>{sourceCard&&<section><h4>Анализы · {sourceCard.sample_name}</h4>
      {!sourceCard.analyses?.length&&<p>Нет связанных активных анализов.</p>}{sourceCard.analyses?.map(r=>{const valid=r.domain==="whole-rock"&&r.sample_id===sampleId,over=other.some(a=>a.analysis_id===r.analysis_id);
        return <label className="rk-assay" key={r.analysis_id}><input type="checkbox" checked={draft.has(r.analysis_id)} disabled={!valid||over} onChange={()=>toggle(r)}/>
          <span><b>{ident(r)||r.analysis_id}</b> · {r.method?.value||"Метод не указан"}<small>{origin(r)}</small><small>ID: {r.analysis_id}</small>
          <small>{DOMAINS[r.domain]||"Неизвестный материал"}{over?" · уже в другой выборке":""}</small></span></label>;})}
      {sourceCard.analyses?.some(a=>a.domain==="unknown")&&<p className="rk-notice">Неопознанные строки доступны в исходных данных, но не считаются валовыми. Подтвердите материал по источнику, а не по названию метода.</p>}</section>}
    {!!draft.size&&<details><summary>Отмеченные записи · {draft.size}</summary>{[...draft.values()].map(a=><div className="rk-row" key={a.analysis_id}>{a.sample_name} · {a.analysis_id}<button onClick={()=>setDraft(prev=>{const copy=new Map(prev);copy.delete(a.analysis_id);return copy;})}>Снять</button></div>)}</details>}
    <footer><button onClick={onClose}>Отмена</button><button className="primary-button" onClick={()=>onApply([...draft.values()])}>Применить · {draft.size}</button></footer>
  </section></Overlay>;
}
function Specimen({sampleId,path,invoke,onClose,onOpenFull}){
  const [version,renew]=useState(0),[add,start]=useState(false),[author,setAuthor]=useState(""),[text,setText]=useState(""),[saving,setSaving]=useState(false),[error,setError]=useState("");
  const fetch=useMemo(()=>()=>Promise.all([request(invoke,path,"project.sample.get",{sample_id:sampleId}),request(invoke,path,"project.rocks.sample",{sample_id:sampleId})]),[invoke,path,sampleId]);
  const state=useRead(JSON.stringify([path,sampleId,version]),fetch);
  const [s,r]=state.value||[],notes=s?.notes?.filter(x=>x.body.startsWith(HEADER))||[];
  const valid=s?.sample_id===sampleId&&r?.sample_id===sampleId;
  async function save(e){e.preventDefault();if(!author.trim()||!text.trim()||saving)return;setSaving(true);setError("");try{await request(invoke,path,"project.sample.note.add",{sample_id:sampleId,author:author.trim(),body:HEADER+text.trim()});setText("");start(false);renew(x=>x+1);}catch(err){setError(errorText(err));}finally{setSaving(false);}}
  return <Overlay title={"Паспорт образца"+(valid?" · "+s.sample_name:"")} onClose={onClose}><section className="rk-stack"><Message state={state}/>
    {valid&&<><p><strong>Место:</strong> {s.context?.locality||"не указано"}<br/><strong>Наблюдаемая порода:</strong> {r.assignments?.find(a=>a.purpose==="observed"&&a.scheme_id==="project"&&a.status==="accepted")?.name_ru||"без принятого определения"}</p>
    <p><strong>Связанные аналитические строки:</strong> {r.analyses.length} · <small>{s.sample_id}</small></p>
    <details className="rk-petro"><summary>Петрография</summary>{notes.length?notes.map(n=><article key={n.note_id}><p>{n.body.slice(HEADER.length)}</p><small>{n.author} · {n.created_at}</small></article>):<p>Петрографическое описание ещё не добавлено.</p>}
    {!add&&<button onClick={()=>start(true)}>Добавить описание</button>}{add&&<form className="rk-stack" onSubmit={save}>
      <label>Автор описания<input maxLength={120} required value={author} onChange={e=>setAuthor(e.target.value)}/></label>
      <label>Текст описания<textarea maxLength={10000-HEADER.length} required value={text} onChange={e=>setText(e.target.value)}/></label>
      <small>Будет добавлена новая заметка с заголовком «Петрография:». Прежние записи не меняются.</small>
      {error&&<p role="alert">{error}</p>}<button disabled={saving||!author.trim()||!text.trim()}>Сохранить новую запись</button></form>}</details>
    {onOpenFull&&<button onClick={()=>onOpenFull(sampleId)}>Открыть полную карточку образца</button>}</>}</section></Overlay>;
}
function CellEvidence({detail,onClose}){
  const {row,feature,cell}=detail;
  return <Overlay title={"Исходная ячейка · "+feature.field} onClose={onClose}><section className="rk-stack"><p><b>{row.sample_name}</b> · {row.analysis_id}</p><p>{origin(row)}</p>
    <p>{featureTitle(feature)}</p>{cell.reason&&<p className="rk-notice">Число недоступно: {reason(cell.reason)}</p>}
    {cell.concentration_chart_exclusion&&<p className="rk-notice">Для концентрационного графика исключено: {reason(cell.concentration_chart_exclusion)}</p>}
    {(cell.evidence||[]).map(m=><div className="rk-evidence" key={m.measurement_id}>
      <b>{show(m.source_cell)} · {show(m.source_header)}</b><p>Дословно: <code>{m.raw_token??"нет исходной записи"}</code></p>
      <small>Measurement ID: {m.measurement_id} · {show(m.value_status)}{m.detection_limit!=null?" · предел: "+m.detection_limit:""}{m.reported_fe_form?" · Fe: "+m.reported_fe_form:""}</small></div>)}
    {!cell.evidence?.length&&<p>Нет исходной ячейки с этим точным сочетанием поля, метода и единицы.</p>}
    {!!cell.other_reported_contexts?.length&&<details><summary>Другие контексты · {cell.other_reported_contexts.length}</summary>{cell.other_reported_contexts.map(m=><p key={m.measurement_id}>{show(m.source_cell)} · {show(m.raw_token)} · {show(m.method)} · {show(m.unit)}</p>)}</details>}
    </section></Overlay>;
}
function cellText(c){if(c.value!=null)return c.evidence?.length===1&&c.evidence[0].raw_token!=null?c.evidence[0].raw_token:String(c.value);
  if(c.evidence?.length===1&&c.evidence[0].raw_token?.trim())return c.evidence[0].raw_token;return "нет числа";}
function ChemistryTable({path,invoke,cohorts,kind,onInspect,onSpecimen}) {
  const [offsets,setOffsets]=useState([0,0]),[custom,setCustom]=useState(null);
  const base=useMemo(()=>({cohorts:cohorts.map(side=>({analysis_ids:side.map(r=>r.analysis_id)}))}),[cohorts]);
  const ready=base.cohorts.every(c=>c.analysis_ids.length>0), scope=JSON.stringify([path,base]);
  const loadCatalog=useMemo(()=>()=>request(invoke,path,"project.rocks.chemistry.compare",base),[invoke,path,base]);
  const catalog=useRead(ready?scope:"",loadCatalog);
  const options=useMemo(()=>(catalog.value?.available_features||[]).filter(f=>kind==="trace"?f.domain==="trace_element_concentration":["oxide_mass_percent","reported_totals_volatiles"].includes(f.domain)),[catalog.value,kind]);
  const features=useMemo(()=>custom===null?(options.length<=40?options.map(f=>f.feature):[]):options.filter(f=>custom.includes(fieldKey(f.feature))).map(f=>f.feature),[options,custom]);
  const payload=useMemo(()=>({...base,features,limit:PAGE,offsets}),[base,features,offsets]);
  const read=useMemo(()=>()=>request(invoke,path,"project.rocks.chemistry.compare",payload),[invoke,path,payload]);
  const matrix=useRead(ready&&features.length?JSON.stringify([path,payload]):"",read);
  const result=matrix.value, groups=result?.cohorts||[], heads=groups.flatMap((g,i)=>(g.rows||[]).map(r=>({g:i,row:r})));
  const shift=(i,d)=>setOffsets(prev=>prev.map((n,j)=>j===i?n+d:n));
  if(!ready)return <p className="rk-notice">Выберите анализы A и B. Без выбора данные не подставляются; измерения минералов в таблицу не входят.</p>;
  return <><Message state={catalog}/>{catalog.value&&<><details className="rk-settings"><summary>Показатели и точные методы · {features.length} из {options.length}</summary>
    {options.length>40&&custom===null&&<p>Доступно больше 40 контекстов. Отметьте до 40; скрытая подстановка первых колонок отключена.</p>}
    {options.map(o=>{const k=fieldKey(o.feature),on=features.some(f=>fieldKey(f)===k);return <label key={k}><input type="checkbox" checked={on} disabled={!on&&features.length>=40} onChange={()=>setCustom(on?features.map(fieldKey).filter(x=>x!==k):[...features.map(fieldKey),k])}/>{featureTitle(o.feature)} · A/B: {o.analysis_counts.join(" / ")}</label>;})}</details>
    {!options.length&&<p>В выбранных анализах нет показателей этого раздела с распознанными единицами.</p>}
    {options.length>0&&!features.length&&<p>Отметьте хотя бы один показатель для сравнения.</p>}
    {catalog.value.overlap?.sample_count>0&&<p className="rk-notice">В A и B совпадают физические образцы: {catalog.value.overlap.sample_count}. Это не независимые выборки.</p>}</>}
    <Message state={matrix}/>{result?.status==="reviewed"&&<><div className="rk-scroll"><table className="rk-table"><thead><tr><th>Показатель</th>{heads.map(({g,row})=><th key={g+row.analysis_id}>
      <span className={"rk-side-"+g}>{g?"B":"A"}</span> · <button className="rk-link" onClick={()=>onSpecimen(row.sample_id)}>{row.sample_name}</button><small title={row.analysis_id}>{ident(row)||row.analysis_id}</small></th>)}</tr></thead><tbody>
      {result.features.map((f,j)=><tr key={fieldKey(f)}><th>{f.field} <small>{unitLabel(f.unit)} · {show(f.method)}{f.measurement_set?" · "+f.measurement_set:""}</small></th>
      {heads.map(({g,row})=>{const cell=row.cells[j];return <td key={g+row.analysis_id}><button className="rk-value" onClick={()=>onInspect({row,feature:f,cell})}>{cellText(cell)}</button>
        {cell.reason&&<small>{reason(cell.reason)}</small>}{!cell.reason&&cell.concentration_chart_exclusion&&<small>Ограничение графика</small>}</td>;})}</tr>)}</tbody></table></div>
      {groups.map((c,i)=><div className="rk-pages" key={i}><b>{i?"B":"A"} · анализы: {c.analysis_count} · образцы: {c.sample_count}</b>{(c.offset>0||c.has_more)&&<><button aria-label={"Предыдущая страница "+(i?"B":"A")} disabled={!c.offset} onClick={()=>shift(i,-PAGE)}>Назад</button><span>{c.offset+1}–{c.offset+c.rows.length}</span><button aria-label={"Следующая страница "+(i?"B":"A")} disabled={!c.has_more} onClick={()=>shift(i,PAGE)}>Далее</button></>}</div>)}
      <p className="rk-meta">Повторы показаны отдельно. Нажмите на значение, чтобы проверить метод, исходную запись и ячейку.</p></>}</>;
}
function HarkerReview({rows,path,invoke,onClose,onOpen}) {
  const versions=useMemo(()=>{
    const m=new Map();
    for(const a of rows){const t=a.rockAssignment;if(t){const key=JSON.stringify([t.rock_type_id,t.scheme_version,t.type_revision]);if(!m.has(key))m.set(key,{...t,key,rows:[]});m.get(key).rows.push(a);}}
    return [...m.values()];
  },[rows]);
  const [picked,pick]=useState(""),[axis,choose]=useState(""),[busy,setBusy]=useState(false),[error,setError]=useState("");
  const life=useRef(true);useEffect(()=>{life.current=true;return()=>{life.current=false;};},[]);
  const type=versions.find(v=>v.key===picked);
  const input=useMemo(()=>type&&({rock_type_id:type.rock_type_id,scheme_id:"project",purpose:"observed",analysis_ids:type.rows.map(r=>r.analysis_id),
    variant:{scheme_version:type.scheme_version,type_revision:type.type_revision}}),[type]);
  const readPairs=useMemo(()=>()=>request(invoke,path,"project.rocks.harker.preview",input),[invoke,path,input]);
  const pairs=useRead(input?JSON.stringify([path,input]):"",readPairs);
  const pair=pairs.value?.candidate_pairs?.find(p=>JSON.stringify(p.axes)===axis);
  const payload=useMemo(()=>pair&&({...input,axes:pair.axes}),[input,pair]);
  const readReview=useMemo(()=>()=>request(invoke,path,"project.rocks.harker.preview",payload),[invoke,path,payload]);
  const state=useRead(payload?JSON.stringify([path,payload]):"",readReview);
  const report=state.value;
  async function open(){if(busy||report?.status!=="ready")return;setBusy(true);setError("");try{
    const latest=await readReview();if(!life.current)return;
    if(latest.review_sha256!==report.review_sha256||latest.status!=="ready")throw Error("Набор изменился. Откройте предпросмотр заново.");
    onOpen(latest.receipt.included.map(r=>r.analysis_id),latest.receipt.axes);
  }catch(e){if(life.current)setError(errorText(e));}finally{if(life.current)setBusy(false);}}
  return <Overlay title="Диаграмма Харкера" onClose={onClose}><section className="rk-stack">
    <p>Одна точка — один подтверждённый валовый анализ. Обе измеренные оси должны относиться к той же аналитической строке, методике и набору.</p>
    {!versions.length?<p className="rk-notice">У выбранных анализов нет принятого типа породы в схеме проекта. Для этого построения он обязателен; для сравнения химии A/B не нужен.</p>:<label>Принятый тип и версия
      <select aria-label="Принятый тип и версия" value={picked} disabled={busy} onChange={e=>{pick(e.target.value);choose("");setError("");}}><option value="">Выберите тип</option>{versions.map(v=><option key={v.key} value={v.key}>{v.name_ru} · {v.scheme_version} / {v.type_revision} · записей: {v.rows.length}</option>)}</select></label>}
    {type&&<p>Анализов выбранного типа: {type.rows.length} из {rows.length}. Вне типа: {rows.length-type.rows.length}. Исходные группы A/B не изменятся.</p>}
    <Message state={pairs}/>{pairs.value&&(!pairs.value.candidate_pairs?.length?<p>Нет пары SiO₂ с другим измеренным оксидом в одном контексте.</p>:<label>Пара измеренных осей
      <select aria-label="Пара измеренных осей" disabled={busy} value={axis} onChange={e=>{choose(e.target.value);setError("");}}><option value="">Выберите оси</option>{pairs.value.candidate_pairs.map(p=><option key={JSON.stringify(p.axes)} value={JSON.stringify(p.axes)}>{p.axes.map(a=>a.field).join(" × ")} · {p.axes[0].unit} · {p.axes[0].method} · {p.axes[0].measurement_set||"без названия набора"}</option>)}</select></label>)}
    <Message state={state}/>{report?.receipt&&<><b>К построению: {report.plotted_analysis_count} из {report.cohort_analysis_count}</b>
      {!!report.receipt.excluded.length&&<details><summary>Исключения · {report.receipt.excluded.length}</summary>{report.receipt.excluded.map(r=><p key={r.analysis_id}>{r.sample_name} · {ident(r)||r.analysis_id} · {r.axis_evidence.filter(e=>e.reason).map(e=>reason(e.reason)).join("; ")}</p>)}</details>}
      <p>Цвет — по источнику. Открытие передаёт точные ID и оси в «Построение», не сохраняет группу и не меняет QC.</p></>}
    {error&&<p role="alert">{error}</p>}<footer><button onClick={onClose}>Отмена</button><button className="primary-button" disabled={busy||report?.status!=="ready"} onClick={open}>Открыть диаграмму</button></footer>
    </section></Overlay>;
}
function RocksScreen({projectDatabasePath:path,invoke,Normalization,Isotopes,onOpenSample,onOpenHarker,session,referenceApi,onOpenReferenceLibrary,hiddenAnalysisIds,hiddenSourceIds}){
  const [kind,setKind]=useState(session?.kind||"oxides"),[mode,setMode]=useState(session?.mode||"raw"),[cohorts,setCohorts]=useState(()=>session?.cohorts||[[],[]]),[picker,setPicker]=useState(null),[inspected,inspect]=useState(null),[sample,setSample]=useState("");
  const [harker,setHarker]=useState(false),[published,setPublished]=useState(false);
  const publishedSection=useRef(null);
  useEffect(()=>{if(published)publishedSection.current?.scrollIntoView?.({block:"start"});},[published]);
  useEffect(()=>{if(session)Object.assign(session,{kind,mode,cohorts});},[session,kind,mode,cohorts]);
  const all=useMemo(()=>cohorts.flat(),[cohorts]),ids=useMemo(()=>all.map(r=>r.analysis_id),[all]);
  const cohortLabels=useMemo(()=>Object.fromEntries(cohorts.flatMap((rows,i)=>rows.map(r=>[r.analysis_id,i?"B":"A"]))),[cohorts]);
  const sampleLabels=useMemo(()=>Object.fromEntries(all.map(r=>[r.analysis_id,r.sample_name])),[all]);
  function changeKind(k){setKind(k);setMode("raw");inspect(null);}
  const scope=JSON.stringify(cohorts.map(s=>s.map(a=>a.analysis_id)));
  return <section className="rk-work" aria-label="Химия пород"><div className="rk-kicker">Рабочая таблица</div><h2>Химия пород</h2><p className="rk-intro">Сравнение валовых анализов, пересчёты и изотопия.</p>
    <nav className="rk-tabs" aria-label="Вид химических данных">{Object.entries(VIEWS).map(([k,t])=><button key={k} aria-pressed={kind===k} onClick={()=>changeKind(k)}>{t}</button>)}</nav>
    <div className="rk-cohorts">{cohorts.map((s,i)=><button key={i} className={"rk-cohort rk-g"+i} aria-label={"Изменить выборку "+(i?"B":"A")} onClick={()=>setPicker(i)}><b className="rk-tag">{i?"B":"A"}</b><span><strong>{s.length?s.map(a=>a.sample_name).filter((x,j,l)=>l.indexOf(x)===j).join(", "):"Выбрать анализы"}</strong>
      <small>{s.length?"Записей: "+s.length+" · "+[...new Set(s.map(a=>a.method?.value||"метод не указан"))].join(", "):"Шифр, порода или место"}</small></span></button>)}</div>
    {!!all.length&&<details className="rk-scope"><summary>Состав выборок, источники и паспорта</summary>{cohorts.map((s,i)=>s.map(r=><p key={r.analysis_id}><b>{i?"B":"A"} · </b><button className="rk-link" onClick={()=>setSample(r.sample_id)}>{r.sample_name}</button> · {r.analysis_id} · {origin(r)}</p>))}</details>}
    {kind==="trace"&&<PartitionCoefficientCalculator invoke={invoke}/>}
    {kind==="isotope"?<section className="rk-panel"><Isotopes projectDatabasePath={path} analysisIds={ids} cohortLabels={cohortLabels} sampleLabels={sampleLabels} invoke={invoke}/></section>:
    <div className="rk-layout"><section className="rk-panel">
      <div className="rk-panelhead"><div className="rk-kicker">Валовая проба</div><h3>{mode==="raw"?"Исходные значения":"Нормирование"}</h3>
        <div className="rk-seg"><button aria-pressed={mode==="raw"} onClick={()=>setMode("raw")}>Измерено</button><button aria-pressed={mode==="derived"} onClick={()=>setMode("derived")}>{kind==="oxides"?"К 100 %":"Нормирование РЗЭ / спайдер"}</button></div></div>
      {mode==="raw"?<ChemistryTable key={kind+scope} path={path} invoke={invoke} kind={kind} cohorts={cohorts} onInspect={inspect} onSpecimen={setSample}/>:
      ids.length?<Normalization key={kind+scope} projectDatabasePath={path} analysisIds={ids} analyses={all} cohortLabels={cohortLabels} kind={kind==="oxides"?"major_sum_100":"ree_pattern"} invoke={invoke}/>:<p className="rk-notice">Сначала укажите точные аналитические записи для пересчёта.</p>}
    </section><aside className="rk-panel rk-tools"><h3>Действия с выборками</h3>{kind==="oxides"&&onOpenHarker&&<><h4>Диаграмма Харкера</h4><p>SiO₂ и второй оксид в одной строке, только измеренные значения.</p><button disabled={!ids.length} onClick={()=>setHarker(true)}>Выбрать оси Харкера</button></>}{referenceApi&&<><h4>Опубликованные валовые составы</h4><p>Сравните свои выборки с измерениями из литературы: X–Y, РЗЭ и спайдер.</p><button aria-expanded={published} onClick={()=>setPublished(p=>!p)}>{published?"Скрыть сравнение":"Сравнить с публикациями"}</button></>}<h4>Нормирование</h4><p>Проверьте исходную базу, единицы и знаменатель. Измеренные значения останутся прежними.</p><button onClick={()=>setMode("derived")}>Открыть нормирование</button><h4>Изотопные системы</h4><p>Измеренные отношения и показатели на возраст t рассматриваются раздельно.</p><button onClick={()=>changeKind("isotope")}>Открыть изотопию</button></aside></div>}
    {published&&referenceApi&&<div className="rk-panel" ref={publishedSection}><RocksReferenceComparison path={path} invoke={invoke} referenceApi={referenceApi} cohorts={cohorts} session={session} onOpenLibrary={onOpenReferenceLibrary} hiddenAnalysisIds={hiddenAnalysisIds} hiddenSourceIds={hiddenSourceIds}/></div>}
    {harker&&<HarkerReview path={path} invoke={invoke} rows={all} onClose={()=>setHarker(false)} onOpen={onOpenHarker}/>}
    {picker!==null&&<CohortPicker key={picker} side={picker?"B":"A"} selected={cohorts[picker]} other={cohorts[1-picker]} path={path} invoke={invoke} onClose={()=>setPicker(null)} onApply={rows=>{setCohorts(v=>v.map((s,i)=>i===picker?rows:s));setPicker(null);inspect(null);}}/>}
    {inspected&&<CellEvidence detail={inspected} onClose={()=>inspect(null)}/>}
    {sample&&<Specimen key={sample} path={path} sampleId={sample} invoke={invoke} onClose={()=>setSample("")} onOpenFull={onOpenSample}/>}
  </section>;
}
export function RocksWorkspace({projectDatabasePath,invoke=invokePetrolab,...props}) {
  if(!projectDatabasePath)return <section className="rk-work"><h2>Химия пород</h2><p>Откройте локальный проект, чтобы выбрать валовые анализы.</p></section>;
  return <RocksScreen key={projectDatabasePath} projectDatabasePath={projectDatabasePath} invoke={invoke} {...props}/>;
}

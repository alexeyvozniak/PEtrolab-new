import {useEffect,useRef,useState} from "react";
import {PlotCanvas,axisKey} from "./PlotWorkspace";
import {ReferencePanelStatus} from "./ReferenceOverlay";
import {datasetKey,referenceKey} from "./referencePreferences";

const BASE=Object.freeze({domain:"whole-rock",observation_kind:"measured"});
const KINDS={binary:"Оси X–Y",ree_pattern:"Профиль РЗЭ",spider:"Спайдер-диаграмма"};
const NAMES={"C1 chondrite":"Хондрит C1","Primitive mantle (diagram values)":"Примитивная мантия"};
const COLOURS={A:"#266f91",B:"#b56328"};
const groupKey=a=>JSON.stringify([a.method,a.measurement_set??null]);
const context=a=>[a.method,a.measurement_set||"Без обозначения набора"].join(" · ");
const describe=a=>a.field+" ["+a.unit+"] · "+context(a);
const measured=a=>["wt.%","ppm","ppb"].includes(a.unit)&&a.method&&a.field&&!a.formula&&!a.calculation&&!["Total","Mg#","Cr#"].includes(a.field);
const errorText=e=>e?.message||String(e);
async function call(invoke,path,command,payload){
  const r=await invoke(command,{...payload,project_database_path:path});
  if(!r||r.error||!Object.hasOwn(r,"result"))throw Error(r?.error?.message||"Нет ответа от научного сервиса.");
  return r.result;
}
async function confirmDomains(invoke,path,rows){
  const samples=new Map();
  for(const a of rows){
    if(!a.sample_id||!a.analysis_id)throw Error("Выберите конкретные валовые анализы.");
    if(!samples.has(a.sample_id))samples.set(a.sample_id,[]);
    samples.get(a.sample_id).push(a.analysis_id);
  }
  for(const [sample_id,ids] of samples){
    const c=await call(invoke,path,"project.rocks.sample",{sample_id});
    if(c.sample_id!==sample_id||ids.some(id=>!c.analyses?.some(a=>a.analysis_id===id&&a.domain==="whole-rock"&&a.sample_id===sample_id)))
      throw Error("Состав выборки изменился или материал больше не подтверждён как валовая порода. Выберите анализы заново.");
  }
}
function useRead(key,loader){
  const [state,set]=useState(null);
  useEffect(()=>{
    if(!key)return;let live=true;
    Promise.resolve().then(loader).then(value=>{if(live)set({key,value});},e=>{if(live)set({key,error:errorText(e)});});
    return()=>{live=false;};
  },[key]); // loader is keyed by its complete request input
  return key&&state?.key===key?state:{loading:!!key};
}
const Status=({state})=>state.error?<p role="alert">{state.error}</p>:state.loading?<p role="status">Загрузка…</p>:null;
function patterns(axes,pattern){
  const out=new Map();
  for(const a of axes)if(["ppm","ppb"].includes(a.unit)&&pattern?.elements.includes(a.field)){
    const k=groupKey(a);if(!out.has(k))out.set(k,{label:context(a),fields:new Map()});
    const f=out.get(k).fields;
    // Service still detects duplicate ppm/ppb measurements for each record.
    if(!f.has(a.field)||a.unit==="ppm")f.set(a.field,a);
  }
  return [...out].flatMap(([key,{label,fields}])=>fields.size>=2?[{key,label,axes:pattern.elements.flatMap(el=>fields.has(el)?[fields.get(el)]:[])}]:[]);
}
function Facet({caption,field,draft,change,values,disabled}){
  return <label>{caption}<select aria-label={caption} value={draft[field]||""} disabled={disabled} onChange={e=>change({[field]:e.target.value})}>
    <option value="">Все</option>{draft[field]&&!values.some(v=>v.value===draft[field])&&<option value={draft[field]}>{draft[field]} (ранее выбрано)</option>}
    {values.map(v=><option key={v.value} value={v.value}>{v.value} · {v.count}</option>)}</select></label>;
}

export function RocksReferenceComparison({path,invoke,referenceApi,cohorts,session,onOpenLibrary,hiddenAnalysisIds=[],hiddenSourceIds=[]}){
  const all=cohorts.flat(),ids=all.map(a=>a.analysis_id),scope=JSON.stringify([path,ids,all.map(a=>a.sample_id)]);
  const [draft,setDraft]=useState(()=>({kind:"binary",pin:"",rock:"",region:"",x:"",y:"",group:"",normalization:"",omit:[],...session?.referenceWholeRock}));
  const [nonce,setNonce]=useState(0),[run,setRun]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState(""),[exportStatus,setExportStatus]=useState(null);
  const [focus,setFocus]=useState(null),[selected,setSelected]=useState(new Set());
  const life=useRef(true);
  useEffect(()=>{life.current=true;return()=>{life.current=false;};},[]);
  const signature=JSON.stringify([scope,draft,nonce,hiddenAnalysisIds,hiddenSourceIds]);
  const current=useRef(signature);current.current=signature;
  useEffect(()=>{setRun(null);setFocus(null);setError("");setExportStatus(null);},[scope,JSON.stringify(hiddenAnalysisIds),JSON.stringify(hiddenSourceIds)]);
  const liveRun=run?.signature===signature?run:null;
  function change(values){setDraft(d=>({...d,...values}));setRun(null);setFocus(null);setSelected(new Set());setError("");setExportStatus(null);}
  useEffect(()=>{if(session)session.referenceWholeRock=draft;},[draft,session]);
  const catalog=useRead(ids.length?JSON.stringify([scope,nonce]):"",()=>call(invoke,path,"plot_data.catalog",{analysis_ids:ids}));
  const inventory=useRead(JSON.stringify([nonce,scope]),()=>referenceApi.facets({filters:BASE}));
  // Source picker only lists measured whole-rock versions; never substitutes a revision.
  const versions=(inventory.value?.datasets||[]).filter(s=>s.total>0);
  const source=versions.find(s=>datasetKey(s)===draft.pin);
  const pins=source?[{dataset_id:source.dataset_id,version:source.version}]:[];
  const filters={...BASE,...(draft.rock?{rock:draft.rock}:{}),...(draft.region?{region:draft.region}:{})};
  const sourceFacets=useRead(source?JSON.stringify([pins,filters,nonce]):"",()=>referenceApi.facets({datasets:pins,filters}));
  const scoped=sourceFacets.value?.datasets?.[0];
  const options=catalog.value?.axes?.filter(measured)||[];
  const x=options.find(a=>axisKey(a)===draft.x),second=options.filter(a=>x&&groupKey(a)===groupKey(x)&&a.field!==x.field);
  const y=second.find(a=>axisKey(a)===draft.y);
  const pattern=catalog.value?.patterns?.[draft.kind],groups=patterns(options,pattern),group=groups.find(g=>g.key===draft.group);
  const axes=draft.kind==="binary"?(x&&y?[x,y]:[]):(group?.axes.filter(a=>!draft.omit.includes(a.field))||[]);
  const norm=pattern?.normalizations?.find(n=>n.id===draft.normalization);
  const ready=!!(ids.length&&scoped?.total&&axes.length>=2&&(draft.kind==="binary"||norm));
  async function build(){
    if(!ready||busy)return;
    const token=signature;setBusy(true);setError("");setRun(null);setFocus(null);setSelected(new Set());setExportStatus(null);
    try{
      await confirmDomains(invoke,path,all);
      const project_query={project_database_path:path,analysis_ids:ids,kind:draft.kind,axes,hidden_analysis_ids:hiddenAnalysisIds,hidden_source_ids:hiddenSourceIds,...(norm?{normalization:norm.id}:{})};
      const project_projection=await call(invoke,path,"plot_data.query",project_query);
      if(!project_projection.points?.length)throw Error("Нет валовых анализов проекта с выбранными осями и числовыми значениями, либо все такие анализы скрыты.");
      const payload={datasets:pins,filters,axes:axes.map(({field,unit})=>({field,unit})),project_query,project_projection};
      const p=await referenceApi.project(payload);
      if(p.filters?.domain!=="whole-rock"||p.filters.observation_kind!=="measured"||p.domain_scope?.unverified_count!==0||
        p.domain_scope?.domain_counts?.["whole-rock"]!==project_projection.points.length||p.datasets?.length!==1||datasetKey(p.datasets[0])!==draft.pin||
        p.project_projection_sha256!==project_projection.projection_sha256||(norm&&p.normalization?.id!==norm.id))
        throw Error("Сравнение не подтвердило валовый домен, версию источника или параметры диаграммы.");
      const byId=new Map(p.project_points.map(r=>[r.analysis_id,r]));
      if(project_projection.points.some(r=>!byId.has(r.analysis_id)))throw Error("Изменился состав выборки проекта.");
      const points=project_projection.points.map(r=>({...r,opacity:1,...(r.vertices?{vertices:byId.get(r.analysis_id).vertices}:{u:byId.get(r.analysis_id).u,v:byId.get(r.analysis_id).v})}));
      if(life.current&&current.current===token)setRun({signature:token,payload,projection:p,points,data:{...project_projection,ticks:p.ticks}});
    }catch(e){if(life.current&&current.current===token)setError(errorText(e));}finally{if(life.current)setBusy(false);}
  }
  async function save(){
    if(!liveRun||busy||liveRun.projection.exportable!==true||!liveRun.projection.plottable_total)return;
    const token=signature;setBusy(true);setExportStatus(null);
    try{
      await confirmDomains(invoke,path,all);if(current.current!==token)return;
      const r=await referenceApi.export({...liveRun.payload,reference_projection_sha256:liveRun.projection.reference_projection_sha256});
      if(life.current&&current.current===token&&r)setExportStatus({text:"Сохранены составы, оси, нормировка и закреплённые версии источников."});
    }catch(e){if(life.current&&current.current===token){setRun(null);setError(errorText(e)+" Постройте сравнение заново.");}}finally{if(life.current)setBusy(false);}
  }
  const picked=liveRun?.projection.rows.find(r=>referenceKey(r)===focus);
  const labels=Object.fromEntries(cohorts.flatMap((rows,i)=>rows.map(a=>[a.analysis_id,i?"B":"A"])));
  const coverage=liveRun?.projection.normalization?liveRun.data.axes.map((a,i)=>[a.field,liveRun.projection.rows.reduce((n,r)=>n+Number(r.vertices[i]?.status==="numeric"),0)]):null;
  return <section className="rk-stack rk-published" aria-label="Сравнить валовые породы с публикациями">
    <h3>Сравнить с публикациями</h3><p>Только измеренные валовые составы. Собственные анализы из A ({cohorts[0].length}) и B ({cohorts[1].length}) не меняются. Закрепите одну редакцию одного опубликованного набора.</p>
    {!ids.length&&<p className="rk-notice">Сначала выберите валовые анализы A или B.</p>}
    <div className="rk-pages"><button disabled={busy} onClick={()=>{setNonce(n=>n+1);setRun(null);setError("");setExportStatus(null);setFocus(null);}}>Обновить список и оси</button>
    {onOpenLibrary&&<button disabled={busy} onClick={onOpenLibrary}>Управление справочниками (ZIP)</button>}</div>
    <Status state={inventory}/><Status state={catalog}/>
    {inventory.value&&versions.length===0&&<p className="rk-notice">В установленных пакетах нет индивидуально измеренных валовых составов. Подключите подходящий справочник. Минералы и расчётные реконструкции сюда не включаются.</p>}
    <div className="rk-fields"><label>Источник и редакция<select aria-label="Источник и редакция валовых анализов" value={draft.pin} disabled={busy} onChange={e=>change({pin:e.target.value,rock:"",region:""})}>
      <option value="">Выберите набор вручную</option>{draft.pin&&!source&&<option value={draft.pin}>Закреплённая версия недоступна · {draft.pin}</option>}
      {versions.map(v=><option key={datasetKey(v)} value={datasetKey(v)}>{v.title||v.dataset_id} · {v.version} · {v.total} записей</option>)}</select></label>
      <label>Вид сравнения<select aria-label="Вид сравнения пород" value={draft.kind} disabled={busy} onChange={e=>change({kind:e.target.value,group:"",normalization:"",omit:[]})}>
        {Object.entries(KINDS).map(([v,t])=><option key={v} value={v}>{t}</option>)}</select></label></div>
    {source&&<><p><strong>{source.dataset_id} · версия {source.version}</strong><br/>{source.doi?"DOI: "+source.doi:source.source_url} · {source.license||"Лицензия не указана"}</p>
      <p className="rk-notice">Проверьте публикацию и номера проб: собственные повторно опубликованные образцы не являются независимым сравнением.</p><Status state={sourceFacets}/>
      <div className="rk-fields"><Facet caption="Порода в источнике" field="rock" draft={draft} change={change} values={scoped?.facets?.rock||[]} disabled={busy||sourceFacets.loading}/>
      <Facet caption="Регион в источнике" field="region" draft={draft} change={change} values={scoped?.facets?.region||[]} disabled={busy||sourceFacets.loading}/></div>
      {scoped&&<small>Измеренных валовых записей по фильтрам: {scoped.total}. Числовую применимость осей проверит сервис.</small>}</>}
    {draft.kind==="binary"?<div className="rk-fields"><label>Ось X<select aria-label="Валовая ось X" value={draft.x} disabled={busy} onChange={e=>change({x:e.target.value,y:""})}>
      <option value="">Выберите поле, единицу и метод</option>{options.map(a=><option key={axisKey(a)} value={axisKey(a)}>{describe(a)}</option>)}</select></label>
      <label>Ось Y<select aria-label="Валовая ось Y" value={draft.y} disabled={busy||!x} onChange={e=>change({y:e.target.value})}>
      <option value="">Выберите поле того же контекста</option>{second.map(a=><option key={axisKey(a)} value={axisKey(a)}>{describe(a)}</option>)}</select></label></div>:
      <><div className="rk-fields"><label>Контекст измерений<select aria-label="Контекст валового профиля" value={draft.group} disabled={busy} onChange={e=>change({group:e.target.value,omit:[]})}>
          <option value="">Выберите метод и набор</option>{groups.map(g=><option key={g.key} value={g.key}>{g.label} · {g.axes.length} эл.</option>)}</select></label>
        <label>Эталон нормировки<select aria-label="Эталон валового профиля" value={draft.normalization} disabled={busy} onChange={e=>change({normalization:e.target.value})}>
          <option value="">Выберите эталон</option>{pattern?.normalizations?.map(n=><option key={n.id} value={n.id}>{NAMES[n.label]||n.label} · Sun и McDonough, 1989</option>)}</select></label></div>
        {norm&&<small>{norm.id} · {norm.table} · знаменатели {norm.unit}. Результат безразмерный; исходные единицы и пропуски сохранены.</small>}
        {group&&<details><summary>Элементы профиля · {axes.length} из {pattern.elements.length}</summary><p>{axes.length<pattern.elements.length?"Неполный набор осей: промежутки между выбранными элементами не изображают полный спектр.":""} Отсутствующие измерения остаются пропусками.</p>
          <div className="rk-fields">{group.axes.map(a=><label key={a.field} className="rk-assay"><input type="checkbox" checked={!draft.omit.includes(a.field)} disabled={busy} onChange={e=>change({omit:e.target.checked?draft.omit.filter(f=>f!==a.field):[...draft.omit,a.field]})}/>{a.field} [{a.unit}]</label>)}</div></details>}
        {group&&<small>Выбранные элементы: {axes.map(a=>a.field+" ["+a.unit+"]").join(", ")}</small>}</>}
    {ids.length&&catalog.value&&(draft.kind==="binary"?options.length<2:!groups.length)&&<p className="rk-notice">Нет двух распознанных измеренных полей в подходящем аналитическом контексте. Проверьте импорт и назначение метода.</p>}
    <button className="primary-button" disabled={!ready||busy} onClick={build}>{busy?"Обработка…":"Построить сравнение"}</button>
    {error&&<p role="alert" className="rk-warning">{error}</p>}
    {liveRun&&<section aria-label="Результат валового сравнения" className="rk-stack" data-reference-domain="whole-rock"
      data-reference-sha256={liveRun.projection.reference_projection_sha256} data-project-sha256={liveRun.projection.project_projection_sha256}>
      <p><strong>◇ Опубликованные валовые анализы · {source.dataset_id} / {source.version}</strong><br/>Фильтры: {draft.rock||"все породы"} · {draft.region||"все регионы"}; только измерения.<br/>
      Собственные: <span style={{color:COLOURS.A}}>● A</span> {liveRun.points.filter(p=>labels[p.analysis_id]==="A").length}; <span style={{color:COLOURS.B}}>■ B</span> {liveRun.points.filter(p=>labels[p.analysis_id]==="B").length} · вне диаграммы: {ids.length-liveRun.points.length} (нет применимых значений либо скрыто).</p>
      <PlotCanvas key={liveRun.projection.reference_projection_sha256} data={liveRun.data} points={liveRun.points} selected={selected}
        onSelect={(items,mode)=>setSelected(prev=>{const next=mode==="replace"?new Set():new Set(prev);for(const id of items){if(mode==="toggle"&&next.has(id))next.delete(id);else next.add(id);}return next;})}
        shape="rectangle" colorFor={()=>COLOURS.A} categoryColor={id=>COLOURS[labels[id]]||COLOURS.A} categorySymbol={id=>labels[id]==="B"?"square":"circle"} fieldStyles={new Map()}
        referencePoints={liveRun.projection.rows} referenceSelected={focus} onReferenceSelect={row=>setFocus(referenceKey(row))}/>
      <ReferencePanelStatus state="ready" projection={liveRun.projection} localCount={liveRun.points.length} catalog={liveRun.projection.dataset_metadata} open={referenceApi.open}/>
      {coverage&&<details><summary>Наличие элементов в опубликованных профилях</summary>{coverage.map(([f,n])=><p key={f}>{f}: {n} числовых отношений / {liveRun.projection.total} записей</p>)}</details>}
      {picked&&<section aria-label="Опубликованная валовая проба"><div className="rk-panelhead"><strong>{picked.sample||picked.source_record_id} · {picked.rock||"Порода не указана"}</strong><button onClick={()=>setFocus(null)}>Закрыть сведения</button></div>
        <p>{picked.region||"Регион не указан"} · {picked.source_locator} · {picked.reference_doi||source.doi||""}</p><p>Запись: {picked.source_record_id} · {picked.dataset_id} / {picked.version}</p>
        <div className="rk-scroll"><table className="rk-table"><thead><tr><th>Поле</th><th>Исходное значение</th><th>Метод / состояние</th><th>Ячейка</th></tr></thead><tbody>
          {(picked.measurements||[]).map((m,i)=><tr key={i}><th>{m.field}</th><td>{m.raw_token??"—"} {m.unit}</td><td>{m.method||"не указан"} {m.qualifier||""}</td><td>{m.source_cell}</td></tr>)}</tbody></table></div></section>}
      <button disabled={busy||!liveRun.projection.exportable||!liveRun.projection.plottable_total} onClick={save}>Выгрузить составы и источники (JSON)</button>
      {!liveRun.projection.exportable&&<p role="status">Лицензия не подтверждена для выгрузки состава.</p>}
      {exportStatus&&<p role={exportStatus.error?"alert":"status"}>{exportStatus.error||exportStatus.text}</p>}
    </section>}
    <small>Это отдельное валовое сравнение, не изменение раскладок «Построение». JSON сохраняет научную проекцию и источники; исходные анализы не нормируются на месте.</small>
  </section>;
}

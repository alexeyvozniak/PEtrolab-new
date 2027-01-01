import {useEffect,useMemo,useState} from "react";
import {ReferenceInspector,referenceRequest} from "./ReferenceOverlay";
import {datasetKey,referenceKey} from "./referencePreferences";

const DIGEST=/^[a-f0-9]{64}$/;
const within=value=>Number.isFinite(value)&&value>=0&&value<=1;
const count=value=>Number.isSafeInteger(value)&&value>=0;
const cellKey=({x,y})=>x+":"+y;
const sortedObject=value=>JSON.stringify(Object.entries(value||{}).sort(([a],[b])=>a.localeCompare(b)));
const fnum=value=>new Intl.NumberFormat("ru-RU").format(value);
const gridOptions=[16,32,64,96,128];

function cellCounts(cells,bins) {
  if(!Array.isArray(cells))throw new Error("Сервис не вернул ячейки обзора.");
  const found=new Map();
  for(const item of cells){
    if(!Number.isInteger(item.x)||!Number.isInteger(item.y)||item.x<0||item.y<0||item.x>=bins||item.y>=bins||!count(item.count)||item.count===0||found.has(cellKey(item)))throw new Error("Сервис вернул недействительные интервалы плотности.");
    found.set(cellKey(item),item.count);
  }
  return found;
}
const sum=map=>[...map.values()].reduce((a,b)=>a+b,0);

/** Fail closed: only exact backend count grids with matching pinned selection. */
export function validateReferenceDensity(response,request,data,bins) {
  if(response?.display_mode!=="reference_density_count_grid"||response.sampling!=="none"||response.is_measurement_points!==false||
    !DIGEST.test(response.density_sha256||"")||response.project_projection_sha256!==data.projection_sha256||
    !Array.isArray(response.project_points)||response.project_points.length!==data.points.length||
    response.project_points.some((p,i)=>p.analysis_id!==data.points[i].analysis_id||!within(p.u)||!within(p.v)||
      JSON.stringify(p.values)!==JSON.stringify(data.points[i].values))||
    response.binning?.coordinate_space!=="shared_linear_normalized"||response.binning?.bins_x!==bins||response.binning?.bins_y!==bins||
    !count(response.total)||!count(response.plottable_total)||!count(response.excluded_count)||!count(response.point_limit)||
    response.plottable_total<=response.point_limit||response.plottable_total+response.excluded_count!==response.total||
    sortedObject(response.filters)!==sortedObject(request.filters)||
    !Array.isArray(response.datasets)||JSON.stringify(response.datasets.map(datasetKey))!==JSON.stringify(request.datasets.map(datasetKey))||
    !Array.isArray(response.dataset_metadata)||JSON.stringify(response.dataset_metadata.map(datasetKey))!==JSON.stringify(request.datasets.map(datasetKey))||
    !Array.isArray(response.bounds)||response.bounds.length!==2||response.bounds.some((a,i)=>a.field!==request.axes[i].field||a.unit!==request.axes[i].unit||!Number.isFinite(a.minimum)||!Number.isFinite(a.maximum)||a.minimum>a.maximum)||
    !Array.isArray(response.ticks)||response.ticks.length!==2||response.ticks.some(axis=>!Array.isArray(axis)||axis.some(tick=>!within(tick.at)||typeof tick.label!=="string"))||
    response.legend?.quantity!=="exact_reference_observation_count"){
    throw new Error("Сервис вернул несовместимый обзор плотности. Обновите диаграмму.");
  }
  const combined=cellCounts(response.cells,bins);
  if(sum(combined)!==response.plottable_total||Math.max(0,...combined.values())!==response.max_cell_count)throw new Error("Число записей в сетке не совпало с точным отбором.");
  if(!Array.isArray(response.dataset_counts)||response.dataset_counts.length!==request.datasets.length)throw new Error("Нет точных подсчётов по источникам.");
  const aggregate=new Map();let total=0,eligible=0,excluded=0;
  response.dataset_counts.forEach((source,index)=>{
    if(datasetKey(source)!==datasetKey(request.datasets[index])||source.domain!==request.filters.domain||source.observation_kind!==request.filters.observation_kind||!count(source.total)||!count(source.plottable_total)||!count(source.excluded_count)||source.plottable_total+source.excluded_count!==source.total)throw new Error("Подсчёты источника не совпали с выбранным типом наблюдений.");
    const cells=cellCounts(source.cells,bins);
    if(sum(cells)!==source.plottable_total)throw new Error("Число записей в сетке источника не совпало с отбором.");
    for(const [key,n] of cells)aggregate.set(key,(aggregate.get(key)||0)+n);
    total+=source.total;eligible+=source.plottable_total;excluded+=source.excluded_count;
  });
  if(total!==response.total||eligible!==response.plottable_total||excluded!==response.excluded_count||aggregate.size!==combined.size||[...combined].some(([key,n])=>aggregate.get(key)!==n))throw new Error("Общая сетка не совпала с суммой выбранных источников.");
  return response;
}

export function useReferenceDensity(api,config,data,bins,epoch) {
  const [result,setResult]=useState(null);
  const signature=JSON.stringify([config,data?.projection_sha256,bins,epoch]);
  const enabled=Boolean(bins&&api?.density&&data?.projectQuery);
  useEffect(()=>{
    if(!enabled)return;
    let active=true;
    const request={...referenceRequest(config,data),bins};
    api.density(request).then(response=>validateReferenceDensity(response,request,data,bins)).then(response=>{
      if(active)setResult({signature,api,data,response});
    }).catch(error=>{if(active)setResult({signature,api,data,error:error.message||String(error)});});
    return()=>{active=false;};
  },[enabled,signature,api,data]);
  if(!enabled)return {state:"off"};
  const current=result?.signature===signature&&result?.api===api&&result?.data===data?result:null;
  if(!current)return {state:"loading",note:"Считаю все подходящие справочные наблюдения по интервалам…"};
  if(current.error)return {state:"blocked",note:current.error};
  return {state:"ready",projection:current.response};
}

export function densityCountColor(n,max) {
  const t=.12+.88*Math.sqrt(n/max);
  const low=[231,244,246],high=[18,64,99];
  return `rgb(${low.map((v,i)=>Math.round(v+(high[i]-v)*t)).join(",")})`;
}

/** Rectangles are overview cells, not selectable project or literature points.
    Default pointer transparency preserves lasso, zoom and existing selection. */
export function DensityGrid({density,inspect,selectedCell,onCell,px,py,contains}) {
  if(!density)return null;
  const {bins_x,bins_y}=density.binning;
  return <g className="reference-density-grid" aria-label="Точная плотность справочных наблюдений">
    {density.cells.map(cell=>{
      const x=px(cell.x/bins_x),right=px((cell.x+1)/bins_x),y=py((cell.y+1)/bins_y),bottom=py(cell.y/bins_y);
      const visible=contains((x+right)/2,(y+bottom)/2),selected=selectedCell&&cellKey(selectedCell)===cellKey(cell);
      const label=`Интервал ${cell.x+1}, ${cell.y+1}: ${fnum(cell.count)} справочных наблюдений`;
      const activate=event=>{event.stopPropagation();onCell?.(cell);};
      return <rect key={cellKey(cell)} className="reference-density-cell" data-density-cell={cellKey(cell)} data-density-count={cell.count}
        x={x} y={y} width={right-x} height={bottom-y} fill={densityCountColor(cell.count,density.max_cell_count)}
        stroke={selected?"#e39a24":"none"} strokeWidth={selected?1.5:0} opacity={.88}
        pointerEvents={inspect?"auto":"none"} role={inspect?"button":undefined} aria-label={inspect?label:undefined}
        aria-pressed={inspect?Boolean(selected):undefined} tabIndex={inspect&&visible?0:-1} aria-hidden={!inspect||!visible||undefined}
        onPointerDown={inspect?event=>event.stopPropagation():undefined} onPointerUp={inspect?event=>event.stopPropagation():undefined}
        onClick={inspect?activate:undefined} onDoubleClick={inspect?event=>event.stopPropagation():undefined}
        onContextMenu={inspect?event=>{event.preventDefault();event.stopPropagation();}:undefined}
        onKeyDown={inspect?event=>{if(event.key==="Enter"||event.key===" "){event.preventDefault();activate(event);}}:undefined}>
        <title>{label}</title>
      </rect>;
    })}
  </g>;
}

const WARNING_LABELS={
  shared_raw_source:"У наборов общий исходный файл.",
  cross_dataset_overlap_not_verified:"Совпадения анализов разных источников не проверены.",
  project_domain_unverified:"Для части анализов проекта материал не подтверждён.",
  analytical_method_equivalence_not_established:"Эквивалентность методов не установлена.",
  source_doi_breakdown_limit:"Разбивка по DOI ограничена. Точные итоги по версиям сохранены.",
};
const REASON_LABELS={below_detection_limit:"Ниже предела обнаружения",missing:"Нет измерения",ambiguous:"Неоднозначные измерения",not_measured:"Неизмеренное значение",uncertain_fe_form:"Не подтверждена форма Fe",analytical_context_mismatch:"Разные аналитические контексты",unresolved:"Не разрешено",not_applicable:"Не применимо"};

function DensitySourceRows({api,density,request,cell}) {
  const [source,setSource]=useState("");
  const [offset,setOffset]=useState(0);
  const [focused,setFocused]=useState(null);
  const [loaded,setLoaded]=useState(null);
  const limit=12;
  const options=density.dataset_counts.flatMap(entry=>{
    const found=entry.cells.find(item=>cellKey(item)===cellKey(cell));
    return found?[{entry,n:found.count,title:density.dataset_metadata.find(item=>datasetKey(item)===datasetKey(entry))?.title||entry.dataset_id}]:[];
  });
  const chosen=options.find(item=>datasetKey(item.entry)===source);
  const exact=chosen?.n??cell.count;
  const signature=JSON.stringify([density.density_sha256,cellKey(cell),source,offset]);
  useEffect(()=>{
    let active=true;
    const selected=chosen?{dataset_id:chosen.entry.dataset_id,version:chosen.entry.version}:undefined;
    api.densityRows({...request,density_sha256:density.density_sha256,x:cell.x,y:cell.y,...(selected?{dataset:selected}:{}),limit,offset}).then(page=>{
      const ids=new Set();
      if(page?.density_sha256!==density.density_sha256||page.cell?.x!==cell.x||page.cell?.y!==cell.y||page.total!==exact||page.offset!==offset||page.limit!==limit||
          !Array.isArray(page.rows)||page.rows.length!==Math.min(limit,Math.max(0,exact-offset))||
          page.rows.some(row=>{
            const key=referenceKey(row);
            if(ids.has(key)||!(selected?datasetKey(row)===datasetKey(selected):options.some(item=>datasetKey(row)===datasetKey(item.entry)))||!Array.isArray(row.matched_axes)||
              row.matched_axes.length!==2||row.matched_axes.some(a=>a.status!=="numeric"||!Number.isFinite(a.value)))return true;
            ids.add(key);return false;
          }))throw new Error("Исходные записи не совпали с закреплённой ячейкой.");
      if(active)setLoaded({signature,page});
    }).catch(error=>{if(active)setLoaded({signature,error:error.message||String(error)});});
    return()=>{active=false;};
  },[signature,api]);
  const current=loaded?.signature===signature?loaded:null;
  const row=current?.page?.rows.find(item=>referenceKey(item)===focused);
  return <section className="density-source-rows reference-inspector" aria-label="Исходные записи интервала">
    <strong>Интервал {cell.x+1}, {cell.y+1} · {fnum(exact)} наблюдений</strong>
    <small>Это записи источника, не вымышленные значения центра ячейки.</small>
    <label>Источник <select aria-label="Источник записей интервала" value={source} onChange={event=>{setSource(event.target.value);setOffset(0);setFocused(null);}}>
      <option value="">Все источники ({fnum(cell.count)})</option>
      {options.map(item=><option key={datasetKey(item.entry)} value={datasetKey(item.entry)}>{item.title} ({fnum(item.n)})</option>)}
    </select></label>
    {!current?<small role="status">Загружаю исходные записи…</small>:current.error?<small role="alert">{current.error}</small>:<>
      <div className="density-rows-list">{current.page.rows.map(item=><button type="button" className="density-row outline-button" key={referenceKey(item)} aria-pressed={focused===referenceKey(item)} onClick={()=>setFocused(referenceKey(item))}>
        <b>{item.sample||item.source_record_id} · {item.phase_original||item.phase||"Фаза не указана"}</b>
        <span>{item.matched_axes.map(a=>`${a.field}: ${a.measurement?.raw_token??a.value} ${a.unit}`).join(" · ")}</span>
        <small>{item.method||"Метод не указан"} · {item.reference_doi||item.dataset_id} · {item.source_record_id}</small>
      </button>)}</div>
      <div className="density-pagination"><button type="button" className="outline-button" disabled={offset===0} onClick={()=>{setOffset(Math.max(0,offset-limit));setFocused(null);}}>Назад</button>
        <small>{fnum(offset+1)}–{fnum(offset+current.page.rows.length)} из {fnum(exact)}</small>
        <button type="button" className="outline-button" disabled={offset+limit>=exact} onClick={()=>{setOffset(offset+limit);setFocused(null);}}>Далее</button></div>
      {row&&<ReferenceInspector row={row} dataset={density.dataset_metadata.find(item=>datasetKey(item)===datasetKey(row))} onClose={()=>setFocused(null)} open={api.open}/>}
    </>}
  </section>;
}

export function ReferenceDensityPanel({state,projection,note,api,config,data,bins,setBins,deactivate,inspect,setInspect,cell,clearCell,localCount}) {
  const [exportStatus,setExportStatus]=useState(null);
  const request=useMemo(()=>({...referenceRequest(config,data),bins}),[config,data,bins]);
  if(state!=="ready")return <div className="reference-panel-status"><small role={state==="blocked"?"alert":"status"}>{note}</small>
    <button className="outline-button" type="button" onClick={deactivate}>Закрыть обзор плотности</button></div>;
  const d=projection;
  const legend=[...new Set([1,Math.max(1,Math.ceil(d.max_cell_count/4)),Math.max(1,Math.ceil(d.max_cell_count/2)),d.max_cell_count])];
  const exportGrid=async()=>{
    setExportStatus({busy:true});
    try{
      const answer=await api.densityExport({...request,density_sha256:d.density_sha256});
      setExportStatus({message:answer?"Сохранены интервалы, точные подсчёты и источники (JSON).":""});
    }catch(error){setExportStatus({error:error.message||String(error)});}
  };
  return <section className="reference-density-panel reference-panel-status" aria-label="Обзор плотности справочных наблюдений">
    <header className="density-heading"><strong>Плотность справочных наблюдений</strong><button className="outline-button" type="button" onClick={deactivate}>Закрыть обзор</button></header>
    <div className="density-summary"><span><b>{fnum(d.plottable_total)}</b> справочных записей</span><span><b>{fnum(localCount)}</b> свои точки</span><span><b>{fnum(d.excluded_count)}</b> исключено</span></div>
    <small>{d.filters.observation_kind==="aggregate"?"Агрегаты, не индивидуальные измерения. ":""}Точный подсчёт всех подходящих записей в {bins}×{bins} интервалах; не отдельные точки и не число независимых проб. Без выборочного прореживания.</small>
    <div className="density-colors" aria-label="Легенда числа наблюдений">{legend.map(n=><span key={n}><i style={{background:densityCountColor(n,d.max_cell_count)}}/>{fnum(n)}</span>)}</div>
    <small>Цвет по корню из числа наблюдений в ячейке; подписи показывают точные числа. Окрашены только непустые интервалы. {d.bounds.some(a=>a.degenerate)?"Постоянная ось расположена посередине.":""}</small>
    <div className="density-controls"><label>Сетка <select aria-label="Размер сетки плотности" value={bins} onChange={event=>setBins(Number(event.target.value))}>{gridOptions.map(n=><option key={n} value={n}>{n} × {n}</option>)}</select></label>
      <button className="outline-button" type="button" aria-pressed={inspect} onClick={()=>setInspect(!inspect)}>{inspect?"Вернуться к отбору своих точек":"Просмотреть исходные записи в интервале"}</button></div>
    <small>{inspect?"Нажмите на окрашенный интервал. Собственные точки сохраняют обычный отбор.":"Сейчас отбор своих точек работает как обычно. Для просмотра исходных записей включите режим интервалов."}</small>
    <details><summary>Источники и качество ({d.dataset_counts.length})</summary>
      {d.dataset_counts.map(entry=><div className="density-dataset" key={datasetKey(entry)}><b>{d.dataset_metadata.find(item=>datasetKey(item)===datasetKey(entry))?.title||entry.dataset_id}</b>
        <small>{entry.dataset_id} · {entry.version} · {fnum(entry.plottable_total)} из {fnum(entry.total)} · исключено {fnum(entry.excluded_count)}</small>
        <small>{d.dataset_metadata.find(item=>datasetKey(item)===datasetKey(entry))?.license||"Лицензия не указана"}</small></div>)}
      {Object.entries(d.exclusion_reason_counts||{}).map(([reason,n])=><small key={reason}>{REASON_LABELS[reason]||reason}: {fnum(n)}</small>)}
      <small>Причины исключения могут пересекаться.</small>
      {d.warnings?.map(warning=><small key={warning}>{WARNING_LABELS[warning]||warning}</small>)}
    </details>
    {cell&&<><button type="button" className="outline-button" onClick={clearCell}>Закрыть записи интервала</button>
      <DensitySourceRows key={d.density_sha256+":"+cellKey(cell)} api={api} density={d} request={request} cell={cell}/></>}
    {api.densityExport&&<button type="button" className="outline-button" disabled={exportStatus?.busy||d.exportable!==true} onClick={exportGrid}>Выгрузить обзор и источники (JSON)</button>}
    {d.exportable!==true&&<small role="status">Лицензия на распространение не подтверждена. Экспорт обзора недоступен.</small>}
    {exportStatus?.message&&<small role="status">{exportStatus.message}</small>}{exportStatus?.error&&<small role="alert">{exportStatus.error}</small>}
    <small>Графический экспорт и сохранение раскладки с обзором пока недоступны; JSON фиксирует закреплённые версии, интервалы и точные подсчёты.</small>
  </section>;
}

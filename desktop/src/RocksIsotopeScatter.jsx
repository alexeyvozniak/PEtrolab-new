import React, { useMemo, useState } from "react";

const GROUPS=["A","B","ungrouped"];
const style={A:{label:"Выборка A",color:"#286d8f"},B:{label:"Выборка B",color:"#ad5d27"},ungrouped:{label:"Без выборки",color:"#647681"}};
const basisLabels={measured_ratio:"измеренное отношение",reported_initial_ratio:"начальное отношение из источника",reported_epsilon:"ε из источника"};
const source=c=>[c.source_name,c.sheet_name,c.source_cell].filter(Boolean).join(" / ");
const exact=n=>String(n);

// Linear display transform only: preserve differences between nearby ratios; normalize only on overflow.
function axisGeometry(values){
  const low=Math.min(...values),high=Math.max(...values);
  if(low===high)return {position:()=>.5,ticks:[{at:.5,label:exact(low)}],constant:true};
  const delta=high-low,magnitude=Math.max(Math.abs(low),Math.abs(high));
  const position=value=>Number.isFinite(delta)?(value-low)/delta:(value/magnitude-low/magnitude)/(high/magnitude-low/magnitude);
  const middle=low/2+high/2,ticks=[{at:0,label:exact(low)}];
  if(middle>low&&middle<high)ticks.push({at:position(middle),label:exact(middle)});
  ticks.push({at:1,label:exact(high)});
  return {position,ticks,constant:false};
}

// A graph of verified service pairs, not another matching implementation. Refuse an inconsistent response.
export function verifiedIsotopeScatter(result,cohortLabels={}){
  if(result?.protocol!=="rocks.isotopes.compare_reported/1"||result.status!=="aligned"||!result.axes?.x||!result.axes?.y||
    !Array.isArray(result.pairs)||!result.pairs.length||result.pairs.length>2000||result.summary?.aligned_analyses!==result.pairs.length||
    !Array.isArray(result.cells)||!Array.isArray(result.excluded))return null;
  const cells=new Map(result.cells.map(c=>[c.measurement_id,c]));
  if(cells.size!==result.cells.length)return null;
  const coords=new Map(),ids=new Set(),records=[];
  const match=(cell,pair,axis,value)=>cell&&cell.analysis_id===pair.analysis_id&&cell.sample_id===pair.sample_id&&cell.value===value&&
    cell.reason==null&&cell.review?.material_id===pair.material_id&&!cell.review_issue&&cell.source_cell&&cell.source_cell_provenance_id&&cell.source_fingerprint_sha256&&
    ["field","unit","method","measurement_set"].every(k=>cell[k]===axis[k])&&["basis","age_ma","reference"].every(k=>cell.review[k]===axis[k]);
  for(const pair of result.pairs){
    const xCell=cells.get(pair.x_measurement_id),yCell=cells.get(pair.y_measurement_id);
    if(!pair.analysis_id||!pair.sample_id||!pair.material_id||ids.has(pair.analysis_id)||pair.x_measurement_id===pair.y_measurement_id||
      !Number.isFinite(pair.x)||!Number.isFinite(pair.y)||!match(xCell,pair,result.axes.x,pair.x)||!match(yCell,pair,result.axes.y,pair.y))return null;
    ids.add(pair.analysis_id);
    const group=["A","B"].includes(cohortLabels[pair.analysis_id])?cohortLabels[pair.analysis_id]:"ungrouped",record={pair,xCell,yCell,group};
    records.push(record);
    const key=JSON.stringify([pair.x,pair.y]);
    if(!coords.has(key))coords.set(key,{key,x:pair.x,y:pair.y,records:[]});
    coords.get(key).records.push(record);
  }
  if(result.excluded.some(r=>ids.has(r.analysis_id)))return null;
  return {coords:[...coords.values()],records,X:axisGeometry(records.map(r=>r.pair.x)),Y:axisGeometry(records.map(r=>r.pair.y)),
    counts:Object.fromEntries(GROUPS.map(g=>[g,records.filter(r=>r.group===g).length]))};
}
function AxisProof({axis,label}){
  return <div className="ri-axis-proof"><strong>{label}: {axis.field}</strong><span>{basisLabels[axis.basis]} · {axis.unit==="epsilon"?"ε, безразмерно":"отношение, безразмерно"}
    {axis.age_ma!=null?` · ${axis.age_ma} млн лет · ${axis.reference}`:" · без приведения к возрасту"}</span>
    <small>Метод: {axis.method||"не указан"} · набор: {axis.measurement_set||"не указан"}</small></div>;
}
function Mark({group}){
  const color=style[group].color;
  if(group==="A")return <circle r="5" fill={color} stroke="#123a4a" strokeWidth="1"/>;
  if(group==="B")return <rect x="-5" y="-5" width="10" height="10" rx="1" fill={color} stroke="#683611" strokeWidth="1"/>;
  return <path d="M0 -6 6 0 0 6 -6 0Z" fill={color} stroke="#3d484b" strokeWidth="1"/>;
}
function Evidence({cell,axis,onInspect}){
  return <div className="ri-point-evidence"><strong>{axis}: <span>{cell.raw_token}</span> <small>[{cell.unit}]</small></strong>
    <span>{source(cell)} · {cell.method} · {cell.measurement_set||"набор не указан"}</span>
    <button type="button" onClick={()=>onInspect(cell)}>Проверить ячейку {axis}</button></div>;
}
export default function RocksIsotopeScatter({result,cohortLabels,sampleLabels={},onInspect}){
  const data=useMemo(()=>verifiedIsotopeScatter(result,cohortLabels),[result,cohortLabels]);
  const [shown,setShown]=useState(()=>Object.fromEntries(GROUPS.map(g=>[g,true]))),[picked,setPicked]=useState(null);
  if(!data)return <p role="alert">Диаграмма недоступна: ответ сопоставления не содержит полностью проверенных пар и ссылок на исходные ячейки. Таблица остаётся доступной.</p>;
  const coords=data.coords.map(c=>({...c,records:c.records.filter(r=>shown[r.group])})).filter(c=>c.records.length);
  const count=coords.reduce((n,c)=>n+c.records.length,0),current=coords.find(c=>c.key===picked);
  const w=690,h=315,left=122,right=w-35,top=27,bottom=h-58;
  const xt=t=>left+10+t*(right-left-20),yt=t=>bottom-10-t*(bottom-top-20);
  return <section className="ri-scatter" aria-label="Диаграмма изотопных пар">
    <h4>Диаграмма исходных пар X–Y</h4><p>Одна запись — один сопоставленный анализ; совпадающие координаты не усредняются. Линейные шкалы без пересчёта возраста, ε или стандартов.</p>
    <div className="ri-axis-context"><AxisProof axis={result.axes.x} label="X"/><AxisProof axis={result.axes.y} label="Y"/></div>
    <fieldset className="ri-group-filter"><legend>Отображение проверенных пар</legend>{GROUPS.filter(g=>data.counts[g]>0).map(g=><label key={g}>
      <input type="checkbox" aria-label={`Показать ${g==="ungrouped"?"без выборки":"выборку "+g}`} checked={shown[g]} onChange={e=>{const checked=e.target.checked;setShown(v=>({...v,[g]:checked}));}}/>
      <svg aria-hidden="true" viewBox="-8 -8 16 16"><Mark group={g}/></svg> {style[g].label} · {data.counts[g]}</label>)}</fieldset>
    <p className="ri-scatter-count" role="status">Показано {count} из {data.records.length} сопоставленных анализов; координат: {coords.length}; исключено при проверке: {result.excluded.length}. Границы осей неизменны при скрытии выборки.</p>
    {!count&&<p>Все выборки скрыты. Отметьте нужную, чтобы снова увидеть пары; таблица ниже не меняется.</p>}
    <figure className="ri-scatter-figure"><div className="ri-scatter-scroll" tabIndex={0} aria-label="Область изотопной диаграммы">
      <svg role="group" aria-label="Изотопная диаграмма X–Y" viewBox={`0 0 ${w} ${h}`}>
        <rect x={left} y={top} width={right-left} height={bottom-top} fill="white" stroke="#9babb0"/>
        {data.X.ticks.map(t=><g key={t.at}><line x1={xt(t.at)} y1={top} x2={xt(t.at)} y2={bottom} stroke="#d7e1e4"/>
          <text x={xt(t.at)} y={bottom+20} textAnchor="middle">{t.label}</text></g>)}
        {data.Y.ticks.map(t=><g key={t.at}><line x1={left} y1={yt(t.at)} x2={right} y2={yt(t.at)} stroke="#d7e1e4"/>
          <text x={left-9} y={yt(t.at)+4} textAnchor="end">{t.label}</text></g>)}
        <text x={(left+right)/2} y={h-8} textAnchor="middle" className="ri-axis-title">{result.axes.x.field} ({result.axes.x.unit})</text>
        <text transform={`translate(14 ${(top+bottom)/2}) rotate(-90)`} textAnchor="middle" className="ri-axis-title">{result.axes.y.field} ({result.axes.y.unit})</text>
        {coords.map(c=>{const groups=[...new Set(c.records.map(r=>r.group))],group=groups[0],multi=c.records.length>1;
          const label=`X ${exact(c.x)}, Y ${exact(c.y)}; ${multi?`${c.records.length} совпадающих анализов`:(sampleLabels[c.records[0].pair.analysis_id]||c.records[0].pair.sample_id)+`, ${style[group].label}`}`;
          return <g key={c.key} data-isotope-point="" data-x={exact(c.x)} data-y={exact(c.y)} data-groups={groups.join(",")} transform={`translate(${xt(data.X.position(c.x))} ${yt(data.Y.position(c.y))})`}
            role="button" tabIndex={0} aria-label={label} aria-pressed={current?.key===c.key} className="ri-scatter-marker" onClick={()=>setPicked(c.key)} onKeyDown={e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();setPicked(c.key);}}}>
            <title>{label}</title><circle r="11" fill="transparent"/>{current?.key===c.key&&<circle r="10" fill="none" stroke="#183e4c" strokeWidth="1.5"/>}
            {multi?<><circle r="7" fill="white" stroke="#526a74" strokeWidth="1.5"/><text y="3.5" textAnchor="middle" className="ri-overlap-count">{c.records.length}</text></>:<Mark group={group}/>}
          </g>;})}
      </svg></div><figcaption>{(data.X.constant||data.Y.constant)&&"Постоянное значение помещено ровно в центр соответствующей оси. "}
        Кружок — A, квадрат — B, ромб — без выборки. Число внутри контура — несколько анализов в одной координате. Нажмите точку для проверки источника; все пары остаются в таблице.</figcaption></figure>
    {current&&<section className="ri-point-review" aria-label="Исходные значения выбранных точек"><h5>В этой координате: {current.records.length}</h5>
      {current.records.map(({pair,xCell,yCell,group})=><article key={pair.analysis_id}><strong>{style[group].label} · {sampleLabels[pair.analysis_id]||"Образец"} · {pair.material_id}</strong>
        <small>Sample ID: <code>{pair.sample_id}</code> · Analysis ID: <code>{pair.analysis_id}</code></small>
        <div className="ri-point-grid"><Evidence cell={xCell} axis="X" onInspect={onInspect}/><Evidence cell={yCell} axis="Y" onInspect={onInspect}/></div>
      </article>)}<button type="button" onClick={()=>setPicked(null)}>Закрыть сведения о точке</button></section>}
    <small>Не показаны 2σ и погрешности, линии смешения или тренды: они не проверены этой операцией. Это предпросмотр; сохранение и экспорт диаграммы с паспортом проверки пока недоступны.</small>
  </section>;
}

import React, { useEffect, useRef, useState } from "react";
import { invokePetrolab } from "./desktopApi";
import "./rocksNormalization.css";

const modes = {major_sum_100:"Главные оксиды к 100 %", ree_pattern:"Спектр РЗЭ", spider:"Мультиэлементный спектр"};
const iron = {as_reported_FeOt:"Всё железо как FeOt", as_reported_Fe2O3t:"Всё железо как Fe₂O₃t",
  as_reported_separate_FeO_Fe2O3:"FeO и Fe₂O₃ измерены отдельно"};
const labels = {no_confirmed_sample:"Нет подтверждённого образца",not_confirmed_whole_rock:"Не подтверждён валовый анализ",
  different_source_sheet_or_block:"Другой источник, лист или блок",missing:"Нет измерения",blank:"Пустая ячейка",
  censored:"Ниже предела обнаружения",negative_concentration:"Отрицательное содержание",no_valid_normalized_values:"Нет допустимых отношений",
  ambiguous_measurements:"Неоднозначные повторы",unit_method_or_set_mismatch:"Другая единица, метод или набор",
  unconfirmed_or_different_iron_form:"Не подтверждена требуемая форма железа",
  original_header_iron_mismatch:"Форма железа не совпадает с исходным заголовком: проверьте и переимпортируйте таблицу",oxide_exceeds_100_wt_percent:"Оксид выше 100 мас.%",
  zero_denominator:"Нулевая сумма",zero_on_log_axis:"Измеренный ноль не отображается на логарифмической шкале",
  insufficient_linked_samples:"Недостаточно связанных образцов",constant_x:"Постоянная ось X",constant_y:"Постоянная ось Y",
  constant_both:"Обе оси постоянны",not_determined:"Не определено",invalid_numeric_token:"Некорректное числовое значение",
  ratio_out_of_numeric_range:"Отношение вне числового диапазона",no_linked_sample:"Не подтверждён образец",
  unconfirmed_analysis_domain:"Не подтверждён домен",different_analysis_domain:"Другой аналитический материал",
  non_numeric:"Нечисловое значение"};
const msg = value => String(value??"").split(":").map(s=>labels[s]??s).join(": ");
const num = v => typeof v === "number" && Number.isFinite(v) ? v.toLocaleString("ru-RU",{maximumSignificantDigits:9}) : "—";
const uniq = xs => [...new Set(xs)];
const labelRef = r => ({"C1 chondrite":"Хондрит C1","Primitive mantle (diagram values)":"Примитивная мантия (нормировка диаграммы)"}[r?.label] || r?.label || "—");
const scopeKey = r => JSON.stringify([r.source_id,r.sheet_name,r.block_id]);
const methodKey = r => JSON.stringify([r.method,r.measurement_set]);
const axisName = a => `${a.field} [${a.unit}] · ${a.method || "без метода"} · ${a.measurement_set || "набор без названия"}`;
const colors = ["#235d75","#97532d","#266442","#77548c","#896e23","#3a6974"];
const cohortColors={A:["#235d75","#367e9b","#266442","#245368"],B:["#97532d","#b6682e","#a23b50","#896e23"],unassigned:["#626e75","#728791"]};
const groupOf=(groups,id)=>["A","B"].includes(groups?.[id])?groups[id]:"unassigned";
const groupName=g=>g==="unassigned"?"Без выборки":"Выборка "+g;
const hasGroups=groups=>groups&&Object.values(groups).some(g=>["A","B"].includes(g));
function GroupBadge({groups,id}){if(!hasGroups(groups))return null;const g=groupOf(groups,id);return <span className="rnorm-cohort-badge" data-rock-cohort={g}>{groupName(g)}</span>;}
// All counts are the already-returned records from one immutable normalization read. No composition roll-up.
function CohortSummary({data,groups}){
  if(!hasGroups(groups))return null;
  const rows=data.input.analysis_audit,byId=new Map(data.results.map(r=>[r.analysis_id,r])),drawnIds=new Set((data.pattern_plot?.series||[]).map(r=>r.analysis_id));
  const grouping=["A","B","unassigned"].map(g=>{const assigned=rows.filter(r=>groupOf(groups,r.analysis_id)===g),results=assigned.map(r=>byId.get(r.analysis_id)).filter(Boolean);
    return {g,selected:assigned.length,scope:results.length,calculated:results.filter(r=>!r.exclusions.length).length,drawn:assigned.filter(r=>drawnIds.has(r.analysis_id)).length};}).filter(r=>r.selected>0);
  return <section className="rnorm-cohorts" aria-label="Состав выборок после нормировки" data-normalization-cohort-summary="">
    {grouping.map(({g,selected,scope,calculated,drawn})=><div key={g} data-rock-cohort={g} data-selected={selected} data-in-scope={scope} data-calculated={calculated}
      data-drawn={data.pattern_plot?drawn:undefined}><strong>{groupName(g)}</strong><small>Анализов выбрано {selected} · в блоке {scope} · рассчитано {calculated}{data.pattern_plot?` · на спектре ${drawn}`:""}</small></div>)}
    <p>Группы не объединяются и не усредняются. Расчёт относится только к выбранному подтверждённому блоку; вне его записи остаются в списке исключений.</p>
  </section>;
}
const variant = (choice,options) => options.includes(choice)?choice:(options.length===1?options[0]:"");

async function ask(invoke, command, payload) {
  const envelope = await invoke(command,payload);
  if (!envelope || envelope.error || !envelope.result) throw new Error(envelope?.error?.message || "Сервис не вернул результат");
  return envelope.result;
}
function Pattern({plot,fields,names,groups}) {
  if (!plot?.series?.length) return <p>Нет положительных отношений для логарифмического спектра.</p>;
  const w=Math.max(480, fields.length*46), x=u=>46+u*(w-64), y=v=>154-132*v;
  const grouped=hasGroups(groups),groupIndices={A:0,B:0,unassigned:0};
  const styles=new Map(plot.series.map((s,i)=>{const g=groupOf(groups,s.analysis_id),palette=cohortColors[g],stroke=grouped?palette[groupIndices[g]++%palette.length]:colors[i%colors.length];
    return [s.analysis_id,{g,stroke,dash:grouped&&g==="B"?"6 3":grouped&&g==="unassigned"?"2 3":undefined}];}));
  return <figure className="rnorm-figure"><figcaption>Отношение к эталону · логарифмическая шкала. Линия прерывается в пропусках.{grouped&&" Кружок и сплошная линия — A; квадрат и пунктир — B; ромб — без выборки. Каждая линия — отдельный анализ."}</figcaption>
    <div className="rnorm-scroll"><svg role="img" aria-label="Нормированные спектры, логарифмическая шкала"
      viewBox={`0 0 ${w} 180`} style={{minWidth:w}}>
      {plot.y_ticks.map(t=><g key={t.at}><line x1="42" x2={w-16} y1={y(t.at)} y2={y(t.at)} stroke="#d4dfe2"/>
        <text x="39" y={y(t.at)+4} textAnchor="end">{t.label}</text></g>)}
      {fields.map((f,i)=><text key={f} x={x(i/(fields.length-1))} y="174" textAnchor="middle">{f}</text>)}
      {plot.series.map(s=>{let joined=false;const {g,stroke,dash}=styles.get(s.analysis_id);
        const d=s.vertices.map(v=>{if(!Number.isFinite(v.v)){joined=false;return "";}const c=joined?"L":"M";joined=true;return `${c}${x(v.u)} ${y(v.v)}`;}).join(" ");
        return <g key={s.analysis_id} data-analysis-id={s.analysis_id} data-rock-cohort={grouped?g:undefined}><title>{grouped?groupName(g)+" · ":""}{names.get(s.analysis_id) || s.analysis_id}</title>
          <path d={d} fill="none" stroke={stroke} strokeWidth="2" strokeDasharray={dash}/>
          {s.vertices.filter(v=>Number.isFinite(v.v)).map(v=>grouped&&g==="B"?<rect key={v.element} x={x(v.u)-3} y={y(v.v)-3} width="6" height="6" fill={stroke}><title>{v.element}: {num(v.ratio)}</title></rect>:
            grouped&&g==="unassigned"?<polygon key={v.element} points={`${x(v.u)},${y(v.v)-4} ${x(v.u)+4},${y(v.v)} ${x(v.u)},${y(v.v)+4} ${x(v.u)-4},${y(v.v)}`} fill={stroke}><title>{v.element}: {num(v.ratio)}</title></polygon>:
            <circle key={v.element} cx={x(v.u)} cy={y(v.v)} r="3" fill={stroke}><title>{v.element}: {num(v.ratio)}</title></circle>)}</g>;})}
    </svg></div><ul className="rnorm-legend">{plot.series.map(s=>{const {g,stroke,dash}=styles.get(s.analysis_id);return <li key={s.analysis_id} data-rock-cohort={grouped?g:undefined}><span className="rnorm-line-swatch" aria-hidden="true" style={{borderTop:`2px ${dash?"dashed":"solid"} ${stroke}`}}/><GroupBadge groups={groups} id={s.analysis_id}/>{names.get(s.analysis_id) || s.analysis_id}</li>;})}</ul></figure>;
}
function Evidence({entry}) {
  return <details><summary>Источник и измерения</summary><p>Образец: {entry.context.sample_id || "нет связи"} · Analysis ID: {entry.analysis_id}<br/>
    Источник: {entry.context.source_id}, лист {entry.context.sheet_name}, блок {entry.context.block_id}, строка {entry.context.source_row_number}<br/>
    Хеш исходного файла: <code>{entry.context.source_fingerprint_sha256}</code></p>
    {!entry.source_measurements.length && <p>Измерений по этим полям нет.</p>}
    <ul>{entry.source_measurements.map(m=><li key={m.measurement_id}>{m.canonical_field}: <strong>{m.raw_token ?? "∅"}</strong> {m.unit} · {m.method || "метод не указан"} · {m.measurement_set || "набор не указан"} · {m.source_cell || "ячейка неизвестна"}{m.source_column_name && ` · исходный заголовок: ${m.source_column_name}`} · ID <code>{m.measurement_id}</code>{m.detection_limit != null && ` · предел: ${num(m.detection_limit)}`}</li>)}</ul>
  </details>;
}
function Comparison({data,names,audit,analysisOrder,groups}) {
  const [view,setView]=useState("derived");
  const byId=new Map(data.results.map(r=>[r.analysis_id,r]));
  const rows=analysisOrder.map(id=>byId.get(id)).filter(Boolean);
  if(!rows.length)return null;
  const ref=data.input.reference;
  const records=rows.map(row=>({row, fields:new Map(row.values.map(v=>[v.field,v])),
    raw:new Map(audit.get(row.analysis_id).source_measurements.map(v=>[v.measurement_id,v]))}));
  return <section aria-label="Сравнение выбранных анализов"><div className="rnorm-view" role="group" aria-label="Значения сравнительной таблицы">
    <button type="button" aria-pressed={view==="raw"} onClick={()=>setView("raw")}>Измерено</button>
    <button type="button" aria-pressed={view==="derived"} onClick={()=>setView("derived")}>{ref?labelRef(ref):"К 100 % суммы"}</button></div>
    <div className="rnorm-scroll"><table><caption>{view==="raw"?"Исходные значения и единицы":"Производные значения"} · каждый столбец — отдельный анализ</caption>
    <thead><tr><th>Показатель</th>{rows.map(r=><th key={r.analysis_id} scope="col" title={r.analysis_id} data-analysis-id={r.analysis_id} data-rock-cohort={hasGroups(groups)?groupOf(groups,r.analysis_id):undefined}><GroupBadge groups={groups} id={r.analysis_id}/>{names.get(r.analysis_id) || r.analysis_id}</th>)}</tr></thead>
    <tbody>{data.method.fields.map(f=><tr key={f}><th scope="row">{f}</th>{records.map(({row,fields,raw})=>{const v=fields.get(f);
      if(!v)return <td key={row.analysis_id}>Нет данных</td>;
      const text=view==="raw"?v.measurement_ids.map(mid=>{const m=raw.get(mid);return m?`${m.raw_token?.trim()||"∅"} ${m.unit}`:mid;}).join("; "):
        num(ref?v.ratio:v.closed_pct);
      const note=msg(v.reason) || (view==="derived"&&ref&&v.ratio===0?msg("zero_on_log_axis"):!ref&&view==="derived"&&row.exclusions.length?"Знаменатель недоступен":"");
      return <td key={row.analysis_id}>{text||"—"}{note&&<small>{note}</small>}</td>;
    })}</tr>)}</tbody></table></div></section>;
}
function Result({data,names,analysisOrder,groups}) {
  const exact = data.input, ref = exact.reference, audit = new Map(exact.analysis_audit.map(a=>[a.analysis_id,a]));
  return <section aria-label="Результат нормировки" className="rnorm-result">
    <h4>{ref ? `Отношение к эталону: ${labelRef(ref)}` : "Доли от суммы перечисленных измеренных оксидов"}</h4>
    <p>Рассчитано анализов: {data.counts.calculated_analyses} из {data.counts.selected_analyses}. В выбранном блоке: {data.counts.in_scope_analyses}.
      {" "}Метод расчёта {data.method.version}. База: {exact.cohort.basis_note}.</p>
    {ref ? <p>Эталон: <a href={ref.source} target="_blank" rel="noreferrer">Sun &amp; McDonough (1989)</a>, {ref.table}; <code>{ref.id}</code>. Знаменатели: ppm. Результат безразмерный; исходные ppb и ppm указаны отдельно.</p>
      : <p>Знаменатель одной записи: сумма измеренных {data.method.fields.join(", ")} (мас.%). LOI/ППП, CO₂, вода и заявленный Total в сумму не входят. Это не безводный пересчёт.</p>}
    <CohortSummary data={data} groups={groups}/>
    {ref && <Pattern plot={data.pattern_plot} fields={data.method.fields} names={names} groups={groups}/>}
    {exact.analysis_audit.filter(a=>a.scope_exclusions.length>0).map(a=><div key={a.analysis_id} className="rnorm-note"><strong><GroupBadge groups={groups} id={a.analysis_id}/>{names.get(a.analysis_id)||a.analysis_id}</strong>: вне расчёта. {a.scope_exclusions.map(msg).join("; ")}.<Evidence entry={a}/></div>)}
    <Comparison data={data} names={names} audit={audit} analysisOrder={analysisOrder} groups={groups}/>
    {data.results.map(r=>{const a=audit.get(r.analysis_id); const raw=new Map(a.source_measurements.map(m=>[m.measurement_id,m]));
      return <section key={r.analysis_id} className="rnorm-record" data-analysis-id={r.analysis_id} data-rock-cohort={hasGroups(groups)?groupOf(groups,r.analysis_id):undefined}><h5>{names.get(r.analysis_id)||r.analysis_id} <GroupBadge groups={groups} id={r.analysis_id}/></h5>
        {!ref && <p>Сумма до замыкания: {num(r.measured_sum_wt_pct)} мас.%.</p>}
        {r.warnings?.map(w=><p className="rnorm-warn" key={w.code}>Сумма {num(w.measured_sum_wt_pct)} мас.% превышает 100 на {num(w.excess_wt_pct)}. Проверьте единицы, базу и исходную таблицу. Это предупреждение, не исключение анализа.</p>)}
        {r.exclusions.length>0 && <p className="rnorm-note">Не рассчитано: {r.exclusions.map(msg).join("; ")}.</p>}
        <details><summary>Разбор расчёта по показателям</summary><div className="rnorm-scroll"><table><thead><tr><th>Показатель</th><th>Измерено</th>{ref&&<th>Эталон, ppm</th>}<th>{ref?"Отношение, ×":"Доля суммы, %"}</th><th>Ограничение</th></tr></thead>
          <tbody>{r.values.map(v=><tr key={v.field}><th scope="row">{v.field}</th><td>{v.measurement_ids.map(mid=>{const m=raw.get(mid);return m?`${m.raw_token?.trim()||"∅"} ${m.unit}`:mid;}).join("; ")||"—"}</td>{ref&&<td>{num(v.reference_ppm)}</td>}
            <td>{num(ref?v.ratio:v.closed_pct)}</td><td>{msg(v.reason) || (ref && v.ratio===0 ? msg("zero_on_log_axis") : (!ref && r.exclusions.length ? "Знаменатель недоступен" : ""))}</td></tr>)}</tbody></table></div></details>
        <Evidence entry={a}/></section>;})}
    <details><summary>Паспорт расчёта</summary><p>Версия: {data.method.method_id} / {data.method.version}. Снимок входа <code>{data.input_fingerprint}</code>; метод <code>{data.method_fingerprint}</code>.</p></details>
  </section>;
}
function Trend({invoke,projectDatabasePath,ids,cohort,axes}) {
  const [x,setX]=useState(""), [y,setY]=useState(""), [out,setOut]=useState(null), [error,setError]=useState(""), [busy,setBusy]=useState(false);
  const keys=axes.map(a=>JSON.stringify(a));const signature=JSON.stringify([x,y,cohort]);const serial=useRef(0);const keyNow=useRef(signature);keyNow.current=signature;
  async function run(){const n=++serial.current;setBusy(true);setError("");setOut(null);
    try {const response=await ask(invoke,"statistics.sample_trend.review",{project_database_path:projectDatabasePath,
        input:{kind:"analysis_snapshot",analysis_ids:ids},features:[JSON.parse(x),JSON.parse(y)],cohort:{...cohort,domain:"whole-rock",reported_mineral:null}});
      if(n===serial.current && keyNow.current===signature)setOut({signature,response});}
    catch(e){if(n===serial.current && keyNow.current===signature)setError(e.message);}
    finally {if(n===serial.current)setBusy(false);}}
  const change=(fn,v)=>{fn(v);setOut(null);setError("");};
  return <details className="rnorm-trend"><summary>На чём держится тренд?</summary>
    <p>Отдельная проверка двух <strong>измеренных</strong> осей, не значений после нормировки. Каждый раз исключаются все анализы одного образца. Для оценки нужны три образца, для оценки после исключения — четыре.</p>
    <div className="rnorm-fields">{[[x,setX,"X"],[y,setY,"Y"]].map(([value,fn,axis])=><label key={axis}>Ось {axis}<select aria-label={`Ось ${axis}`} value={value} onChange={e=>change(fn,e.target.value)}><option value="">Выберите показатель</option>{axes.map((a,i)=><option key={keys[i]} value={keys[i]}>{axisName(a)}</option>)}</select></label>)}</div>
    <button type="button" disabled={busy||!cohort||!keys.includes(x)||!keys.includes(y)||JSON.parse(x||"{}").field===JSON.parse(y||"{}").field} onClick={run}>Проверить тренд</button>
    {error&&<p role="alert">{error}</p>}
    {out && out.signature===signature && <div><p>Включено {out.response.counts.used_analyses} анализов, {out.response.counts.linked_samples_used} образцов. Это не тест значимости.</p>
      {Object.entries(out.response.estimates).map(([k,v])=><details key={k} open><summary>{k==="equal_analysis"?"Все анализы имеют одинаковый вес":"Каждый образец имеет одинаковый вес"}</summary><p>Все данные: r = {num(v.full.r)} {msg(v.full.reason)}. Диапазон после исключения: {v.r_range?.map(num).join(" … ")||"—"}.</p>
      <ul>{v.leave_one_sample_out.map(f=><li key={f.omitted_sample_id}>Без {f.omitted_sample_id}: r = {num(f.r)} {msg(f.reason)} {f.sign_reversal?"· смена знака":""}</li>)}</ul></details>)}
      <details><summary>Исключённые анализы</summary><ul>{out.response.input.analysis_audit.filter(r=>r.exclusions.length).map(r=><li key={r.analysis_id}>{r.analysis_id}: {r.exclusions.map(msg).join("; ")}</li>)}</ul></details></div>}
  </details>;
}
function Workbench({projectDatabasePath,ids,kind,invoke,analyses,groups}) {
  const [catalog,setCatalog]=useState(null), [meta,setMeta]=useState([]), [loadErr,setLoadErr]=useState("");
  const [mode,setMode]=useState(kind),[scope,setScope]=useState(""),[method,setMethod]=useState(""),[basis,setBasis]=useState(""),[ref,setRef]=useState(""),[fe,setFe]=useState("");
  const [output,setOutput]=useState(null),[err,setErr]=useState(""),[busy,setBusy]=useState(false);
  const serial=useRef(0);const alive=useRef(true);
  useEffect(()=>{alive.current=true;let active=true;
    async function init(){try{const cat=await ask(invoke,"plot_data.catalog",{project_database_path:projectDatabasePath,analysis_ids:ids,include_categories:true});
        const byId=new Map(analyses.filter(a=>ids.includes(a.analysis_id)&&a.block_id).map(a=>[a.analysis_id,a]));
        // A & B typically already supply these rows. Without them, resolve actual
        // linked Sample cards, never invent a source block or an analytical method.
        const missing=uniq((cat.categories||[]).filter(r=>!byId.has(r.analysis_id)&&r.sample_id).map(r=>r.sample_id));
        for(const sid of missing){if(!active)return;const card=await ask(invoke,"project.rocks.sample",{project_database_path:projectDatabasePath,sample_id:sid});
          for(const row of card.analyses||[]){if(ids.includes(row.analysis_id)&&!byId.has(row.analysis_id))byId.set(row.analysis_id,{...row,sample_name:card.sample_name});}}
        if(active){setMeta([...byId.values()]);setCatalog(cat);}}
      catch(e){if(active)setLoadErr(e.message);}}
    if(ids.length && projectDatabasePath)init();
    return ()=>{active=false;alive.current=false;};},[]); // mounting key binds this exact project/selection
  const scopes=new Map(meta.filter(a=>a.source_id&&a.sheet_name&&a.block_id).map(a=>[scopeKey(a),a]));
  const sc=variant(scope,[...scopes.keys()]), sample=scopes.get(sc);
  const trace=mode!=="major_sum_100", pattern=catalog?.patterns?.[mode];
  const references=pattern?.normalizations || [];
  const refId=references.some(r=>r.id===ref)?ref:(pattern?.default_normalization||"");
  const validAxes=(catalog?.axes||[]).filter(a=>a.method);
  const axisFits=a=>trace?(pattern?.elements.includes(a.field) && ["ppm","ppb"].includes(a.unit)):a.unit==="wt.%";
  const methods=uniq(validAxes.filter(axisFits).map(methodKey)), meth=variant(method,methods);
  const cohort=sample && basis.trim()?{source_id:sample.source_id,sheet_name:sample.sheet_name,block_id:sample.block_id,basis_note:basis.trim()}:null;
  const options=meth?{kind:mode,method:JSON.parse(meth)[0],measurement_set:JSON.parse(meth)[1],
    ...(trace?{fields:pattern?.elements,reference_id:refId}:{iron_basis:fe})}:null;
  const signature=JSON.stringify([cohort,options]);const now=useRef(signature);now.current=signature;
  const names=new Map(meta.map(r=>[r.analysis_id,[r.sample_name||r.sample_id,r.source_name||r.sheet_name,r.source_row_number!=null?`стр. ${r.source_row_number}`:null].filter(Boolean).join(" · ") || r.analysis_id]));
  const change=(fn,value)=>{fn(value);setOutput(null);setErr("");};
  async function run(){const n=++serial.current;setBusy(true);setOutput(null);setErr("");
    try{const data=await ask(invoke,"project.rocks.normalization.review",{project_database_path:projectDatabasePath,input:{kind:"analysis_snapshot",analysis_ids:ids},cohort,options});
      if(alive.current&&n===serial.current&&now.current===signature)setOutput({signature,data});}
    catch(e){if(alive.current&&n===serial.current&&now.current===signature)setErr(e.message);}
    finally{if(alive.current&&n===serial.current)setBusy(false);}}
  if(!projectDatabasePath||!ids.length)return <p>Выберите конкретные анализы A или B для нормировки.</p>;
  if(loadErr)return <p role="alert">{loadErr}</p>;
  if(!catalog)return <p role="status">Загружаются методы и источники выбранных анализов…</p>;
  return <section className="rnorm" aria-label="Нормировки валовой химии"><h3>Нормировки и устойчивость тренда</h3>
    <p>Исходные измерения остаются без изменений. Расчёт выполняется отдельно для каждой записи выбранного блока.</p>
    <div className="rnorm-fields"><label>Представление<select aria-label="Представление" value={mode} onChange={e=>{change(setMode,e.target.value);setMethod("");setRef("");}}>{Object.entries(modes).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
    <label>Источник, лист и блок<select aria-label="Источник, лист и блок" value={sc} onChange={e=>{change(setScope,e.target.value);setBasis("");}}><option value="">Выберите блок</option>{[...scopes].map(([k,r])=><option key={k} value={k}>{r.source_name||r.source_id} · {r.sheet_name} · {r.block_id}</option>)}</select></label>
    <label>Метод и набор измерений<select aria-label="Метод и набор измерений" value={meth} onChange={e=>change(setMethod,e.target.value)}><option value="">Выберите метод</option>{methods.map(k=>{const [m,s]=JSON.parse(k);return <option value={k} key={k}>{m} · {s || "набор без названия"}</option>;})}</select></label>
    {trace?<label>Эталон<select aria-label="Эталон" value={refId} onChange={e=>change(setRef,e.target.value)}>{references.map(r=><option value={r.id} key={r.id}>{labelRef(r)}</option>)}</select></label>:
      <label>Представление железа<select aria-label="Представление железа" value={fe} onChange={e=>change(setFe,e.target.value)}><option value="">Выберите по протоколу анализа</option>{Object.entries(iron).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>}</div>
    {!scopes.size&&<p className="rnorm-note">Не найден блок с подтверждённой связью анализа и образца. Проверьте выбранные строки и назначения Sample.</p>}
    {!methods.length&&<p className="rnorm-note">Нет измерений с подходящими единицами и известным методом для этого представления.</p>}
    <label className="rnorm-basis">Материал и база: что сверено по источнику?<input value={basis} placeholder="Например: валовая навеска, единая база по лабораторному протоколу" onChange={e=>change(setBasis,e.target.value)}/></label>
    <button type="button" onClick={run} disabled={busy||!cohort||!meth||!(trace?refId:fe)}>{busy?"Расчёт…":"Рассчитать нормировку"}</button>
    {err&&<p role="alert">{err}</p>}{output?.signature===signature&&<Result data={output.data} names={names} analysisOrder={ids} groups={groups}/>}
    <Trend key={sc} invoke={invoke} projectDatabasePath={projectDatabasePath} ids={ids} cohort={cohort} axes={validAxes}/>
  </section>;
}
export function RocksNormalization({projectDatabasePath,analysisIds=[],kind="ree_pattern",invoke=invokePetrolab,analyses=[],cohortLabels={}}) {
  const ids=uniq((analysisIds||[]).filter(Boolean));
  return <Workbench key={JSON.stringify([projectDatabasePath,ids,kind,analyses.map(a=>[a.analysis_id,a.source_id,a.sheet_name,a.block_id]),ids.map(id=>[id,groupOf(cohortLabels,id)])])}
    projectDatabasePath={projectDatabasePath} ids={ids} kind={modes[kind]?kind:"ree_pattern"} invoke={invoke} analyses={analyses} groups={cohortLabels}/>;
}
export default RocksNormalization;

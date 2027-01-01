import {useState} from "react";
import {datasetKey} from "./referencePreferences";

const count=value=>Number.isSafeInteger(value)&&value>=0;
const sum=object=>Object.values(object||{}).reduce((a,b)=>a+b,0);
const sorted=value=>JSON.stringify(Object.entries(value||{}).sort(([a],[b])=>a.localeCompare(b)));
const labels={
 numeric:"Числовое измерение",
 missing:"Нет точного поля",
 unit_mismatch:"Другая указанная единица, без пересчёта",
 other_iron_field:"Другое указанное поле Fe, без подмены",
 uncertain_fe_form:"Не подтверждена форма Fe",
 below_detection_limit:"Ниже предела обнаружения",
 not_applicable:"Не применимо (помета источника)",
 unresolved:"Не разрешено",
 ambiguous:"Несколько измерений одного поля/единицы",
 analytical_context_mismatch:"Разные методы или наборы измерений внутри записи",
 not_measured:"Не допущено как измерение (тип значения источника)",
 negative_component:"Отрицательный компонент тройной диаграммы",
 zero_component_sum:"Нулевая сумма компонентов тройной диаграммы",
};
const label=reason=>labels[reason]||reason;
const number=value=>new Intl.NumberFormat("ru-RU").format(value);

function validStatuses(items,axes,total) {
  return Array.isArray(items)&&items.length===axes.length&&items.every((axis,i)=>axis.field===axes[i].field&&axis.unit===axes[i].unit&&
    Object.values(axis.status_counts||{}).every(count)&&sum(axis.status_counts)===total);
}
function exactCounts(item) {
  return [item.total,item.eligible_axes_total,item.plottable_total,item.excluded_count].every(count)&&
    item.eligible_axes_total<=item.total&&item.plottable_total<=item.eligible_axes_total&&item.plottable_total+item.excluded_count===item.total&&
    Object.values(item.primary_exclusion_counts||{}).every(count)&&sum(item.primary_exclusion_counts)===item.excluded_count&&
    Object.values(item.exclusion_reason_counts||{}).every(n=>count(n)&&n<=item.excluded_count);
}
function methodBreakdown(rows,limited,total,eligible) {
  if(limited)return rows===null;
  return Array.isArray(rows)&&rows.every(row=>[row.total,row.plottable_total,row.excluded_count].every(count)&&row.total===row.plottable_total+row.excluded_count)&&
    rows.reduce((n,row)=>n+row.total,0)===total&&rows.reduce((n,row)=>n+row.plottable_total,0)===eligible;
}
function validate(result,request,projection) {
  if(result?.schema_version!==1||result.kind!==request.kind||!exactCounts(result)||
    result.eligibility_basis!=="exact_reported_field_unit_unique_measured_same_context"||result.primary_reason_basis!=="first_invalid_axis_in_requested_order_then_geometry"||
    result.exclusion_reason_counts_overlap!==true||result.project_method_equivalence_established!==false||
    sorted(result.filters)!==sorted(request.filters)||JSON.stringify(result.axes)!==JSON.stringify(request.axes)||
    !Array.isArray(result.datasets)||JSON.stringify(result.datasets.map(datasetKey))!==JSON.stringify(request.datasets.map(datasetKey))||
    !validStatuses(result.axis_status_counts,request.axes,result.total)||
    !Array.isArray(result.dataset_counts)||result.dataset_counts.length!==request.datasets.length||
    result.dataset_counts.some((item,index)=>datasetKey(item)!==datasetKey(request.datasets[index])||!exactCounts(item)||
      item.domain!==request.filters.domain||item.observation_kind!==request.filters.observation_kind||!validStatuses(item.axis_status_counts,request.axes,item.total)||
      !methodBreakdown(item.row_method_counts,item.row_method_breakdown_limited,item.total,item.plottable_total)||
      !methodBreakdown(item.eligible_measurement_contexts,item.measurement_context_breakdown_limited,item.plottable_total,item.plottable_total))||
    ["total","plottable_total","eligible_axes_total","excluded_count"].some(key=>result.dataset_counts.reduce((n,item)=>n+item[key],0)!==result[key])||
    (projection&&(projection.total!==result.total||projection.plottable_total!==result.plottable_total))){
    throw new Error("Диагностика не совпала с закреплённой выборкой. Обновите сравнение.");
  }
  return result;
}
function StatusRows({values}) {
  return <ul className="axis-quality-list">{Object.entries(values||{}).map(([reason,n])=><li key={reason}><span>{label(reason)}</span><b>{number(n)}</b></li>)}</ul>;
}
function Contexts({item}) {
  return <div className="axis-quality-contexts">
    <strong>Метод, указанный для записи источника</strong>
    {item.row_method_breakdown_limited?<small>Слишком много различных меток; точная разбивка не показана.</small>:item.row_method_counts?.map((row,index)=><small key={index}>{row.method||"Не указан"} · {number(row.plottable_total)} из {number(row.total)}</small>)}
    <strong>Аналитические контексты пригодных значений</strong>
    {item.measurement_context_breakdown_limited?<small>Разбивка ограничена; итог остаётся точным.</small>:item.eligible_measurement_contexts?.length?item.eligible_measurement_contexts.map((row,index)=><small key={index}>{row.method||"Метод не указан"} · набор {row.measurement_set||"не указан"} · {number(row.plottable_total)}</small>):<small>Нет пригодных комбинаций.</small>}
  </div>;
}
export function ReferenceAxisQuality({api,config,data,projection}) {
  const [state,setState]=useState(null);
  const request={datasets:config.datasets,filters:{domain:"mineral",observation_kind:"measured",...config.filters},
    axes:data.axes.map(({field,unit})=>({field,unit})),kind:data.kind};
  const diagnose=async()=>{
    setState({busy:true});
    try{setState({result:validate(await api.axisQuality(request),request,projection)});}
    catch(error){setState({error:error.message||String(error)});}
  };
  const quality=state?.result;
  return <section className="reference-axis-quality reference-panel-status" aria-label="Диагностика справочных осей">
    {!quality?<><button type="button" className="outline-button" disabled={state?.busy} onClick={diagnose}>{state?.busy?"Проверяю точные значения…":"Почему справочные записи не построены?"}</button>
      {state?.error&&<small role="alert">{state.error}</small>}</>:<>
      <header><strong>Диагностика точных осей</strong><button className="outline-button" type="button" onClick={()=>setState(null)}>Закрыть</button></header>
      <div className="axis-quality-summary"><span><b>{number(quality.plottable_total)}</b> из {number(quality.total)} пригодны</span><span><b>{number(quality.excluded_count)}</b> исключено</span></div>
      <small>Проверено полное выбранное множество, не случайная выборка. Требуются точные поля и единицы, уникальные числовые измерения одного сообщённого аналитического контекста. Не смешиваются разные методы/наборы измерений внутри записи; эквивалентность методов вашего проекта не установлена.</small>
      {quality.excluded_count>0?<><b>Первичная причина — по одной на исключённую запись</b><StatusRows values={quality.primary_exclusion_counts}/>
        <small>Показана первая неподходящая ось по порядку; геометрию проверяем после наличия всех числовых осей.</small></>:<small>Все записи по этому отбору подходят.</small>}
      {quality.dataset_counts.map(item=><div key={datasetKey(item)} className="axis-quality-source">
        <b>{item.title}</b><small>{item.dataset_id} · {item.version} · {number(item.plottable_total)} из {number(item.total)}</small>
        <Contexts item={item}/>
        <details><summary>По отдельным осям и примеры исключённых записей</summary>
          {item.axis_status_counts.map(axis=><div key={axis.field+axis.unit}><b>{axis.field} · {axis.unit}</b><StatusRows values={axis.status_counts}/></div>)}
          {!!Object.keys(item.exclusion_reason_counts||{}).length&&<><b>Все причины (могут пересекаться)</b><StatusRows values={item.exclusion_reason_counts}/><small>Не складывайте эти флаги как число исключённых записей.</small></>}
          {Object.entries(item.primary_reason_examples||{}).map(([reason,rows])=><div key={reason}><b>{label(reason)}: примеры исходных записей</b>
            <small>До {quality.example_limit_per_primary_reason} примеров, не полный список.</small>
            {rows.map(row=><small key={row.source_record_id}>{row.source_record_id} · {row.source_locator||""}</small>)}</div>)}
        </details>
      </div>)}
      <small>Фильтр «Метод» относится к метке записи источника. Здесь отдельно показан контекст самих пригодных измерений. Значения не конвертируются и не дополняются.</small>
    </>}
  </section>;
}

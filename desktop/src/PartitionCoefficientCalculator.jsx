import { useEffect, useRef, useState } from "react";
import "./partitionCoefficientCalculator.css";

const emptyPhase = () => ({kind:"",raw:"",qualifier:"numeric",limit:"",source:"",uncertaintyKind:"",uncertainty:""});
const empty = () => ({mode:"",pairId:"",reference:"",mineral:"",meltKind:"",conditions:"",element:"",unit:"",basis:"",
  basisLabel:"",min:emptyPhase(),melt:emptyPhase(),confirmed:false,equilibrium:false,uncertaintyModel:"",correlation:"",
  reportedD:"",reportedSource:"",reportedNote:""});
const phaseKinds={measured:"Индивидуальное измерение",within_run_mean:"Среднее одного эксперимента",user_supplied:"Ручной ввод (не проверено)"};
const units={"wt.%":"мас.%","ppm":"ppm","ppb":"ppb"};
const uncertaintyKinds={standard_uncertainty_1sigma:"Стандартная, 1σ",expanded_uncertainty_k2:"Расширенная, k=2",replicate_sd:"Разброс измерений, SD"};
const warningLabels={
  ratio_of_within_run_means_not_mean_of_pointwise_ratios:"Отношение средних концентраций, не среднее отношений отдельных точек.",
  pairing_and_values_manually_supplied_not_verified:"Парность и числа указаны вручную и не проверены независимо.",
  same_oxide_mass_factor_cancels_no_conversion_performed:"Одинаковая оксидная основа; стехиометрический множитель сокращается без пересчёта.",
  upper_bound_conditional_on_nominal_melt_concentration:"Верхняя граница условна при номинальной концентрации расплава; неопределённость границы не рассчитана.",
  explicit_zero_not_plottable_on_log_axis:"Явный ноль не может быть точкой на логарифмической оси.",
  replicate_dispersion_is_not_standard_uncertainty_or_published_D_error:"Это распространение разброса измерений, не стандартная неопределённость среднего или опубликованная ошибка D.",
};
const reasonLabels={
  zero_melt_denominator:"Нулевая концентрация расплава: деление невозможно.",
  melt_below_detection_limit:"Концентрация расплава ниже предела обнаружения: численное D не определено.",
  mineral_below_detection_limit:"Концентрация минерала ниже предела обнаружения.",
  different_experiment_pairs:"Концентрации не относятся к одной подтверждённой паре.",
  different_concentration_units:"Единицы концентраций различаются.",
  different_element_or_oxide_basis:"Массовая основа концентраций различается.",
  concentration_outside_mass_domain:"Концентрация вне допустимого массового диапазона.",
  raw_token_numeric_value_mismatch:"Текст источника не совпадает с числом.",
  inconsistent_detection_limit:"Предел обнаружения противоречит исходной записи.",
  not_quantified_concentrations_of_this_pair:"Нет количественных исходных концентраций одной пары.",
  ratio_out_of_numeric_range:"Результат вне числового диапазона.",
};
const numberFormat=new Intl.NumberFormat("ru",{maximumSignificantDigits:9,useGrouping:false});
const formatValue=n=>Number.isFinite(n)?numberFormat.format(n):"—";
function parse(text) {
  const clean=text.trim().replace(",",".");
  if(!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(clean))return null;
  const n=Number(clean);
  if(!Number.isFinite(n)||(n===0&&/[1-9]/.test(clean.split(/[eE]/)[0])))return null;
  return n;
}
async function request(invoke,command,payload){
  const r=await invoke(command,payload);
  if(!r?.result)throw new Error(r?.error?.message||"Сервис не вернул результат.");
  return r.result;
}
function phaseReady(p,mode){
  return p.source.trim()&&p.kind&&!(mode==="paired_experiment"&&p.kind==="user_supplied")&&
    (p.qualifier!=="numeric"||parse(p.raw)!==null)&&
    (p.qualifier!=="below_detection_limit"||p.limit.trim()===""||parse(p.limit)>0)&&
    (!p.uncertaintyKind||(parse(p.uncertainty)!==null&&parse(p.uncertainty)>=0));
}

function PhaseInput({name,phase,mode,unit,update}){
  return <fieldset className="pc-phase"><legend>{name}</legend>
    <div className="pc-grid">
      <label>{name}: вид значения<select value={phase.kind} onChange={e=>update("kind",e.target.value)}>
        <option value="">Не выбран</option>
        {Object.entries(phaseKinds).filter(([id])=>id!=="user_supplied"||mode==="manual_pair")
          .map(([id,title])=><option key={id} value={id}>{title}</option>)}
      </select></label>
      <label>{name}: статус концентрации<select value={phase.qualifier} onChange={e=>update("qualifier",e.target.value)}>
        <option value="numeric">Числовая</option><option value="below_detection_limit">Ниже предела обнаружения</option>
        <option value="missing">Нет значения</option>
      </select></label>
      <label>{name}: исходная концентрация<input inputMode={phase.qualifier==="numeric"?"decimal":"text"}
        value={phase.raw} placeholder={phase.qualifier==="below_detection_limit"?"<0.08 или <DL":""}
        onChange={e=>update("raw",e.target.value)}/></label>
      {phase.qualifier==="below_detection_limit"&&<label>{name}: предел, если известен<input inputMode="decimal" value={phase.limit}
        onChange={e=>update("limit",e.target.value)} placeholder="Не подставлять DL/2"/></label>}
      <label className="pc-wide">{name}: исходная ячейка или строка таблицы<input value={phase.source}
        onChange={e=>update("source",e.target.value)} placeholder="Таблица, номер анализа, строка"/></label>
    </div>
    <details className="pc-uncertainty"><summary>Неопределённость концентрации ({units[unit]||"единица не выбрана"})</summary>
      <div className="pc-grid">
        <label>{name}: вид неопределённости<select value={phase.uncertaintyKind} onChange={e=>update("uncertaintyKind",e.target.value)}>
          <option value="">Не указана</option>{Object.entries(uncertaintyKinds).map(([id,title])=><option key={id} value={id}>{title}</option>)}
        </select></label>
        {phase.uncertaintyKind&&<label>{name}: неопределённость<input inputMode="decimal" value={phase.uncertainty}
          onChange={e=>update("uncertainty",e.target.value)}/></label>}
      </div>
    </details>
  </fieldset>;
}

function Result({data}){
  const result=data.results[0];
  const display=result.status==="numeric"?formatValue(result.value):result.status==="upper_bound"?"< "+formatValue(result.bound.value):"Не рассчитано";
  return <section className="pc-result" aria-label="Результат распределения">
    <h4>Расчётное D({result.element}) · {data.pair.mineral_phase} / {data.pair.melt_material==="quenched_glass"?"закалённое стекло":"расплав"}</h4>
    <div className="pc-values">
      <div><small>{data.interpretation==="conditional_equilibrium_partition_coefficient"?"При допущении равновесия":"Отношение концентраций"}</small><output>{display}</output></div>
      {result.reported_d_not_used&&<div><small>Опубликовано (не использовано)</small><output>{formatValue(result.reported_d_not_used.value)}</output></div>}
      {result.uncertainty&&<div><small>{result.uncertainty.kind==="linearized_dispersion_only"?"Условный разброс (SD)":"Линеаризованная 1σ"}</small><output>{formatValue(result.uncertainty.value)}</output></div>}
    </div>
    {result.reason&&<p role={result.status==="excluded"?"alert":undefined} className={result.status==="excluded"?"rk-warning":""}>{reasonLabels[result.reason]||result.reason}</p>}
    {!result.uncertainty&&<p>Неопределённость D не рассчитана.</p>}
    <ul className="pc-warnings">{result.warnings.map(w=><li key={w}>{warningLabels[w]||w}</li>)}</ul>
    <details><summary>Исходные значения, модель и источники</summary><dl className="pc-proof">
      <dt>Пара</dt><dd>{data.pair.pair_id} · {data.pair.reference}</dd>
      <dt>Условия</dt><dd>{data.pair.conditions_note||"Не сообщены"}</dd>
      {["mineral","melt"].map((key,i)=>{const m=result.input[key];return <div className="pc-proof-item" key={key}>
        <dt>{i?"Расплав":"Минерал"}: источник</dt><dd>{m.source_locator} · {m.raw_token??"пропуск"} [{units[m.unit]||m.unit}], {phaseKinds[m.value_kind]||m.value_kind}; {m.basis_label}
        {m.uncertainty&&<> · неопределённость: {formatValue(m.uncertainty.value)} ({uncertaintyKinds[m.uncertainty.kind]})</>}</dd></div>;})}
      <dt>Метод</dt><dd><code>{data.method_id} · {data.version}</code></dd>
      <dt>Формула</dt><dd>{data.formula}</dd>
      {result.reported_d_not_used&&<><dt>Источник опубликованного D</dt><dd>{result.reported_d_not_used.source_locator} · {result.reported_d_not_used.uncertainty_note||"Без указанной неопределённости"}</dd></>}
      <dt>Отпечаток входов</dt><dd><code>{data.input_fingerprint}</code></dd>
    </dl></details>
    <p>Результат не является измерением проекта или прогнозом для другого расплава. Проект не изменён.</p>
  </section>;
}

function Calculator({invoke,close}){
  const [catalog,setCatalog]=useState(null),[loadError,setLoadError]=useState("");
  const [form,setForm]=useState(empty),[result,setResult]=useState(null),[error,setError]=useState(""),[pending,setPending]=useState(false);
  const generation=useRef(0);
  useEffect(()=>{
    let active=true;
    request(invoke,"partition.coefficients.catalog",{}).then(c=>{if(active)setCatalog(c);}).catch(e=>{if(active)setLoadError(e.message)});
    return()=>{active=false;generation.current++;};
  },[invoke]);
  function invalidate(){generation.current++;setPending(false);setResult(null);setError("");}
  function put(key,value){
    invalidate();setForm(f=>({...f,[key]:value,...(key==="confirmed"?{}:{confirmed:false})}));
  }
  function putPhase(side,key,value){
    invalidate();setForm(f=>({...f,confirmed:false,[side]:{...f[side],[key]:value,...(key==="qualifier"?{raw:"",limit:""}:{})}}));
  }
  const element=form.element.trim();
  const valid=!!(catalog&&form.mode&&form.pairId.trim()&&form.reference.trim()&&form.mineral.trim()&&form.meltKind&&
    catalog.elements.includes(element)&&form.unit&&form.basis&&(form.basis==="element_mass"||form.basisLabel.trim())&&
    phaseReady(form.min,form.mode)&&phaseReady(form.melt,form.mode)&&form.confirmed&&
    (!form.uncertaintyModel||(parse(form.correlation)!==null&&Math.abs(parse(form.correlation))<=1))&&
    (!form.reportedD.trim()||(parse(form.reportedD)!==null&&parse(form.reportedD)>=0&&form.reportedSource.trim())));
  const observation=p=>({
    pair_id:form.pairId.trim(),source_locator:p.source.trim(),value:p.qualifier==="numeric"?parse(p.raw):null,
    unit:form.unit,basis:form.basis,basis_label:form.basis==="element_mass"?element:form.basisLabel.trim(),
    value_kind:p.kind,raw_token:p.raw||null,qualifier:p.qualifier==="numeric"?null:p.qualifier,
    detection_limit:p.qualifier==="below_detection_limit"&&p.limit.trim()?parse(p.limit):null,
    uncertainty:p.uncertaintyKind?{value:parse(p.uncertainty),unit:form.unit,kind:p.uncertaintyKind}:null,
  });
  async function calculate(event){
    event.preventDefault();if(!valid||pending)return;
    const token=++generation.current;setPending(true);setError("");setResult(null);
    const row={element,mineral:observation(form.min),melt:observation(form.melt),
      uncertainty_model:form.uncertaintyModel?{quantity:form.uncertaintyModel,correlation:parse(form.correlation)}:null};
    if(form.reportedD.trim())row.reported_d={value:parse(form.reportedD),raw_token:form.reportedD,
      source_locator:form.reportedSource.trim(),uncertainty_note:form.reportedNote.trim()||null};
    const payload={pair:{mode:form.mode,pair_id:form.pairId.trim(),reference:form.reference.trim(),mineral_phase:form.mineral.trim(),
      melt_material:form.meltKind,conditions_note:form.conditions.trim()||null,pairing_confirmed:form.confirmed,equilibrium_assumed:form.equilibrium},rows:[row]};
    try{const answer=await request(invoke,"partition.coefficients.calculate",payload);if(token===generation.current)setResult(answer);}
    catch(e){if(token===generation.current)setError(e.message);}
    finally{if(token===generation.current)setPending(false);}
  }
  return <section aria-label="Калькулятор минерал–расплав" className="rk-panel pc-panel">
    <header className="pc-header"><h3>Коэффициент распределения D</h3><button type="button" className="outline-button" onClick={close}>Закрыть калькулятор D</button></header>
    <p>Ручной расчёт отношения концентраций одной пары минерал–расплав. Не используйте валовую породу вместо расплава. Модель не предсказывает D для других условий.</p>
    {!catalog&&!loadError&&<p role="status">Загружаю метод…</p>}{loadError&&<p role="alert" className="rk-warning">{loadError}</p>}
    {catalog&&<form aria-label="Входные данные D" onSubmit={calculate}>
      <div className="pc-grid pc-pair">
        <label>Основа подбора пары<select value={form.mode} onChange={e=>put("mode",e.target.value)}><option value="">Выберите</option>
          <option value="paired_experiment">Один эксперимент</option><option value="manual_pair">Условная ручная пара</option></select></label>
        <label>Шифр пары / опыта<input value={form.pairId} onChange={e=>put("pairId",e.target.value)}/></label>
        <label>Минеральная фаза<input value={form.mineral} onChange={e=>put("mineral",e.target.value)} placeholder="Например, флогопит"/></label>
        <label>Материал расплава<select value={form.meltKind} onChange={e=>put("meltKind",e.target.value)}><option value="">Не выбран</option><option value="melt">Расплав</option><option value="quenched_glass">Закалённое стекло</option></select></label>
        <label>Источник (DOI или описание)<input value={form.reference} onChange={e=>put("reference",e.target.value)}/></label>
        <label>Условия, если известны<input value={form.conditions} onChange={e=>put("conditions",e.target.value)} placeholder="P, T, состав, fO₂"/></label>
        <label>Элемент<input list="pc-elements" value={form.element} onChange={e=>put("element",e.target.value)} placeholder="Rb, Ta, Y…"/><datalist id="pc-elements">{catalog.elements.map(el=><option key={el} value={el}/>)}</datalist></label>
        <label>Общая единица обеих концентраций<select value={form.unit} onChange={e=>put("unit",e.target.value)}><option value="">Не выбрана</option>{catalog.units.map(u=><option key={u} value={u}>{units[u]||u}</option>)}</select></label>
        <label>Общая массовая основа<select value={form.basis} onChange={e=>put("basis",e.target.value)}><option value="">Не выбрана</option><option value="element_mass">Один элемент</option><option value="same_reported_oxide_mass">Один и тот же оксид</option></select></label>
        {form.basis==="same_reported_oxide_mass"&&<label>Точное обозначение оксида в обеих фазах<input value={form.basisLabel} onChange={e=>put("basisLabel",e.target.value)}/></label>}
      </div>
      <div className="pc-phases">
        <PhaseInput name="Минерал" phase={form.min} mode={form.mode} unit={form.unit} update={(key,value)=>putPhase("min",key,value)}/>
        <PhaseInput name="Расплав" phase={form.melt} mode={form.mode} unit={form.unit} update={(key,value)=>putPhase("melt",key,value)}/>
      </div>
      <details className="pc-extra"><summary>Неопределённость D (необязательно)</summary>
        <div className="pc-grid"><label>Модель распространения неопределённости<select value={form.uncertaintyModel}
          onChange={e=>put("uncertaintyModel",e.target.value)}><option value="">Не рассчитывать</option><option value="standard_uncertainty">Стандартная неопределённость</option><option value="replicate_sd_dispersion">Распространение разброса SD</option></select></label>
          {form.uncertaintyModel&&<label>Корреляция ρ, −1…1 (0 — независимость)<input inputMode="decimal" value={form.correlation} onChange={e=>put("correlation",e.target.value)}/></label>}
        </div><small>Нулевая корреляция не подставляется автоматически; типы неопределённости обеих фаз должны совпадать с моделью.</small>
      </details>
      <details className="pc-extra"><summary>Сопоставить с опубликованным D (необязательно)</summary>
        <div className="pc-grid">
          <label>Опубликованное D<input value={form.reportedD} inputMode="decimal" onChange={e=>put("reportedD",e.target.value)}/></label>
          <label>Источник опубликованного D<input value={form.reportedSource} onChange={e=>put("reportedSource",e.target.value)}/></label>
          <label>Сообщённая неопределённость (текст)<input value={form.reportedNote} onChange={e=>put("reportedNote",e.target.value)}/></label>
        </div>
      </details>
      <label className="pc-check"><input type="checkbox" checked={form.equilibrium} onChange={e=>put("equilibrium",e.target.checked)}/>Принимаю допущение о равновесии минерала и расплава.</label>
      <label className="pc-check"><input type="checkbox" checked={form.confirmed} onChange={e=>put("confirmed",e.target.checked)}/>Я сверил источник, принадлежность к одной паре, форму концентраций, единицы и материал расплава.</label>
      <button type="submit" className="primary-button" disabled={!valid||pending}>{pending?"Расчёт…":"Рассчитать D"}</button>
      {!valid&&<small className="pc-help">Заполните сведения о паре, элементе и обеих концентрациях; подтвердите исходные условия.</small>}
      {error&&<p role="alert" className="rk-warning">{error}</p>}
      {result&&<Result data={result}/>}
    </form>}
  </section>;
}
export default function PartitionCoefficientCalculator({invoke}){
  const [opened,setOpen]=useState(false);
  return opened?<Calculator invoke={invoke} close={()=>setOpen(false)}/>:
    <div className="pc-launch"><button type="button" className="outline-button" onClick={()=>setOpen(true)}>Коэффициенты распределения (D)</button></div>;
}

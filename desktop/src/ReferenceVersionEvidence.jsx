import {useState} from "react";
import {linkedRevisions,revisionParent} from "./referenceVersions";

const clean=value=>typeof value==="string"?value.slice(0,7000)+(value.length>7000?"… (показана часть описания)":""):"";
const safeUrl=value=>{try{const url=new URL(value);return ["https:","http:"].includes(url.protocol)&&!url.username&&!url.password?url.href:null;}catch{return null;}};
const doiLink=value=>typeof value==="string"&&/^10\.\d{4,9}\/\S+$/.test(value)?`https://doi.org/${value}`:null;
function External({url,children,open}){
  const [error,setError]=useState("");
  if(!url||!open)return <span>{children}</span>;
  return <><a href={url} onClick={event=>{event.preventDefault();open(url).catch(err=>setError(err.message||String(err)));}}>{children}</a>{error&&<small role="alert">{error}</small>}</>;
}

/** Declared, attributable source metadata, not a new composition inference.
    Parent linkage is verified only against the installed exact SHA. */
export function ReferenceVersionEvidence({data,catalog,open,expanded=false,force=false}) {
  if(!data)return null;
  const meta=data.source_metadata||{};
  const linkage=revisionParent(data,catalog),children=linkedRevisions(data,catalog);
  const proof=meta.author_apfu_evidence&&typeof meta.author_apfu_evidence==="object"?meta.author_apfu_evidence:null;
  const elemental=meta.author_elemental_table_evidence&&typeof meta.author_elemental_table_evidence==="object"?meta.author_elemental_table_evidence:null;
  if(!force&&!linkage&&!children.length)return null;
  const labels={matched:"Родительская версия установлена: SHA-256 содержимого совпадает.",
    not_installed:"Родительская версия сейчас не установлена; связь заявлена в метаданных.",
    checksum_mismatch:"SHA-256 установленной родительской версии не совпадает. Связь не подтверждена.",
    invalid:"Метаданные связи с родительской версией некорректны."};
  return <details className="reference-revision-evidence" open={expanded||undefined}>
    <summary>{linkage?"Причина пересмотра и доказательства":children.length?"Есть связанная пересмотренная версия":"Источник и версия"}</summary>
    <div className="reference-revision-body">
      <small><b>Версия:</b> {data.version} · {data.analysis_count} записей</small>
      {linkage&&<><small role={linkage.status==="matched"?"status":"note"}>{labels[linkage.status]}</small>
        {linkage.parent&&<><small><b>Родитель:</b> {linkage.parent.version}</small><small className="reference-revision-sha">SHA-256 родителя: {linkage.parent.data_sha256}</small></>}</>}
      {children.length>0&&<small>Связанные редакции, указавшие эту версию и совпадающий SHA: {children.map(item=>item.version).join(", ")}. Они не заменяют выбранную версию автоматически.</small>}
      {clean(meta.review_date)&&<small><b>Дата проверки:</b> {clean(meta.review_date)}</small>}
      {clean(meta.revision_reason)&&<small><b>Заявленная причина пересмотра:</b> {clean(meta.revision_reason)}</small>}
      {clean(meta.change_description)&&<small><b>Что сохранено и изменено:</b> {clean(meta.change_description)}</small>}
      {proof&&<div className="reference-revision-proof"><b>Доказательства источника (авторская таблица APFU)</b>
        {Number.isSafeInteger(proof.confirmed_natural_analyses)&&<small>Природных анализов в сверке: {proof.confirmed_natural_analyses}</small>}
        {Number.isSafeInteger(proof.matched_source_rows)&&<small>Сопоставленных исходных строк: {proof.matched_source_rows}</small>}
        {Number.isSafeInteger(proof.linked_apfu_rows)&&<small>Строк авторской таблицы: {proof.linked_apfu_rows}</small>}
        {proof.source_derived_not_measured_valence===true&&<small>Авторский расчёт не является измерением валентности железа (Fe²⁺/Fe³⁺).</small>}
        {safeUrl(proof.source_url)&&<small><External url={safeUrl(proof.source_url)} open={open}>Авторская таблица APFU</External></small>}
        {clean(proof.source_license_basis)&&<small>Основание лицензии: {clean(proof.source_license_basis)}</small>}
        {clean(proof.raw_sha256)&&<small className="reference-revision-sha">SHA-256 авторской таблицы: {clean(proof.raw_sha256)}</small>}
        {clean(proof.audit_json_sha256)&&<small className="reference-revision-sha">SHA-256 отчёта сверки: {clean(proof.audit_json_sha256)}</small>}
      </div>}
      {elemental&&<div className="reference-revision-proof"><b>Доказательства источника (авторская таблица элементных содержаний)</b>
        {Number.isSafeInteger(elemental.matched_rows)&&<small>Сопоставленных исходных строк: {elemental.matched_rows}</small>}
        {Number.isSafeInteger(elemental.confirmed_fe_basis_cells)&&<small>Ячеек с подтверждённой основой Fe: {elemental.confirmed_fe_basis_cells}</small>}
        {Number.isSafeInteger(elemental.persistent_conflict_rows)&&<small>Строк со сохраняющимися расхождениями: {elemental.persistent_conflict_rows}</small>}
        {elemental.persistent_conflict_cell_counts&&typeof elemental.persistent_conflict_cell_counts==="object"&&Object.entries(elemental.persistent_conflict_cell_counts).slice(0,30).map(([field,n])=>Number.isSafeInteger(n)?<small key={field}>{field}: {n} конфликтных ячеек</small>:null)}
        {elemental.source_derived_not_measured_valence===true&&<small>Авторский расчёт не является измерением валентности железа (Fe²⁺/Fe³⁺).</small>}
        {safeUrl(elemental.source_workbook_url)&&<small><External url={safeUrl(elemental.source_workbook_url)} open={open}>Авторская рабочая книга</External></small>}
        {clean(elemental.source_workbook_sha256)&&<small className="reference-revision-sha">SHA-256 авторской книги: {clean(elemental.source_workbook_sha256)}</small>}
        {clean(elemental.audit_json_sha256)&&<small className="reference-revision-sha">SHA-256 отчёта сверки: {clean(elemental.audit_json_sha256)}</small>}
      </div>}
      {clean(data.citation)&&<small><b>Привязка к публикации:</b> {clean(data.citation)}</small>}
      {doiLink(data.doi)&&<small><External url={doiLink(data.doi)} open={open}>DOI набора {data.doi}</External></small>}
      {doiLink(meta.source_publication_doi)&&<small><External url={doiLink(meta.source_publication_doi)} open={open}>DOI статьи {meta.source_publication_doi}</External></small>}
      {clean(data.license)&&<small><b>Лицензия:</b> {clean(data.license)}</small>}
      {clean(data.raw_sha256)&&<small className="reference-revision-sha">SHA-256 исходного файла: {clean(data.raw_sha256)}</small>}
      {clean(data.data_sha256)&&<small className="reference-revision-sha">SHA-256 содержимого версии: {clean(data.data_sha256)}</small>}
    </div>
  </details>;
}

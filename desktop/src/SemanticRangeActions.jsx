import { useEffect, useState } from 'react';
import { createPortal } from "react-dom";

function SampleGroupPreview({ section, records, busy, onPreview, onApply }) {
  const [field, setField] = useState("");
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const transposed = section.orientation === "columns_are_analyses";
  const fromHeading = field === "heading";
  const request = { block_id: section.block_id, ...(fromHeading ? { group_by: "heading" } : { field_index: Number(field) }),
    preview_ids: records.map((record) => record.preview_id) };

  async function review() {
    setPending(true);
    setPreview(null);
    setError("");
    try { setPreview(await onPreview(request)); }
    catch (caught) { setError(caught.message); }
    finally { setPending(false); }
  }

  return <details className="import-sample-group">
    <summary>Создать образцы</summary>
    <p>Выделено анализов: {records.length}</p>
    <div className="semantic-assignment-controls">
      <label>Поле для группировки <select value={field} disabled={busy || pending} onChange={(event) => {
        setField(event.target.value);
        setPreview(null);
        setError("");
      }}>
        <option value="">Выберите поле</option>
        <option value="heading">Заголовок блока</option>
        {section.mappings.map((mapping) => {
          const index = transposed ? mapping.source_row_index : mapping.source_column_index;
          return <option key={index} value={index}>{index + 1} · {mapping.source_header || "Без заголовка"}</option>;
        })}
      </select></label>
      <button type="button" disabled={busy || pending || field === "" || records.length > 2000}
        onClick={review}>Предпросмотр групп образцов</button>
    </div>
    {records.length > 2000 && <p>Выделите до 2000 анализов.</p>}
    {error && <p role="alert">{error}</p>}
    {preview && <section aria-label="Группы образцов">
      <p role="status">Групп: {preview.groups.length} · {fromHeading ? "Без подходящего заголовка" : "Пустых значений"}: {preview.missing} · Уже назначено: {preview.already_assigned}
        {preview.reported > 0 && ` · Есть обозначение в строке: ${preview.reported}`}</p>
      {fromHeading && (preview.heading
        ? <p>Строка {preview.heading.row} · {preview.heading.raw_token}</p>
        : <p>У блока нет однозначного заголовка образца перед таблицей.</p>)}
      <ul>{preview.groups.map(({ name, count }) => <li key={name}>
        {name} · анализов: {count}{preview.conflicts.includes(name) && " · имя уже занято"}
      </li>)}</ul>
      {preview.conflicts.length > 0 && <p role="alert">Выберите существующий образец для этих строк или задайте новое имя вручную.</p>}
      <button type="button" className="primary-button" disabled={busy || !preview.groups.length || preview.conflicts.length > 0}
        onClick={() => onApply({ ...request, confirmation_fingerprint: preview.confirmation_fingerprint })}>Применить назначение</button>
    </section>}
  </details>;
}

export function SemanticRangeActions({ records, selection, setSelection, actions, analytes, annotations, onDecision, onPreview, samples, onAssignSample, onReviewFormulaBatch, busy, blockId, requestedRole, section, sampleGroupPanel, sampleGroupRevision, onPreviewSampleGroups, onApplySampleGroups }) {
  const [role, setRole] = useState('sample');
  const [value, setValue] = useState('');
  const [unit, setUnit] = useState('');
  const [extension, setExtension] = useState(null);
  const [error, setError] = useState('');
  const [remember, setRemember] = useState(false);
  const [sampleTarget, setSampleTarget] = useState('');
  const [sampleName, setSampleName] = useState('');
  useEffect(() => { if (requestedRole) setRole(requestedRole); }, [requestedRole]);
  useEffect(() => { setExtension(null); setError(''); }, [selection, annotations]);
  const selectedAction = actions.find((a) => a.role === role);
  const lastAnnotation = annotations.at(-1);
  const selectedRecords = selection ? records.filter((record) => record.block_id === blockId && (record.orientation === 'columns_are_analyses'
    ? record.source_column_number - 1 >= selection.start_column && record.source_column_number - 1 <= selection.end_column
    : record.row_number >= selection.start_row && record.row_number <= selection.end_row)) : [];
  async function previewExtension() {
    if (!lastAnnotation) return;
    setError('');
    try {
      const decision = { action: 'extend', annotation_id: lastAnnotation.id, range: selection };
      await onPreview(decision);
      setExtension(decision);
    } catch (caught) { setError(caught.message); }
  }
  return <div className="semantic-actions" aria-label="Действия с выделением">
    <div className="semantic-selection-head"><b>{selection ? `Строки ${selection.start_row}–${selection.end_row} · колонки ${selection.start_column + 1}–${selection.end_column + 1}` : 'Выделите ячейки, строку или колонку'}</b>
      <button type="button" disabled={busy || !annotations.length} onClick={() => onDecision({ action: 'undo' })}>Отменить последнее назначение</button></div>
    {selection && <>
      {onReviewFormulaBatch && selectedRecords.length > 0 && <div className="semantic-assignment-controls">
        <button type="button" disabled={busy || selectedRecords.length > 2000} onClick={() => onReviewFormulaBatch(selectedRecords.map((record) => record.preview_id))}>Рассчитать формулы · {selectedRecords.length}</button>
        {selectedRecords.length > 2000 && <small>Сузьте диапазон до 2000 анализов.</small>}
      </div>}
      {selectedRecords.length > 0 && <details className="semantic-sample-evidence"><summary>Образцы в выделении · {selectedRecords.length} анализов · физические связи не объединяются по имени</summary>{selectedRecords.slice(0, 8).map((record) => {
        const association = record.sample_association;
        return <div key={record.preview_id}><b>{record.identity.join(' · ')}</b>: {association?.reported ? `${association.reported.value} · ${association.reported.origin}` : 'Нет обозначения в файле'}<small> · {association?.assignment ? `Физический образец: ${association.assignment.sample_name}` : 'Связь с физическим образцом не назначена'}</small>{(association?.candidates || []).map((candidate, index) => <button type="button" key={index} disabled={busy} title={`Неподтверждённая подсказка: ${candidate.confidence}; ${candidate.sheet_name}, строка ${candidate.row}`} onClick={() => { setRole('sample'); setValue(candidate.value); }}>Предложить {candidate.value}</button>)}</div>;
      })}{selectedRecords.length > 8 && <small>Показаны первые 8; сузьте выделение для остальных.</small>}</details>}
      {role === 'sample' && samples && selectedRecords.length > 0 && <div className="semantic-assignment-controls">
        <select aria-label="Физический образец" value={sampleTarget} onChange={(event) => setSampleTarget(event.target.value)} disabled={busy}>
          <option value="">Выберите физический образец</option>
          <option value="new">Создать отдельный образец</option>
          {samples.map((sample) => <option key={sample.sample_id} value={sample.sample_id}>{sample.sample_name}{sample.pending ? " · черновик" : ""}</option>)}
        </select>
        {sampleTarget === 'new' && <input aria-label="Имя нового образца" value={sampleName} onChange={(event) => setSampleName(event.target.value)} disabled={busy} />}
        <button type="button" disabled={busy || !sampleTarget || (sampleTarget === 'new' && !sampleName.trim())} onClick={() => onAssignSample({
          mode: sampleTarget === 'new' ? 'new' : 'existing', sample_id: sampleTarget,
          sample_name: sampleName, preview_ids: selectedRecords.map((record) => record.preview_id),
        })}>Связать с физическим образцом</button>
        {selectedRecords.some((record) => record.sample_association?.assignment) && <button type="button" disabled={busy} onClick={() => onAssignSample({
          mode: 'clear', preview_ids: selectedRecords.map((record) => record.preview_id),
        })}>Снять связь</button>}
      </div>}
      {role === "sample" && selectedRecords.length > 0 && onPreviewSampleGroups && sampleGroupPanel &&
        createPortal(<SampleGroupPreview key={`${sampleGroupRevision}:${JSON.stringify(selection)}`}
          section={section} records={selectedRecords} busy={busy} onPreview={onPreviewSampleGroups} onApply={onApplySampleGroups} />,
        sampleGroupPanel)}
      <div className="semantic-bounds">
        {[['start_row', 'От строки', 1], ['end_row', 'До строки', 1], ['start_column', 'От колонки', 0], ['end_column', 'До колонки', 0]].map(([key, label, offset]) => <label key={key}>{label}<input type="number" min="1" aria-label={label} value={selection[key] + (offset === 0 ? 1 : 0)} onChange={(event) => { setSelection({ ...selection, [key]: Number(event.target.value) - (offset === 0 ? 1 : 0) }); setExtension(null); }} disabled={busy} /></label>)}
      </div>
      <div className="semantic-assignment-controls">
        <select aria-label="Роль выделенного диапазона" value={role} onChange={(event) => { setRole(event.target.value); setExtension(null); }} disabled={busy}>{actions.map((action) => <option key={action.role} value={action.role}>{action.label}</option>)}</select>
        {selectedAction?.value_required && <input aria-label="Значение назначения" placeholder={role === 'component' ? 'Например, SiO2' : 'Название или ID'} value={value} onChange={(event) => setValue(event.target.value)} list={role === 'component' ? 'canonical-analytes' : undefined} disabled={busy} />}
        <datalist id="canonical-analytes">{analytes.map((analyte) => <option key={analyte} value={analyte} />)}</datalist>
        {role === 'component' && <input aria-label="Единица компонента" placeholder="wt.%, ppm…" value={unit} onChange={(event) => setUnit(event.target.value)} disabled={busy} />}
        <button type="button" disabled={busy || (selectedAction?.value_required && !value.trim())} onClick={() => onDecision({ role, value, unit, block_id: blockId, range: selection, remember_alias: remember })}>Назначить диапазону</button>
      </div>
      {role === 'component' && <label><input type="checkbox" checked={remember} onChange={(event) => setRemember(event.target.checked)} /> Запомнить исходный заголовок как обозначение в этом проекте</label>}
      {lastAnnotation && <div className="semantic-extension"><span>{lastAnnotation.value || lastAnnotation.role} · назначение {lastAnnotation.range.start_row}–{lastAnnotation.range.end_row}</span>
        <button type="button" onClick={previewExtension} disabled={busy}>Проверить расширение до выделения</button>
        {extension && <><b role="status">{lastAnnotation.value} → строки {extension.range.start_row}–{extension.range.end_row}. Исходные значения сохранятся.</b><button type="button" disabled={busy} onClick={() => { onDecision(extension); setExtension(null); }}>Подтвердить расширение</button><button type="button" onClick={() => setExtension(null)}>Отмена расширения</button></>}
      </div>}
    </>}
    {error && <p role="alert">{error}</p>}
    <small>Разметка поверх исходника · перетаскивание или Shift для диапазона · правый клик для действий</small>
  </div>;
}

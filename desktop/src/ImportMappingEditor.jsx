import { useEffect, useMemo, useState } from "react";
import "./importMapping.css";

const TARGETS = ["Ignore", "Analysis", "Sample", "Sample name", "Point", "Mineral", "Method", "Generation", "Rock", "Source", "Comment", "Position", "Photo number", "Size (µm)", "Measurement"];
const UNITS = ["wt.%", "at.%", "ppm", "ppb", "apfu", "mol%", "ratio", "epsilon", "permil"];
const EMPTY_WARNINGS = [];

function mappingAxis(mapping) {
  return mapping.source_axis || (Number.isInteger(mapping.source_column_index) ? "column" : "row");
}

function mappingIndex(mapping) {
  return mappingAxis(mapping) === "column" ? mapping.source_column_index : mapping.source_row_index;
}

function columnLetters(index) {
  let value = Number(index) + 1;
  let result = "";
  while (value > 0) {
    const remainder = (value - 1) % 26;
    result = String.fromCharCode(65 + remainder) + result;
    value = Math.floor((value - 1) / 26);
  }
  return result || "?";
}

function sourceCoordinate(mapping) {
  const index = mappingIndex(mapping);
  return mappingAxis(mapping) === "column"
    ? `${columnLetters(index)} · колонка ${index + 1}`
    : `строка ${index + 1}`;
}

function sourceTitle(mapping) {
  const header = mapping.source_header;
  return header == null || String(header).trim() === "" ? "Без заголовка" : String(header);
}

const keyFor = (blockId, axis, index) => `${blockId}::${axis}::${index}`;
const keyForMapping = (blockId, mapping) => keyFor(blockId, mappingAxis(mapping), mappingIndex(mapping));

function targetFromMapping(mapping) {
  if (mapping.target_role === "measurement") return "Measurement";
  if (mapping.target_role === "identity" && ["Analysis", "Sample", "Point"].includes(mapping.canonical_field)) return mapping.canonical_field;
  if (mapping.target_role === "metadata" && TARGETS.includes(mapping.canonical_field)) return mapping.canonical_field;
  return "Ignore";
}

function appliedState(mapping) {
  const target = targetFromMapping(mapping);
  return {
    target,
    field: target === "Measurement" ? (mapping.canonical_field || mapping.source_header || "") : target,
    unit: target === "Measurement" ? (mapping.unit || "") : "",
    method: target === "Measurement" ? (mapping.method || "") : "",
    measurementSet: target === "Measurement" ? (mapping.measurement_set || "") : "",
    reviewDecision: mapping.review_decision || (target === "Ignore" ? "unresolved" : "recognized"),
  };
}

function warningKey(warning) {
  const axis = warning.source_axis || "column";
  const index = axis === "column" ? warning.source_column_index : warning.source_row_index;
  return keyFor(warning.block_id || warning.sheet_name || "", axis, index);
}

function buildDraft(recipe, warnings) {
  const suggestions = new Map(
    warnings
      .filter((warning) => warning.code === "UNIT_REQUIRES_REVIEW")
      .map((warning) => [warningKey(warning), warning.canonical_field || warning.source_header]),
  );
  const draft = {};
  for (const section of recipe.sections) {
    for (const mapping of section.mappings) {
      const key = keyForMapping(section.block_id, mapping);
      const current = appliedState(mapping);
      const suggestedField = mapping.review_decision === "explicit_ignore" ? null
        : (mapping.suggested_target === "measurement" ? mapping.suggested_canonical_field : null) || suggestions.get(key);
      draft[key] = current.target === "Ignore" && suggestedField
        ? { target: "Measurement", field: suggestedField, unit: "", method: "", measurementSet: "", reviewDecision: "unresolved" }
        : current;
    }
  }
  return draft;
}

function statesEqual(left, right) {
  return Boolean(left && right)
    && left.target === right.target
    && left.field === right.field
    && left.unit === right.unit
    && left.method === right.method
    && left.measurementSet === right.measurementSet
    && left.reviewDecision === right.reviewDecision;
}

// These are label shapes, not unit recommendations. The source field must
// already be unambiguously recognized by the server; manually edited drafts,
// calculated/qualified labels, summaries and unknowns stay individual.
const LABEL_GROUPS = [
  { id: "oxide", title: "Оксидные обозначения" },
  { id: "element", title: "Обозначения элементов" },
];
function labelGroup(mapping, value, initial) {
  const recognition = mapping.recognition;
  const canonical = mapping.suggested_canonical_field;
  if (mapping.target_role !== "ignore" || mapping.review_decision !== "unresolved"
      || mapping.suggested_target !== "measurement" || recognition?.automatic !== true
      || recognition.canonical_field !== canonical || !canonical
      || /[*†‡]|\bcalc(?:ulated)?\b/i.test(mapping.source_header || "")
      || value?.target !== "Measurement" || value.unit || value.field !== canonical
      || !statesEqual(value, initial)) return null;
  if (/^[A-Z][a-z]?$/.test(canonical)) return "element";
  if (/^[A-Z][a-z]?\d*O\d*t?$/.test(canonical) && !["H2O", "CO2", "Li2O", "B2O3"].includes(canonical)) {
    return "oxide";
  }
  return null;
}

function LabelUnitReview({ section, draft, applied, groupUnits, setGroupUnits, busy, onStage }) {
  const groups = LABEL_GROUPS.map((group) => ({
    ...group,
    items: section.mappings.filter((mapping) => {
      const key = keyForMapping(section.block_id, mapping);
      return labelGroup(mapping, draft[key], applied[key]) === group.id;
    }),
  })).filter((group) => group.items.length > 0);
  if (!groups.length) return null;
  return (
    <div className="mapping-label-review" role="group" aria-label="Групповой выбор единиц по обозначениям">
      <b>Разобрать единицы по группам обозначений</b>
      <p>Название компонента не доказывает единицу. Выбери её только по своим сведениям об анализе. Это изменит черновик; окончательное сопоставление нужно применить отдельно.</p>
      {groups.map((group) => {
        const key = `${section.block_id}::${group.id}`;
        const unit = groupUnits[key] || "";
        return (
          <section className="mapping-label-group" key={key} aria-label={group.title}>
            <div className="mapping-label-group-controls">
              <b>{group.title} · {group.items.length}</b>
              <select aria-label={`Единица: ${group.title}`} value={unit}
                onChange={(event) => setGroupUnits((current) => ({ ...current, [key]: event.target.value }))} disabled={busy}>
                <option value="">Выбрать единицу…</option>
                {UNITS.map((item) => <option key={item} value={item}>{item}</option>)}
              </select>
              <button type="button" className="compact-button" onClick={() => onStage(section, group.id, unit)}
                disabled={busy || !unit}>Назначить в черновике ({group.items.length})</button>
            </div>
            <details open={unit ? true : undefined}>
              <summary>Точный состав: {group.items.length} полей{unit ? ` · выбранная единица ${unit}` : ""}</summary>
              <ul>
                {group.items.map((mapping) => (
                  <li key={keyForMapping(section.block_id, mapping)}>
                    <b>{sourceTitle(mapping)}</b> <span>{sourceCoordinate(mapping)} · {mapping.suggested_canonical_field}</span>
                  </li>
                ))}
              </ul>
            </details>
          </section>
        );
      })}
      <small>Уже изменённые, неизвестные и расчётные поля не затрагиваются.</small>
    </div>
  );
}

function MappingRow({ mapping, value, busy, onChange }) {
  const measurement = value.target === "Measurement";
  const invalid = measurement && (!value.field.trim() || !value.unit);
  const unresolved = (value.target === "Ignore" && value.reviewDecision !== "explicit_ignore") || invalid;
  return (
    <article className={`mapping-review-item${unresolved ? " unresolved" : ""}${invalid ? " mapping-invalid" : ""}`}>
      <div className="mapping-review-source">
        <div>
          <b className={mapping.source_header ? "" : "blank-source-header"}>{sourceTitle(mapping)}</b>
          <small>{sourceCoordinate(mapping)}</small>
        </div>
        <span className={unresolved ? "needs-decision" : "ready"}>{invalid ? "Нужна единица" : unresolved ? "Нужно решить" : "Готово"}</span>
      </div>
      <label className="mapping-control mapping-target-control">
        <span>Что это</span>
        <select
          value={value.target}
          onChange={(event) => {
            const target = event.target.value;
            onChange({
              ...value,
              target,
              field: target === "Measurement" ? (value.field || mapping.source_header || "") : target,
              unit: target === "Measurement" ? value.unit : "",
              method: target === "Measurement" ? value.method : "",
              measurementSet: target === "Measurement" ? value.measurementSet : "",
              reviewDecision: target === "Ignore" ? "explicit_ignore" : "assigned",
            });
          }}
          disabled={busy}
        >
          {TARGETS.map((item) => <option key={item} value={item}>{item === "Ignore" ? "Не импортировать" : item}</option>)}
        </select>
      </label>
      {measurement && (
        <div className="mapping-measurement-controls">
          <label className="mapping-control">
            <span>Поле PetroLab</span>
            <input value={value.field} onChange={(event) => onChange({ ...value, field: event.target.value })} disabled={busy} aria-label={`Поле ${sourceTitle(mapping)}`} placeholder={mapping.source_header ? "" : "Введите название поля"} />
          </label>
          <label className="mapping-control">
            <span>Единица</span>
            <select aria-label={`Единица ${sourceTitle(mapping)}`} value={value.unit} onChange={(event) => onChange({ ...value, unit: event.target.value, reviewDecision: event.target.value ? "assigned" : "unresolved" })} disabled={busy}>
              <option value="">Выбрать…</option>
              {UNITS.map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
          </label>
          <details className="mapping-advanced">
            <summary>Метод и набор</summary>
            <label className="mapping-control"><span>Метод</span><input value={value.method} onChange={(event) => onChange({ ...value, method: event.target.value })} disabled={busy} placeholder="EPMA / WDS / SIMS…" aria-label={`Метод ${sourceTitle(mapping)}`} /></label>
            <label className="mapping-control"><span>Набор</span><input value={value.measurementSet} onChange={(event) => onChange({ ...value, measurementSet: event.target.value })} disabled={busy} placeholder="major / trace…" aria-label={`Набор ${sourceTitle(mapping)}`} /></label>
          </details>
        </div>
      )}
      {value.target === "Ignore" && value.reviewDecision === "explicit_ignore" && <p className="mapping-ignore-note">Поле будет сохранено только в исходном файле и не попадёт в Analysis.</p>}
    </article>
  );
}

export function ImportMappingEditor({ recipe, warnings = EMPTY_WARNINGS, activeBlockId = null, busy, onApplyAll, onDirtyChange }) {
  const [draft, setDraft] = useState(() => buildDraft(recipe, warnings));
  const [blockUnits, setBlockUnits] = useState({});
  const [groupUnits, setGroupUnits] = useState({});
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    setDraft(buildDraft(recipe, warnings));
    setBlockUnits({});
    setGroupUnits({});
    setShowAll(false);
  }, [recipe, warnings]);

  // Service suggestions are initial display state, not unapplied user edits.
  const applied = useMemo(() => buildDraft(recipe, warnings), [recipe, warnings]);

  const dirtyKeys = useMemo(() => Object.keys(draft).filter((key) => !statesEqual(draft[key], applied[key])), [draft, applied]);
  const invalidCount = useMemo(
    () => Object.values(draft).filter((value) => value.target === "Measurement" && (!value.field.trim() || !value.unit)).length,
    [draft],
  );

  useEffect(() => { onDirtyChange?.(dirtyKeys.length > 0); }, [dirtyKeys.length, onDirtyChange]);

  const update = (section, mapping, nextValue) => {
    const key = keyForMapping(section.block_id, mapping);
    setDraft((current) => ({ ...current, [key]: nextValue }));
  };

  const applyUnitToBlock = (section) => {
    const unit = blockUnits[section.block_id];
    if (!unit) return;
    setDraft((current) => {
      const next = { ...current };
      for (const mapping of section.mappings) {
        const key = keyForMapping(section.block_id, mapping);
        if (next[key]?.target === "Measurement" && !next[key]?.unit) next[key] = { ...next[key], unit, reviewDecision: "assigned" };
      }
      return next;
    });
  };

  const applyUnitToLabelGroup = (section, group, unit) => {
    if (!UNITS.includes(unit)) return;
    setDraft((current) => {
      const next = { ...current };
      for (const mapping of section.mappings) {
        const key = keyForMapping(section.block_id, mapping);
        if (labelGroup(mapping, current[key], applied[key]) === group) {
          next[key] = { ...current[key], unit, reviewDecision: "assigned" };
        }
      }
      return next;
    });
  };

  const resetDraft = () => {
    setDraft(buildDraft(recipe, warnings));
    setBlockUnits({});
    setGroupUnits({});
  };

  const explicitlyIgnoreUnresolved = (section) => {
    setDraft((current) => {
      const next = { ...current };
      for (const mapping of section.mappings) {
        const key = keyForMapping(section.block_id, mapping);
        if (next[key]?.target === "Ignore" && next[key]?.reviewDecision !== "explicit_ignore") {
          next[key] = { ...next[key], reviewDecision: "explicit_ignore" };
        }
      }
      return next;
    });
  };

  const submit = () => {
    const index = new Map();
    for (const section of recipe.sections) {
      for (const mapping of section.mappings) index.set(keyForMapping(section.block_id, mapping), { section, mapping });
    }
    const decisions = dirtyKeys.map((key) => {
      const { section, mapping } = index.get(key);
      const value = draft[key];
      return {
        block_id: section.block_id,
        source_axis: mappingAxis(mapping),
        source_index: mappingIndex(mapping),
        target: value.target,
        canonical_field: value.target === "Measurement" ? value.field.trim() : null,
        unit: value.target === "Measurement" ? value.unit : null,
        method: value.target === "Measurement" ? (value.method.trim() || null) : null,
        measurement_set: value.target === "Measurement" ? (value.measurementSet.trim() || null) : null,
      };
    });
    onApplyAll(decisions);
  };

  const enabledSections = recipe.sections.filter((section) => section.enabled !== false && (!activeBlockId || section.block_id === activeBlockId));

  return (
    <div className="mapping-editor">
      <div className="mapping-explainer">
        <div>
          <b>Здесь показаны все физические поля выбранного блока.</b>
          <span>Нераспознанные и колонки без заголовка не исчезают: они остаются видимыми как «Не импортировать», пока ты сам не назначишь им роль.</span>
        </div>
        <div className="mapping-summary">
          <span>Изменений: <b>{dirtyKeys.length}</b></span>
          {invalidCount > 0 && <span className="mapping-needs-review">Без единицы: <b>{invalidCount}</b></span>}
        </div>
      </div>

      {enabledSections.map((section, sectionIndex) => (
        <section className="mapping-sheet" key={section.block_id}>
          {(() => {
            const unresolvedCount = section.mappings.filter((mapping) => {
              const value = draft[keyForMapping(section.block_id, mapping)] || appliedState(mapping);
              return (value.target === "Ignore" && value.reviewDecision !== "explicit_ignore")
                || (value.target === "Measurement" && (!value.field.trim() || !value.unit));
            }).length;
            const shownMappings = showAll ? section.mappings : section.mappings.filter((mapping) => {
              const value = draft[keyForMapping(section.block_id, mapping)] || appliedState(mapping);
              return (value.target === "Ignore" && value.reviewDecision !== "explicit_ignore")
                || (value.target === "Measurement" && (!value.field.trim() || !value.unit));
            });
            return (
          <>
            <div className="mapping-sheet-head">
              <div>
                <b>{section.sheet_name} · блок {sectionIndex + 1}</b>
                <span>{section.orientation === "columns_are_analyses" ? "анализы по столбцам" : `заголовок: строка ${section.header_row}`} · полей: {section.mappings.length}</span>
              </div>
              <div className="mapping-view-toggle" role="group" aria-label="Какие поля показывать">
                <button type="button" className={!showAll ? "active" : ""} onClick={() => setShowAll(false)}>Нужно решить {unresolvedCount}</button>
                <button type="button" className={showAll ? "active" : ""} onClick={() => setShowAll(true)}>Все {section.mappings.length}</button>
              </div>
              <div className="sheet-unit-control">
                <label>Одна единица для нерешённых Measurement</label>
                <select value={blockUnits[section.block_id] || ""} onChange={(event) => setBlockUnits((current) => ({ ...current, [section.block_id]: event.target.value }))} disabled={busy}>
                  <option value="">Выбрать…</option>
                  {UNITS.map((item) => <option key={item} value={item}>{item}</option>)}
                </select>
                <button className="compact-button" onClick={() => applyUnitToBlock(section)} disabled={busy || !blockUnits[section.block_id]}>
                  Назначить полям без единицы
                </button>
              </div>
              {section.mappings.some((mapping) => { const value = draft[keyForMapping(section.block_id, mapping)]; return value?.target === 'Ignore' && value.reviewDecision !== 'explicit_ignore'; }) && <button className="mapping-ignore-all" onClick={() => explicitlyIgnoreUnresolved(section)} disabled={busy}>Не импортировать нераспознанные поля</button>}
            </div>
            <LabelUnitReview section={section} draft={draft} applied={applied}
              groupUnits={groupUnits} setGroupUnits={setGroupUnits} busy={busy} onStage={applyUnitToLabelGroup} />
            <div className="mapping-review-list">
              {shownMappings.length ? shownMappings.map((mapping) => (
                <MappingRow
                  key={keyForMapping(section.block_id, mapping)}
                  mapping={mapping}
                  value={draft[keyForMapping(section.block_id, mapping)] || appliedState(mapping)}
                  busy={busy}
                  onChange={(nextValue) => update(section, mapping, nextValue)}
                />
              )) : <div className="mapping-all-resolved"><b>Все поля этого блока разобраны</b><span>Открой «Все», чтобы проверить автоматические сопоставления.</span></div>}
            </div>
          </>
            );
          })()}
        </section>
      ))}

      <div className="mapping-actions">
        <button className="outline-button" onClick={resetDraft} disabled={busy || dirtyKeys.length === 0}>Сбросить изменения</button>
        <button className="primary-button" onClick={submit} disabled={busy || dirtyKeys.length === 0 || dirtyKeys.some((key) => draft[key].target === 'Measurement' && (!draft[key].field.trim() || !draft[key].unit))}>
          Применить сопоставление ({dirtyKeys.length})
        </button>
      </div>
    </div>
  );
}

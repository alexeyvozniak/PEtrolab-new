"""Review, persist and reopen versioned mineral formula runs."""

from contextlib import closing
import json

from .analyte_dictionary import LEGACY_COMPONENTS, recognize_analyte
from .desktop_workflow import _measurement_numeric_value
from .import_apply import _id, _now, open_project
from .import_preview import ImportCommandError, value_status
from .mineral_formulae import (
    AMPHIBOLE, ANALCIME, APATITE, BADDELEYITE, BARITE, CARBONATE_1CAT, CARBONATE_2CAT, FELDSPAR, GARNET, GARNET_DROOP, ILMENITE, ILMENITE_DROOP,
    MICA_11, MICA_22, NEPHELINE, PEROVSKITE, PYROXENE, PYROXENE_DROOP, SPINEL, SPINEL_DROOP,
    TITANIAN_GARNET, TITANIAN_GARNET_DROOP,
    EPIDOTE, MELILITE, MONAZITE, TITANITE, XENOTIME, ZIRCON,
    calculate_mineral_formula,
)
from .li_pcr import LI_PCR_METHODS, calculate_li_pcr
from .olivine_formula import OLIVINE, calculate_olivine
from .plot_data import _selection
from .statistics_service import _fingerprint
from .sphalerite_formula import SPHALERITE_S, calculate_sphalerite_ratios, elemental_source_mismatch, validate_elemental_sources
from .ree_phosphate_ratios import PHOSPHATE_RATIO_METHODS, PHOSPHATE_RATIO_METHOD_IDS, calculate_ree_phosphate_ratios
from .sulfide_element_ratios import SULFIDE_RATIO_METHODS, SULFIDE_RATIO_METHOD_IDS, calculate_sulfide_element_ratios, elemental_ratio_unit


_OXIDE_METHODS = {method["method_id"]: method for method in (
    FELDSPAR, PYROXENE, SPINEL, ILMENITE, ZIRCON, PEROVSKITE, CARBONATE_1CAT, CARBONATE_2CAT, GARNET, NEPHELINE,
    APATITE, TITANITE, MICA_11, MICA_22, AMPHIBOLE, PYROXENE_DROOP, GARNET_DROOP, SPINEL_DROOP, ILMENITE_DROOP,
    TITANIAN_GARNET, TITANIAN_GARNET_DROOP, MONAZITE, XENOTIME, BADDELEYITE, BARITE, ANALCIME, EPIDOTE, MELILITE, SPHALERITE_S, *PHOSPHATE_RATIO_METHODS, *SULFIDE_RATIO_METHODS, *LI_PCR_METHODS,
)}
_FORMULA_COMPOSITION_FIELDS = (frozenset(LEGACY_COMPONENTS) | {"F", "Cl", "OH"}) - {"Total", "LOI"}
_IRON_FORMS = {"FeO", "Fe2O3", "FeOt", "Fe2O3t"}
_TOTAL_OR_UNRESOLVED_IRON = {"FeOt", "Fe2O3t", "Fe_total", "Fe"}
_DERIVED_UNITS = {
    "apfu": "APFU", "element_ratio": "atom/P", "divalent_component_mol_percent": "mol.%", "end_member_mol_percent": "mol.%",
    "feldspar_quaternary_mol_percent": "mol.%",
    "quadrilateral_apfu": "APFU", "site_sum_apfu": "APFU", "site_occupancy_apfu": "APFU", "charge_per_formula": "e/f.u.",
    "anion_balance_apfu": "APFU", "estimated_anions_apfu": "APFU", "iron_partition_apfu": "APFU",
    "droop_diagnostics_apfu": "APFU", "estimated_oxides_wt_pct": "wt.%",
    "indices": "1", "cation_fraction": "1",
}


def list_formula_methods():
    return [OLIVINE, *_OXIDE_METHODS.values()]


def _method(method_id):
    if method_id == OLIVINE["method_id"]:
        return OLIVINE
    if not isinstance(method_id, str) or method_id not in _OXIDE_METHODS:
        raise ImportCommandError("FORMULA_METHOD_UNAVAILABLE", "Метод расчёта формулы недоступен.")
    return _OXIDE_METHODS[method_id]


def _calculate(values, method):
    if method["method_id"] == OLIVINE["method_id"]:
        return calculate_olivine(values, method)
    if method["method_id"] == SPHALERITE_S["method_id"]:
        return calculate_sphalerite_ratios(values, method)
    if method["method_id"] in PHOSPHATE_RATIO_METHOD_IDS:
        return calculate_ree_phosphate_ratios(values, method)
    if method["method_id"] in SULFIDE_RATIO_METHOD_IDS:
        return calculate_sulfide_element_ratios(values, method)
    if "pcr_model" in method:
        return calculate_li_pcr(values, method)
    return calculate_mineral_formula(values, method)


def _validate_garnet_exclusions(method, excluded, values, contexts):
    method_id = method["method_id"]
    is_titanian_droop = method_id == TITANIAN_GARNET_DROOP["method_id"]
    if method_id in {TITANIAN_GARNET["method_id"], TITANIAN_GARNET_DROOP["method_id"]}:
        for row in excluded:
            field = row["field"]
            if (field not in _FORMULA_COMPOSITION_FIELDS or row["unit"] != method["input_unit"]
                    or (contexts and (row["method"], row["measurement_set"]) not in contexts)
                    or row["value_status"] == "missing"):
                continue
            if is_titanian_droop and field in _IRON_FORMS:
                if row["reason"] == "non_quantitative" and field in {"FeOt", "Fe2O3t"} and not (
                    {"FeOt", "Fe2O3t"} & values.keys()
                ):
                    raise ImportCommandError("FORMULA_INVALID_MEASUREMENT",
                                             f"{field}: требуется определённое числовое измерение суммарного железа.")
                raise ImportCommandError("FORMULA_UNRESOLVED_IRON",
                                         "Для этого метода нужна одна однозначно заданная форма суммарного железа.")
            if _measurement_numeric_value(row) == 0:
                continue
            if field in {"FeOt", "Fe2O3t"} and row["reason"] == "unsupported_component":
                raise ImportCommandError("FORMULA_UNRESOLVED_IRON",
                                         "Для модели титанистого граната нужны отдельные значения FeO и Fe₂O₃.")
            if row["reason"] == "unsupported_component":
                raise ImportCommandError("FORMULA_UNSUPPORTED_COMPONENTS",
                                         f"{field}: компонент вне модели титанистого граната.",
                                         {"unsupported_components": [field]})
            if field not in method["required_components"] and row["reason"] == "non_quantitative":
                raise ImportCommandError("FORMULA_INVALID_MEASUREMENT",
                                         f"{field}: требуется определённое числовое измерение.")


def _source_total_iron_mismatch(row):
    header = row.get("source_header") or row.get("source_column_name")
    if row.get("value_status") == "missing" or not header:
        return None
    detected = recognize_analyte(header)["canonical_field"]
    field = row.get("field", row.get("canonical_field"))
    if detected in {"FeOt", "Fe2O3t"} and (field != detected or row.get("reported_fe_form") != detected):
        return {"source_header": header, "source_form": detected, "stored_form": row.get("reported_fe_form"),
                "stored_field": field}


def _verify_source_total_iron(row):
    if mismatch := _source_total_iron_mismatch(row):
        raise ImportCommandError("FORMULA_UNRESOLVED_IRON",
                                 "Заголовок источника указывает на суммарное Fe, но сохранённая форма отличается. "
                                 "Проверьте форму железа и переимпортируйте исходную таблицу; данные не изменены.", mismatch)


def _validate_unresolved_iron(method, excluded, values, contexts):
    """Check omitted iron in the selected analytical set; never guess its valence."""
    if not method.get("split_iron_guard"):
        return []
    evidence = []
    both_split = {"FeO", "Fe2O3"} <= values.keys()
    # CIAAW molar masses already versioned in the formula definition.
    factor = 2 * method["components"]["FeO"]["molar_mass"] / method["components"]["Fe2O3"]["molar_mass"]
    tolerance = method["total_iron_consistency_abs_tolerance_wt_pct"]
    for row in excluded:
        if contexts and (row["method"], row["measurement_set"]) not in contexts:
            continue
        if row.get("value_status") == "missing":
            continue
        _verify_source_total_iron(row)
        if row["field"] == "Fe" and row["unit"] in {"ppm", "ppb"}:
            continue
        field = row["field"]
        reported = row.get("reported_fe_form")
        if (field not in _TOTAL_OR_UNRESOLVED_IRON and reported not in {"FeOt", "Fe2O3t", "unresolved"}
                and not (field in {"FeO", "Fe2O3"} and reported != field)):
            continue
        number = _measurement_numeric_value(row)
        explicit_total = (field in {"FeOt", "Fe2O3t"} and row.get("reported_fe_form") == field
                          and row["unit"] == method["input_unit"] and number is not None and number >= 0)
        if explicit_total and both_split:
            equivalent = number if field == "FeOt" else number * factor
            split_equivalent = values["FeO"] + values["Fe2O3"] * factor
            if abs(equivalent - split_equivalent) <= tolerance:
                evidence.append({**row, "decision": "consistent_total_not_counted_twice"})
                continue
            raise ImportCommandError("FORMULA_UNRESOLVED_IRON",
                                     "Суммарное Fe противоречит раздельным FeO и Fe₂O₃. "
                                     "Проверьте исходную форму железа; данные не изменены.",
                                     {"iron_field": field, "raw_token": row["raw_token"],
                                      "total_as_FeO_wt_pct": equivalent, "split_as_FeO_wt_pct": split_equivalent,
                                      "rounding_tolerance_wt_pct": tolerance})
        if explicit_total and number == 0 and not any(values.get(k, 0) > 0 for k in ("FeO", "Fe2O3")):
            evidence.append({**row, "decision": "explicit_zero_total"})
            continue
        raise ImportCommandError("FORMULA_UNRESOLVED_IRON",
                                 f"{field}: суммарное или неопределённое железо нельзя исключить из пересчёта. "
                                 "Выберите метод для суммарного Fe или раздельно заданные FeO и Fe₂O₃.",
                                 {"iron_field": field, "raw_token": row["raw_token"]})
    return evidence


def review_import_formula(record, method_id):
    method = _method(method_id)
    inputs = []
    excluded = []
    values = {}
    contexts = set()
    for measurement in record["measurements"]:
        field = measurement["field"]
        value = _measurement_numeric_value(measurement)
        reason = None
        if field not in method["components"]:
            reason = "unsupported_component"
        elif measurement["unit"] != method["input_unit"]:
            reason = "incompatible_unit"
        elif value is None:
            reason = "non_quantitative"
        elif field in _IRON_FORMS and measurement["reported_fe_form"] != field:
            reason = "incompatible_iron_form"
        if reason:
            excluded.append({**measurement, "reason": reason})
            continue
        if field in values:
            raise ImportCommandError("FORMULA_AMBIGUOUS_COMPONENT", "В строке несколько измерений одного оксида.")
        contexts.add((measurement["method"], measurement["measurement_set"]))
        values[field] = value
        inputs.append({**measurement, "effective_value": value})
    if len(contexts) > 1:
        raise ImportCommandError("FORMULA_MIXED_INPUT", "Для пересчёта нужен один аналитический метод и набор.")
    if set(method["components"]) & _IRON_FORMS:
        for measurement in record["measurements"]:
            if not contexts or (measurement["method"], measurement["measurement_set"]) in contexts:
                _verify_source_total_iron(measurement)
    if method.get("reject_unresolved_iron") and any(
        item["reason"] in {"incompatible_iron_form", "unsupported_component", "non_quantitative"}
        and item["field"] in {"FeO", "Fe2O3", "FeOt", "Fe2O3t"}
        and item["unit"] == method["input_unit"]
        and item["value_status"] != "missing"
        for item in excluded
    ):
        raise ImportCommandError("FORMULA_UNRESOLVED_IRON",
                                 "Для эпидота нужна однозначно заданная количественная форма железа.")
    fingerprint = _fingerprint({"preview_id": record["preview_id"], "method": method,
                                "measurements": record["measurements"]})
    try:
        if method.get("input_kind") == "elemental_wt_percent":
            validate_elemental_sources(inputs)
        _validate_garnet_exclusions(method, excluded, values, contexts)
        _validate_unresolved_iron(method, excluded, values, contexts)
        result = _calculate(values, method)
    except ImportCommandError as error:
        missing = [field for field in method["required_components"] if field not in values]
        if not missing:
            raise
        unusable = [{key: row[key] for key in ("field", "source_cell", "raw_token", "value_status", "reason")}
                    for row in excluded if row["field"] in missing]
        message = error.message
        if (method["method_id"] == TITANIAN_GARNET["method_id"]
                and error.code == "FORMULA_UNSUPPORTED_COMPONENTS" and not error.details):
            below_detection = {row["field"] for row in unusable if row["value_status"] == "below_detection_limit"}
            inputs_needed = [f"{field} (ниже предела обнаружения)" if field in below_detection else field for field in missing]
            message = "Нет пригодного измерения: " + ", ".join(inputs_needed) + "."
        raise ImportCommandError(error.code, message, {**error.details, "missing_components": missing,
                                                      "unusable_components": unusable}) from error
    return {"preview_id": record["preview_id"], "method_definition": method, "measurements": inputs,
            "excluded_measurements": excluded, "preview": result,
            "confirmation_fingerprint": fingerprint}


def formula_inputs(database_path, analysis_id, method_id):
    """Present all original cells, including unusable ones, before review."""
    _selection([analysis_id])
    method = _method(method_id)
    with closing(open_project(database_path)) as connection:
        connection.execute("BEGIN")
        rows = connection.execute("""SELECT m.measurement_id, m.canonical_field AS field, m.source_cell,
            m.method, m.measurement_set, m.unit, m.raw_token, m.qualifier, m.value_status, m.reported_fe_form, m.source_column_name
            FROM measurement m JOIN analysis a USING (analysis_id)
            JOIN import_batch b USING (import_batch_id)
            LEFT JOIN import_batch_retraction x USING (import_batch_id)
            WHERE a.analysis_id = ? AND b.status = 'applied' AND x.import_batch_id IS NULL
            ORDER BY m.source_column_index, m.measurement_id""", (analysis_id,)).fetchall()
        if not rows:
            raise ImportCommandError("FORMULA_INPUT_UNAVAILABLE", "Измерения анализа недоступны.")
        corrections = _corrections(connection, json.dumps([r["measurement_id"] for r in rows]))
    groups = {}
    for row in rows:
        item = dict(row)
        item["correction"] = corrections.get(item["measurement_id"])
        field = item["field"]
        reason = None
        if _source_total_iron_mismatch(item):
            reason = "Форма Fe в заголовке отличается; проверьте импорт"
        elif field not in method["components"]:
            reason = "Вне метода"
        elif method.get("input_kind") == "elemental_wt_percent" and elemental_source_mismatch(item):
            reason = "Нужна исходная массовая доля элемента, не оксида"
        elif item["unit"] != method["input_unit"]:
            reason = "Требуются единицы " + method["input_unit"]
        elif field in _IRON_FORMS and item["reported_fe_form"] != field:
            reason = "Уточните форму железа"
        elif _effective_number(item, item["correction"]) is None:
            reason = "Ниже предела обнаружения" if item["value_status"] == "below_detection_limit" else "Нет числа"
        item["reason"] = reason
        groups.setdefault((row["method"], row["measurement_set"]), []).append(item)
    return [{"method": key[0], "measurement_set": key[1], "measurements": items}
            for key, items in groups.items()]


def _read_input(connection, analysis_id, measurement_ids, method):
    _selection([analysis_id])
    _, encoded = _selection(measurement_ids)
    if not encoded or len(measurement_ids) > len(method["components"]):
        raise ValueError("measurement_ids")
    source = connection.execute("""SELECT a.source_id, a.import_batch_id, b.recipe_revision_id, b.source_fingerprint_sha256
        FROM analysis a JOIN import_batch b USING (import_batch_id)
        LEFT JOIN import_batch_retraction x USING (import_batch_id)
        WHERE a.analysis_id = ? AND b.status = 'applied' AND x.import_batch_id IS NULL""", (analysis_id,)).fetchone()
    if not source:
        raise ImportCommandError("FORMULA_INPUT_UNAVAILABLE", "Исходный анализ недоступен.")
    rows = connection.execute("""SELECT m.measurement_id, m.canonical_field, m.unit, m.measurement_set, m.method, m.raw_token,
            m.value_status, m.qualifier, m.detection_limit, m.reported_fe_form, m.fe_handling, m.source_column_name
        FROM measurement m JOIN json_each(?) requested ON requested.value = m.measurement_id
        WHERE m.analysis_id = ? ORDER BY m.measurement_id""", (encoded, analysis_id)).fetchall()
    if len(rows) != len(measurement_ids):
        raise ImportCommandError("FORMULA_INPUT_UNAVAILABLE", "Часть измерений недоступна для этого анализа.")
    if len({(row["method"], row["measurement_set"]) for row in rows}) != 1 or any(row["unit"] != method["input_unit"] for row in rows):
        raise ImportCommandError("FORMULA_MIXED_INPUT", "Выберите измерения одного метода и набора в wt.%.")
    if len({row["canonical_field"] for row in rows}) != len(rows):
        raise ImportCommandError("FORMULA_AMBIGUOUS_COMPONENT", "Для каждого оксида выберите одно измерение.")

    corrections = _corrections(connection, encoded)
    inputs = []
    values = {}
    for row in rows:
        measurement = dict(row)
        _verify_source_total_iron(measurement)
        # Keep the fingerprint of historical, unaffected input records stable.
        if method.get("input_kind") == "elemental_wt_percent":
            validate_elemental_sources([measurement])
        else:
            measurement.pop("source_column_name")
        oxide = row["canonical_field"]
        if oxide in _IRON_FORMS and row["reported_fe_form"] != oxide:
            raise ImportCommandError("FORMULA_UNRESOLVED_IRON", "Форма железа в источнике не соответствует выбранному оксиду.")
        correction = corrections.get(row["measurement_id"])
        number = _effective_number(measurement, correction)
        if number is None:
            raise ImportCommandError("FORMULA_INVALID_MEASUREMENT", f"{oxide}: требуется определённое числовое измерение.")
        inputs.append({**measurement, "correction": correction, "effective_value": number})
        values[oxide] = number
    if method["method_id"] in {TITANIAN_GARNET["method_id"], TITANIAN_GARNET_DROOP["method_id"]}:
        _check_omitted_garnet_inputs(connection, analysis_id, method, values, rows[0])
    context = {}
    if method.get("split_iron_guard"):
        context["iron_context"] = _check_omitted_iron_inputs(connection, analysis_id, method, values, rows[0], set(measurement_ids))
    evidence = {"analysis_id": analysis_id, "source": dict(source), "measurements": inputs, **context}
    return {**evidence, "input_fingerprint": _fingerprint(evidence)}, values


def _check_omitted_iron_inputs(connection, analysis_id, method, values, selected, selected_ids):
    rows = connection.execute("""SELECT measurement_id, canonical_field AS field, raw_token,
            qualifier, value_status, unit, method, measurement_set, reported_fe_form, source_column_name
            FROM measurement WHERE analysis_id = ? AND method IS ? AND measurement_set IS ?
            ORDER BY measurement_id""",
            (analysis_id, selected["method"], selected["measurement_set"])).fetchall()
    omitted = [dict(row) for row in rows if row["measurement_id"] not in selected_ids and (
        row["field"] in _TOTAL_OR_UNRESOLVED_IRON or row["reported_fe_form"] in {"FeOt", "Fe2O3t", "unresolved"}
        or (row["field"] in {"FeO","Fe2O3"} and row["reported_fe_form"] != row["field"])
        or _source_total_iron_mismatch(dict(row)))]
    corrections = _corrections(connection, json.dumps([row["measurement_id"] for row in omitted]))
    for row in omitted:
        row["correction"] = corrections.get(row["measurement_id"])
        row["source_raw_token"] = row["raw_token"]
        if correction := row["correction"]:
            row.update(raw_token=correction["raw_token"], qualifier=None, value_status=value_status(correction["raw_token"]))
    return _validate_unresolved_iron(method, omitted, values, set())


def _check_omitted_garnet_inputs(connection, analysis_id, method, values, selected):
    # A distinct unselected oxide in the same set can invalidate the model.
    rows = connection.execute("""SELECT measurement_id, canonical_field AS field, raw_token,
            qualifier, value_status, unit, method, measurement_set FROM measurement
            WHERE analysis_id = ? AND method IS ? AND measurement_set IS ? AND unit = ?""",
            (analysis_id, selected["method"], selected["measurement_set"], method["input_unit"])).fetchall()
    omitted = [dict(row) for row in rows if row["field"] not in values and row["field"] in _FORMULA_COMPOSITION_FIELDS]
    corrections = _corrections(connection, json.dumps([row["measurement_id"] for row in omitted]))
    for row in omitted:
        correction = corrections.get(row["measurement_id"])
        if correction:
            row.update(raw_token=correction["raw_token"], qualifier=None, value_status=value_status(correction["raw_token"]))
        row["reason"] = ("unsupported_component" if row["field"] not in method["components"]
                         else "non_quantitative" if _measurement_numeric_value(row) is None else "unselected")
    _validate_garnet_exclusions(method, omitted, values, set())


def _corrections(connection, encoded):
    corrections = {}
    for row in connection.execute("""SELECT d.measurement_id, j.entry_json
        FROM edit_draft d JOIN operation_journal j ON j.edit_draft_id = d.id
        JOIN json_each(?) requested ON requested.value = d.measurement_id
        WHERE json_extract(j.entry_json, '$.action') = 'commit_edit_draft'
          AND json_extract(j.entry_json, '$.state') = 'applied'
          AND json_extract(j.entry_json, '$.parameters.phase') = 'completed'""", (encoded,)):
        if row["measurement_id"] in corrections:
            raise ImportCommandError("FORMULA_AMBIGUOUS_CORRECTION", "Для измерения найдено несколько подтверждённых поправок.")
        edit = json.loads(row["entry_json"])
        corrections[row["measurement_id"]] = {"operation_id": edit["id"], "raw_token": edit["parameters"]["change"]["new_value"],
                                               "source_sha256": edit["parameters"]["after_sha256"]}

    return corrections


def _effective_number(measurement, correction):
    effective = measurement if correction is None else {**measurement, "raw_token": correction["raw_token"],
        "qualifier": None, "value_status": value_status(correction["raw_token"])}
    return _measurement_numeric_value(effective)


def review_formula(database_path, method_id, analysis_id, measurement_ids):
    method = _method(method_id)
    with closing(open_project(database_path)) as connection:
        connection.execute("BEGIN")
        review, values = _read_input(connection, analysis_id, measurement_ids, method)
        result = _calculate(values, method)
    return {**review, "method_definition": method, "method_definition_fingerprint": _fingerprint(method), "preview": result}


def run_formula(database_path, method_id, analysis_id, measurement_ids, input_fingerprint, method_fingerprint):
    method = _method(method_id)
    if method_fingerprint != _fingerprint(method):
        raise ImportCommandError("FORMULA_REVIEW_STALE", "Версия метода изменилась. Повторите проверку.")
    with closing(open_project(database_path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        reviewed, values = _read_input(connection, analysis_id, measurement_ids, method)
        if reviewed["input_fingerprint"] != input_fingerprint:
            raise ImportCommandError("FORMULA_REVIEW_STALE", "Входные измерения изменились. Повторите проверку.")
        return _persist_formula_run(connection, reviewed, values, method)


def _persist_formula_run(connection, reviewed, values, method):
    result = _calculate(values, method)
    run_id = _id()
    derived = [{"id": _id(), "run_id": run_id, "analysis_id": reviewed["analysis_id"],
                "field": f"{series}.{key}", "unit": elemental_ratio_unit(method["method_id"]) if series == "element_ratio" else unit, "value": value}
               for series, unit in _DERIVED_UNITS.items() for key, value in result.get(series, {}).items()]
    project_id = connection.execute("SELECT project_id FROM project_identity WHERE singleton = 1").fetchone()[0]
    record = {**reviewed, "id": run_id, "project_id": project_id, "method_id": method["method_id"],
              "method_version": method["version"], "method_definition": method,
              "method_definition_fingerprint": _fingerprint(method),
              "input_measurement_ids": [row["measurement_id"] for row in reviewed["measurements"]],
              "result_manifest": {**result, "derived_values": derived}, "created_at": _now(), "status": "current", "stale_reasons": []}
    connection.execute("INSERT INTO calculation_run VALUES (?, ?, ?, ?)",
                       (run_id, project_id, record["created_at"], json.dumps(record, ensure_ascii=False, allow_nan=False)))
    return record


def persist_import_formulae(connection, batch_id, plan, acceptances):
    records = {row["preview_id"]: row for row in plan["planned_records"]}
    run_ids = []
    for preview_id, acceptance in acceptances.items():
        record = records.get(preview_id)
        review = check_import_formula_acceptance(record, acceptance)
        analysis = connection.execute("SELECT analysis_id FROM analysis WHERE import_batch_id = ? AND preview_id = ?",
                                      (batch_id, preview_id)).fetchone()
        if analysis is None:
            raise ImportCommandError("FORMULA_INPUT_UNAVAILABLE", "Подтверждённый анализ отсутствует в импорте.")
        analysis_id = analysis["analysis_id"]
        fields = {(row["source_cell"], row["field"]) for row in review["measurements"]}
        measurement_ids = [row["measurement_id"] for row in connection.execute(
            "SELECT measurement_id, source_cell, canonical_field FROM measurement WHERE analysis_id = ?", (analysis_id,)
        ) if (row["source_cell"], row["canonical_field"]) in fields]
        if len(measurement_ids) != len(fields):
            raise ImportCommandError("FORMULA_INPUT_UNAVAILABLE", "Не найдены точные измерения для подтверждённого расчёта.")
        method = review["method_definition"]
        reviewed, values = _read_input(connection, analysis_id, measurement_ids, method)
        if values != {row["field"]: row["effective_value"] for row in review["measurements"]}:
            raise ImportCommandError("FORMULA_REVIEW_STALE", "Измерения отличаются от подтверждённого расчёта.")
        run_ids.append(_persist_formula_run(connection, reviewed, values, method)["id"])
    return run_ids


def check_import_formula_acceptance(record, acceptance):
    try:
        if record is not None:
            review = review_import_formula(record, acceptance["method_id"])
            if review["confirmation_fingerprint"] == acceptance["confirmation_fingerprint"]:
                return review
    except ImportCommandError as error:
        raise ImportCommandError("FORMULA_REVIEW_STALE", "Повторите или снимите подтверждение формулы.") from error
    raise ImportCommandError("FORMULA_REVIEW_STALE", "Повторите или снимите подтверждение формулы.")


def open_formula_run(database_path, run_id):
    _selection([run_id])
    with closing(open_project(database_path)) as connection:
        connection.execute("BEGIN")
        return _open_formula_run(connection, run_id)


def _open_formula_run(connection, run_id):
    row = connection.execute("""SELECT definition_json FROM calculation_run
        WHERE id = ? AND json_extract(definition_json, '$.method_id') LIKE 'formula.%'""", (run_id,)).fetchone()
    if not row:
        raise ImportCommandError("FORMULA_RUN_UNAVAILABLE", "Сохранённый расчёт формулы недоступен.")
    run = json.loads(row[0])
    reasons = []
    try:
        method = _method(run["method_id"])
    except ImportCommandError:
        reasons.append("method_unavailable")
        method = run["method_definition"]
    if _fingerprint(method) != run["method_definition_fingerprint"]:
        reasons.append("method_changed")
    try:
        review, _ = _read_input(connection, run["analysis_id"], run["input_measurement_ids"], run["method_definition"])
        if review["input_fingerprint"] != run["input_fingerprint"]:
            reasons.append("inputs_changed")
    except ImportCommandError:
        reasons.append("inputs_unavailable")
    return {**run, "status": "stale" if reasons else "current", "stale_reasons": reasons}


def list_formula_runs(database_path, analysis_id=None):
    if analysis_id is not None:
        _selection([analysis_id])
    with closing(open_project(database_path)) as connection:
        rows = connection.execute("""SELECT r.id, r.created_at, json_extract(r.definition_json, '$.method_id') AS method_id,
                   json_extract(r.definition_json, '$.method_version') AS method_version,
                   json_extract(r.definition_json, '$.method_definition.name') AS method_name,
                   a.analysis_id, a.identity_json
            FROM calculation_run r JOIN analysis a ON a.analysis_id = json_extract(r.definition_json, '$.analysis_id')
            WHERE json_extract(r.definition_json, '$.method_id') LIKE 'formula.%' AND (? IS NULL OR a.analysis_id = ?)
            ORDER BY r.created_at DESC, r.rowid DESC""", (analysis_id, analysis_id))
        results = []
        for row in rows:
            item = dict(row)
            item["analysis_label"] = " · ".join(value for value in json.loads(item.pop("identity_json")) if value) or item["analysis_id"]
            results.append(item)
        return results

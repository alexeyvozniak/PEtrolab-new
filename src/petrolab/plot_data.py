"""Pure numeric projections of stored Measurements for scientific plots."""

from bisect import bisect_right
from collections import defaultdict
from contextlib import closing, nullcontext
from hashlib import sha256
import json
from math import fsum, hypot, isclose, isfinite
import re
import sqlite3
from pathlib import Path
from uuid import UUID

from .desktop_workflow import _measurement_numeric_value
from .import_apply import _id, _now, open_project
from .sulfide_element_ratios import ELEMENT_RATIO_METHODS, elemental_ratio_unit
from .oxide_molar_ratio import measured_oxide_label, molar_basis, molar_cation_ratio, source_oxide_matches
from .import_preview import ImportCommandError
from .plot_fields import (KDE_BANDWIDTH_RANGE, clip_to_plot_rectangle, convex_hull, gaussian_kde_rings,
                          normal_probability_ellipse)
from .plot_symbols import PLOT_SYMBOLS
from .statistics_core import feature_domain, review_feature_domains
from .trace_patterns import PATTERN_ORDERS, normalized_pattern_value, pattern_catalog, pattern_coordinates, pattern_reference


_ACTIVE_MEASUREMENTS = """
    FROM measurement m JOIN analysis a USING (analysis_id)
    JOIN import_batch b ON b.import_batch_id = a.import_batch_id
    JOIN source_file s ON s.source_id = a.source_id
    LEFT JOIN import_batch_retraction r ON r.import_batch_id = b.import_batch_id
    WHERE b.status = 'applied' AND r.import_batch_id IS NULL
      AND (? IS NULL OR a.analysis_id IN (SELECT value FROM json_each(?)))
"""
_AXIS_FIELDS = ("field", "unit", "measurement_set", "method")
_COORDINATE_AXIS_COUNTS = {"binary": 2, "ternary": 3, "histogram": 1}
_HISTOGRAM_BINNING = "sturges_v1"
_AXIS_PROJECTION = "m.canonical_field AS field, m.unit, m.measurement_set, m.method"
_ACTIVE_ANALYSES = """
    FROM analysis a JOIN import_batch b USING (import_batch_id)
    JOIN source_file s ON s.source_id = a.source_id
    LEFT JOIN import_batch_retraction r USING (import_batch_id)
    WHERE b.status = 'applied' AND r.import_batch_id IS NULL
      AND (? IS NULL OR a.analysis_id IN (SELECT value FROM json_each(?)))
"""


def _selection(ids):
    if ids is None:
        return None, None
    if (not isinstance(ids, list) or not ids
            or not all(isinstance(item, str) and str(UUID(item)) == item for item in ids)
            or len(ids) != len(set(ids))):
        raise ValueError("analysis_ids")
    return 1, json.dumps(ids)


def plot_catalog(database_path, analysis_ids=None, *, include_formula=False, include_categories=False):
    if type(include_formula) is not bool:
        raise ValueError('include_formula')
    if type(include_categories) is not bool:
        raise ValueError('include_categories')
    with closing(open_project(database_path)) as connection:
        connection.execute('BEGIN')
        parameters = _selection(analysis_ids)
        rows = connection.execute(
            f"SELECT DISTINCT {_AXIS_PROJECTION} {_ACTIVE_MEASUREMENTS} ORDER BY field, unit, measurement_set, method",
            parameters,
        ).fetchall()
        sources = connection.execute(
            f"SELECT DISTINCT s.source_id, s.display_name AS source_name {_ACTIVE_MEASUREMENTS} ORDER BY source_name, s.source_id",
            parameters,
        ).fetchall()
        result = {"axes": [dict(row) for row in rows], "sources": [dict(row) for row in sources],
                  "patterns": pattern_catalog()}
        if include_formula:
            result['formula_series'] = _plot_formula_series(connection, parameters)
        if include_categories:
            # Explicit stored assignments only; do not classify or substitute
            # predictions for the reported mineral name. One read snapshot.
            result['categories'] = _category_rows(connection, parameters)
        return result


def _category_rows(connection, parameters):
    category_rows = connection.execute(f"""
        WITH active AS (SELECT a.analysis_id {_ACTIVE_ANALYSES})
        SELECT active.analysis_id, s.sample_id, s.sample_name,
               g.id AS generation_id, g.name AS generation_name,
               json_extract(e.reported_mineral_json, '$.value') AS reported_mineral
        FROM active
        LEFT JOIN analysis_import_semantics e USING (analysis_id)
        LEFT JOIN sample s ON s.sample_id = json_extract(e.sample_association_json, '$.sample_id')
        LEFT JOIN analysis_generation ag USING (analysis_id)
        LEFT JOIN generation g ON g.id = ag.generation_id
        ORDER BY active.analysis_id
    """, parameters)
    return [dict(row) for row in category_rows]


def validate_category_style(connection, analysis_ids, style):
    """Bind saved colors to exact metadata, without altering numeric projections."""
    if not isinstance(style, dict) or set(style) != {"mode", "entries", "assignments"}:
        raise ValueError("category_style")
    mode = style["mode"]
    if mode not in ("sample", "generation", "mineral"):
        raise ValueError("category_style_mode")
    if not isinstance(style["entries"], list) or len(style["entries"]) > 4001 or not isinstance(style["assignments"], dict):
        raise ValueError("category_style_entries")
    rows = _category_rows(connection, _selection(analysis_ids))
    assignments = {}
    groups = {}
    for row in rows:
        raw = row[{"sample":"sample_id","generation":"generation_id","mineral":"reported_mineral"}[mode]]
        name = row[{"sample":"sample_name","generation":"generation_name","mineral":"reported_mineral"}[mode]]
        key = str(raw) if raw is not None and str(raw).strip() else None
        assignments[row["analysis_id"]] = key
        entry = groups.setdefault(key, {"label": "Не указано" if key is None else str(name or raw), "count": 0})
        entry["count"] += 1
    names = {}
    for group in groups.values():
        names[group["label"]] = names.get(group["label"], 0) + 1
    for key, group in groups.items():
        if key is not None and names[group["label"]] > 1:
            group["label"] += " · " + key[:8]
    if assignments != style["assignments"]:
        raise ImportCommandError("PLOT_CATEGORY_CHANGED", "Назначения категорий изменились. Обновите окрашивание перед сохранением или публикацией.")
    seen = set()
    for entry in style["entries"]:
        if not isinstance(entry, dict) or set(entry) - {"symbol"} != {"key", "label", "count", "color"}:
            raise ValueError("category_style_entry")
        key = entry["key"]
        if key is not None and not isinstance(key, str):
            raise ValueError("category_style_key")
        if key in seen or key not in groups or type(entry["count"]) is not int or not isinstance(entry["color"], str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", entry["color"]):
            raise ValueError("category_style_entry")
        if "symbol" in entry and (key is None or entry["symbol"] not in PLOT_SYMBOLS):
            raise ValueError("plot_symbol")
        if key is None and entry["color"].lower() != "#8c9590":
            raise ValueError("category_missing_color")
        if groups[key] != {"label": entry["label"], "count": entry["count"]}:
            raise ImportCommandError("PLOT_CATEGORY_CHANGED", "Названия или состав категорий изменились. Обновите окрашивание.")
        seen.add(key)
    if seen != groups.keys():
        raise ValueError("category_style_incomplete")
    return style


def _plot_formula_series(connection, selection):
    series = {}
    rows = connection.execute(f"""
        WITH active AS (SELECT a.analysis_id {_ACTIVE_ANALYSES})
        SELECT r.id, r.created_at, active.analysis_id,
               json_extract(r.definition_json, '$.method_id') AS method_id,
               json_extract(r.definition_json, '$.method_version') AS method_version,
               json_extract(r.definition_json, '$.method_definition_fingerprint') AS method_fingerprint,
               json_extract(r.definition_json, '$.method_definition') AS method_definition,
               json_extract(r.definition_json, '$.result_manifest.apfu') AS apfu,
               json_extract(r.definition_json, '$.result_manifest.element_ratio') AS element_ratio
        FROM calculation_run r JOIN active ON active.analysis_id = json_extract(r.definition_json, '$.analysis_id')
        WHERE json_extract(r.definition_json, '$.method_id') LIKE 'formula.%'
          AND (json_type(r.definition_json, '$.result_manifest.apfu') = 'object'
            OR json_type(r.definition_json, '$.result_manifest.element_ratio') = 'object')
        ORDER BY method_id, method_version, method_fingerprint, r.created_at DESC, r.id
    """, selection)
    for row in rows:
        definition = json.loads(row['method_definition'])
        key = row['method_id'], row['method_version'], row['method_fingerprint']
        ratio = key[0] in ELEMENT_RATIO_METHODS
        field_series = 'element_ratio' if ratio else 'apfu'
        if row[field_series] is None:
            continue
        group = series.setdefault(key, {
            'method_id': key[0], 'method_version': key[1], 'method_definition_fingerprint': key[2],
            'name': definition['name'], 'oxygen_basis': definition.get('oxygen_basis'),
            'cation_basis': definition.get('cation_basis'),
            **({'sulfur_basis': definition['sulfur_basis']} if 'sulfur_basis' in definition else {}),
            **({'phosphorus_basis': 1} if 'phosphorus_basis' in definition else {}),
            **({'formula_axis_unit': elemental_ratio_unit(key[0])} if ratio else {}), 'runs': [],
        })
        group['runs'].append({'run_id': row['id'], 'analysis_id': row['analysis_id'], 'created_at': row['created_at'],
                              'fields': sorted(f'{field_series}.{item}' for item in json.loads(row[field_series]))})
    return list(series.values())


def _axis_key(axis):
    if not isinstance(axis, dict) or set(axis) != set(_AXIS_FIELDS):
        raise ValueError("axes")
    if not all(isinstance(axis[key], str) and axis[key] for key in ("field", "unit")):
        raise ValueError("axes")
    if not all(axis[key] is None or isinstance(axis[key], str) for key in ("measurement_set", "method")):
        raise ValueError("axes")
    return tuple(axis[key] for key in _AXIS_FIELDS)


def _coordinate_axis(axis):
    if isinstance(axis, dict) and 'formula' in axis:
        key = _axis_key({field: value for field, value in axis.items() if field != 'formula'})
        binding = axis['formula']
        ratio = isinstance(binding, dict) and isinstance(binding.get('method_id'), str) and binding['method_id'] in ELEMENT_RATIO_METHODS
        prefix, unit = ('element_ratio.', elemental_ratio_unit(binding['method_id'])) if ratio else ('apfu.', 'APFU')
        if (not key[0].startswith(prefix) or key[0] == prefix or key[1:] != (unit, None, None)
                or not isinstance(binding, dict) or set(binding) != {'version', 'method_id', 'method_version', 'method_definition_fingerprint', 'run_ids'}
                or type(binding['version']) is not int or binding['version'] != 1
                or not isinstance(binding['method_id'], str) or not binding['method_id'].startswith('formula.')
                or not isinstance(binding['method_version'], str) or not binding['method_version']
                or not isinstance(binding['method_definition_fingerprint'], str)
                or not re.fullmatch(r'[0-9a-f]{64}', binding['method_definition_fingerprint'])
                or binding['run_ids'] is None):
            raise ValueError('axis_formula')
        _selection(binding['run_ids'])
        return key, 'formula_ratio' if ratio else 'apfu', (binding['method_id'], binding['method_version'],
                             binding['method_definition_fingerprint'], tuple(sorted(binding['run_ids'])))
    if not isinstance(axis, dict) or 'calculation' not in axis:
        return _axis_key(axis), None, ()
    key = _axis_key({field: value for field, value in axis.items() if field != 'calculation'})
    definition = axis['calculation']
    if not isinstance(definition, dict) or set(definition) != {'operation', 'version', 'operands'}:
        raise ValueError('axis_calculation')
    operation, operands = definition['operation'], definition['operands']
    if (operation not in ('sum', 'ratio', 'mg_number', 'molar_cation_ratio') or type(definition['version']) is not int or definition['version'] != 1
            or not isinstance(operands, list) or not 2 <= len(operands) <= (2 if operation in ('ratio', 'mg_number', 'molar_cation_ratio') else 16)):
        raise ValueError('axis_calculation')
    inputs = tuple(map(_axis_key, operands))
    if operation == 'mg_number':
        # Version 1: CIAAW 2024 abridged Mg 24.305, Fe 55.845, O 15.999.
        # FeOt is total iron expressed as FeO; it is not measured Fe2+.
        expected_label = 'Mg# (FeO)' if inputs[1][0] == 'FeO' else 'Mg# (FeOt, total Fe)'
        if (inputs[0][0] != 'MgO' or inputs[1][0] not in ('FeO', 'FeOt')
                or any(item[1] != 'wt.%' or item[2:] != key[2:] for item in inputs)
                or key[:2] != (expected_label, 'mol.%')):
            raise ImportCommandError('PLOT_CALCULATION_INCOMPATIBLE_OPERANDS',
                                     'Mg# требует MgO и явно указанного FeO или FeOt в wt.% одного аналитического набора.')
        return key, operation, inputs
    if operation == 'molar_cation_ratio':
        label=measured_oxide_label(inputs[0][0])
        if (not label or inputs[1][0]!='SiO2' or key[:2]!=(label,'mol/mol')
                or not key[3] or any(item[1]!='wt.%' or item[2:]!=key[2:] for item in inputs)):
            raise ImportCommandError('PLOT_CALCULATION_INCOMPATIBLE_OPERANDS',
                                     'Al/Si или Mg/Si требуют измеренные оксиды Al₂O₃ либо MgO и SiO₂ в wt.% одного явно указанного аналитического метода и набора.')
        return key,operation,inputs
    domains = {feature_domain(item) for item in operands}
    allowed = {'wt.%'} if domains == {'oxide_wt_percent'} else {'ppm', 'ppb'} if domains == {'trace_concentration'} else set()
    if (not allowed or len({item[0] for item in inputs}) != len(inputs)
            or any(item[2:] != key[2:] for item in inputs)
            or review_feature_domains(operands)['overlapping_iron']
            or (key[1] != 'ratio' if operation == 'ratio' else key[1] not in allowed)):
        raise ImportCommandError('PLOT_CALCULATION_INCOMPATIBLE_OPERANDS',
                                 'Выберите совместимые компоненты одного аналитического набора без двойного учёта железа.')
    return key, operation, inputs


def _plot_keys(kind, axes):
    if not isinstance(kind, str) or not isinstance(axes, list):
        raise ValueError("plot")
    if kind in PATTERN_ORDERS:
        if not 2 <= len(axes) <= len(PATTERN_ORDERS[kind]):
            raise ValueError("plot")
    elif len(axes) != _COORDINATE_AXIS_COUNTS.get(kind):
        raise ValueError("plot")
    definitions = [_coordinate_axis(axis) for axis in axes]
    keys = [definition[0] for definition in definitions]
    calculated = any(operation is not None for _, operation, _ in definitions)
    if any(operation == 'molar_cation_ratio' for _,operation,_ in definitions):
        if kind!='binary' or len({key[2:] for key in keys})!=1 or any(operation not in (None,'molar_cation_ratio') for _,operation,_ in definitions):
            raise ImportCommandError('PLOT_CALCULATION_INCOMPATIBLE_OPERANDS',
                                     'Молярные Al/Si и Mg/Si сравниваются на бинарных осях одного аналитического набора; не смешивайте их с формульными осями.')
    if len(set(keys)) != len(keys):
        raise ValueError("axes")
    if calculated and kind not in {"binary", "ternary"}:
        raise ImportCommandError('PLOT_CALCULATION_UNSUPPORTED', 'Расчётные оси доступны на бинарных и тройных диаграммах.')
    if kind == "ternary" and (len({key[1:] for key in keys}) != 1 or keys[0][1] not in ({"wt.%", "ppm", "ppb", "ratio", "APFU"} if calculated else {"wt.%", "ppm", "ppb"})):
        raise ImportCommandError("PLOT_TERNARY_INCOMPATIBLE_AXES", "Для тройной диаграммы выберите компоненты в одной единице и одном аналитическом наборе.")
    if kind == 'ternary' and calculated:
        if keys[0][1] == 'APFU':
            compatible = all(operation == 'apfu' for _, operation, _ in definitions) and len({binding for _, _, binding in definitions}) == 1
        elif keys[0][1] == 'ratio':
            ratio_inputs = [inputs for _, operation, inputs in definitions if operation == 'ratio']
            combined = [dict(zip(_AXIS_FIELDS, item)) for inputs in ratio_inputs for item in inputs]
            compatible = (len(ratio_inputs) == 3 and len({inputs[1] for inputs in ratio_inputs}) == 1
                          and len({inputs[0][0] for inputs in ratio_inputs}) == 3
                          and not review_feature_domains(combined)['overlapping_iron'])
        else:
            operands = [item for key, _, inputs in definitions for item in (inputs or (key,))]
            features = [dict(zip(_AXIS_FIELDS, item)) for item in operands]
            compatible = (len({item[0] for item in operands}) == len(operands)
                          and len({feature_domain(feature) for feature in features}) == 1
                          and not review_feature_domains(features)['overlapping_iron'])
        if not compatible:
            raise ImportCommandError('PLOT_TERNARY_INCOMPATIBLE_AXES', 'Для тройной диаграммы выберите одну основу APFU, неперекрывающиеся компоненты одного домена или отношения с общим знаменателем.')
    if kind in PATTERN_ORDERS and (len({key[2:] for key in keys}) != 1 or any(key[1] not in {"ppm", "ppb"} for key in keys)):
        raise ImportCommandError("PLOT_PATTERN_INCOMPATIBLE_AXES", "Для спектра выберите концентрации в ppm или ppb из одного аналитического набора и метода.")
    return keys


def _required_axis_keys(axes):
    required = set()
    for axis in axes:
        key, operation, operands = _coordinate_axis(axis)
        if operation not in ('apfu', 'formula_ratio'):
            required.update(operands or (key,))
    return required


def _formula_axis_runs(connection, bindings):
    from .formula_service import _open_formula_run

    runs, results = {}, {}
    for binding in dict.fromkeys(bindings):
        method, version, fingerprint, ids = binding
        by_analysis = {}
        for run_id in ids:
            if run_id not in runs:
                runs[run_id] = _open_formula_run(connection, run_id)
            run = runs[run_id]
            if (run['method_id'], run['method_version'], run['method_definition_fingerprint']) != (method, version, fingerprint):
                raise ImportCommandError('PLOT_FORMULA_METHOD_MISMATCH', 'Выбранный расчёт APFU имеет другое определение метода.')
            analysis_id = run['analysis_id']
            if analysis_id in by_analysis:
                raise ImportCommandError('PLOT_FORMULA_AMBIGUOUS', 'Выберите один сохранённый расчёт APFU для каждого анализа.')
            by_analysis[analysis_id] = run
        results[binding] = by_analysis
    return results


def _formula_axis_value(field, run):
    if run is None:
        return None, {'field': field, 'reason': 'formula_run_missing'}
    evidence = {'field': field, 'reason': None, 'run_id': run['id'], 'method_id': run['method_id'],
                'method_version': run['method_version'], 'method_definition_fingerprint': run['method_definition_fingerprint'],
                'input_fingerprint': run['input_fingerprint'], 'input_measurement_ids': run['input_measurement_ids']}
    evidence['oxygen_basis'] = run['method_definition'].get('oxygen_basis')
    evidence['cation_basis'] = run['method_definition'].get('cation_basis')
    if 'sulfur_basis' in run['method_definition']:
        evidence['sulfur_basis'] = run['method_definition']['sulfur_basis']
    if run['status'] != 'current':
        return None, {**evidence, 'reason': 'formula_run_stale', 'stale_reasons': run['stale_reasons']}
    axis_unit = elemental_ratio_unit(run['method_id'])
    if axis_unit == 'atom/P':
        evidence['phosphorus_basis'] = 1
    derived = next((item for item in run['result_manifest']['derived_values'] if item['field'] == field and item['unit'] == axis_unit), None)
    if derived is None:
        return None, {**evidence, 'reason': 'formula_component_missing'}
    return derived['value'], {**evidence, 'derived_value_id': derived['id']}


def _coordinate_value(record, definition):
    key, operation, inputs = definition
    measurements, values = [], []
    for item in inputs or (key,):
        rows = record[item]
        measurements.extend({field: row[field] for field in ('measurement_id', 'raw_token', 'unit', 'value_status', 'reported_fe_form')}
                            for row in rows)
        if len(rows) != 1:
            return None, 'duplicate_measurements' if rows else 'missing', measurements
        row = rows[0]
        if operation=='molar_cation_ratio':
            header=row['source_header'] if 'source_header' in row.keys() else row['source_column_name'] if 'source_column_name' in row.keys() else None
            measurements[-1].update(field=item[0],source_header=header)
            if not source_oxide_matches(row,item[0]):
                return None,'oxide_basis_mismatch',measurements
        if item[0] in {'FeO', 'Fe2O3', 'FeOt', 'Fe2O3t'} and row['reported_fe_form'] != item[0]:
            return None, 'incompatible_iron_form', measurements
        value = _measurement_numeric_value(row)
        if value is None:
            status = row['value_status']
            return None, status if status and status != 'numeric' else 'unusable_measurement', measurements
        values.append(value)
    if operation is None:
        return values[0], None, measurements
    if any(value < 0 for value in values):
        return None, 'negative_operand', measurements
    if operation == 'ratio' and values[1] == 0:
        return None, 'zero_denominator', measurements
    if operation == 'molar_cation_ratio':
        value,status=molar_cation_ratio(inputs[0][0],values)
        return value,status,measurements
    if operation == 'mg_number':
        if not any(values):
            return None, 'zero_denominator', measurements
        magnitude = max(values)
        mg = (values[0] / magnitude) / 40.304
        fe = (values[1] / magnitude) / 71.844
        return 100 * mg / (mg + fe), None, measurements
    try:
        if operation == 'ratio':
            value = values[0] / values[1]
            if inputs[0][1] != inputs[1][1]:
                value *= 1000 if inputs[0][1] == 'ppm' else .001
        else:
            value = fsum(number * (1 if item[1] == key[1] else 1000 if key[1] == 'ppb' else .001)
                         for item, number in zip(inputs, values))
    except (OverflowError, ValueError):
        return None, 'calculation_out_of_range', measurements
    return (value, None, measurements) if isfinite(value) else (None, 'calculation_out_of_range', measurements)


def _linear_coordinates(values):
    if not values:
        return [], []
    low, high = min(values), max(values)
    if low == high:
        return [0.5] * len(values), [{"at": 0.5, "label": f"{low:.6g}"}]
    magnitude = max(abs(low), abs(high))
    minimum, maximum = low / magnitude, high / magnitude
    span = maximum - minimum
    if span == 0:
        return [(value - low) / (high - low) for value in values], [
            {"at": 0, "label": repr(low)}, {"at": 1, "label": repr(high)},
        ]
    return [(value / magnitude - minimum) / span for value in values], [
        {"at": 0, "label": f"{low:.6g}"},
        {"at": 0.5, "label": f"{low / 2 + high / 2:.6g}"},
        {"at": 1, "label": f"{high:.6g}"},
    ]


def _binary_coordinates(points):
    coordinates = []
    ticks = []
    for axis_index in range(2):
        positions, axis_ticks = _linear_coordinates([point["values"][axis_index] for point in points])
        coordinates.append(positions)
        ticks.append(axis_ticks)
    for point, u, v in zip(points, *coordinates):
        point.update(u=u, v=v)
    return ticks


def _ternary_coordinates(values):
    magnitude = max(values)
    if magnitude <= 0 or min(values) < 0:
        return None
    shares = [value / magnitude for value in values]
    total = sum(shares)
    return {"u": (shares[1] + shares[2] / 2) / total, "v": shares[2] / total}


def _point_plot_bindings(bindings, axis_count):
    if not isinstance(bindings, list) or not all(
        isinstance(binding, dict) and set(binding) == {"analytical_point_id", "axis_analysis_ids"}
        and isinstance(binding["axis_analysis_ids"], list) and len(binding["axis_analysis_ids"]) == axis_count
        for binding in bindings
    ):
        raise ValueError("point_plot_bindings")
    point_ids = [binding["analytical_point_id"] for binding in bindings]
    _selection(point_ids)
    axis_sources = [analysis_id for binding in bindings for analysis_id in binding["axis_analysis_ids"]
                    if analysis_id is not None]
    if any(not isinstance(analysis_id, str) for analysis_id in axis_sources):
        raise ValueError("point_plot_axis_analysis_ids")
    _selection(list(dict.fromkeys(axis_sources)) or None)
    return point_ids, list(dict.fromkeys(axis_sources))


def query_analytical_point_plot(database_path, kind, axes, bindings,
                                hidden_analysis_ids=None, hidden_source_ids=None, *, transaction=None):
    """Project explicit axis sources without treating an Analytical Point as an Analysis."""
    if kind not in ("binary", "ternary"):
        raise ValueError("point_plot_kind")
    _plot_keys(kind, axes)
    point_ids, axis_sources = _point_plot_bindings(bindings, len(axes))
    _selection(hidden_analysis_ids or None)
    _selection(hidden_source_ids or None)
    definitions = [_coordinate_axis(axis) for axis in axes]
    required = _required_axis_keys(axes)
    formula_bindings = [binding for _, operation, binding in definitions if operation in ("apfu", "formula_ratio")]
    members = defaultdict(dict)
    observed = defaultdict(lambda: defaultdict(list))
    with (closing(open_project(database_path)) if transaction is None else nullcontext(transaction)) as connection:
        if transaction is None:
            connection.execute("BEGIN")
        points = connection.execute("""
            SELECT p.analytical_point_id, p.point_name, s.sample_name
            FROM analytical_point p JOIN sample s USING (sample_id)
            WHERE p.analytical_point_id IN (SELECT value FROM json_each(?))
        """, (json.dumps(point_ids),))
        metadata = {row["analytical_point_id"]: dict(row) for row in points}
        for row in connection.execute("""
            SELECT l.analytical_point_id, l.analysis_id, a.source_id,
                   b.status = 'applied' AND r.import_batch_id IS NULL AS active
            FROM analytical_point_analysis l JOIN analysis a USING (analysis_id)
            JOIN import_batch b USING (import_batch_id)
            LEFT JOIN import_batch_retraction r USING (import_batch_id)
            WHERE l.analytical_point_id IN (SELECT value FROM json_each(?))
            ORDER BY l.analysis_id
        """, (json.dumps(point_ids),)):
            members[row["analytical_point_id"]][row["analysis_id"]] = row
        for row in connection.execute(f"""
            SELECT {_AXIS_PROJECTION}, a.analysis_id, m.raw_token, m.qualifier, m.value_status,
                   m.measurement_id, m.detection_limit, m.reported_fe_form, m.source_column_name
            {_ACTIVE_MEASUREMENTS} AND m.canonical_field IN (SELECT value FROM json_each(?))
            ORDER BY a.analysis_id, m.rowid
        """, (1, json.dumps(axis_sources), json.dumps(sorted({key[0] for key in required})))):
            key = tuple(row[field] for field in _AXIS_FIELDS)
            if key in required:
                observed[row["analysis_id"]][key].append(row)
        formula_runs = _formula_axis_runs(connection, formula_bindings) if formula_bindings else {}

    points, exclusions = [], []
    hidden_analyses, hidden_sources = set(hidden_analysis_ids or []), set(hidden_source_ids or [])
    for binding in bindings:
        point_id = binding["analytical_point_id"]
        linked = members[point_id]
        if (any(operation=="molar_cation_ratio" for _,operation,_ in definitions)
                and len(set(binding["axis_analysis_ids"]))>1):
            exclusions.append({"analytical_point_id":point_id,"reason":"analytical_context_mismatch","axes":[]})
            continue
        if point_id not in metadata:
            exclusions.append({"analytical_point_id": point_id, "reason": "point_unavailable", "axes": []})
            continue
        values, evidence = [], []
        for analysis_id, definition in zip(binding["axis_analysis_ids"], definitions):
            key, operation, calculation = definition
            member = linked.get(analysis_id)
            value, measurements = None, []
            if analysis_id is None:
                reason = "unassigned_axis"
            elif member is None or not member["active"]:
                reason = "source_unavailable"
            elif analysis_id in hidden_analyses or member["source_id"] in hidden_sources:
                reason = "hidden_input"
            elif operation in ("apfu", "formula_ratio"):
                value, provenance = _formula_axis_value(key[0], formula_runs[calculation].get(analysis_id))
                values.append(value)
                evidence.append({**provenance, "analysis_id": analysis_id})
                continue
            else:
                value, reason, measurements = _coordinate_value(observed[analysis_id], definition)
            values.append(value)
            evidence.append({"field": key[0], "analysis_id": analysis_id, "reason": reason, "measurements": measurements,
                             **({"molar_cation_ratio_basis":molar_basis(calculation[0][0])} if operation=="molar_cation_ratio" else {})})
        reason = next((item["reason"] for item in evidence if item["reason"] is not None), None)
        coordinates = {}
        if reason is None and kind == "ternary":
            coordinates = _ternary_coordinates(values)
            if coordinates is None:
                reason = "negative_component" if min(values) < 0 else "zero_component_sum"
        if reason:
            exclusions.append({"analytical_point_id": point_id, "reason": reason, "axes": evidence})
            continue
        points.append({**metadata[point_id], **coordinates, "values": values, "axis_inputs": evidence,
                       "analysis_ids": [analysis_id for analysis_id, row in linked.items() if row["active"]]})
    result = {"input_kind": "analytical_point", "kind": kind, "axes": axes, "bindings": bindings,
              "input_count": len(bindings), "points": points, "exclusions": exclusions,
              "point_inputs": [metadata[point_id] for point_id in point_ids if point_id in metadata],
              "ticks": _binary_coordinates(points) if kind == "binary" else []}
    result["projection_sha256"] = sha256(json.dumps(result, ensure_ascii=False, sort_keys=True,
                                                     allow_nan=False).encode()).hexdigest()
    return result


def _histogram(points):
    if not points:
        return [], [[], []]
    values = [point["values"][0] for point in points]
    low, high = min(values), max(values)
    intervals = (len(values) - 1).bit_length() + 1
    edges = [low]
    if low < high:
        for index in range(1, intervals):
            fraction = index / intervals
            edge = low * (1 - fraction) + high * fraction
            if edges[-1] < edge < high:
                edges.append(edge)
    edges.append(high)
    positions, x_ticks = _linear_coordinates(edges)
    if low == high:
        positions = [0, 1]
    bins = [defaultdict(list) for _ in range(len(edges) - 1)]
    for point, value in zip(points, values):
        index = min(bisect_right(edges, value) - 1, len(bins) - 1)
        bins[index][point["source_id"]].append(point["analysis_id"])
    counts = [sum(map(len, bin_sources.values())) for bin_sources in bins]
    maximum = max(counts)
    bars = []
    for index, (bin_sources, count) in enumerate(zip(bins, counts)):
        series, base = [], 0
        for source_id, ids in sorted(bin_sources.items()):
            series.append({"source_id": source_id, "analysis_ids": ids, "base": base / maximum,
                           "height": len(ids) / maximum})
            base += len(ids)
        bars.append({"lower": edges[index], "upper": edges[index + 1], "left": positions[index],
                     "right": positions[index + 1], "count": count, "series": series})
    y_ticks = [{"at": count / maximum, "label": str(count)} for count in sorted({0, maximum // 2, maximum})]
    return bars, [x_ticks, y_ticks]


def _alternate_concentration_key(key):
    element, unit, measurement_set, method = key
    return element, "ppb" if unit == "ppm" else "ppm", measurement_set, method


def _pattern_vertices(record, keys, concentrations):
    vertices = []
    for index, key in enumerate(keys):
        element, unit, _, _ = key
        rows = record[key] + record[_alternate_concentration_key(key)]
        value = _measurement_numeric_value(rows[0]) if len(rows) == 1 else None
        ratio = normalized_pattern_value(value, rows[0]["unit"] if rows else unit, concentrations[element])
        status = "missing"
        if len(rows) > 1:
            status = "duplicate_measurements"
        elif rows:
            if value is None:
                status = rows[0]["value_status"] or "unusable_measurement"
                if status == "numeric":
                    status = "unusable_measurement"
            elif ratio is None:
                status = "nonpositive" if value <= 0 else "ratio_out_of_range"
            else:
                status = "numeric"
        measurements = [{field: row[field] for field in ("measurement_id", "unit", "raw_token", "qualifier", "detection_limit")}
                        for row in rows]
        vertices.append({"element": element, "u": index / (len(keys) - 1), "v": None, "ratio": ratio,
                         "status": status, "measurements": measurements})
    return vertices


def query_plot_data(database_path, kind, axes, analysis_ids=None, hidden_analysis_ids=None, hidden_source_ids=None,
                    layers=None, *, normalization=None, profile_connection=None, read_only=False, require_reported_fe=False, project_connection=None):
    profile = profile_connection is not None
    keys = [_coordinate_axis(axes[0])[0]] if profile else _plot_keys(kind, axes)
    calculated = profile or any('calculation' in axis or 'formula' in axis for axis in axes)
    definitions = [_coordinate_axis(axis) for axis in axes] if calculated else []
    if profile and any(operation=="molar_cation_ratio" for _,operation,_ in definitions):
        raise ImportCommandError("PLOT_CALCULATION_UNSUPPORTED","Al/Si и Mg/Si доступны на бинарных диаграммах.")
    formula_bindings = [binding for _, operation, binding in definitions if operation in ('apfu', 'formula_ratio')]
    reference = pattern_reference(kind, [key[0] for key in keys], normalization) if kind in PATTERN_ORDERS else None
    layers = _validated_layers(layers)
    parameter, selection = _selection(analysis_ids)
    if any(value is not None and not isinstance(value, list) for value in (hidden_analysis_ids, hidden_source_ids)):
        raise ValueError("plot_visibility")
    _selection(hidden_analysis_ids or None)
    _selection(hidden_source_ids or None)
    hidden_analyses = set(hidden_analysis_ids or [])
    hidden_sources = set(hidden_source_ids or [])
    key_set = _required_axis_keys(axes) if calculated else set(keys)
    if reference is not None:
        key_set.update(map(_alternate_concentration_key, keys))
    fields = json.dumps(sorted({key[0] for key in key_set}))
    if profile:
        context = nullcontext(profile_connection)
    elif project_connection is not None:
        context = nullcontext(project_connection)
    elif read_only:
        connection = sqlite3.connect(Path(database_path).resolve().as_uri() + "?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        context = closing(connection)
    else:
        context = closing(open_project(database_path))
    with context as connection:
        if not profile and project_connection is None:
            connection.execute("BEGIN")
        active_analyses = connection.execute(
            f"SELECT a.analysis_id, a.source_id, a.identity_json, s.display_name AS source_name {_ACTIVE_ANALYSES}", (parameter, selection),
        ).fetchall()
        visible = {row["analysis_id"] for row in active_analyses
                   if row["analysis_id"] not in hidden_analyses and row["source_id"] not in hidden_sources}
        rows = connection.execute(f"""
            SELECT {_AXIS_PROJECTION}, a.analysis_id, a.identity_json, s.source_id, s.display_name AS source_name,
                   m.raw_token, m.qualifier, m.value_status, m.measurement_id, m.detection_limit, m.reported_fe_form, m.source_column_name
            {_ACTIVE_MEASUREMENTS} AND m.canonical_field IN (SELECT value FROM json_each(?))
            ORDER BY a.analysis_id, m.rowid
        """, (parameter, selection, fields))
        metadata = {row['analysis_id']: row for row in active_analyses if row['analysis_id'] in visible} if formula_bindings else {}
        observed = {analysis_id: defaultdict(list) for analysis_id in sorted(metadata)}
        for row in rows:
            key = tuple(row[field] for field in _AXIS_FIELDS)
            if key not in key_set:
                continue
            analysis_id = row["analysis_id"]
            if analysis_id not in visible:
                continue
            value = row if reference is not None or calculated else _measurement_numeric_value(row)
            if (require_reported_fe and not calculated and reference is None and value is not None
                    and key[0] in {"FeO", "Fe2O3", "FeOt", "Fe2O3t"}
                    and row["reported_fe_form"] != key[0]):
                raise ImportCommandError("REFERENCE_IRON_FORM_UNCONFIRMED",
                                         "Сопоставление требует явно указанной формы железа в измерениях проекта.")
            observed.setdefault(analysis_id, defaultdict(list))[key].append(value)
            metadata[analysis_id] = row
        formula_runs = _formula_axis_runs(connection, formula_bindings) if formula_bindings else {}

    points = []
    pattern_exclusions = []
    coordinate_exclusions = []
    for analysis_id, record in observed.items():
        row = metadata[analysis_id]
        identity = " · ".join(token for token in json.loads(row["identity_json"]) if token)
        point = {"analysis_id": analysis_id, "label": identity, "source_id": row["source_id"],
                 "source_name": row["source_name"]}
        if reference is not None:
            vertices = _pattern_vertices(record, keys, reference["concentrations"])
            if any(vertex["ratio"] is not None for vertex in vertices):
                points.append({**point, "vertices": vertices})
            else:
                pattern_exclusions.append({"analysis_id": analysis_id, "reason": "no_positive_ratio", "vertices": vertices})
            continue
        if calculated:
            values, evidence = [], []
            for definition in definitions:
                key, operation, binding = definition
                if operation in ('apfu', 'formula_ratio'):
                    value, provenance = _formula_axis_value(key[0], formula_runs[binding].get(analysis_id))
                else:
                    value, status, measurements = _coordinate_value(record, definition)
                    provenance = {'field': key[0], 'reason': status, 'measurements': measurements,
                                  **({'molar_cation_ratio_basis':molar_basis(binding[0][0])} if operation=='molar_cation_ratio' else {})}
                values.append(value)
                evidence.append(provenance)
            failure = next((item['reason'] for item in evidence if item['reason'] is not None), None)
            if failure:
                coordinate_exclusions.append({'analysis_id': analysis_id, 'reason': failure, 'axes': evidence})
                continue
            point['axis_inputs'] = evidence
        else:
            values = [record[key][0] if len(record[key]) == 1 else None for key in keys]
        if any(value is None or not isfinite(value) for value in values):
            continue
        point["values"] = values
        if kind == "ternary":
            coordinates = _ternary_coordinates(values)
            if coordinates is None:
                if calculated:
                    coordinate_exclusions.append({'analysis_id': analysis_id, 'axes': evidence,
                        'reason': 'negative_component' if min(values) < 0 else 'zero_component_sum'})
                continue
            point.update(coordinates)
        points.append(point)

    ticks = []
    if kind == "binary":
        ticks = _binary_coordinates(points)
    if kind == "histogram":
        histogram_bins, ticks = _histogram(points)
    if reference is not None:
        ticks = [[{"at": index / (len(keys) - 1), "label": key[0]} for index, key in enumerate(keys)],
                 pattern_coordinates(points)]
        pattern_exclusions.extend({"analysis_id": analysis_id, "reason": "no_matching_axes", "vertices": []}
                                  for analysis_id in sorted(visible - observed.keys()))
    by_id = {point["analysis_id"]: point for point in points}
    fields = []
    for layer in layers:
        field = layer["field"]
        if field is None or not field["visible"]:
            continue
        if kind not in ("binary", "ternary"):
            fields.append({"layer_id": layer["id"], "analysis_ids": [], "vertices": [],
                           "message": "Поля доступны для бинарных и тройных диаграмм."})
            continue
        included = [by_id[analysis_id] for analysis_id in layer["analysis_ids"] if analysis_id in by_id]
        coordinates = [(point["u"], point["v"]) for point in included]
        message = None
        if field["method"] == "convex_hull":
            vertices = convex_hull(coordinates)
        elif field["method"] == "gaussian_kde_v1":
            rings = []
            if kind != "binary":
                message = "KDE v1 поддерживается на бинарной диаграмме."
            elif len(coordinates) < 3:
                message = "Для KDE нужны как минимум три действительных анализа."
            else:
                rings = gaussian_kde_rings(
                    coordinates, field["bandwidth_x"], field["bandwidth_y"], field["level"],
                )
                if len(coordinates) < 10:
                    message = "Малая выборка для KDE. Интерпретируйте контур с осторожностью."
            fields.append({"layer_id": layer["id"], "analysis_ids": [point["analysis_id"] for point in included],
                           "vertices": [], "rings": rings, "message": message})
            continue
        elif kind == "binary":
            vertices = clip_to_plot_rectangle(normal_probability_ellipse(coordinates, field["probability"]))
        else:
            vertices = []
            message = "Эллипс вероятности поддерживается на бинарной диаграмме."
        if not vertices and message is None:
            message = "Для поля нужны как минимум три неколлинеарные точки."
        fields.append({"layer_id": layer["id"], "analysis_ids": [point["analysis_id"] for point in included],
                       "vertices": vertices, "message": message})
    result = {"kind": kind, "axes": axes, "points": points, "ticks": ticks, "fields": fields,
              "input_analysis_ids": sorted(row["analysis_id"] for row in active_analyses),
              "input_count": len(active_analyses), "hidden_count": len(active_analyses) - len(visible),
              "excluded_count": len(visible) - len(points)}
    if reference is not None:
        result.update(normalization=reference, exclusions=pattern_exclusions)
    if calculated:
        coordinate_exclusions.extend({'analysis_id': analysis_id, 'reason': 'no_matching_axes', 'axes': []}
                                     for analysis_id in sorted(visible - observed.keys()))
        result['exclusions'] = sorted(coordinate_exclusions, key=lambda item: item['analysis_id'])
    if kind == "histogram":
        result.update(binning=_HISTOGRAM_BINNING, bins=histogram_bins)
    result["projection_sha256"] = sha256(json.dumps(result, ensure_ascii=False, sort_keys=True,
                                                     allow_nan=False).encode()).hexdigest()
    return result


def _validate_profile_request(media_id, points, axis, reference_px, reference_um):
    _selection([media_id])
    if not isinstance(points, list) or not 2 <= len(points) <= 100:
        raise ValueError("profile_points")
    if any(not isinstance(point, dict) or set(point) != {"spatial_annotation_id", "analysis_id"}
           for point in points):
        raise ValueError("profile_point")
    _selection([point["spatial_annotation_id"] for point in points])
    analysis_ids = [point["analysis_id"] for point in points]
    _selection(analysis_ids)
    _coordinate_axis(axis)
    if any(type(value) not in (int, float) or not 0 < value <= 1e12
           for value in (reference_px, reference_um)):
        raise ImportCommandError("PROFILE_CALIBRATION", "Введите положительную длину в пикселях и микрометрах.")
    scale = reference_um / reference_px
    if not isfinite(scale) or scale <= 0:
        raise ValueError("profile_calibration")
    return analysis_ids, scale


def _validate_profile_calibration(connection, media_id, reference_px, calibration_points):
    if calibration_points is None:
        return
    error = ImportCommandError("PROFILE_CALIBRATION", "Концы линейки должны находиться на исходном фото и соответствовать длине в пикселях.")
    if not isinstance(calibration_points, list) or len(calibration_points) != 2:
        raise error
    size = connection.execute(
        "SELECT width_px, height_px FROM media_asset WHERE media_asset_id = ?", (media_id,)
    ).fetchone()
    if size is None:
        raise error
    for point in calibration_points:
        if not isinstance(point, dict) or set(point) != {"x_px", "y_px"} or any(
            type(point[axis]) not in (int, float) or not 0 <= point[axis] < limit
            for axis, limit in zip(("x_px", "y_px"), size)
        ):
            raise error
    start, end = calibration_points
    length = hypot(end["x_px"] - start["x_px"], end["y_px"] - start["y_px"])
    if length == 0 or not isclose(length, reference_px, rel_tol=1e-9):
        raise error


def query_zoning_profile(database_path, media_id, points, axis, reference_px, reference_um, *, transaction=None,
                         calibration_points=None):
    analysis_ids, scale = _validate_profile_request(media_id, points, axis, reference_px, reference_um)
    ordered = []
    with (closing(open_project(database_path)) if transaction is None else nullcontext(transaction)) as connection:
        if transaction is None:
            connection.execute("BEGIN")
        _validate_profile_calibration(connection, media_id, reference_px, calibration_points)
        for point in points:
            location = connection.execute("""
                SELECT a.x_px, a.y_px
                FROM spatial_annotation a
                JOIN media_asset m USING (media_asset_id)
                JOIN analytical_point_annotation pa USING (spatial_annotation_id)
                JOIN analytical_point p USING (analytical_point_id)
                JOIN analytical_point_analysis l USING (analytical_point_id)
                WHERE a.media_asset_id = ? AND a.spatial_annotation_id = ?
                  AND l.analysis_id = ? AND l.link_type = 'same_point'
                  AND a.geometry_kind = 'point' AND pa.cross_sample_exception = 0
                  AND p.sample_id = m.sample_id
            """, (media_id, point["spatial_annotation_id"], point["analysis_id"])).fetchone()
            if location is None:
                raise ImportCommandError("PROFILE_POINT_UNAVAILABLE", "Сохранённая точная связь точки с анализом недоступна.")
            ordered.append({**point, **dict(location)})
        projection = query_plot_data(database_path, "profile", [axis], analysis_ids, profile_connection=connection)
    if set(projection["input_analysis_ids"]) != set(analysis_ids):
        raise ImportCommandError("PROFILE_POINT_UNAVAILABLE", "Один из анализов больше недоступен.")
    values = {row["analysis_id"]: row for row in projection["points"]}
    exclusions = {row["analysis_id"]: row for row in projection["exclusions"]}
    distance = 0.0
    previous = ordered[0]
    for point in ordered:
        distance += hypot(point["x_px"] - previous["x_px"], point["y_px"] - previous["y_px"]) * scale
        if not isfinite(distance):
            raise ValueError("profile_calibration")
        previous = point
        analysis_id = point["analysis_id"]
        value = values.get(analysis_id)
        excluded = exclusions.get(analysis_id)
        point.update(distance_um=distance, value=value["values"][0] if value else None,
                     reason=excluded["reason"] if excluded else "unusable_measurement" if not value else None,
                     evidence=value["axis_inputs"] if value else excluded["axes"] if excluded else [])
    result = {"method": "ordered_euclidean_v1", "media_asset_id": media_id, "axis": axis,
              "reference_px": reference_px, "reference_um": reference_um, "points": ordered}
    if calibration_points is not None:
        result["calibration_points"] = calibration_points
    return result


def _write_visibility_entry(connection, analysis_ids, hidden, session_id, *, reverses_operation_id=None,
                            actor="Локальный пользователь"):
    action = "hide_plot_points" if hidden else "restore_plot_points"
    inverse = "restore_plot_points" if hidden else "hide_plot_points"
    parameters = {"analysis_ids": analysis_ids, "hidden": hidden}
    if session_id is not None:
        parameters["session_id"] = session_id
    if reverses_operation_id is not None:
        parameters["reverses_operation_id"] = reverses_operation_id
    reversible = reverses_operation_id is None
    entry = {
        "id": _id(), "project_id": connection.execute("SELECT project_id FROM project_identity WHERE singleton = 1").fetchone()[0],
        "action": action, "category": "view_only",
        "scope": [{"entity_type": "analysis", "entity_id": analysis_id, "expected_revision": None, "result_revision": None}
                  for analysis_id in analysis_ids],
        "parameters": parameters, "reversible": reversible,
        "inverse_action": {"action": inverse, "parameters": {"analysis_ids": analysis_ids}} if reversible else None,
        "state": "applied", "actor": actor, "created_at": _now(),
    }
    connection.execute("INSERT INTO operation_journal (id, entry_json) VALUES (?, ?)",
                       (entry["id"], json.dumps(entry, ensure_ascii=False)))
    return entry


def record_plot_visibility(database_path, analysis_ids, hidden, *, session_id=None):
    if analysis_ids is None:
        raise ValueError("analysis_ids")
    if session_id is not None and (not isinstance(session_id, str) or str(UUID(session_id)) != session_id):
        raise ValueError("session_id")
    _, encoded = _selection(analysis_ids)
    with closing(open_project(database_path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        known = connection.execute("""
            SELECT COUNT(*) FROM analysis WHERE analysis_id IN (SELECT value FROM json_each(?))
        """, (encoded,)).fetchone()[0]
        if known != len(analysis_ids):
            raise ImportCommandError("PLOT_ANALYSIS_UNAVAILABLE", "Часть анализов недоступна. Видимость не изменена.")
        return _write_visibility_entry(connection, analysis_ids, hidden, session_id)


def undo_plot_visibility(database_path, operation_id, session_id, hidden_analysis_ids, *, actor="Локальный пользователь"):
    if not isinstance(session_id, str) or str(UUID(session_id)) != session_id:
        raise ValueError("session_id")
    if not isinstance(hidden_analysis_ids, list):
        raise ValueError("hidden_analysis_ids")
    if not isinstance(actor, str) or not 1 <= len(actor.strip()) <= 120:
        raise ValueError("actor")
    _selection(hidden_analysis_ids or None)
    with closing(open_project(database_path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        stored = connection.execute("SELECT rowid, entry_json FROM operation_journal WHERE id = ?", (operation_id,)).fetchone()
        entry = json.loads(stored["entry_json"]) if stored else {}
        parameters = entry.get("parameters", {})
        if (entry.get("action") not in {"hide_plot_points", "restore_plot_points"}
                or entry.get("state") != "applied" or not entry.get("reversible")
                or parameters.get("session_id") != session_id):
            raise ImportCommandError("PLOT_VISIBILITY_UNDO_UNAVAILABLE", "Эта операция недоступна для отмены в текущем виде.")
        ids = parameters["analysis_ids"]
        hidden = parameters["hidden"]
        later = connection.execute("""
            SELECT DISTINCT affected.value
            FROM operation_journal j, json_each(j.entry_json, '$.parameters.analysis_ids') affected
            WHERE j.rowid > ? AND json_extract(j.entry_json, '$.state') = 'applied'
              AND json_extract(j.entry_json, '$.category') = 'view_only'
              AND json_extract(j.entry_json, '$.reversible') = 1
              AND json_extract(j.entry_json, '$.parameters.session_id') = ?
              AND affected.value IN (SELECT value FROM json_each(?))
        """, (stored["rowid"], session_id, json.dumps(ids))).fetchall()
        current = set(hidden_analysis_ids)
        conflicts = {row[0] for row in later} | {item for item in ids if (item in current) != hidden}
        if conflicts:
            raise ImportCommandError("PLOT_VISIBILITY_UNDO_CONFLICT", "Видимость части точек изменилась после этой операции.",
                                     {"analysis_ids": [item for item in ids if item in conflicts]})
        entry["state"] = "undone"
        connection.execute("UPDATE operation_journal SET entry_json = ? WHERE id = ?",
                           (json.dumps(entry, ensure_ascii=False), operation_id))
        return _write_visibility_entry(connection, ids, not hidden, session_id, reverses_operation_id=operation_id,
                                       actor=actor.strip())


def _layout_input(connection, analysis_ids):
    parameters = _selection(analysis_ids)
    rows = connection.execute(f"SELECT a.analysis_id, a.source_id {_ACTIVE_ANALYSES} ORDER BY a.analysis_id", parameters).fetchall()
    if not rows or (analysis_ids is not None and len(rows) != len(analysis_ids)):
        raise ImportCommandError("PLOT_LAYOUT_INPUT_UNAVAILABLE", "Часть входных анализов недоступна. Раскладку нельзя открыть или сохранить с изменённым составом.")
    axes = connection.execute(f"SELECT DISTINCT {_AXIS_PROJECTION} {_ACTIVE_MEASUREMENTS}", parameters)
    return rows, {tuple(row) for row in axes}


def _validate_field_style(style):
    if (not isinstance(style, dict) or set(style) != {"mode", "color", "fill_opacity", "stroke_width"}
            or style["mode"] not in ("outline", "fill", "both")
            or not isinstance(style["color"], str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", style["color"])
            or type(style["fill_opacity"]) not in (int, float) or not 0.05 <= style["fill_opacity"] <= 1
            or type(style["stroke_width"]) not in (int, float) or not 0.5 <= style["stroke_width"] <= 4):
        raise ValueError("plot_field_style")


def _validated_layers(layers):
    if layers is None:
        return []
    if not isinstance(layers, list) or len(layers) > 32:
        raise ValueError("layers")
    ids = []
    for layer in layers:
        if not isinstance(layer, dict) or set(layer) != {"id", "name", "analysis_ids", "show_points", "opacity", "field"}:
            raise ValueError("layers")
        ids.append(layer["id"])
        _selection(layer["analysis_ids"])
        if (not isinstance(layer["name"], str) or not 1 <= len(layer["name"].strip()) <= 120
                or layer["analysis_ids"] is None or type(layer["show_points"]) is not bool
                or type(layer["opacity"]) not in (float, int) or not 0 <= layer["opacity"] <= 1):
            raise ValueError("layers")
        field = layer["field"]
        if field is None:
            continue
        if not isinstance(field, dict) or type(field.get("visible")) is not bool:
            raise ValueError("field")
        required = {"method", "visible", "probability"}
        kde_parameters = {"bandwidth_x", "bandwidth_y", "level"}
        if field.get("method") == "gaussian_kde_v1":
            required |= kde_parameters
        if set(field) - {"style"} != required:
            raise ValueError("field")
        if "style" in field:
            _validate_field_style(field["style"])
        if field["method"] == "gaussian_kde_v1":
            low, high = KDE_BANDWIDTH_RANGE
            if (field["probability"] is not None
                    or any(type(field[key]) not in (int, float) or not low <= field[key] <= high
                           for key in ("bandwidth_x", "bandwidth_y"))
                    or type(field["level"]) not in (int, float) or not 0 < field["level"] < 1):
                raise ValueError("field")
            continue
        if field["method"] == "convex_hull" and field["probability"] is None:
            continue
        if (field["method"] != "normal_probability_ellipse" or type(field["probability"]) not in (int, float)
                or not 0 < field["probability"] < 1):
            raise ValueError("field")
    _selection(ids or None)
    return layers


def validate_point_style(panel):
    if "point_style" not in panel:
        return
    style = panel["point_style"]
    if (panel["kind"] == "histogram" or not isinstance(style, dict)
            or set(style) - {"symbol"} != {"opacity", "size_scale"}
            or ("symbol" in style and style["symbol"] not in PLOT_SYMBOLS)
            or type(style["opacity"]) not in (int, float)
            or type(style["size_scale"]) not in (int, float)
            or not 0.05 <= style["opacity"] <= 1
            or not 0.5 <= style["size_scale"] <= 2):
        raise ValueError("plot_point_style")


def plot_schema_version(panels, layers, category_style):
    if any("reference_layer" in panel for panel in panels):
        return 10
    if any("point_bindings" in panel for panel in panels):
        return 9
    if any((layer["field"] or {}).get("method") == "gaussian_kde_v1" for layer in layers):
        return 6
    if (any("symbol" in panel.get("point_style", {}) for panel in panels)
            or any("symbol" in entry for entry in (category_style or {}).get("entries", []))):
        return 5
    if any("style" in (layer["field"] or {}) for layer in layers):
        return 4
    if any("point_style" in panel for panel in panels):
        return 3
    return 2 if category_style is not None else 1


def save_plot_specification(database_path, name, analysis_ids, panels, colors, hidden_analyses, hidden_sources, layers=None, *, transaction=None, category_style=None, photo_view=None):
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
        raise ImportCommandError("PLOT_LAYOUT_NAME_INVALID", "Введите название раскладки до 120 символов.")
    if not isinstance(panels, list) or not 1 <= len(panels) <= 32:
        raise ValueError("panels")
    layers = _validated_layers(layers)
    if not isinstance(colors, dict) or any(not isinstance(color, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", color)
                                           for color in colors.values()):
        raise ValueError("colors")
    for mask in (hidden_analyses, hidden_sources):
        if not isinstance(mask, list):
            raise ValueError("visibility")
        _selection(mask or None)
    panel_ids = []
    panel_keys = set()
    saved_panels = []
    for panel in panels:
        if not isinstance(panel, dict) or set(panel) - {"normalization", "binning", "point_style", "point_bindings", "reference_layer"} != {"id", "kind", "axes"}:
            raise ValueError("panels")
        validate_point_style(panel)
        panel_ids.append(panel["id"])
        kind = panel["kind"]
        keys = _plot_keys(kind, panel["axes"])
        if "point_bindings" in panel:
            if kind not in ("binary", "ternary"):
                raise ValueError("point_plot_kind")
            _point_plot_bindings(panel["point_bindings"], len(panel["axes"]))
        panel_keys.update(_required_axis_keys(panel["axes"]))
        normalization = "sum_of_three_components" if kind == "ternary" else None
        if kind in PATTERN_ORDERS:
            normalization = pattern_reference(kind, [key[0] for key in keys], panel.get("normalization"))["id"]
        if "binning" in panel and (kind != "histogram" or panel["binning"] != _HISTOGRAM_BINNING):
            raise ImportCommandError("PLOT_HISTOGRAM_BINNING_UNSUPPORTED", "Версия интервалов гистограммы не поддерживается.")
        saved_panels.append({
            **panel, "title": " / ".join(axis["field"] for axis in panel["axes"]),
            "axes": [{**axis, "scale": "linear", "manual_range": None} for axis in panel["axes"]],
            "normalization": normalization,
        })
        if kind == "histogram":
            saved_panels[-1]["binning"] = _HISTOGRAM_BINNING
    _selection(panel_ids)
    with (closing(open_project(database_path)) if transaction is None else nullcontext(transaction)) as connection:
        with (connection if transaction is None else nullcontext()):
            if transaction is None:
                connection.execute("BEGIN IMMEDIATE")
            return _insert_plot_specification(connection, name, analysis_ids, saved_panels, panel_keys, colors,
                                              hidden_analyses, hidden_sources, layers, category_style, photo_view)


def _insert_plot_specification(connection, name, analysis_ids, saved_panels, panel_keys, colors, hidden_analyses, hidden_sources, layers, category_style=None, photo_view=None):
    point_ids = None
    if any("reference_layer" in panel for panel in saved_panels) and (
            photo_view is not None or any("point_bindings" in panel for panel in saved_panels)):
        raise ImportCommandError("REFERENCE_PROJECTION_UNSUPPORTED", "Справочный слой несовместим с режимом фото и объединёнными точками.")
    if any("point_bindings" in panel for panel in saved_panels):
        if layers or category_style is not None or photo_view is not None:
            raise ImportCommandError("POINT_LAYOUT_STYLE_UNSUPPORTED", "Для объединённых точек пока недоступны слои, категории и режим фото.")
        point_ids = _saved_point_layout_scope(saved_panels)
        for panel in saved_panels:
            projection = query_analytical_point_plot(None, panel["kind"], _saved_plot_axes(panel),
                                                     panel["point_bindings"], transaction=connection)
            if any(item["reason"] == "point_unavailable" or
                   any(axis["reason"] == "source_unavailable" for axis in item["axes"])
                   for item in projection["exclusions"]):
                raise ImportCommandError("POINT_LAYOUT_SOURCE_UNAVAILABLE", "Проверьте связь каждого источника оси с выбранной точкой.")
        current = [row["analysis_id"] for row in connection.execute(f"""
            SELECT a.analysis_id {_ACTIVE_ANALYSES}
            AND EXISTS (SELECT 1 FROM analytical_point_analysis l WHERE l.analysis_id = a.analysis_id
                        AND l.analytical_point_id IN (SELECT value FROM json_each(?)))
            ORDER BY a.analysis_id
        """, (None, None, json.dumps(point_ids)))]
        if analysis_ids is not None:
            _selection(analysis_ids)
            if set(analysis_ids) != set(current):
                raise ImportCommandError("POINT_LAYOUT_INPUT_CHANGED", "Состав анализов изменился. Загрузите точки заново.")
        analysis_ids = current
    rows, available = _layout_input(connection, analysis_ids)
    if not panel_keys <= available:
        raise ImportCommandError("PLOT_LAYOUT_AXES_UNAVAILABLE", "Часть полей раскладки недоступна для выбранного набора.")
    name = name.strip()
    if connection.execute("SELECT 1 FROM plot_specification WHERE name = ?", (name,)).fetchone():
        raise ImportCommandError("PLOT_LAYOUT_NAME_EXISTS", "Раскладка с таким названием уже есть.")
    scope = {row["analysis_id"] for row in rows}
    bindings = [_coordinate_axis({key: value for key, value in axis.items() if key not in {'scale', 'manual_range'}})[2]
                for panel in saved_panels for axis in panel['axes'] if 'formula' in axis]
    if bindings:
        for bound_runs in _formula_axis_runs(connection, bindings).values():
            if not bound_runs.keys() <= scope:
                raise ImportCommandError('PLOT_FORMULA_SCOPE', 'Формулы раскладки должны относиться к выбранным анализам.')
    if any(not set(layer["analysis_ids"]) <= scope for layer in layers):
        raise ImportCommandError("PLOT_LAYER_INPUT_UNAVAILABLE", "Часть анализов слоя находится вне входного набора раскладки.")
    sources = {row["source_id"] for row in rows}
    source_rows = connection.execute("""
        SELECT source_id, display_name FROM source_file WHERE source_id IN (SELECT value FROM json_each(?))
        ORDER BY display_name, source_id
    """, (json.dumps(sorted(sources)),))
    legend = [{"value": row["source_id"], "label": row["display_name"],
               "color": colors.get(row["source_id"], "#527eac"), "symbol": "circle"} for row in source_rows]
    now = _now()
    spec = {
        "id": _id(), "project_id": connection.execute("SELECT project_id FROM project_identity WHERE singleton = 1").fetchone()[0],
        "name": name,
        "input": {"kind": "analysis_snapshot", "analysis_ids": list(analysis_ids or sorted(scope))},
        "panels": saved_panels, "legend": {"group_by": "source", "entries": legend}, "filters": [],
        "layers": layers,
        "hidden_analysis_ids": [item for item in hidden_analyses if item in scope],
        "hidden_source_ids": [item for item in hidden_sources if item in sources], "created_at": now, "updated_at": now,
    }
    if point_ids is not None:
        spec["input"] = {"kind": "analytical_point_snapshot", "analytical_point_ids": point_ids,
                         "analysis_ids": list(analysis_ids)}
    if category_style is not None:
        spec["category_style"] = validate_category_style(connection, spec["input"]["analysis_ids"], category_style)
    spec["schema_version"] = plot_schema_version(saved_panels, layers, spec.get("category_style"))
    if photo_view is not None:
        spec["photo_view"] = _validate_photo_view(connection, photo_view, saved_panels, check_profile_links=True)
        if "profile" in photo_view and not {point["analysis_id"] for point in photo_view["profile"]["points"]} <= scope:
            raise ImportCommandError("PROFILE_POINT_UNAVAILABLE", "Часть точек профиля находится вне входного набора раскладки.")
        spec["schema_version"] = 8 if "profile" in photo_view else 7
        if "calibration_points" in photo_view.get("profile", {}):
            spec["schema_version"] = 9
    if spec["schema_version"] == 10:
        from .reference_library import validate_saved_reference_layer
        for panel in saved_panels:
            if "reference_layer" in panel:
                validate_saved_reference_layer(connection, panel, spec)
    connection.execute("INSERT INTO plot_specification (id, name, definition_json) VALUES (?, ?, ?)",
                       (spec["id"], name, json.dumps(spec, ensure_ascii=False)))
    return spec


def _saved_plot_axes(panel):
    return [{key: value for key, value in axis.items() if key not in {"scale", "manual_range"}}
            for axis in panel["axes"]]


def _saved_point_layout_scope(panels):
    scope = None
    for panel in panels:
        if "point_bindings" not in panel or panel["kind"] not in ("binary", "ternary"):
            raise ValueError("point_layout_panels")
        point_ids, _ = _point_plot_bindings(panel["point_bindings"], len(panel["axes"]))
        if scope is not None and scope != point_ids:
            raise ValueError("point_layout_scope")
        scope = point_ids
    return scope


def list_plot_specifications(database_path):
    with closing(open_project(database_path)) as connection:
        return [dict(row) for row in connection.execute("SELECT id, name FROM plot_specification ORDER BY name, id")]


def _validated_plot_specification(connection, spec_id, *, check_reference=True):
    row = connection.execute("SELECT definition_json FROM plot_specification WHERE id = ?", (spec_id,)).fetchone()
    if not row:
        raise ImportCommandError("PLOT_LAYOUT_UNAVAILABLE", "Раскладка недоступна.")
    spec = json.loads(row[0])
    _validated_layers(spec.get("layers"))
    expected_version = plot_schema_version(spec["panels"], spec.get("layers", []), spec.get("category_style"))
    # Photo layouts made by the PR26 preview used version 6 before KDE shipped.
    view = spec.get("photo_view")
    supported_versions = {expected_version}
    if isinstance(view, dict):
        profile = view.get("profile")
        supported_versions = {8} if "profile" in view else {6, 7}
        if isinstance(profile, dict) and "calibration_points" in profile:
            supported_versions = {9}
    if spec.get("schema_version") not in supported_versions:
        raise ImportCommandError("PLOT_LAYOUT_VERSION_UNSUPPORTED", "Версия раскладки несовместима с этой версией PetroLab.")
    if any(panel["kind"] == "histogram" and panel.get("binning") != _HISTOGRAM_BINNING for panel in spec["panels"]):
        raise ImportCommandError("PLOT_HISTOGRAM_BINNING_UNSUPPORTED", "Версия интервалов гистограммы не поддерживается.")
    if expected_version == 9:
        scope = _saved_point_layout_scope(spec["panels"])
        if spec["input"].get("kind") != "analytical_point_snapshot" or spec["input"].get("analytical_point_ids") != scope:
            raise ValueError("point_layout_scope")
        _selection(spec["input"]["analysis_ids"])
    else:
        _, available = _layout_input(connection, spec["input"]["analysis_ids"])
    keys = set()
    for panel in spec['panels']:
        validate_point_style(panel)
        axes = _saved_plot_axes(panel)
        _plot_keys(panel['kind'], axes)
        keys.update(_required_axis_keys(axes))
    if expected_version != 9 and not keys <= available:
        raise ImportCommandError("PLOT_LAYOUT_AXES_UNAVAILABLE", "Часть сохранённых полей недоступна. Раскладка не изменилась.")
    if "category_style" in spec:
        validate_category_style(connection, spec["input"]["analysis_ids"], spec["category_style"])
    if "photo_view" in spec:
        _validate_photo_view(connection, spec["photo_view"], spec["panels"])
    if expected_version == 10 and check_reference:
        from .reference_library import validate_saved_reference_layer
        for panel in spec["panels"]:
            if "reference_layer" in panel:
                validate_saved_reference_layer(connection, panel, spec)
    return spec


def open_plot_specification(database_path, spec_id):
    _selection([spec_id])
    with closing(open_project(database_path)) as connection:
        connection.execute("BEGIN")
        return _validated_plot_specification(connection, spec_id)


def review_plot_reference_specification(database_path, spec_id):
    """Read-only explicit review of a stale reference-layer layout, not an open or save.

    Return original metadata even when the exact old source version is unavailable.
    Recalculate only on the same saved project projection and exact source versions.
    Never rewrite a saved layout, silently replace a bound formula or select a new source.
    """
    _selection([spec_id])
    with closing(open_project(database_path)) as connection:
        connection.execute("BEGIN")
        row=connection.execute("SELECT definition_json FROM plot_specification WHERE id = ?", (spec_id,)).fetchone()
        if not row:
            raise ImportCommandError("PLOT_LAYOUT_UNAVAILABLE", "Раскладка недоступна.")
        original=json.loads(row[0])
        if original.get("schema_version") != 10:
            raise ImportCommandError("REFERENCE_REVIEW_UNAVAILABLE", "У раскладки нет закреплённого справочного слоя.")
        metadata={key:original.get(key) for key in ("id","name","schema_version","created_at")}
        metadata["panels"]=[{key:panel.get(key) for key in ("id","kind","title","axes","reference_layer")} for panel in original["panels"]]
        response={"original":metadata,"proposal":None,"panels":[],"persisted":False}
        try:
            candidate=_validated_plot_specification(connection,spec_id,check_reference=False)
            from .reference_library import review_saved_reference_layer
            reviews=[]
            for panel in candidate["panels"]:
                if "reference_layer" not in panel:
                    continue
                old=panel["reference_layer"]
                current=review_saved_reference_layer(connection,panel,candidate)
                fresh={**old,"reference_projection_sha256":current["reference_projection_sha256"],"project_projection_sha256":current["project_projection_sha256"]}
                reviews.append({"panel_id":panel["id"],"old_reference_sha256":old["reference_projection_sha256"],"new_reference_sha256":fresh["reference_projection_sha256"],"total":current["total"],"plottable_total":current["plottable_total"],"excluded_count":current["excluded_count"],"warnings":current.get("warnings",[])})
                panel["reference_layer"]=fresh
            response.update(proposal=candidate,panels=reviews)
        except ImportCommandError as error:
            response["review_error"]={"code":error.code,"message":error.message,"details":error.details}
        except (ValueError, sqlite3.Error, KeyError) as error:
            response["review_error"]={"code":"REFERENCE_REVIEW_UNAVAILABLE","message":"Сохранённые поля, проекция или данные недоступны для повторной проверки."}
        return response

def _validate_photo_view(connection, view, panels, *, check_profile_links=False):
    if not isinstance(view, dict) or set(view) - {"profile"} != {"media_asset_id", "panel_ids"}:
        raise ValueError("photo_view")
    ids = view["panel_ids"]
    if not isinstance(ids, list) or not 1 <= len(ids) <= 3 or len(set(ids)) != len(ids):
        raise ValueError("photo_view.panel_ids")
    if not set(ids) <= {panel["id"] for panel in panels}:
        raise ValueError("photo_view.panel_ids")
    media_id = view["media_asset_id"]
    if media_id is not None:
        _selection([media_id])
        if not connection.execute("SELECT 1 FROM media_asset WHERE media_asset_id = ?", (media_id,)).fetchone():
            raise ImportCommandError("PHOTO_VIEW_UNAVAILABLE", "Сохранённое фото недоступно; замена не выбрана.")
    result = {"media_asset_id": media_id, "panel_ids": list(ids)}
    if "profile" in view:
        profile = view["profile"]
        if (not isinstance(profile, dict) or set(profile) - {"calibration_points"} !=
                {"points", "axis", "reference_px", "reference_um"} or not media_id):
            raise ValueError("photo_view.profile")
        calibration_points = profile.get("calibration_points")
        if "calibration_points" in profile and calibration_points is None:
            raise ValueError("photo_view.profile.calibration_points")
        args = (media_id, profile["points"], profile["axis"], profile["reference_px"], profile["reference_um"])
        if check_profile_links:
            query_zoning_profile(None, *args, transaction=connection, calibration_points=calibration_points)
        else:
            _validate_profile_request(*args)
            _validate_profile_calibration(connection, media_id, profile["reference_px"], calibration_points)
        result["profile"] = profile
    return result

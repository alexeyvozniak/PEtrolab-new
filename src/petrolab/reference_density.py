"""Exact reference-only binary count grids; never a sample of measurement dots.

The ordinary point-overlay limit remains unchanged. This explicitly separate
mode reads pinned immutable releases in read-only snapshots, computes the
entire eligible population, and supports exact per-bin source drill-down.
"""
from __future__ import annotations

from collections import Counter, OrderedDict
from contextlib import ExitStack, closing
from hashlib import sha256
from itertools import groupby
from math import floor
import os
from pathlib import Path
import re
import sqlite3
import tempfile

from .plot_data import _linear_coordinates, query_plot_data
from .reference_library import (
    DIGEST, FE_FORMS, MAX_OVERLAY, MAX_PAGE, MAX_RESPONSE_BYTES,
    DISCOVERY_FIELDS, DISCOVERY_VOCABULARY_VERSION,
    _canonical_axis, _exportable, _extend_bounded, _fail, _hash_json, _json,
    _manifest_overlap, _num, _obj, _parse, _project_domains,
    _reference_filter_conditions, _selector, _str, discovery_classification,
)

BINNING_VERSION = "reference-binary-count-grid-v1"
DEFAULT_BINS = 32
MIN_BINS = 8
MAX_BINS = 128
MAX_DENSITY_RECORDS = 2_000_000  # across selected releases, not per release
MAX_SOURCE_DOIS = 512  # a missing breakdown is disclosed, never approximated
_GRID_CACHE = OrderedDict()  # only complete exact grid JSON, no raw source rows
MAX_GRID_CACHE = 8
MAX_GRID_CACHE_BYTES = 16 * 1024**2
MAX_GRID_KEY_BYTES = 64 * 1024
PAYLOAD_REQUIRED = {"datasets", "axes", "project_projection", "project_query"}
PAYLOAD_OPTIONAL = {"filters", "bins"}

def _project_snapshot(params, axes, filters):
    supplied = params["project_projection"]
    if not isinstance(supplied, dict) or supplied.get("kind") != "binary" or len(axes) != 2:
        _fail("REFERENCE_DENSITY_UNSUPPORTED", "Обзор плотности поддерживает только бинарные измеренные оси.")
    if supplied.get("fields"):
        _fail("REFERENCE_DENSITY_UNSUPPORTED", "Отключите геометрические поля перед обзором плотности.")
    source_hash = supplied.get("projection_sha256")
    if not isinstance(source_hash, str) or not DIGEST.fullmatch(source_hash):
        _fail("REFERENCE_PROJECTION_INVALID", "Исходная проекция изменилась. Постройте диаграмму заново.")
    query = _obj(params["project_query"], {"project_database_path", "kind", "axes"},
                 {"analysis_ids", "hidden_analysis_ids", "hidden_source_ids", "layers", "normalization"})
    if query["kind"] != "binary" or query.get("normalization") is not None:
        _fail("REFERENCE_DENSITY_UNSUPPORTED", "Обзор плотности поддерживает только бинарную диаграмму без нормировки.")
    # The real desktop serializes the optional pattern normalization as null
    # for binary queries. Absence and explicit null are the same raw-linear
    # query; any actual normalization request remains unsupported.
    path = Path(_str(query["project_database_path"]))
    if not path.is_file():
        _fail("PROJECT_FILE_UNAVAILABLE", "Выбранный файл проекта недоступен.")
    if not isinstance(query["axes"], list) or len(query["axes"]) != 2 or any(
            not isinstance(axis, dict) or "formula" in axis or "calculation" in axis
            for axis in query["axes"]):
        _fail("REFERENCE_DENSITY_UNSUPPORTED", "Расчётные оси пока не поддерживаются в обзоре плотности.")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN")
        projection = query_plot_data(path, "binary", query["axes"], query.get("analysis_ids"),
                                     query.get("hidden_analysis_ids"), query.get("hidden_source_ids"),
                                     query.get("layers"), read_only=True, require_reported_fe=True,
                                     project_connection=conn)
        if projection["projection_sha256"] != source_hash:
            _fail("REFERENCE_PROJECTION_INVALID", "Исходная проекция изменилась. Постройте диаграмму заново.")
        if projection["fields"]:
            _fail("REFERENCE_DENSITY_UNSUPPORTED", "Отключите геометрические поля перед обзором плотности.")
        if [(a["field"], a["unit"]) for a in projection["axes"]] != list(axes):
            _fail("REFERENCE_DENSITY_UNSUPPORTED", "Оси обзора плотности не совпадают с осями проекта.")
        for field, unit in axes:
            _canonical_axis(field, unit)
            if field in {"Total", "Mg#", "Cr#"} or field.startswith("ε") or re.search(r"\((?:0|t|i)\)$", field):
                _fail("REFERENCE_DENSITY_UNSUPPORTED", "Расчётные показатели источника не являются измеренными осями.")
        domain = _project_domains(conn, projection["points"], filters["domain"],
                                  explicit="domain" in params.get("filters", {}))
    points = [dict(p) for p in projection["points"]]
    for point in points:
        if not isinstance(point.get("values"), list) or len(point["values"]) != 2:
            raise ValueError("project point values")
        for value in point["values"]:
            _num(value)
    return projection, points, domain


def _slot_status(slot, count, field):
    """Same priority and rules as ReferenceLibrary._matched; no conversions."""
    if count == 0:
        return "missing"
    if count != 1:
        return "ambiguous"
    if slot["qualifier"] is not None:
        return slot["qualifier"]
    if slot["value_kind"] != "measured":
        return "not_measured"
    if field in FE_FORMS and not slot["reported_fe_form"]:
        return "uncertain_fe_form"
    _num(slot["value"])
    return "numeric"


def _status_rows(db, filters, axes):
    # Read only requested indexed columns and locators, not megabytes of full
    # source/record JSON. Single LEFT JOIN, avoiding duplicate cross products.
    conditions, args = _reference_filter_conditions(filters)
    join = " OR ".join("(m.field=? AND m.unit=?)" for _ in axes)
    query = ("SELECT a.id AS row_id,a.reference_doi,m.ordinal,m.field,m.unit,m.value,m.qualifier,"
             "m.value_kind,m.reported_fe_form,m.method,m.measurement_set FROM reference_analysis a "
             "LEFT JOIN reference_measurement m ON m.analysis_id=a.id AND (" + join + ")"
             " WHERE " + (" AND ".join(conditions) or "1=1") + " ORDER BY a.id,m.ordinal")
    values = [value for axis in axes for value in axis] + args
    for row_id, group in groupby(db.execute(query, values), key=lambda row: row["row_id"]):
        slots = [None, None]
        counts = [0, 0]
        source_doi = None
        for row in group:
            source_doi = row["reference_doi"]
            if row["ordinal"] is not None:
                index = axes.index((row["field"], row["unit"]))
                counts[index] += 1
                if counts[index] == 1:
                    slots[index] = row
        statuses = [_slot_status(slot, n, field) for slot, n, (field, _) in zip(slots, counts, axes)]
        point = None
        if statuses == ["numeric", "numeric"]:
            if (slots[0]["method"], slots[0]["measurement_set"]) != (slots[1]["method"], slots[1]["measurement_set"]):
                statuses = ["analytical_context_mismatch"] * 2
            else:
                point = (slots[0]["value"], slots[1]["value"])
        yield row_id, source_doi, statuses, point


def _eligible_rows(library, db, filters, axes, *, ordered=False):
    sql, args = library._where(filters, axes)
    # The standard overlay's own exact eligibility predicate is authoritative.
    return db.execute("SELECT a.id,m0.value,m1.value" + sql + (" ORDER BY a.id" if ordered else ""), args)


def _extend_bounds(bounds, pair):
    for axis, value in zip(bounds, pair):
        _num(value)
        axis[0] = value if axis[0] is None else min(axis[0], value)
        axis[1] = value if axis[1] is None else max(axis[1], value)


def _position(value, bounds):
    # Exactly the existing _linear_coordinates arithmetic. Do not derive
    # anything from rounded tick labels or apply requested unit conversion.
    low, high = bounds
    if low == high:
        return .5
    magnitude = max(abs(low), abs(high))
    minimum, maximum = low / magnitude, high / magnitude
    span = maximum - minimum
    return (value - low) / (high - low) if span == 0 else (value / magnitude - minimum) / span


def _cell(pair, bounds, bins):
    # Half-open intervals in normalized linear display coordinates; final
    # interval includes the maximum. Equal-value axes use the midpoint.
    coordinates = [_position(value, axis) for value, axis in zip(pair, bounds)]
    if not all(0 <= value <= 1 for value in coordinates):
        raise ValueError("density point outside authoritative bounds")
    return tuple(min(bins-1, floor(value * bins)) for value in coordinates)


def _cells(counts):
    return [{"x": x, "y": y, "count": n} for (x,y),n in sorted(counts.items())]


def _scan_summary(db, filters, axes, bounds, expected, numeric):
    total = eligible = 0
    by_axis = [Counter(), Counter()]
    reasons = Counter()
    doi_counts = {}
    doi_limited = False
    for _, doi, statuses, point in _status_rows(db, filters, axes):
        total += 1
        for counter, status in zip(by_axis, statuses):
            counter[status] += 1
        if point is not None:
            eligible += 1
            _extend_bounds(bounds, point)
        else:
            reasons.update(set(statuses) - {"numeric"})
        if not doi_limited:
            if doi not in doi_counts and len(doi_counts) >= MAX_SOURCE_DOIS:
                doi_counts = {}
                doi_limited = True
            else:
                counter = doi_counts.setdefault(doi, Counter())
                counter["total"] += 1
                counter["plottable_total" if point is not None else "excluded_count"] += 1
    if total != expected or eligible != numeric:
        _fail("REFERENCE_DENSITY_INVALID", "Подсчёт обзора не совпал с точным отбором измеренных осей.")
    return {
        "total": total, "plottable_total": eligible, "excluded_count": total - eligible,
        "axis_status_counts": [{ "field":field, "unit":unit, "status_counts":dict(sorted(counter.items()))}
                               for (field,unit),counter in zip(axes,by_axis)],
        "exclusion_reason_counts": dict(sorted(reasons.items())),
        "source_doi_counts": None if doi_limited else [
            {"reference_doi":doi, "total":counts["total"], "plottable_total":counts["plottable_total"],
             "excluded_count":counts["excluded_count"]}
            for doi,counts in sorted(doi_counts.items(),key=lambda item:(item[0] is not None,item[0] or ""))],
        "source_doi_breakdown_limited": doi_limited,
    }


def _density(library, params, stack):
    _obj(dict(params), PAYLOAD_REQUIRED, PAYLOAD_OPTIONAL)
    bins = params.get("bins", DEFAULT_BINS)
    if type(bins) is not int or not MIN_BINS <= bins <= MAX_BINS:
        raise ValueError("bins")
    selectors, filters, axes = library._query_args({k:v for k,v in params.items() if k != "bins"}, project=True)
    if filters["observation_kind"] not in {"measured","aggregate"}:
        _fail("REFERENCE_DENSITY_UNSUPPORTED", "Плотность доступна только для отдельно выбранных индивидуальных или агрегированных наблюдений.")
    projection, points, domain = _project_snapshot(params, axes, filters)
    bounds = [[None,None],[None,None]]
    for point in points:
        _extend_bounds(bounds, point["values"])
    opened = []
    dataset_metadata = []
    total = eligible = 0
    for selector in selectors:
        path = library._filename(selector)
        db = stack.enter_context(closing(library._read(path)))
        info = library._info(db, path)
        dataset_metadata.append(info)
        _manifest_overlap(dataset_metadata)
        count,numeric = library._counts_verified(db,info,filters,axes)
        total += count
        eligible += numeric
        if total > MAX_DENSITY_RECORDS:
            _fail("REFERENCE_DENSITY_LIMIT", "Слишком много справочных записей для обзора. Сузьте выборку.",
                  maximum=MAX_DENSITY_RECORDS,count_at_least=total)
        opened.append((selector,db,info,count,numeric))
    if eligible <= MAX_OVERLAY:
        _fail("REFERENCE_DENSITY_NOT_REQUIRED", "Доступно обычное отображение всех справочных точек.",
              plottable_total=eligible,point_limit=MAX_OVERLAY,total=total)

    # Reopen + verify every selected source and the actual project/domain
    # snapshot before consulting this bounded exact-grid cache. It never
    # bypasses an input cap, license change, stale project, or tamper check.
    cache_key = _json([str(library.root.resolve()),
                       [[selector,info["content_sha256"]] for selector,_,info,_,_ in opened],
                       projection["projection_sha256"], domain, filters, axes, bins,
                       MAX_OVERLAY, MAX_DENSITY_RECORDS, MAX_SOURCE_DOIS, MAX_RESPONSE_BYTES,
                       BINNING_VERSION, DISCOVERY_VOCABULARY_VERSION])
    cacheable = len(cache_key.encode("utf-8")) <= MAX_GRID_KEY_BYTES
    if cacheable and cache_key in _GRID_CACHE:
        _GRID_CACHE.move_to_end(cache_key)
        cached = _parse(_GRID_CACHE[cache_key])
        cached_bounds = [[axis["minimum"],axis["maximum"]] for axis in cached["bounds"]]
        return cached, opened, filters, axes, cached_bounds, bins

    combined_cells = Counter()
    reasons = Counter()
    by_axis = [Counter(),Counter()]
    summaries = []
    for selector,db,info,count,numeric in opened:
        summary = _scan_summary(db,filters,axes,bounds,count,numeric)
        reasons.update(summary["exclusion_reason_counts"])
        for accumulator,axis in zip(by_axis,summary["axis_status_counts"]):
            accumulator.update(axis["status_counts"])
        summaries.append({**selector,"domain":filters["domain"],"observation_kind":filters["observation_kind"],**summary})

    for summary,(_,db,_,_,numeric) in zip(summaries,opened):
        counts = Counter()
        for row in _eligible_rows(library,db,filters,axes):
            counts[_cell((row[1],row[2]),bounds,bins)] += 1
        if sum(counts.values()) != numeric:
            _fail("REFERENCE_DENSITY_INVALID", "Плотность не совпала с точным количеством точек.")
        summary["cells"] = _cells(counts)
        combined_cells.update(counts)
    if sum(combined_cells.values()) != eligible:
        _fail("REFERENCE_DENSITY_INVALID", "Плотность не совпала с точным количеством точек.")

    ticks = []
    for i,axis in enumerate(bounds):
        coordinates,axis_ticks = _linear_coordinates([p["values"][i] for p in points] + axis)
        ticks.append(axis_ticks)
        for point,position in zip(points,coordinates):
            point["u" if i == 0 else "v"] = position
    blockers = [{**selector,"reason":"license_unverified_for_redistribution"} for selector,_,info,_,_ in opened if not _exportable(info)]
    warnings = _manifest_overlap(dataset_metadata)
    if domain["unverified_count"]:
        warnings.append("project_domain_unverified")
    if points:
        warnings.append("analytical_method_equivalence_not_established")
    if any(item["source_doi_breakdown_limited"] for item in summaries):
        warnings.append("source_doi_breakdown_limit")
    result = {
        "schema_version":1,
        "display_mode":"reference_density_count_grid",
        "binning_version":BINNING_VERSION,
        "sampling":"none",
        "is_measurement_points":False,
        "binning":{"bins_x":bins,"bins_y":bins,"coordinate_space":"shared_linear_normalized",
                   "intervals":"left_closed_right_open_except_last_includes_maximum",
                   "degenerate_axis_position":.5},
        "bounds":[{"field":field,"unit":unit,"minimum":axis[0],"maximum":axis[1],"degenerate":axis[0]==axis[1]}
                  for (field,unit),axis in zip(axes,bounds)],
        "ticks":ticks,"project_points":points,
        "total":total,"plottable_total":eligible,"excluded_count":total-eligible,
        "point_limit":MAX_OVERLAY,"cells":_cells(combined_cells),"max_cell_count":max(combined_cells.values()),
        "axis_status_counts":[{"field":field,"unit":unit,"status_counts":dict(sorted(counter.items()))}
                              for (field,unit),counter in zip(axes,by_axis)],
        "exclusion_reason_counts":dict(sorted(reasons.items())),
        "exclusion_reason_counts_overlap":True,
        "dataset_counts":summaries,
        "datasets":selectors,"dataset_metadata":dataset_metadata,"filters":filters,
        "project_axes":projection["axes"],"project_projection_sha256":projection["projection_sha256"],
        "domain_scope":domain,"exportable":not blockers,"export_blockers":blockers,"warnings":warnings,
        "legend":{"quantity":"exact_reference_observation_count",
                  "not":"individual_measurement_points_or_probability_density",
                  "note":"Cell count is the number of eligible reported observations, not the number of independent samples."},
    }
    if any(field in filters for field in DISCOVERY_FIELDS):
        result["discovery_vocabulary_version"] = DISCOVERY_VOCABULARY_VERSION
    if len(_json(result).encode("utf-8")) > MAX_RESPONSE_BYTES:
        _fail("REFERENCE_RESULT_LIMIT", "Слишком большой объём обзора. Уменьшите число интервалов или наборов.")
    result["density_sha256"] = _hash_json(result)
    if cacheable:
        encoded = _json(result).encode("utf-8")
        if len(encoded)+len(cache_key.encode("utf-8")) <= MAX_GRID_CACHE_BYTES:
            _GRID_CACHE[cache_key] = encoded
            _GRID_CACHE.move_to_end(cache_key)
            while len(_GRID_CACHE)>MAX_GRID_CACHE or sum(
                    len(k.encode("utf-8"))+len(v) for k,v in _GRID_CACHE.items()) > MAX_GRID_CACHE_BYTES:
                _GRID_CACHE.popitem(last=False)
    return result, opened, filters, axes, bounds, bins


def density(library, params):
    with ExitStack() as stack:
        result,*_ = _density(library,params,stack)
        return result


def density_rows(library, params):
    _obj(dict(params), PAYLOAD_REQUIRED | {"density_sha256","x","y"}, PAYLOAD_OPTIONAL | {"dataset","limit","offset"})
    expected = params["density_sha256"]
    if not isinstance(expected,str) or not DIGEST.fullmatch(expected):
        raise ValueError("density_sha256")
    x,y = params["x"],params["y"]
    limit,offset = params.get("limit",100),params.get("offset",0)
    if type(limit) is not int or not 1 <= limit <= MAX_PAGE or type(offset) is not int or offset < 0:
        raise ValueError("limit or offset")
    selected = _selector(params["dataset"]) if "dataset" in params else None
    payload = {k:v for k,v in params.items() if k in PAYLOAD_REQUIRED | PAYLOAD_OPTIONAL}
    with ExitStack() as stack:
        result,opened,filters,axes,bounds,bins = _density(library,payload,stack)
        if expected != result["density_sha256"]:
            _fail("REFERENCE_DENSITY_CHANGED", "Обзор плотности изменился. Обновите рисунок перед просмотром исходных записей.")
        if type(x) is not int or type(y) is not int or not (0 <= x < bins and 0 <= y < bins):
            raise ValueError("cell")
        if selected is not None and selected not in result["datasets"]:
            raise ValueError("dataset not selected")
        total = 0; rows = []; skip = offset
        for summary,(selector,db,_,_,_) in zip(result["dataset_counts"],opened):
            if selected is not None and selected != selector:
                continue
            count = next((cell["count"] for cell in summary["cells"] if (cell["x"],cell["y"]) == (x,y)),0)
            total += count
            if skip >= count:
                skip -= count
                continue
            if len(rows) >= limit:
                continue
            ids = []
            remaining = limit-len(rows)
            expected_page = min(remaining,count-skip)
            for record in _eligible_rows(library,db,filters,axes,ordered=True):
                if _cell((record[1],record[2]),bounds,bins) != (x,y):
                    continue
                if skip:
                    skip -= 1
                    continue
                ids.append(record[0])
                if len(ids) >= remaining:
                    break
            if len(ids) != expected_page:
                _fail("REFERENCE_DENSITY_INVALID", "Исходные строки не совпали с точным количеством наблюдений в интервале.")
            if ids:
                sql = "SELECT record_json FROM reference_analysis WHERE id IN (SELECT value FROM json_each(?)) ORDER BY id"
                records = (_parse(row[0]) for row in db.execute(sql,(_json(ids),)))
                _extend_bounded(rows,({**row,**selector,"matched_axes":library._matched(row,axes),
                                       "discovery":discovery_classification(row.get("phase"),domain=row["domain"])}
                                      for row in records))
        return {"density_sha256":expected,"cell":{"x":x,"y":y},"dataset":selected,
                "total":total,"rows":rows,"limit":limit,"offset":offset,
                "order":"pinned_dataset_order_then_immutable_record_order"}


def density_export(library, params):
    _obj(dict(params), PAYLOAD_REQUIRED | {"density_sha256","output_path"}, PAYLOAD_OPTIONAL)
    payload = {k:v for k,v in params.items() if k in PAYLOAD_REQUIRED | PAYLOAD_OPTIONAL}
    result = density(library,payload)
    if params["density_sha256"] != result["density_sha256"]:
        _fail("REFERENCE_DENSITY_CHANGED", "Обзор плотности изменился. Обновите рисунок перед экспортом.")
    if result["exportable"] is not True:
        _fail("REFERENCE_EXPORT_LICENSE", "Для части источников нет разрешения на распространение данных.")
    output = Path(_str(params["output_path"]))
    if output.suffix.lower() != ".json":
        raise ValueError("reference density export must use .json")
    data = _json({"schema_version":1,"kind":"reference_density_provenance","density":result}).encode("utf-8")
    temporary = None
    try:
        fd,name = tempfile.mkstemp(prefix=".reference-density-",suffix=".tmp",dir=output.parent)
        temporary = Path(name)
        with os.fdopen(fd,"wb") as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.link(temporary,output)
    except FileExistsError:
        _fail("EXPORT_FILE_EXISTS", "Файл уже существует. Выберите другое имя.")
    except OSError:
        _fail("EXPORT_FAILED", "Не удалось сохранить сведения об обзоре плотности.")
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return {"output_path":str(output),"sha256":sha256(data).hexdigest(),"density_sha256":result["density_sha256"]}

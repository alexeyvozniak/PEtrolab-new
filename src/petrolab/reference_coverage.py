"""Universal, project-independent inventory of installed literature observations.

This catalog describes actual records, not the IMA/name-recognition dictionary.
It never treats sample labels or repeated analytical spots as independent samples.
"""
from __future__ import annotations

from collections import Counter, OrderedDict, defaultdict
from contextlib import closing
import json
import re

from .reference_library import (
    DOMAINS, FILTERS, KINDS, DIGEST, MAX_RESPONSE_BYTES,
    _exportable, _extend_bounded, _fail, _json, _obj, _selector, _str,
    DISCOVERY_FIELDS, DISCOVERY_VOCABULARY_VERSION, discovery_classification,
    _reference_field, _reference_filter_conditions, _validate_discovery_filters,
)

MAX_DATASETS = 100
MAX_GROUP_PAGE = 200
MAX_DIMENSION_VALUES = 100
MAX_DISTINCT_KEYS = 250_000
MAX_DISTINCT_BYTES = 32 * 1024**2
_COVERAGE_CACHE = OrderedDict()
MAX_COVERAGE_CACHE = 16
MAX_COVERAGE_CACHE_BYTES = 8 * 1024**2
MAX_COVERAGE_KEY_BYTES = 64 * 1024
GROUP_FIELDS = ("domain", "observation_kind", "phase", "phase_group", "phase_original", "method")
DIMENSIONS = {*GROUP_FIELDS, "rock", "region", "reference_doi", *DISCOVERY_FIELDS}
STATUSES = ("numeric", "below_detection_limit", "missing", "not_applicable", "unresolved")
VALUE_KINDS = tuple(sorted(KINDS))
STATUS_SQL = """CASE WHEN m.qualifier IS NOT NULL THEN m.qualifier
                    WHEN m.value IS NOT NULL THEN 'numeric' ELSE 'unresolved' END"""
CAVEATS = {
    "coverage": "Counts refer only to installed, verified records and versions, not an inventory of IMA mineral names.",
    "sample_labels": "Distinct_sample_labels counts literal trimmed labels without scoping; scoped counts use source DOI or declared study/provenance key. These are not physical samples, grains, independent observations, or a geologically inferred equivalence.",
    "publication_keys": "Explicit study/publication DOI when provided, otherwise origin DOI, source DOI, or literal citation. These provenance-key counts do not prove the number of unique scientific publications.",
    "measurement_slots": "A slot is a field in one reported observation; numeric, below detection, missing, unresolved and not applicable are separate. A numeric source-derived field or aggregate is not an individual measured analysis.",
    "discovery": "Versioned browsing classes and groups derived from explicitly reviewed source phase labels; unclassified is not zero coverage. These are not IMA species, formula families, or scientific composition-based classifications.",
    "overlap": "Identical NDJSON hashes are counted once in combined content totals. Nonidentical releases and aggregators may overlap; repeated labels/DOIs do not establish duplicate or independent physical observations.",
}


def _where(filters, *, measurements=False):
    base = " FROM reference_analysis a"
    if measurements:
        base += " JOIN reference_measurement m ON m.analysis_id=a.id"
    conditions, args = _reference_filter_conditions(filters)
    return (base + " WHERE " + (" AND ".join(conditions) or "1=1"), args)


def _histogram(keys, data):
    return {key: data.get(key, 0) for key in keys}


def _doi(value):
    if not isinstance(value, str):
        return None
    text = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi\s*:\s*)", "", value.strip(), flags=re.I)
    return text.casefold() if re.fullmatch(r"10\.\d{4,9}/\S+", text) else None


def _text(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


class _Distinct:
    """Bound memory use: a limited count is unknown, never an approximate claim."""
    def __init__(self):
        self.by_kind = defaultdict(set)
        self.count = 0
        self.bytes = 0
        self.overflow = set()

    def add(self, kind, value):
        if value is None or kind in self.overflow:
            return
        values = self.by_kind[kind]
        if value in values:
            return
        size = len(_json(value).encode("utf-8")) + 64
        if self.count >= MAX_DISTINCT_KEYS or self.bytes + size > MAX_DISTINCT_BYTES:
            self.overflow.add(kind)
            return
        values.add(value)
        self.count += 1
        self.bytes += size

    def merge(self, other):
        for kind in sorted(other.overflow):
            self.overflow.add(kind)
        # Stable order for deterministic output even when a cap is reached.
        for kind in sorted(other.by_kind):
            for value in sorted(other.by_kind[kind]):
                self.add(kind, value)

    def number(self, kind):
        return None if kind in self.overflow else len(self.by_kind[kind])

    def summary(self):
        keys = sorted(self.by_kind["provenance_keys"])
        return {
            "distinct_sample_labels": self.number("sample_labels"),
            "distinct_publication_scoped_sample_labels": self.number("publication_labels"),
            "distinct_source_doi_scoped_sample_labels": self.number("source_doi_labels"),
            "source_doi_key_count": self.number("source_dois"),
            "declared_publication_doi_count": self.number("declared_publication_dois"),
            "literal_citation_count": self.number("citations"),
            "provenance_key_count": self.number("provenance_keys"),
            "provenance_keys": [{"kind": typ, "key": value,
                                 "declared_publication": (None if "declared_publication_dois" in self.overflow else
                                                          typ == "doi" and value in self.by_kind["declared_publication_dois"])}
                                for typ, value in keys[:MAX_DIMENSION_VALUES]],
            "provenance_keys_truncated": len(keys) > MAX_DIMENSION_VALUES or "provenance_keys" in self.overflow,
            "explicit_origin_key_count": self.number("origin_keys"),
            "explicit_origin_overlap_count": None if "origin_keys" in self.overflow else self.number("origin_overlaps"),
            "distinct_counts_limited": sorted(self.overflow),
        }


def _label_counts(db, info, filters):
    where, args = _where(filters)
    # Read only distinct provenance fields and sample labels, never full
    # measurement JSON into Python. A primary DOI is not inferred from chemistry.
    fields = {
        "sample": "a.sample",
        "source_doi": "a.reference_doi",
        "row_publication": "json_extract(a.record_json,'$.source_metadata.publication_doi')",
        "row_source_publication": "json_extract(a.record_json,'$.source_metadata.source_publication_doi')",
        "row_study": "json_extract(a.record_json,'$.source_metadata.study_doi')",
        "origin_doi": "json_extract(a.record_json,'$.origin_reference_doi')",
        "origin_id": "json_extract(a.record_json,'$.origin_record_id')",
        "citation": "json_extract(a.record_json,'$.reference_citation')",
    }
    names = list(fields)
    sql = "SELECT " + ", ".join(f"{expression} AS {name}" for name, expression in fields.items())
    sql += ", count(*) AS n" + where + " GROUP BY " + ",".join(names)
    metadata = info.get("source_metadata") or {}
    manifest_publication = next((d for d in (_doi(metadata.get(k)) for k in
                                 ("source_publication_doi", "study_doi", "publication_doi")) if d), None)
    distinct = _Distinct()
    record_sources = Counter()
    for row in db.execute(sql, args):
        n = row["n"]
        source_doi = _doi(row["source_doi"]) or _doi(info.get("doi"))
        declared_doi = next((d for d in (_doi(row["row_publication"]), _doi(row["row_source_publication"]),
                                          _doi(row["row_study"]), manifest_publication) if d), None)
        origin_doi = _doi(row["origin_doi"])
        citation = _text(row["citation"]) or _text(info.get("citation"))
        if source_doi:
            distinct.add("source_dois", source_doi)
        if citation:
            distinct.add("citations", citation)
        if declared_doi:
            provenance = ("doi", declared_doi)
            record_sources["declared_publication_doi"] += n
            distinct.add("declared_publication_dois", declared_doi)
        elif origin_doi:
            provenance = ("doi", origin_doi)
            record_sources["origin_doi_fallback"] += n
        elif source_doi:
            provenance = ("doi", source_doi)
            record_sources["source_doi_fallback"] += n
        elif citation:
            provenance = ("citation", citation)
            record_sources["literal_citation_fallback"] += n
        else:
            provenance = None
            record_sources["provenance_unavailable"] += n
        distinct.add("provenance_keys", provenance)
        label = _text(row["sample"])
        if label:
            record_sources["records_with_sample_label"] += n
            distinct.add("sample_labels", label)
            if provenance:
                distinct.add("publication_labels", (*provenance, label))
            if source_doi:
                distinct.add("source_doi_labels", (source_doi, label))
        else:
            record_sources["records_without_sample_label"] += n
        origin_id = _text(row["origin_id"])
        if origin_doi and origin_id:
            key = (origin_doi, origin_id)
            if n > 1 or key in distinct.by_kind["origin_keys"]:
                distinct.add("origin_overlaps", key)
            distinct.add("origin_keys", key)
    return distinct, record_sources


def _records_and_slots(db, filters):
    where, args = _where(filters)
    domain, kinds = Counter(), Counter()
    record_count = 0
    scope = []
    for row in db.execute("SELECT a.domain,a.observation_kind,count(*) AS n" + where +
                          " GROUP BY a.domain,a.observation_kind ORDER BY a.domain,a.observation_kind", args):
        n = row["n"]
        record_count += n
        domain[row["domain"]] += n
        kinds[row["observation_kind"]] += n
        scope.append({"domain": row["domain"], "observation_kind": row["observation_kind"], "records": n})
    where, args = _where(filters, measurements=True)
    quality = Counter()
    value_kinds = Counter()
    matrix = []
    individual_numeric = 0
    slots = 0
    for row in db.execute("SELECT a.observation_kind,m.value_kind," + STATUS_SQL + " AS status,count(*) AS n" + where +
                          " GROUP BY a.observation_kind,m.value_kind,status ORDER BY a.observation_kind,m.value_kind,status", args):
        n = row["n"]
        slots += n
        quality[row["status"]] += n
        value_kinds[row["value_kind"]] += n
        if (row["observation_kind"], row["value_kind"], row["status"]) == ("measured", "measured", "numeric"):
            individual_numeric += n
        matrix.append({"observation_kind": row["observation_kind"], "measurement_value_kind": row["value_kind"],
                       "qualifier": row["status"], "count": n})
    return {"records": record_count, "measurement_slots": slots,
            "individual_measured_numeric_slots": individual_numeric,
            "qualifier_counts": _histogram(STATUSES, quality),
            "measurement_value_kind_counts": _histogram(VALUE_KINDS, value_kinds),
            "observation_kind_counts": _histogram(VALUE_KINDS, kinds),
            "domain_counts": _histogram(sorted(DOMAINS), domain),
            "domain_observation_kind_counts": scope, "quality_by_observation_value_kind": matrix}


def _dimension_counts(db, filters):
    where, args = _where(filters)
    dimensions, limited = {}, []
    for field in sorted(DIMENSIONS):
        expression = _reference_field(field)
        rows = db.execute("SELECT " + expression + " AS value,count(*) AS n" + where +
                          " GROUP BY " + expression + " ORDER BY n DESC,value LIMIT ?", (*args, MAX_DIMENSION_VALUES+1)).fetchall()
        if len(rows) > MAX_DIMENSION_VALUES:
            limited.append(field)
        dimensions[field] = [{"value": row["value"], "count": row["n"]} for row in rows[:MAX_DIMENSION_VALUES]]
    return dimensions, limited


def _field_counts(db, filters):
    where, args = _where(filters, measurements=True)
    rows = db.execute("SELECT m.field,m.unit,count(*) AS slots,"
                      "SUM(CASE WHEN m.qualifier IS NULL AND m.value IS NOT NULL THEN 1 ELSE 0 END) AS numeric,"
                      "SUM(CASE WHEN a.observation_kind='measured' AND m.value_kind='measured' AND "
                      "m.qualifier IS NULL AND m.value IS NOT NULL THEN 1 ELSE 0 END) AS individual_numeric,"
                      "SUM(CASE WHEN m.qualifier='below_detection_limit' THEN 1 ELSE 0 END) AS below_detection_limit,"
                      "SUM(CASE WHEN m.qualifier='missing' THEN 1 ELSE 0 END) AS missing,"
                      "SUM(CASE WHEN m.qualifier='unresolved' THEN 1 ELSE 0 END) AS unresolved,"
                      "SUM(CASE WHEN m.qualifier='not_applicable' THEN 1 ELSE 0 END) AS not_applicable,"
                      "SUM(CASE WHEN a.observation_kind='aggregate' THEN 1 ELSE 0 END) AS aggregate_record_slots,"
                      "SUM(CASE WHEN a.observation_kind='aggregate' AND m.qualifier IS NULL AND m.value IS NOT NULL "
                      "THEN 1 ELSE 0 END) AS aggregate_numeric,"
                      "SUM(CASE WHEN m.value_kind='source_derived' THEN 1 ELSE 0 END) AS source_derived_slots" + where +
                      " GROUP BY m.field,m.unit ORDER BY slots DESC,m.field,m.unit LIMIT ?", (*args, MAX_DIMENSION_VALUES+1)).fetchall()
    return [dict(row) for row in rows[:MAX_DIMENSION_VALUES]], len(rows) > MAX_DIMENSION_VALUES


def _group_count(db, filters):
    where,args = _where(filters)
    keys = ",".join("a."+field for field in GROUP_FIELDS)
    return db.execute("SELECT count(*) FROM (SELECT 1" + where + " GROUP BY " + keys + ")", args).fetchone()[0]


def _groups(db, filters, selector, include, limit, offset):
    where,args = _where(filters, measurements=True)
    keys = ",".join("a."+field for field in GROUP_FIELDS)
    statuses = ",".join(f"SUM(CASE WHEN ({STATUS_SQL})='{s}' THEN 1 ELSE 0 END) AS status_{s}" for s in STATUSES)
    kinds = ",".join(f"SUM(CASE WHEN m.value_kind='{k}' THEN 1 ELSE 0 END) AS kind_{k}" for k in VALUE_KINDS)
    sql = ("SELECT " + keys + ",count(DISTINCT a.id) AS records,count(*) AS slots," + statuses + "," + kinds
           + ",SUM(CASE WHEN a.observation_kind='measured' AND m.value_kind='measured' AND m.qualifier IS NULL "
             "AND m.value IS NOT NULL THEN 1 ELSE 0 END) AS individual_numeric" + where +
           " GROUP BY " + keys + " ORDER BY " + keys + " LIMIT ? OFFSET ?")
    for row in db.execute(sql, (*args, limit, offset)):
        yield {**selector, **{field: row[field] for field in GROUP_FIELDS},
               "discovery": discovery_classification(row["phase"],domain=row["domain"]), "records": row["records"],
               "measurement_slots": row["slots"], "individual_measured_numeric_slots": row["individual_numeric"],
               "qualifier_counts": {status: row["status_"+status] for status in STATUSES},
               "measurement_value_kind_counts": {kind: row["kind_"+kind] for kind in VALUE_KINDS},
               "included_in_totals": include}


def _combine_total_counts(summaries):
    scalar_fields = ("records","measurement_slots","individual_measured_numeric_slots")
    counts = {field: sum(summary[field] for summary in summaries) for field in scalar_fields}
    dict_fields = ("qualifier_counts", "measurement_value_kind_counts", "observation_kind_counts", "domain_counts")
    for field in dict_fields:
        values = Counter()
        for summary in summaries:
            values.update(summary[field])
        keys = {"qualifier_counts": STATUSES, "measurement_value_kind_counts": VALUE_KINDS,
                "observation_kind_counts": VALUE_KINDS, "domain_counts": sorted(DOMAINS)}[field]
        counts[field] = _histogram(keys, values)
    scopes, matrix = Counter(), Counter()
    for summary in summaries:
        for row in summary["domain_observation_kind_counts"]:
            scopes[(row["domain"],row["observation_kind"])] += row["records"]
        for row in summary["quality_by_observation_value_kind"]:
            matrix[(row["observation_kind"],row["measurement_value_kind"],row["qualifier"])] += row["count"]
    counts["domain_observation_kind_counts"] = [{"domain": d,"observation_kind": k,"records": n}
                                               for (d,k),n in sorted(scopes.items())]
    counts["quality_by_observation_value_kind"] = [{"observation_kind": k,"measurement_value_kind": v,
                                                   "qualifier": q,"count": n} for (k,v,q),n in sorted(matrix.items())]
    return counts


def _combined_dimensions(summaries):
    combined, limited = {field: Counter() for field in DIMENSIONS}, set()
    for summary in summaries:
        limited.update(summary["dimension_truncated_fields"])
        for field, counts in summary["dimensions"].items():
            combined[field].update({item["value"]: item["count"] for item in counts})
    dimensions = {}
    for field in sorted(DIMENSIONS):
        rows = sorted(combined[field].items(), key=lambda item: (-item[1], item[0] is not None, item[0] or ""))
        if len(rows) > MAX_DIMENSION_VALUES:
            limited.add(field)
        dimensions[field] = [{"value": value, "count": count} for value,count in rows[:MAX_DIMENSION_VALUES]]
    return dimensions, sorted(limited)


def _combined_field_counts(summaries):
    values = defaultdict(Counter)
    limited = False
    for summary in summaries:
        limited |= summary["analyte_fields_truncated"]
        for item in summary["analyte_fields"]:
            key=(item["field"],item["unit"])
            values[key].update({k:v for k,v in item.items() if k not in {"field","unit"}})
    ordered=sorted(values.items(), key=lambda item:(-item[1]["slots"],*item[0]))
    return ([{"field": field,"unit": unit,**counts} for (field,unit),counts in ordered[:MAX_DIMENSION_VALUES]],
            limited or len(ordered)>MAX_DIMENSION_VALUES)


def coverage(library, params):
    _obj(dict(params), set(), {"datasets", "filters", "limit", "offset"})
    selectors = params.get("datasets")
    inventory = library.list() if selectors is None else None
    if inventory is not None:
        selectors = [{k: item[k] for k in ("dataset_id","version")} for item in inventory["datasets"]]
    if not isinstance(selectors, list) or len(selectors) > MAX_DATASETS:
        _fail("REFERENCE_COVERAGE_LIMIT", "Слишком много версий справочников. Выберите нужные явно.")
    selectors = sorted((_selector(x) for x in selectors),key=lambda x:(x["dataset_id"],x["version"]))
    if len({(s["dataset_id"],s["version"]) for s in selectors}) != len(selectors):
        raise ValueError("duplicate dataset versions")
    filters = params.get("filters", {})
    _obj(filters,set(),FILTERS)
    for value in filters.values():
        _str(value)
    _validate_discovery_filters(filters)
    if ("domain" in filters and filters["domain"] not in DOMAINS or
            "observation_kind" in filters and filters["observation_kind"] not in KINDS):
        raise ValueError("invalid domain or observation_kind filter")
    limit,offset = params.get("limit", 100),params.get("offset",0)
    if type(limit) is not int or not 1 <= limit <= MAX_GROUP_PAGE or type(offset) is not int or offset < 0:
        raise ValueError("limit or offset")

    # First inspect the selected installed releases, without choosing a
    # version automatically. Identical data hashes count once in totals.
    infos = []
    for selector in selectors:
        path = library._filename(selector)
        with closing(library._read(path)) as db:
            infos.append(library._info(db,path))
    # Cache only fully verified, pinned releases and exact request parameters.
    # An unavailable pack changes the key, a modified pack must first pass
    # _info again. No cached label or measurement counts are approximations.
    cache_key = _json([str(library.root.resolve()),
                       [[i["dataset_id"], i["version"], i["content_sha256"]] for i in infos],
                       inventory["unavailable"] if inventory else [], filters, limit, offset,
                       MAX_DISTINCT_KEYS, MAX_DISTINCT_BYTES, MAX_DIMENSION_VALUES, MAX_RESPONSE_BYTES,
                       DISCOVERY_VOCABULARY_VERSION])
    cacheable = len(cache_key.encode("utf-8")) <= MAX_COVERAGE_KEY_BYTES
    if cacheable and cache_key in _COVERAGE_CACHE:
        _COVERAGE_CACHE.move_to_end(cache_key)
        return json.loads(_COVERAGE_CACHE[cache_key])
    by_id, by_sha = defaultdict(list), defaultdict(list)
    for info in infos:
        selector = {k: info[k] for k in ("dataset_id","version")}
        by_id[info["dataset_id"]].append((selector,info["data_sha256"]))
        by_sha[info["data_sha256"]].append(selector)
    ambiguities = [{"dataset_id": key,"versions": [selector["version"] for selector,_ in values]}
                   for key,values in sorted(by_id.items()) if len({digest for _,digest in values}) > 1]
    duplicates = [{"data_sha256": digest,"releases": versions}
                  for digest,versions in sorted(by_sha.items()) if len(versions)>1]
    duplicate_of = {(item["dataset_id"],item["version"]): values[0] for values in by_sha.values() for item in values[1:]}

    datasets, groups = [], []
    total_keys = _Distinct()
    total_records_with = Counter()
    unique_summaries = []
    groups_total = 0
    skip = offset
    shared_source = shared_raw = False
    seen_raw = set()
    warnings = []
    for info in infos:
        selector = {k:info[k] for k in ("dataset_id","version")}
        duplicate = duplicate_of.get((info["dataset_id"],info["version"]))
        include = duplicate is None and not ambiguities
        path = library._filename(selector)
        with closing(library._read(path)) as db:
            if library._info(db, path) != info:
                _fail("REFERENCE_DATASET_INVALID", "Справочник изменился при подсчёте покрытия.")
            summary = _records_and_slots(db, filters)
            dims, limited = _dimension_counts(db, filters)
            fields, fields_limited = _field_counts(db, filters)
            keys, record_sources = _label_counts(db, info, filters)
            summary.update(keys.summary(), records_with_sample_label=record_sources["records_with_sample_label"],
                           records_without_sample_label=record_sources["records_without_sample_label"],
                           provenance_key_record_counts={k:v for k,v in sorted(record_sources.items())
                                                         if not k.startswith("records_")},
                           dimensions=dims, dimension_truncated_fields=limited,
                           analyte_fields=fields, analyte_fields_truncated=fields_limited)
            item = {**info,"coverage":summary,"included_in_totals":include,"exportable":_exportable(info)}
            if duplicate:
                item["duplicate_of"] = duplicate
            _extend_bounded(datasets,[item])
            count = _group_count(db, filters)
            groups_total += count
            if skip >= count:
                skip -= count
            elif len(groups) < limit:
                _extend_bounded(groups, _groups(db, filters, selector, include, limit-len(groups), skip))
                skip = 0
            if include:
                if keys.by_kind["source_dois"] & total_keys.by_kind["source_dois"]:
                    shared_source = True
                for origin in keys.by_kind["origin_keys"] & total_keys.by_kind["origin_keys"]:
                    total_keys.add("origin_overlaps",origin)
                total_keys.merge(keys)
                total_records_with.update(record_sources)
                unique_summaries.append(summary)
                metadata=info.get("source_metadata") or {}
                raw=info.get("raw_sha256") or metadata.get("original_raw_sha256")
                if isinstance(raw,str) and DIGEST.fullmatch(raw):
                    if raw in seen_raw:
                        shared_raw=True
                    seen_raw.add(raw)
    if duplicates:
        warnings.append("identical_content_deduplicated_in_totals")
    if ambiguities:
        warnings.append("multiple_versions_require_explicit_selection_for_totals")
    if len(infos)>1:
        warnings.append("cross_dataset_overlap_not_verified")
    if inventory and inventory["unavailable"]:
        warnings.append("unavailable_installed_datasets")
    if shared_source:
        warnings.append("shared_source_doi_not_independent_publications")
    if shared_raw:
        warnings.append("shared_original_source_not_independent_assays")
    if total_keys.number("origin_overlaps"):
        warnings.append("explicit_origin_overlap")
    if total_keys.overflow or any(item["coverage"]["distinct_counts_limited"] for item in datasets):
        warnings.append("distinct_count_limit")
    totals=None
    if not ambiguities:
        totals=_combine_total_counts(unique_summaries)
        dims, limited=_combined_dimensions(unique_summaries)
        fields, fields_limited=_combined_field_counts(unique_summaries)
        totals.update(total_keys.summary(), records_with_sample_label=total_records_with["records_with_sample_label"],
                      records_without_sample_label=total_records_with["records_without_sample_label"],
                      provenance_key_record_counts={k:v for k,v in sorted(total_records_with.items())
                                                    if not k.startswith("records_")},
                      dimensions=dims,dimension_truncated_fields=limited,
                      analyte_fields=fields,analyte_fields_truncated=fields_limited,
                      unique_content_releases=len(unique_summaries))
    result={"schema_version":1,"discovery_vocabulary_version":DISCOVERY_VOCABULARY_VERSION,"datasets":datasets,"groups":groups,"groups_total":groups_total,
            "limit":limit,"offset":offset,"filters":filters,"totals":totals,
            "identical_content_releases":duplicates,"ambiguous_dataset_ids":ambiguities,
            "unavailable":inventory["unavailable"] if inventory else [],"warnings":warnings,
            "caveats":CAVEATS,"counts_scope":"actual_reference_records_by_pinned_dataset_version"}
    encoded = _json(result).encode("utf-8")
    if len(encoded)>MAX_RESPONSE_BYTES:
        _fail("REFERENCE_RESULT_LIMIT","Слишком большой объём каталога. Сузьте выборку.")
    if cacheable and len(encoded) + len(cache_key.encode("utf-8")) <= MAX_COVERAGE_CACHE_BYTES:
        _COVERAGE_CACHE[cache_key] = encoded
        _COVERAGE_CACHE.move_to_end(cache_key)
        while len(_COVERAGE_CACHE) > MAX_COVERAGE_CACHE or sum(
                len(k.encode("utf-8")) + len(v) for k,v in _COVERAGE_CACHE.items()) > MAX_COVERAGE_CACHE_BYTES:
            _COVERAGE_CACHE.popitem(last=False)
    return result

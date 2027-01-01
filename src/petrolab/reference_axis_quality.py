"""Opt-in diagnostics of exact raw reference-axis eligibility.

No recalculation, conversion, inferred iron basis or cross-method pooling.
Uses the same authoritative per-record matching and SQL eligibility count as
the raw reference overlay. Ternary geometry uses the same coordinate rule.
"""
from __future__ import annotations

from collections import Counter
from contextlib import closing
import re

from .plot_data import _ternary_coordinates
from .reference_library import (
    FE_FORMS, MAX_RESPONSE_BYTES, _fail, _json, _manifest_overlap, _obj, _parse,
)

MAX_DIAGNOSTIC_RECORDS = 100_000
MAX_DIAGNOSTIC_BYTES = 512 * 1024**2  # cumulative JSON scan budget
MAX_CONTEXT_KEYS = 256
EXAMPLE_LIMIT = 3

def _refined_status(record, axis, match):
    # Existing matching treats no exact field+unit as missing. Explain when
    # another explicitly reported unit or iron field exists without converting.
    status = match["status"]
    if status != "missing":
        return status
    field,unit=axis
    if any(m["field"]==field and m["unit"]!=unit for m in record["measurements"]):
        return "unit_mismatch"
    if field in FE_FORMS and any(m["field"] in FE_FORMS and m["field"]!=field for m in record["measurements"]):
        return "other_iron_field"
    return status


class _Contexts:
    """Bound distinct context memory; capped breakdown is unavailable, not approximate."""
    def __init__(self):
        self.by_context={}
        self.limited=False

    def add(self,key,eligible=True):
        if self.limited:return
        if key not in self.by_context and len(self.by_context)>=MAX_CONTEXT_KEYS:
            self.by_context.clear();self.limited=True;return
        counts=self.by_context.setdefault(key,Counter())
        counts["total"]+=1
        counts["eligible" if eligible else "excluded"]+=1

    def result(self, label):
        if self.limited:return None
        return [{**dict(zip(label,key)),"total":counts["total"],"plottable_total":counts["eligible"],"excluded_count":counts["excluded"]}
                for key,counts in sorted(self.by_context.items(),key=lambda item:tuple((v is not None,v or "") for v in item[0]))]


def _diagnose_dataset(library, db, info, selector, filters, axes, kind, expected, numeric, byte_budget):
    total=eligible=axis_numeric=0
    by_axis=[Counter() for _ in axes]
    primary=Counter(); flags=Counter(); examples={}
    row_methods=_Contexts(); measurement_contexts=_Contexts()
    sql,args=library._where(filters)
    for result in db.execute("SELECT a.record_json"+sql+" ORDER BY a.id",args):
        byte_budget[0]+=len(result[0].encode("utf-8"))
        if byte_budget[0]>MAX_DIAGNOSTIC_BYTES:
            _fail("REFERENCE_AXIS_QUALITY_LIMIT","Слишком большой объём исходных записей для полной диагностики. Сузьте выборку.",
                  maximum_bytes=MAX_DIAGNOSTIC_BYTES,bytes_at_least=byte_budget[0])
        row=_parse(result[0])
        total+=1
        matches=library._matched(row,axes)
        statuses=[_refined_status(row,axis,match) for axis,match in zip(axes,matches)]
        for counter,status in zip(by_axis,statuses):
            counter[status]+=1
        reason=next((status for status in statuses if status!="numeric"),None)
        row_flags={status for status in statuses if status!="numeric"}
        if reason is None:
            axis_numeric+=1
            if kind=="ternary":
                values=[match["value"] for match in matches]
                if _ternary_coordinates(values) is None:
                    reason="negative_component" if min(values)<0 else "zero_component_sum"
                    row_flags.add(reason)
        plotted=reason is None
        row_methods.add((row.get("method"),),plotted)
        if plotted:
            eligible+=1
            measurement=matches[0]["measurement"]
            measurement_contexts.add((measurement.get("method"),measurement.get("measurement_set")))
        else:
            primary[reason]+=1
            flags.update(row_flags)
            group=examples.setdefault(reason,[])
            if len(group)<EXAMPLE_LIMIT:
                group.append({key:row.get(key) for key in ("source_record_id","source_locator","reference_doi","phase_original","method")})
    if total!=expected or axis_numeric!=numeric or sum(primary.values())!=total-eligible:
        _fail("REFERENCE_AXIS_QUALITY_INVALID","Диагностика не совпала с точным отбором справочных осей.")
    return {**selector,
            "title":info["title"],"doi":info.get("doi"),"data_sha256":info["data_sha256"],"content_sha256":info["content_sha256"],
            "domain":filters["domain"],"observation_kind":filters["observation_kind"],
            "total":total,"eligible_axes_total":axis_numeric,"plottable_total":eligible,"excluded_count":total-eligible,
            "axis_status_counts":[{"field":field,"unit":unit,"status_counts":dict(sorted(counter.items()))}
                                  for (field,unit),counter in zip(axes,by_axis)],
            "primary_exclusion_counts":dict(sorted(primary.items())),
            "exclusion_reason_counts":dict(sorted(flags.items())),
            "row_method_counts":row_methods.result(("method",)),
            "eligible_measurement_contexts":measurement_contexts.result(("method","measurement_set")),
            "row_method_breakdown_limited":row_methods.limited,"measurement_context_breakdown_limited":measurement_contexts.limited,
            "primary_reason_examples":{key:examples[key] for key in sorted(examples)}}


def axis_quality(library, params):
    _obj(dict(params),{"datasets","axes","kind"},{"filters"})
    kind=params["kind"]
    if kind not in {"binary","ternary"}:
        _fail("REFERENCE_AXIS_QUALITY_UNSUPPORTED","Диагностика поддерживает исходные бинарные и тройные оси.")
    selectors,filters,axes=library._query_args({k:v for k,v in params.items() if k!="kind"})
    if len(axes)!=(2 if kind=="binary" else 3) or any(
            field in {"Total","Mg#","Cr#"} or field.startswith("ε") or re.search(r"\((?:0|t|i)\)$",field)
            for field,_ in axes):
        _fail("REFERENCE_AXIS_QUALITY_UNSUPPORTED","Нужны точные измеренные оси без расчётных показателей.")
    infos=[];summaries=[];byte_budget=[0]
    total=eligible=axis_numeric=0
    primary=Counter();flags=Counter();status_counters=[Counter() for _ in axes]
    for selector in selectors:
        path=library._filename(selector)
        with closing(library._read(path)) as db:
            info=library._info(db,path);infos.append(info)
            _manifest_overlap(infos)
            count,numeric=library._counts_verified(db,info,filters,axes)
            if total+count>MAX_DIAGNOSTIC_RECORDS:
                _fail("REFERENCE_AXIS_QUALITY_LIMIT","Слишком большая выборка для полной диагностики. Сузьте её по фазе, методу или набору.",
                      maximum=MAX_DIAGNOSTIC_RECORDS,count_at_least=total+count)
            summary=_diagnose_dataset(library,db,info,selector,filters,axes,kind,count,numeric,byte_budget)
            summaries.append(summary)
            total+=count;eligible+=summary["plottable_total"];axis_numeric+=numeric
            primary.update(summary["primary_exclusion_counts"]);flags.update(summary["exclusion_reason_counts"])
            for counter,axis in zip(status_counters,summary["axis_status_counts"]):counter.update(axis["status_counts"])
    result={"schema_version":1,"kind":kind,"datasets":selectors,"filters":filters,
            "axes":[{"field":field,"unit":unit} for field,unit in axes],
            "total":total,"eligible_axes_total":axis_numeric,"plottable_total":eligible,"excluded_count":total-eligible,
            "primary_exclusion_counts":dict(sorted(primary.items())),"exclusion_reason_counts":dict(sorted(flags.items())),
            "primary_reason_basis":"first_invalid_axis_in_requested_order_then_geometry",
            "exclusion_reason_counts_overlap":True,"axis_status_counts":[{"field":field,"unit":unit,"status_counts":dict(sorted(counter.items()))}
                 for (field,unit),counter in zip(axes,status_counters)],
            "eligibility_basis":"exact_reported_field_unit_unique_measured_same_context",
            "counts_scope":"reference_filtered_observations_not_independent_samples",
            "project_method_equivalence_established":False,
            "example_limit_per_primary_reason":EXAMPLE_LIMIT,"dataset_counts":summaries,
            "warnings":_manifest_overlap(infos)}
    if len(_json(result).encode("utf-8"))>MAX_RESPONSE_BYTES:
        _fail("REFERENCE_RESULT_LIMIT","Слишком большой объём диагностики. Сузьте выборку.")
    return result

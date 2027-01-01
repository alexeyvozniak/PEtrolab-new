"""Versioned read-only whole-rock normalization. All derived numbers remain separate from observations."""
from math import fsum

from .rock_measurement_snapshot import _axis_observation, read_rock_measurement_snapshot
from .statistics_service import _fingerprint
from .trace_patterns import PATTERN_ORDERS, normalized_pattern_value, pattern_coordinates, pattern_reference


_BASE = ("SiO2", "TiO2", "Al2O3", "MnO", "MgO", "CaO", "Na2O", "K2O", "P2O5")
_FE = {"as_reported_FeOt": ("FeOt",), "as_reported_Fe2O3t": ("Fe2O3t",),
       "as_reported_separate_FeO_Fe2O3": ("FeO", "Fe2O3")}
_IRON_FORMS = frozenset(f for fields in _FE.values() for f in fields)
_DIAGNOSTICS = ("LOI", "CO2", "H2O", "H2O+", "H2O-", "Total")
_SCOPE = ("source_id", "sheet_name", "block_id", "basis_note")
_VERSION = "1.0.0"


def _known(value):
    return isinstance(value, str) and value.strip().casefold() not in {
        "", "unknown", "unreported", "неизвестно", "не указан"}


def _parameters(cohort, options):
    if (not isinstance(cohort, dict) or set(cohort) != set(_SCOPE)
            or not all(_known(cohort[k]) for k in _SCOPE)):
        raise ValueError("reviewed_whole_rock_source_sheet_block_and_basis_required")
    if not isinstance(options, dict) or not _known(options.get("method")) or not (
            options.get("measurement_set") is None or _known(options["measurement_set"])):
        raise ValueError("explicit_method_and_measurement_set_required")
    common = {"kind", "method", "measurement_set"}
    kind = options.get("kind")
    if isinstance(kind, str) and kind in PATTERN_ORDERS:
        fields = options.get("fields")
        if (set(options) != common | {"fields", "reference_id"} or not isinstance(fields, list)
                or not 2 <= len(fields) <= len(PATTERN_ORDERS[kind]) or not _known(options.get("reference_id"))):
            raise ValueError("explicit_ordered_elements_and_versioned_reference_required")
        reference = pattern_reference(kind, fields, options["reference_id"])
        return fields, fields, reference
    if kind == "major_sum_100":
        if (set(options) != common | {"iron_basis"} or not isinstance(options["iron_basis"], str)
                or options["iron_basis"] not in _FE):
            raise ValueError("explicit_reported_iron_basis_required")
        fields = [*_BASE, *_FE[options["iron_basis"]]]
        # Include all iron forms and diagnostic volatiles/analytical total as evidence, never as
        # implicit substitutes, inferred sums, or a denominator of '100 - LOI'.
        observed_fields = [*_BASE, "FeOt", "Fe2O3t", "FeO", "Fe2O3", *_DIAGNOSTICS]
        return fields, observed_fields, None
    raise ValueError("unsupported_rock_normalization")


def _scope_reasons(context, cohort):
    reasons = []
    if not context["sample_id"] or context["association_status"] != "linked":
        reasons.append("no_confirmed_sample")
    if context["domain"] != "whole-rock" or context["domain_revision"] < 1:
        reasons.append("not_confirmed_whole_rock")
    if any(context[k] != cohort[k] for k in _SCOPE[:3]):
        reasons.append("different_source_sheet_or_block")
    return reasons


def _observed(rows, field, units, options):
    same = [m for m in rows if m["canonical_field"] == field]
    matched = [m for m in same if m["unit"] in units and m["method"] == options["method"]
               and m["measurement_set"] == options["measurement_set"]]
    selected_ids = {m["measurement_id"] for m in matched}
    others = [m["measurement_id"] for m in same if m["measurement_id"] not in selected_ids]
    if len(matched) == 1:
        obs = _axis_observation(matched, (field, matched[0]["unit"], options["measurement_set"], options["method"]))
        if field in _IRON_FORMS:
            # Older project import metadata may have labelled FeO* or Fe2O3(T)
            # as a split oxide. Do not treat a total-iron header as measured
            # valence or repair a previously stored measurement implicitly.
            from .formula_service import _source_total_iron_mismatch
            if mismatch := _source_total_iron_mismatch(matched[0]):
                obs.update(value=None, reason="original_header_iron_mismatch",
                           iron_source_evidence=mismatch)
        if obs["value"] is not None and obs["value"] < 0:
            obs.update(value=None, reason="negative_concentration")
    else:
        obs = {"reason": "ambiguous_measurements" if matched else ("unit_method_or_set_mismatch" if same else "missing"),
               "value": None, "measurement_ids": [m["measurement_id"] for m in matched]}
    return {**obs, "field":field, "input_unit": matched[0]["unit"] if len(matched)==1 else None,
            "other_measurement_ids":others}


def _trace(rows, fields, reference, options):
    values = []
    vertices = []
    for i, element in enumerate(fields):
        obs = _observed(rows, element, {"ppm","ppb"}, options)
        raw, ref = obs["value"], reference["concentrations"][element]
        display = normalized_pattern_value(raw, obs["input_unit"], ref)
        derived = 0. if raw == 0 else display
        reason = "ratio_out_of_numeric_range" if raw is not None and raw > 0 and derived is None else obs["reason"]
        # Measured 0 => quantitative ratio 0 but cannot appear on a log axis.
        status = "zero_on_log_axis" if derived == 0 else reason
        values.append({**obs, "ratio":derived, "reference_ppm":ref, "reason":reason})
        vertices.append({"element":element, "u":i/(len(fields)-1), "v":None, "ratio":display,
                         "status":status or "numeric", "measurement_ids":obs["measurement_ids"]})
    return {"values":values, "vertices":vertices}


def _major(rows, fields, options):
    values = [_observed(rows, f, {"wt.%"}, options) for f in fields]
    for v in values:
        if v["value"] is not None and v["value"] > 100:
            v.update(value=None, reason="oxide_exceeds_100_wt_percent")
    reasons = [v["field"]+":"+v["reason"] for v in values if v["reason"]]
    total = None if reasons else fsum(v["value"] for v in values)
    if total == 0:
        reasons.append("zero_denominator")
    # No analytical tolerance has been declared. Report the observed excess, small or
    # large, without inventing a QC rejection cutoff or assuming a dry basis.
    warnings = ([{"code":"measured_oxide_sum_above_100_wt_pct", "measured_sum_wt_pct":total,
                  "excess_wt_pct":total-100., "interpretation":"review_original_basis_units_and_source"}]
                if total is not None and total > 100. else [])
    for v in values:
        v["closed_pct"] = None if reasons else (100. * v["value"]) / total
    return {"values":values, "measured_sum_wt_pct":total, "exclusions":reasons, "warnings":warnings,
            "diagnostic_measurements_not_in_sum":{
                f:[m["measurement_id"] for m in rows if m["canonical_field"] == f]
                for f in _DIAGNOSTICS},
            "other_iron_measurements_not_in_sum":[m["measurement_id"] for m in rows
                if m["canonical_field"] in {"FeOt","Fe2O3t","FeO","Fe2O3"}-set(fields)]}


def review_rock_normalization(database_path, requested, cohort, options):
    """Return snapshot with linked Sample/Analysis/Measurement evidence and optional log-plot series."""
    fields, read_fields, ref = _parameters(cohort, options)
    selection, contexts, measurements = read_rock_measurement_snapshot(database_path, requested, read_fields,
                                                                     include_source_header=ref is None)
    audit, results, series = [], [], []
    for aid in sorted(selection["analysis_ids"]):
        ctx, data = contexts[aid], measurements.get(aid, [])
        why = _scope_reasons(ctx, cohort)
        audit.append({"analysis_id":aid, "context":ctx, "source_measurements":data, "scope_exclusions":why})
        if why:
            continue
        identifiers = {"analysis_id":aid, "sample_id":ctx["sample_id"], "source_id":ctx["source_id"]}
        if ref:
            result = _trace(data,fields,ref,options)
            vertices = result.pop("vertices")
            has_quant = any(v["ratio"] is not None for v in result["values"])
            drawable = any(v["ratio"] is not None for v in vertices)
            result.update(drawable_on_log=drawable, exclusions=[] if has_quant else ["no_valid_normalized_values"])
            if drawable:
                series.append({**identifiers, "vertices":vertices})
        else:
            result = _major(data,fields,options)
        results.append({**identifiers, **result})
    method = {"method_id":"rocks.normalize."+options["kind"], "version":_VERSION if ref else "1.0.2",
              "definition":"element_concentration_divided_by_versioned_reference_in_ppm" if ref else
              "100_times_measured_oxide_divided_by_sum_of_complete_named_measured_oxide_suite",
              "fields":fields,
              "output_unit":"dimensionless_reference_ratio" if ref else "percent_of_named_measured_oxide_sum",
              "warnings": ["zero_is_not_drawable_on_log_axis", "no_interpolation_over_missing_elements"] if ref else
                          ["closed_named_subset_not_bulk_anhydrous_total", "closure_can_induce_correlations",
                           "loi_and_co2_not_added_or_subtracted"]}
    inputs = {"selection":selection, "cohort":cohort, "options":options,"reference":ref,"analysis_audit":audit}
    return {"method":method, "method_fingerprint":_fingerprint(method), "input":inputs,
            "input_fingerprint":_fingerprint(inputs),"results":results,
            "counts":{"selected_analyses":len(audit),"in_scope_analyses":len(results),
                      "calculated_analyses":sum(not r["exclusions"] for r in results)},
            "pattern_plot":{"series":series,"y_ticks":pattern_coordinates(series)} if ref else None}

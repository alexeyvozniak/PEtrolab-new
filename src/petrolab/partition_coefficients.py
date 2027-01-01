"""Mass-concentration distribution ratios for explicit mineral–melt pairs.

A deterministic divider, not a mineral/melt equilibrium or petrogenetic model.
"""
from copy import deepcopy
from math import hypot, isfinite, sqrt
import re

from .analyte_dictionary import ELEMENTS
from .statistics_service import _fingerprint

_METHOD = "partition.mineral_melt.concentration_ratio"
_VERSION = "1.0.0"
_UNITS = {"wt.%": 100.0, "ppm": 1_000_000.0, "ppb": 1_000_000_000.0}
_BASES = {"element_mass", "same_reported_oxide_mass"}
_MEASURED_KINDS = {"measured", "within_run_mean"}
_VALUE_KINDS = _MEASURED_KINDS | {"user_supplied", "source_derived", "cross_run_aggregate", "unknown"}
_QUALIFIERS = {None, "missing", "below_detection_limit", "not_determined", "not_applicable", "unresolved"}
_UNCERTAINTY_KINDS = {"standard_uncertainty_1sigma", "expanded_uncertainty_k2", "replicate_sd"}
_NUMBER = re.compile(r"[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?")
_REFERENCE = "https://doi.org/10.1007/s00410-021-01831-3"


def _keys(record, required, optional=()):
    if not isinstance(record, dict) or not set(required) <= record.keys() or record.keys() - (set(required) | set(optional)):
        raise ValueError("partition_input_fields")


def _text(value, label, maximum=1000):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(label)
    return value


def _number(value, label):
    if type(value) not in (int, float) or (type(value) is int and value.bit_length() > 1023) or not isfinite(value):
        raise ValueError(label)
    return float(value)


def _token_number(raw):
    if not isinstance(raw, str) or not _NUMBER.fullmatch(raw.strip()):
        return None
    text = raw.strip().replace(",", ".")
    result = float(text)
    if not isfinite(result) or (result == 0 and any(x in "123456789" for x in re.split("[eE]", text)[0])):
        return None
    return result


def catalog():
    return {"method_id": _METHOD, "version": _VERSION, "units": list(_UNITS), "bases": sorted(_BASES), "elements": sorted(ELEMENTS),
            "pair_modes": ["paired_experiment", "manual_pair"], "melt_material": ["melt", "quenched_glass"],
            "uncertainty_kinds": sorted(_UNCERTAINTY_KINDS), "source": _REFERENCE,
            "formula": "D_i = C_i(mineral) / C_i(melt); mass basis",
            "warnings": ["same_composition_basis_and_units_required", "not_a_predictive_partition_model"]}


def _pair(pair):
    _keys(pair, ("mode", "pair_id", "reference", "mineral_phase", "melt_material", "conditions_note",
                 "pairing_confirmed", "equilibrium_assumed"))
    for name in ("pair_id", "reference", "mineral_phase"):
        _text(pair[name], name)
    if pair["conditions_note"] is not None:
        _text(pair["conditions_note"], "conditions_note")
    if pair["mode"] not in ("manual_pair", "paired_experiment"):
        raise ValueError("pair_mode")
    if pair["melt_material"] not in ("melt", "quenched_glass"):
        raise ValueError("actual_melt_or_quenched_glass_required_not_whole_rock")
    if pair["pairing_confirmed"] is not True or type(pair["equilibrium_assumed"]) is not bool:
        raise ValueError("explicit_pairing_and_equilibrium_assumption_required")


def _uncertainty(item, unit):
    if item is None:
        return None
    _keys(item, ("value", "kind", "unit"), ("raw_token",))
    if item["unit"] != unit or not isinstance(item["kind"], str) or item["kind"] not in _UNCERTAINTY_KINDS:
        raise ValueError("uncertainty_kind_or_unit")
    if _number(item["value"], "uncertainty") < 0:
        raise ValueError("uncertainty")
    if item.get("raw_token") is not None:
        _text(item["raw_token"], "uncertainty_raw_token")
    return item


def _observation(item, element):
    _keys(item, ("pair_id", "source_locator", "value", "unit", "basis", "basis_label", "value_kind",
                 "raw_token", "qualifier", "detection_limit", "uncertainty"))
    for name in ("pair_id", "source_locator", "basis_label"):
        _text(item[name], name)
    unit, basis = item["unit"], item["basis"]
    if not isinstance(unit, str) or unit not in _UNITS or not isinstance(basis, str) or basis not in _BASES:
        raise ValueError("concentration_unit_or_basis")
    if basis == "element_mass" and item["basis_label"] != element:
        raise ValueError("element_mass_basis_requires_exact_element")
    if (not isinstance(item["value_kind"], str) or item["value_kind"] not in _VALUE_KINDS
            or (item["qualifier"] is not None and not isinstance(item["qualifier"], str)) or item["qualifier"] not in _QUALIFIERS):
        raise ValueError("concentration_kind_or_qualifier")
    raw = item["raw_token"]
    if raw is not None and not isinstance(raw, str):
        raise ValueError("raw_token")
    limit = item["detection_limit"]
    if limit is not None and not 0 < (limit := _number(limit, "detection_limit")) <= _UNITS[unit]:
        raise ValueError("detection_limit")
    qualifier, value = item["qualifier"], item["value"]
    reason = None
    if qualifier is None:
        value = _number(value, "concentration")
        if _token_number(raw) != value:
            reason = "raw_token_numeric_value_mismatch"
        elif not 0 <= value <= _UNITS[unit]:
            reason = "concentration_outside_mass_domain"
    elif value is not None:
        raise ValueError("qualified_concentration_must_not_be_quantified")
    if qualifier == "below_detection_limit" and isinstance(raw, str) and raw.strip().startswith("<"):
        inline = _token_number(raw.strip()[1:])
        if inline is not None:
            if inline <= 0 or inline > _UNITS[unit] or (limit is not None and limit != inline):
                reason = "inconsistent_detection_limit"
            else:
                limit = inline  # explicitly reported bound, not a substituted concentration
    _uncertainty(item["uncertainty"], unit)
    return value, limit, reason


def _uncertainty_model(value):
    if value is None:
        return
    _keys(value, ("quantity", "correlation"))
    if value["quantity"] not in ("standard_uncertainty", "replicate_sd_dispersion"):
        raise ValueError("uncertainty_quantity")
    if not -1 <= _number(value["correlation"], "uncertainty_correlation") <= 1:
        raise ValueError("uncertainty_correlation")


def _sigma(value, quantity):
    if value is None:
        return None
    kind = value["kind"]
    if quantity == "replicate_sd_dispersion":
        return float(value["value"]) if kind == "replicate_sd" else None
    if kind == "standard_uncertainty_1sigma":
        return float(value["value"])
    if kind == "expanded_uncertainty_k2":
        return float(value["value"]) / 2
    return None


def _ratio_uncertainty(ratio, denominator, mineral, melt, model):
    if model is None:
        return None, "uncertainty_model_not_selected"
    quantity = model["quantity"]
    a = _sigma(mineral["uncertainty"], quantity)
    b = _sigma(melt["uncertainty"], quantity)
    if a is None or b is None:
        return None, "missing_or_incompatible_concentration_uncertainty"
    rho = model["correlation"]
    # First-order propagation JΣJᵀ with explicit correlation. The derivative
    # form also permits an explicitly measured zero numerator.
    d_min = a / denominator
    d_melt = ratio * (b / denominator) if ratio else 0.0
    sd = hypot(d_min - rho * d_melt, sqrt(max(0.0, 1 - rho * rho)) * d_melt)
    if not isfinite(sd):
        return None, "uncertainty_out_of_numeric_range"
    return {"value": sd, "unit": "ratio", "quantity": quantity, "correlation": rho,
            "kind": "linearized_1sigma" if quantity == "standard_uncertainty" else "linearized_dispersion_only"}, "calculated"


def _reported_d(item):
    if item is None:
        return
    _keys(item, ("value", "raw_token", "source_locator"), ("uncertainty_note",))
    value = _number(item["value"], "reported_D")
    if value < 0 or _token_number(item["raw_token"]) != value:
        raise ValueError("reported_D")
    _text(item["source_locator"], "reported_D_source")
    if item.get("uncertainty_note") is not None:
        _text(item["uncertainty_note"], "reported_D_uncertainty_note")


def _row(pair, row):
    _keys(row, ("element", "mineral", "melt", "uncertainty_model"), ("reported_d",))
    element = row["element"]
    if not isinstance(element, str) or element not in ELEMENTS:
        raise ValueError("exact_canonical_element_required")
    mineral, melt = row["mineral"], row["melt"]
    cmin, min_limit, min_reason = _observation(mineral, element)
    cmelt, melt_limit, melt_reason = _observation(melt, element)
    _uncertainty_model(row["uncertainty_model"])
    _reported_d(row.get("reported_d"))
    result = {"element": element, "status": "excluded", "reason": None, "value": None, "unit": "ratio",
              "value_kind": "calculated", "bound": None, "uncertainty": None, "uncertainty_status": "not_numeric",
              "input": deepcopy(row), "warnings": [], "reported_d_not_used": deepcopy(row.get("reported_d")),
              "effective_limits": {"mineral": min_limit, "melt": melt_limit}}
    reason = min_reason or melt_reason
    if not reason and (mineral["pair_id"] != pair["pair_id"] or melt["pair_id"] != pair["pair_id"]):
        reason = "different_experiment_pairs"
    if not reason and mineral["unit"] != melt["unit"]:
        reason = "different_concentration_units"
    if not reason and (mineral["basis"], mineral["basis_label"]) != (melt["basis"], melt["basis_label"]):
        reason = "different_element_or_oxide_basis"
    kinds = {mineral["value_kind"], melt["value_kind"]}
    accepted = _MEASURED_KINDS if pair["mode"] == "paired_experiment" else _MEASURED_KINDS | {"user_supplied"}
    if not reason and not kinds <= accepted:
        reason = "not_quantified_concentrations_of_this_pair"
    if "within_run_mean" in kinds:
        result["warnings"].append("ratio_of_within_run_means_not_mean_of_pointwise_ratios")
    if pair["mode"] == "manual_pair":
        result["warnings"].append("pairing_and_values_manually_supplied_not_verified")
    if mineral["basis"] == "same_reported_oxide_mass":
        result["warnings"].append("same_oxide_mass_factor_cancels_no_conversion_performed")
    if not reason and melt["qualifier"]:
        reason = "melt_" + melt["qualifier"]
    if not reason and cmelt == 0:
        reason = "zero_melt_denominator"
    if not reason and mineral["qualifier"]:
        if mineral["qualifier"] == "below_detection_limit" and min_limit is not None and cmelt > 0:
            limit = min_limit / cmelt
            if isfinite(limit) and limit > 0:
                result.update(status="upper_bound", reason="mineral_below_detection_limit", bound={"operator":"<","value":limit},
                              uncertainty_status="not_propagated_for_bound")
                result["warnings"].append("upper_bound_conditional_on_nominal_melt_concentration")
                return result
        reason = "mineral_" + mineral["qualifier"]
    if reason:
        result["reason"] = reason
        return result
    ratio = cmin / cmelt
    if not isfinite(ratio) or (cmin > 0 and ratio == 0):
        result["reason"] = "ratio_out_of_numeric_range"
        return result
    uncertainty, status = _ratio_uncertainty(ratio, cmelt, mineral, melt, row["uncertainty_model"])
    result.update(status="numeric", value=ratio, uncertainty=uncertainty, uncertainty_status=status)
    if ratio == 0:
        result["warnings"].append("explicit_zero_not_plottable_on_log_axis")
    if uncertainty and uncertainty["kind"] == "linearized_dispersion_only":
        result["warnings"].append("replicate_dispersion_is_not_standard_uncertainty_or_published_D_error")
    return result


def calculate(params):
    """Review independently declared concentration pairs. No project/database write."""
    _keys(params, ("pair", "rows"))
    pair = params["pair"]
    _pair(pair)
    rows = params["rows"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 200:
        raise ValueError("partition_rows")
    results = [_row(pair, row) for row in rows]
    if len({r["element"] for r in results}) != len(results):
        raise ValueError("one_row_per_element_in_explicit_pair")
    return {"method_id": _METHOD, "version": _VERSION, "input_fingerprint": _fingerprint(params),
            "pair": deepcopy(pair), "formula": catalog()["formula"], "source": _REFERENCE,
            "interpretation": "conditional_equilibrium_partition_coefficient" if pair["equilibrium_assumed"]
                              else "apparent_mineral_melt_distribution_ratio",
            "warnings": ["not_a_predictive_partition_model", "pairing_equilibrium_and_material_not_independently_verified"],
            "results": results, "summary": {status: sum(r["status"] == status for r in results)
                                           for status in ("numeric", "upper_bound", "excluded")}}

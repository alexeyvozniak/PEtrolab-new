"""Exploratory Pearson sensitivity by linked Sample, without mutating project data.

Public review_sample_trend returns a self-contained, JSON-serializable snapshot.
Pass two measured axis descriptors and one explicitly reviewed cohort (see docs).
No automatic stripping, imputation, unit/basis conversion or cross-analysis joins.
"""
from collections import defaultdict
from copy import deepcopy
from decimal import Decimal, localcontext
import re
from statistics import mean
import unicodedata

from .analyte_dictionary import ELEMENTS, recognize_analyte
from .clean_table import VALID_MEASUREMENT_UNITS
from .import_preview import ImportCommandError
from .plot_data import _axis_key
from .rock_measurement_snapshot import _axis_observation, read_rock_measurement_snapshot
from .statistics_service import _fingerprint

METHOD = {"method_id": "statistics.trend.leave_one_sample_out", "version": "1.0.1",
          "coefficient": "Pearson", "min_linked_samples_per_estimate": 3,
          "policies": ["equal_sample_paired_mean", "equal_analysis"],
          "pairing": "same analysis only; unique measured x and y",
          "range": "min/max defined omitted-Sample coefficients; not a confidence interval",
          "scope": "one reviewed source/sheet/block, domain, and basis; mineral also requires exact reported mineral"}
_CONTEXT = ("source_id", "sheet_name", "block_id", "domain")
_WARNINGS = ["exploratory_not_significance_or_genesis",
             "linked_samples_not_proof_of_statistical_independence",
             "concentration_closure_can_induce_correlation"]


def _moments_by_sample(groups):
    # Accumulate binary64 values as exact integers on one dyadic scale per
    # axis. Particularly important when subtracting an influential large sample:
    # floating-point subtraction of sums of squares can erase all residual variance.
    ratios = {sample: [(float(x).as_integer_ratio(), float(y).as_integer_ratio()) for x, y in pairs]
              for sample, pairs in groups.items()}
    dx = max((x[1] for pairs in ratios.values() for x, _ in pairs), default=1)
    dy = max((y[1] for pairs in ratios.values() for _, y in pairs), default=1)
    moments = {}
    for sample, pairs in ratios.items():
        sx = sy = sxx = syy = sxy = 0
        for (nx, qx), (ny, qy) in pairs:
            x, y = nx * (dx // qx), ny * (dy // qy)
            sx += x
            sy += y
            sxx += x*x
            syy += y*y
            sxy += x*y
        moments[sample] = (len(pairs), sx, sy, sxx, syy, sxy)
    return moments


def _estimate(moments, sample_count):
    n, sx, sy, sxx, syy, sxy = moments
    vx, vy = n*sxx - sx*sx, n*syy - sy*sy
    result = {"n_points": n, "n_samples": sample_count, "r": None}
    if sample_count < METHOD["min_linked_samples_per_estimate"]:
        return {**result, "reason": "insufficient_linked_samples"}
    if not vx or not vy:
        return {**result, "reason": "constant_" + ("both" if not vx and not vy else ("x" if not vx else "y"))}
    with localcontext() as ctx:
        ctx.prec = 40
        r = float(Decimal(n*sxy - sx*sy) / Decimal(vx*vy).sqrt())
    return {**result, "r": r, "reason": None}


def _sensitivity(groups):
    by_sample = _moments_by_sample(groups)
    total = tuple(map(sum, zip(*by_sample.values()))) if groups else (0,)*6
    full = _estimate(total, len(groups))
    folds = []
    for sample_id, omitted in sorted(by_sample.items()):
        estimate = _estimate(tuple(a-b for a, b in zip(total, omitted)), len(groups)-1)
        delta = estimate["r"] - full["r"] if full["r"] is not None and estimate["r"] is not None else None
        flip = ((estimate["r"] < 0 < full["r"] or full["r"] < 0 < estimate["r"]) if delta is not None else None)
        folds.append({"omitted_sample_id": sample_id, **estimate, "delta_r": delta, "sign_reversal": flip})
    rs = [item["r"] for item in folds if item["r"] is not None]
    return {"full": full, "leave_one_sample_out": folds, "defined_fold_count": len(rs),
            "r_range": [min(rs), max(rs)] if rs else None}


def _is_isotope_axis(field, unit):
    # A dimensionless ratio alone is NOT isotope evidence (e.g. elemental Rb/Sr).
    if unit.strip().casefold() == "epsilon":
        return True
    normalized = unicodedata.normalize("NFKC", field).strip()
    result = recognize_analyte(normalized)
    if result["confidence"] == "deterministic_parser":
        canonical = result["canonical_field"] or ""
        if canonical[:1].isdigit() or canonical.startswith(("ε", "δ", "Δ")):
            return True
    # Guard explicit nuclides even for hand-mapped fields with a decorated basis
    # such as "(87Sr/86Sr)initial" which isn't an exact canonical spelling.
    if re.match(r"(?:[εϵ϶δΔ]|epsilon|delta)\s*[-_( ]*\s*(?:[0-9]|[A-Za-z])", normalized, flags=re.I):
        return True
    for symbol in re.findall(r"(?<![A-Za-z0-9])[0-9]{1,3}\s*[-^]?\s*([A-Z][a-z]?)(?![A-Za-z0-9])", normalized):
        if symbol in ELEMENTS:
            return True
    # Reverse mass notation occurs as Sr87/Sr86; never classify bare oxide
    # formulae such as SiO2 or ordinary element/element ratios as isotope axes.
    pair = re.search(r"(?<![A-Za-z])([A-Z][a-z]?)[- ]?([0-9]{1,3})\s*/\s*([A-Z][a-z]?)[- ]?([0-9]{1,3})(?![A-Za-z0-9])", normalized)
    return bool(pair and pair[1] in ELEMENTS and pair[3] in ELEMENTS)


def _validate(features, cohort):
    if not isinstance(features, list) or len(features) != 2:
        raise ValueError("two_measured_axes_required")
    keys = [_axis_key(feature) for feature in features]
    isotope_axes = [dict(axis=name, field=key[0], unit=key[1]) for name,key in zip(("x","y"),keys)
                    if _is_isotope_axis(key[0],key[1])]
    if isotope_axes:
        raise ImportCommandError("ISOTOPE_CONTEXT_REQUIRED",
            "Общий расчёт тренда не принимает изотопные оси: сначала проверьте материал и основу "
            "значения, а для начальных отношений и ε(t) также применимые возраст и эталон.",
            {"axes":isotope_axes, "generic_trend_available":False})
    if keys[0][0] == keys[1][0] or any(not key[3] or key[3].strip().casefold() in
                                       {"", "unknown", "unreported", "неизвестно", "не указан"} for key in keys):
        raise ValueError("distinct_fields_with_known_methods_required")
    if any(key[1] not in {*VALID_MEASUREMENT_UNITS, "epsilon", "permil"} for key in keys):
        raise ValueError("known_measured_axis_units_required")
    if (not isinstance(cohort, dict) or set(cohort) != {*_CONTEXT, "basis_note", "reported_mineral"}
            or any(not isinstance(cohort[k], str) or not cohort[k].strip() for k in (*_CONTEXT, "basis_note"))
            or cohort["domain"] not in {"whole-rock", "mineral", "other"}):
        raise ValueError("explicit_reviewed_cohort_required")
    if cohort["domain"] == "mineral":
        if not isinstance(cohort["reported_mineral"], str) or not cohort["reported_mineral"].strip():
            raise ValueError("reported_mineral_required")
    elif cohort["reported_mineral"] is not None:
        raise ValueError("unexpected_mineral_filter")
    return keys


def _snapshot(resolved, features, cohort, contexts, measurements):
    keys = _validate(features, cohort)
    used = defaultdict(list)
    audit = []
    for aid in sorted(resolved["analysis_ids"]):
        ctx, data = contexts[aid], measurements.get(aid, [])
        sample = ctx["sample_id"]
        reasons = []
        if not sample:
            reasons.append("no_linked_sample")
        if ctx["domain"] == "unknown":
            reasons.append("unconfirmed_analysis_domain")
        elif ctx["domain"] != cohort["domain"]:
            reasons.append("different_analysis_domain")
        if any(ctx[k] != cohort[k] for k in _CONTEXT[:3]):
            reasons.append("different_source_sheet_or_block")
        if cohort["domain"] == "mineral" and ctx["reported_mineral"] != cohort["reported_mineral"]:
            reasons.append("different_or_missing_reported_mineral")
        obs = [_axis_observation(data, key) for key in keys]
        reasons.extend(axis + ":" + item["reason"] for axis, item in zip(("x", "y"), obs) if item["reason"])
        audit.append({"analysis_id": aid, "context": ctx, "axes": obs, "source_measurements": data,
                      "exclusions": reasons})
        if not reasons:
            used[sample].append((obs[0]["value"], obs[1]["value"]))
    averaged = {sample: [(mean(x for x, _ in pairs), mean(y for _, y in pairs))] for sample, pairs in used.items()}
    estimation = {"equal_sample_paired_mean": _sensitivity(averaged), "equal_analysis": _sensitivity(used)}
    counts = {"selected_analyses": len(audit), "used_analyses": sum(map(len, used.values())),
              "linked_samples_used": len(used), "analyses_by_sample_used": {s: len(used[s]) for s in sorted(used)}}
    inputs = {"selection": resolved, "features": features, "cohort": cohort, "analysis_audit": audit}
    return {"method": deepcopy(METHOD), "method_fingerprint": _fingerprint(METHOD),
            "input_fingerprint": _fingerprint(inputs), "input": inputs, "counts": counts,
            "estimates": estimation, "warnings": list(_WARNINGS)}


def review_sample_trend(database_path, requested, features, cohort):
    """Read one consistent project snapshot; return snapshot suitable for JSON export.

    Cohort keys: source_id, sheet_name, block_id, domain, reported_mineral,
    basis_note (researcher's explicit confirmation/description, not inferred).
    Legacy installations need the rock registry migration. No rows are written.
    """
    _validate(features, cohort)
    resolved, contexts, measurements = read_rock_measurement_snapshot(database_path, requested, [f["field"] for f in features])
    return _snapshot(resolved, features, cohort, contexts, measurements)

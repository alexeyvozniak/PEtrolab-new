"""Scientific projection of literature rows onto exact, verified project axes.

Separate from the reference registry: no storage writes and never a project Analysis.
Pass axes from the freshly computed project projection, not client-only coordinates.
"""
from collections import defaultdict
from copy import deepcopy
from math import isfinite, isclose, fsum
import json
import re

from .analyte_dictionary import ELEMENTS
from .formula_service import (_method, _open_formula_run, _source_total_iron_mismatch, review_import_formula,
                              _FORMULA_COMPOSITION_FIELDS, _corrections, _effective_number)
from .import_preview import ImportCommandError
from .plot_data import _coordinate_axis, _coordinate_value
from .oxide_molar_ratio import molar_basis
from .statistics_service import _fingerprint
from .reference_formula_phase import project_phase_evidence, reference_phase_evidence

_VERSION = "1.0.0"
_FE_FORMS = {"FeO", "Fe2O3", "FeOt", "Fe2O3t"}
_FE_ALIASES = {"total_as_FeO": "FeOt", "total_as_Fe2O3": "Fe2O3t"}


def _context(measurement):
    return measurement.get("method"), measurement.get("measurement_set")


def _bridge(measurement):
    """Ephemeral quantitative adapter; preserve the immutable original in output evidence."""
    field = measurement["field"]
    fe = measurement.get("reported_fe_form")
    value = measurement.get("value")
    qualifier = measurement.get("qualifier")
    numeric = (type(value) in (float, int) and isfinite(value) and qualifier is None
               and measurement.get("value_kind") == "measured")
    return {
        "field": field, "unit": measurement["unit"], "measurement_id": measurement["source_cell"],
        "source_cell": measurement["source_cell"], "source_header": measurement.get("source_header"),
        # The registry already validates its numeric value against the original token.
        # This temporary canonical representation is for the shared numerical core only.
        "raw_token": repr(value) if numeric else measurement.get("raw_token"),
        "value_status": "numeric" if numeric else qualifier or "non_numeric",
        "qualifier": qualifier, "reported_fe_form": _FE_ALIASES.get(fe, fe),
        "method": measurement.get("method"), "measurement_set": measurement.get("measurement_set"),
    }


def _quality(measurement):
    if measurement.get("value_kind") != "measured":
        return "reference_value_not_measured"
    if qualifier := measurement.get("qualifier"):
        return qualifier
    value = measurement.get("value")
    if type(value) not in (int, float) or not isfinite(value):
        return "unusable_measurement"
    if measurement["field"] in _FE_FORMS and _FE_ALIASES.get(measurement.get("reported_fe_form"),
                                                              measurement.get("reported_fe_form")) != measurement["field"]:
        return "incompatible_iron_form"
    if _source_total_iron_mismatch(_bridge(measurement)):
        return "incompatible_iron_source_header"
    if measurement["unit"] == "wt.%" and not 0 <= value <= 100:
        return "outside_composition_domain"
    return None


def _find(record, field, unit):
    matches = [m for m in record["measurements"] if m["field"] == field and m["unit"] == unit]
    if len(matches) > 1:
        return None, "duplicate_measurements", matches
    if not matches:
        if field in _FE_FORMS and any(m["field"] in _FE_FORMS - {field} for m in record["measurements"]):
            return None, "iron_basis_mismatch", []
        if any(m["field"] == field for m in record["measurements"]):
            return None, "unit_mismatch", []
        return None, "missing", []
    measurement = matches[0]
    reason = _quality(measurement)
    return (None if reason else measurement), reason, matches


_DROOP_TRIAL_REVIEWED = {"formula.spinel.4o.droop", "formula.ilmenite.3o.droop"}


def _resolved_droop_trial_warning(warning, result, method):
    """Distinguish a real failure from the pre-partition FeO-equivalent trial.

    Only the two independently reviewed Droop oxide methods qualify. Recheck
    the saved final result's total cations, charge, Fe partition and exact
    correspondence to the original trial warning; no general diagnostic bypass.
    """
    if (not result or not method or method["method_id"] not in _DROOP_TRIAL_REVIEWED
            or warning.get("kind") != "outside_model_check" or warning.get("field") != "cation_sum_apfu"):
        return False
    try:
        diagnostic = result["droop_diagnostics_apfu"]
        initial, target = diagnostic["initial_cation_sum"], method["droop_ideal_cations"]
        unconstrained, available = diagnostic["unconstrained_Fe3+"], diagnostic["normalized_total_Fe"]
        partition, apfu = result["iron_partition_apfu"], result["apfu"]
        ferrous, ferric = partition["Fe2+"], partition["Fe3+"]
        bounds = method["applicability_checks"]["cation_sum_apfu"]
        numbers = [initial,target,unconstrained,available,ferrous,ferric,diagnostic["target_cation_sum"],
                   result["cation_sum_apfu"],warning["value"],*apfu.values()]
        if any(type(x) not in (int,float) or not isfinite(x) for x in numbers):
            return False
        tol=1e-10
        eq=lambda a,b:isclose(a,b,abs_tol=tol,rel_tol=0.0)
        if (initial<=0 or target<=0 or available<0 or ferrous<0 or ferric<0 or ferric>available+tol
                or any(x<0 for x in apfu.values()) or "Fe_total" in apfu
                or set(partition)!={"Fe2+","Fe3+"}
                or not eq(diagnostic["target_cation_sum"],target)
                or not eq(warning["value"],initial) or warning.get("range")!=bounds
                or bounds[0]<=initial<=bounds[1]
                or not bounds[0]<=target<=bounds[1]
                or not eq(unconstrained,2*method["oxygen_basis"]*(1-target/initial))
                or not eq(ferric,unconstrained) or not eq(ferrous+ferric,available)
                or not eq(apfu["Fe2+"],ferrous) or not eq(apfu["Fe3+"],ferric)
                or not eq(fsum(apfu.values()),target) or not eq(result["cation_sum_apfu"],target)):
            return False
        charges={"Fe2+":2,"Fe3+":3}
        for component in method["components"].values():
            species=component["species"]
            if species=="Fe_total":continue
            charge=2*component["oxygens"]/component["cations"]
            if species in charges and charges[species]!=charge:return False
            charges[species]=charge
        return eq(fsum(v*charges[species] for species,v in apfu.items()),2*method["oxygen_basis"])
    except (KeyError,ValueError,TypeError,ZeroDivisionError,OverflowError):
        return False


def _outside_formula_model(warnings, result=None, method=None):
    # Low oxide sums remain diagnostic. Initial all-Fe-as-FeO trial values can
    # only be demoted when independently verified final Droop evidence exists.
    return any(w.get("kind") == "outside_model_check" and w.get("field") != "oxide_sum_wt_pct"
               and not _resolved_droop_trial_warning(w, result, method) for w in warnings)


def _droop_trial_evidence(result):
    return {"initial_cation_sum": result["droop_diagnostics_apfu"]["initial_cation_sum"],
            "final_cation_sum": result["cation_sum_apfu"],
            "model_partition_apfu": deepcopy(result["iron_partition_apfu"]),
            "model_not_measured": True, "final_charge_and_cation_balance_verified": True}


def _comparison_warnings(warnings,result,method):
    return [({**w, "kind":"droop_initial_basis_diagnostic", "original_field":"cation_sum_apfu",
              "message":"Пробная сумма катионов на основе всего Fe как FeO; конечная оценка Droop "
                        "проверена по сумме катионов, заряду и диапазону Fe³⁺. Это модель, не измерение валентности."}
             if _resolved_droop_trial_warning(w,result,method) else w) for w in warnings]


_REE_PHOSPHATE_4O = {"formula.monazite.4o", "formula.xenotime.4o"}
_FULL_OXIDE_SCOPE_GUARD = _REE_PHOSPHATE_4O | _DROOP_TRIAL_REVIEWED
# Explicitly recognize composition fields (including non-dictionary formulae
# such as As2O5). Metadata, analytical totals and LOI are not components.
_OXIDE_LIKE = re.compile(r"(?:[A-Z][a-z]?\d*)+O\d*[tT]?")
def _composition_field(field, unit):
    return (isinstance(field,str) and unit == "wt.%" and field not in {"Total","LOI"} and
            (field in _FORMULA_COMPOSITION_FIELDS or field in ELEMENTS or _OXIDE_LIKE.fullmatch(field)))


def _unsupported_4o_component(field, unit, method):
    return (method["method_id"] in _FULL_OXIDE_SCOPE_GUARD and field not in method["components"]
            and _composition_field(field,unit))


def _project_omitted_4o_components(connection, run, method):
    """New comparison guard only. Do not silently rewrite an old Calculation Run.

    The same analytical set may contain unsupported real chemical constituents
    outside the chosen oxygen normalization. A successful cation check cannot
    demonstrate a valid full oxygen denominator. Raw and explicitly corrected
    positive values conservatively block the comparison.
    """
    if method["method_id"] not in _FULL_OXIDE_SCOPE_GUARD:
        return []
    selected = run["measurements"][0]
    selected_ids=set(run["input_measurement_ids"])
    rows = [dict(row) for row in connection.execute("""SELECT measurement_id, canonical_field AS field, unit,
          raw_token, value_status, qualifier FROM measurement
          WHERE analysis_id = ? AND method IS ? AND measurement_set IS ? AND unit = ?
          ORDER BY measurement_id""",
          (run["analysis_id"], selected["method"], selected["measurement_set"], method["input_unit"]))
          if _unsupported_4o_component(row["field"], row["unit"], method) or
             (method["method_id"] in _DROOP_TRIAL_REVIEWED and row["measurement_id"] not in selected_ids
              and _composition_field(row["field"],row["unit"]))]
    corrections = _corrections(connection, json.dumps([row["measurement_id"] for row in rows]))
    return [row for row in rows if any(value is not None and value > 0
            for value in (_effective_number(row,None),_effective_number(row,corrections.get(row["measurement_id"]))))]


def _reference_omitted_4o_components(record, context, method):
    omitted=[deepcopy(m) for m in record["measurements"] if _context(m) == context and
             _unsupported_4o_component(m["field"], m["unit"], method) and m.get("qualifier") is None
             and type(m.get("value")) in (float,int) and isfinite(m["value"]) and m["value"] > 0]
    # Source pack can preserve an unmapped real constituent in record metadata;
    # notably CoO in the Calera workbook. It MUST NOT vanish from a full
    # structural Droop basis merely because it was not a registry field.
    if method["method_id"] in _DROOP_TRIAL_REVIEWED:
        metadata=record.get("source_metadata") or {}
        retained=metadata.get("unmodeled_source_measurement") if isinstance(metadata,dict) else None
        candidates=retained if isinstance(retained,list) else [retained]
        for m in candidates:
            if not isinstance(m,dict) or not _unsupported_4o_component(m.get("field_original"),m.get("unit"),method):
                continue
            if m.get("qualifier") in {"missing"}:continue
            try:
                value=float(str(m.get("raw_token")).replace(",",".").strip())
            except (TypeError,ValueError):
                value=None
            if m.get("qualifier") is not None or value is None or not isfinite(value) or value>0:
                omitted.append({**deepcopy(m),"source_unmodelled_constituent":True})
    return omitted


def _formula_plan(connection, binding):
    method_id, version, fingerprint, run_ids = binding
    if connection is None or not run_ids:
        return None, "project_formula_not_confirmed"
    try:
        method = _method(method_id)
        if (method["version"], _fingerprint(method)) != (version, fingerprint):
            return None, "project_formula_definition_mismatch"
        scopes, phase_proofs, trial_proofs = [], [], []
        analysis_ids = set()
        for run_id in run_ids:
            run = _open_formula_run(connection, run_id)
            if (run["status"] != "current" or (run["method_id"], run["method_version"],
                run["method_definition_fingerprint"]) != (method_id, version, fingerprint)):
                return None, "project_formula_not_confirmed"
            if _project_omitted_4o_components(connection, run, method):
                return None, "project_formula_unmodelled_component"
            if _outside_formula_model(run["result_manifest"].get("warnings", []), run["result_manifest"], method):
                return None, "project_formula_outside_model"
            if any(_resolved_droop_trial_warning(w,run["result_manifest"],method) for w in run["result_manifest"].get("warnings",[])):
                trial_proofs.append({"run_id":run_id,**_droop_trial_evidence(run["result_manifest"])})
            phase_proof, phase_reason = project_phase_evidence(connection, run, method)
            if phase_reason:
                return None, phase_reason
            phase_proofs.append(phase_proof)
            if run["analysis_id"] in analysis_ids:
                return None, "project_formula_not_confirmed"
            analysis_ids.add(run["analysis_id"])
            fields = [(m["canonical_field"], m["unit"]) for m in run["measurements"]]
            if (not fields or len(fields) != len(set(fields)) or any(unit != method["input_unit"] for _, unit in fields)):
                return None, "project_formula_component_basis_mismatch"
            scopes.append(tuple(sorted(fields)))
        if len(set(scopes)) != 1:
            return None, "project_formula_component_basis_mismatch"
    except (ImportCommandError, ValueError, KeyError):
        return None, "project_formula_not_confirmed"
    return {"method_id": method_id, "method_version": version, "method_definition_fingerprint": fingerprint,
            "method": method, "project_run_ids": list(run_ids), "scope": scopes[0],
            "project_phase_evidence": phase_proofs,
            **({"project_droop_trial_diagnostics":trial_proofs} if trial_proofs else {})}, None


def prepare_reference_axes(connection, project_axes):
    """Build read-only plans from service-validated project definitions.

    APFU needs a project connection and the pinned current Formula Runs. A shared
    method ID is insufficient: all selected runs must have an identical quantitative
    input component scope. Unsupported axes remain disabled with an explicit reason.
    """
    plans, formulas = [], {}
    for axis in project_axes:
        key, operation, operands = _coordinate_axis(axis)
        plan = {"axis": deepcopy(axis), "definition": (key, operation, operands), "reason": None}
        if operation is None or operation in ("mg_number","molar_cation_ratio"):
            plan["required"] = [(item[0], item[1]) for item in (operands or (key,))]
        elif operation in ("apfu", "formula_ratio"):
            if operands not in formulas:
                formulas[operands] = _formula_plan(connection, operands)
            formula, reason = formulas[operands]
            plan.update(formula=formula, reason=reason, required=list(formula["scope"]) if formula else [])
        else:
            plan.update(reason="reference_calculation_unsupported", required=[])
        plans.append(plan)
    return plans


def _formula_value(record, plan, context):
    formula = plan["formula"]
    method = formula["method"]
    phase_proof, phase_reason = reference_phase_evidence(record, method)
    if phase_reason:
        return None, phase_reason, {}, []
    if omitted := _reference_omitted_4o_components(record, context, method):
        return None, "reference_formula_unmodelled_component", {
            "unmodelled_components": omitted,
            "basis_note": "The selected formula omits positive or explicitly unresolved unmodelled compositional evidence; full oxygen denominator is unverified.",
        }, []
    required = set(formula["scope"])
    # Fixed-denominator elemental ratios have a mathematically independent denominator.
    # Extra optional elements are recorded as unused evidence and never
    # converted to zeros. For all other formula models maintain exact scope.
    independent = method.get("independent_element_ratios") is True
    unused_elements = []
    # Do not silently drop extra measured or censored supported components.
    # An explicit missing/blank is not a measurement.
    for measurement in record["measurements"]:
        if _context(measurement) != context:
            continue
        key = measurement["field"], measurement["unit"]
        if independent and method.get("formula_axis_series") == "element_ratio" and key not in required:
            unused_elements.append(deepcopy(measurement))
            continue
        if (measurement["field"] in method["components"] and key not in required
                and measurement.get("qualifier") != "missing"):
            if not independent:
                return None, "reference_formula_component_basis_mismatch", {}, []
            unused_elements.append(deepcopy(measurement))
    # Include excluded iron from the same material for the existing redox guard.
    # All selected project fields are quantitative. No published APFU or modeled
    # Fe partition is promoted to measured oxide input.
    measurements = [_bridge(m) for m in record["measurements"] if _context(m) == context and
                    ((m["field"], m["unit"]) in required or m["field"] not in method["components"])]
    try:
        reviewed = review_import_formula({"preview_id": record["source_record_id"], "measurements": measurements},
                                         formula["method_id"])
    except ImportCommandError as error:
        return None, "reference_" + error.code.lower(), {"error": error.details, "message": error.message}, []
    scope = {(m["field"], m["unit"]) for m in reviewed["measurements"]}
    if scope != required:
        return None, "reference_formula_component_basis_mismatch", {}, []
    result = reviewed["preview"]
    warnings = result.get("warnings", [])
    if _outside_formula_model(warnings, result, method):
        return None, "reference_formula_outside_model", {}, warnings
    warnings = _comparison_warnings(warnings, result, method)
    ratio = plan["definition"][1] == "formula_ratio"
    field = plan["definition"][0][0].removeprefix("element_ratio." if ratio else "apfu.")
    value = result["element_ratio" if ratio else "apfu"].get(field)
    if type(value) not in (float, int) or not isfinite(value):
        return None, "reference_formula_component_missing", {}, warnings
    provenance = {
        "kind": "petrolab_calculated", "method_id": formula["method_id"], "method_version": formula["method_version"],
        "method_definition_fingerprint": formula["method_definition_fingerprint"],
        "oxygen_basis": method.get("oxygen_basis"), "cation_basis": method.get("cation_basis"),
        **({"phosphorus_basis": method["phosphorus_basis"], "unused_reference_element_context": unused_elements,
            "basis_note": "Each selected elemental numerator is divided only by measured P; atom/P is not structural APFU."}
           if independent and ratio and method.get("phosphorus_basis") else
           {"sulfur_basis": method["sulfur_basis"], "unused_reference_element_context": unused_elements,
            "basis_note": ("Each selected elemental numerator is divided only by measured sulfur; atom/S is not structural APFU."
                           if ratio else "Each selected elemental numerator is divided only by measured sulfur; no omitted element is zero.")}
           if independent else {}),
        **({"droop_trial_diagnostic_review": _droop_trial_evidence(result)}
           if any(w.get("kind")=="droop_initial_basis_diagnostic" for w in warnings) else {}),
        "iron_policy": method["iron_policy"], "oh_basis": method["oh_basis"],
        "references": deepcopy(method.get("references", [])), "project_run_ids": formula["project_run_ids"],
        "formula_components": [list(x) for x in formula["scope"]],
        "reference_phase_evidence": phase_proof,
        "project_phase_evidence": formula["project_phase_evidence"],
        **({"project_droop_trial_diagnostics":deepcopy(formula["project_droop_trial_diagnostics"])}
           if "project_droop_trial_diagnostics" in formula else {}),
        "reference_context": list(context),
        "excluded_iron_context": [m for m in record["measurements"] if _context(m) == context and
                                  m["field"] in _FE_FORMS and (m["field"], m["unit"]) not in required],
    }
    return value, None, provenance, warnings


def reference_axis_values(record, plans):
    """Produce existing matched_axes-compatible items with explicit derived provenance.

    Values of a point can only come from one reference analytical context. No
    scope/units are inferred, and every original source measurement is retained.
    """
    located = {pair: _find(record, *pair) for pair in set(pair for plan in plans for pair in plan["required"])}
    contexts = {_context(measurement) for measurement, reason, _ in located.values() if not reason}
    context = next(iter(contexts)) if len(contexts) == 1 else None
    results = []
    for plan in plans:
        key, operation, operands = plan["definition"]
        matches = [located[pair] for pair in plan["required"]]
        observations = [m for _, _, found in matches for m in found]
        item = {"field": key[0], "unit": key[1], "status": "numeric", "value": None,
                "measurements": observations, "value_kind": "petrolab_calculated" if operation else "measured"}
        reasons = plan["reason"] or next((reason for _, reason, _ in matches if reason), None)
        if not reasons and len(contexts) > 1:
            reasons = "analytical_context_mismatch"
        if not reasons and operation and record.get("observation_kind") != "measured":
            reasons = "reference_calculation_requires_individual_measurement"
        if not reasons and operation in ("apfu", "formula_ratio") and record.get("domain") != "mineral":
            reasons = "reference_formula_requires_mineral"
        if not reasons and operation and (context is None or not context[0]):
            reasons = "reference_context_unconfirmed"
        if reasons:
            item["status"] = reasons
        elif operation in ("apfu", "formula_ratio"):
            value, error, provenance, warnings = _formula_value(record, plan, context)
            item.update(value=value, status=error or "numeric", calculation_provenance=provenance, warnings=warnings)
        elif operation in ("mg_number","molar_cation_ratio"):
            temporary = defaultdict(list)
            for operand in operands:
                temporary[operand].append(_bridge(located[(operand[0], operand[1])][0]))
            value, error, _ = _coordinate_value(temporary, plan["definition"])
            item.update(value=value, status=error or "numeric", calculation_provenance={
                "kind": "petrolab_calculated", "projection_version": _VERSION,
                "axis_definition": deepcopy(plan["axis"]), "reference_context": list(context),
                **({"molar_cation_ratio_basis":molar_basis(operands[0][0]),"basis":"measured_oxide_molar_ratio",
                    "calculation_method":"measured_oxide_cation_ratio_v1"} if operation=="molar_cation_ratio" else
                   {"basis":"molar_Mg_over_Mg_plus_Fe2+" if operands[1][0]=="FeO" else "molar_Mg_over_Mg_plus_total_Fe",
                    "calculation_method":"project_mg_number_v1"}),
            })
        else:
            measurement = matches[0][0]
            item.update(value=measurement["value"], measurement=measurement)
        results.append(item)
    return results

"""Explicit age corrections for present-day atomic isotope ratios, not geochronology."""
from copy import deepcopy
from math import expm1, isfinite

from .import_preview import ImportCommandError

_METHOD = "isotopes.initial.closed_system"
_VERSION = "1.0.0"
_IUPAC = "https://doi.org/10.1515/pac-2021-1202"
_SJ1977 = "https://doi.org/10.1016/0012-821X(77)90060-7"
_ALASINO = "https://repositorio.usp.br/directbitstream/9b60d1be-2320-48c6-b0a7-dc41a7877432/2836061.pdf#page=8"
_BOUVIER = "https://doi.org/10.1016/j.epsl.2008.06.010"
_SYSTEMS = {
    "Sr87": ("87Sr/86Sr", "87Rb/86Sr", "87Rb"),
    "Nd143": ("143Nd/144Nd", "147Sm/144Nd", "147Sm"),
    "Pb206": ("206Pb/204Pb", "238U/204Pb", "238U"),
    "Pb207": ("207Pb/204Pb", "235U/204Pb", "235U"),
    "Pb208": ("208Pb/204Pb", "232Th/204Pb", "232Th"),
}

_DECAY = {
    "iugs_iupac_2022_v1": {
        "label": "IUGS–IUPAC (2022), consensus values",
        "constants_per_year": {
            "87Rb": {"value": 1.3972e-11, "source": _IUPAC},
            "147Sm": {"value": 6.524e-12, "source": _IUPAC},
            "238U": {"value": 1.55125e-10, "source": _IUPAC},
        },
        "note": "The 2022 report does not endorse a consensus for 235U; 232Th is outside its scope.",
    },
    "legacy_1977_2017_v1": {
        "label": "Legacy Sr–Nd (Alasino 2017) and Pb (Steiger & Jäger 1977)",
        "constants_per_year": {
            "87Rb": {"value": 1.42e-11, "source": _SJ1977},
            "147Sm": {"value": 6.54e-12, "source": _ALASINO},
            "238U": {"value": 1.55125e-10, "source": _SJ1977},
            "235U": {"value": 9.8485e-10, "source": _SJ1977},
            "232Th": {"value": 4.9475e-11, "source": _SJ1977},
        },
        "note": "Historical conventions for reproducing literature, not all current consensus values.",
    },
}
_CHUR = {
    "bouvier_2008_v1": {"label": "Bouvier et al. (2008)", "143Nd/144Nd": 0.512630,
                        "147Sm/144Nd": 0.1960, "source": _BOUVIER},
    "legacy_alasino_2017_v1": {"label": "CHUR adopted by Alasino et al. (2017), Table 4",
                              "143Nd/144Nd": 0.512638, "147Sm/144Nd": 0.1967, "source": _ALASINO},
}


def catalog():
    """Versions are named explicitly; no default decay constants or CHUR."""
    return deepcopy({"method_id": _METHOD, "version": _VERSION,
                     "systems": {system: {"daughter_ratio": daughter, "parent_ratio": parent, "parent": nuclide}
                                 for system, (daughter, parent, nuclide) in _SYSTEMS.items()},
                     "decay_models": _DECAY, "chur_references": _CHUR})


def _finite_number(value, name):
    if (type(value) not in (int, float)
            or (type(value) is int and value.bit_length() > 1023) or not isfinite(value)):
        raise ValueError(name)
    return float(value)


def _ratio(record, name, *, parent=False):
    if not isinstance(record, dict) or set(record) != {"value", "unit"} or record["unit"] != "ratio":
        raise ValueError(f"{name}: explicit atomic isotope ratio required, not concentration or mass ratio")
    n = _finite_number(record["value"], name)
    if n < 0 or (n == 0 and not parent):
        raise ValueError(name)
    return n


def _initial(daughter, parent, ingrowth):
    result = daughter - parent * ingrowth
    if not isfinite(result) or result <= 0:
        raise ImportCommandError("ISOTOPE_OUTSIDE_MODEL",
                                 "Недопустимое начальное отношение: проверьте возраст, отношения и замкнутость системы.")
    return result


def calculate(params):
    """Correct one isotope system from manually verified atomic ratios; no project write."""
    required = {"system", "decay_model_id", "chur_reference_id", "age", "input_basis",
                "closed_system_confirmed", "ratios"}
    if not isinstance(params, dict) or set(params) != required:
        raise ValueError("isotope_age_input")
    system = params["system"]
    model_id = params["decay_model_id"]
    chur_id = params["chur_reference_id"]
    age = params["age"]
    if not isinstance(system, str) or system not in _SYSTEMS:
        raise ValueError("isotope_system")
    if not isinstance(model_id, str) or model_id not in _DECAY:
        raise ValueError("decay_model_id")
    if (not isinstance(age, dict) or set(age) != {"value", "unit"} or age["unit"] != "Ma"
            or not 0 <= (age_ma := _finite_number(age["value"], "age_ma")) <= 4600):
        raise ValueError("age: explicit Ma, from 0 to 4600")
    if params["input_basis"] != "present_day_atomic_ratios":
        raise ValueError("present_day_atomic_ratios_required")
    if params["closed_system_confirmed"] is not True:
        raise ValueError("closed_system_confirmation_required")
    daughter_field, parent_field, nuclide = _SYSTEMS[system]
    model = _DECAY[model_id]
    if nuclide not in model["constants_per_year"]:
        raise ValueError("decay_constant_not_in_selected_model")
    if chur_id is not None and (system != "Nd143" or not isinstance(chur_id, str) or chur_id not in _CHUR):
        raise ValueError("chur_reference_id")
    ratios = params["ratios"]
    if not isinstance(ratios, dict) or set(ratios) != {daughter_field, parent_field}:
        raise ValueError("exact_daughter_and_parent_isotope_ratios_required")
    daughter = _ratio(ratios[daughter_field], daughter_field)
    parent = _ratio(ratios[parent_field], parent_field, parent=True)
    constant = model["constants_per_year"][nuclide]
    ingrowth = expm1(constant["value"] * (age_ma * 1_000_000))
    corrected = _initial(daughter, parent, ingrowth)
    values = {daughter_field + "(i)": {"value": corrected, "unit": "ratio", "basis": "calculated_initial_ratio"}}
    reference = _CHUR[chur_id] if chur_id is not None else None
    if reference is not None:
        chur_t = _initial(reference[daughter_field], reference[parent_field], ingrowth)
        epsilon = 10_000 * (corrected / chur_t - 1)
        if not isfinite(epsilon):
            raise ImportCommandError("ISOTOPE_OUTSIDE_MODEL", "Получено недопустимое значение εNd(t).")
        values["εNd(t)"] = {"value": epsilon, "unit": "epsilon", "basis": "calculated_epsilon"}
    else:
        chur_t = None
    return deepcopy({
        "method_id": _METHOD, "method_version": _VERSION, "input": params,
        "decay_model": {"id": model_id, "parent": nuclide, "lambda_per_year": constant["value"],
                        "source": constant["source"], "note": model["note"]},
        "chur_reference": {"id": chur_id, **reference} if reference else None,
        "chur_at_age": chur_t, "results": values,
        "equations": ["R_initial = R_present - P_present * expm1(lambda * t_years)",
                      "epsilon_Nd = 10000 * (R_initial / R_CHUR_at_same_age - 1)"] if reference else [
                      "R_initial = R_present - P_present * expm1(lambda * t_years)"],
        "warnings": ["conditional_on_closed_system_since_selected_age",
                     "uncertainty_not_propagated", "manual_input_not_matched_to_project_measurements"],
        "source": "https://www.homepages.ucl.ac.uk/~ucfbpve/papers/VermeeschGChron2020/",
    })

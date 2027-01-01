"""Elemental ratios of a sphalerite analysis per one measured sulfur atom.

This is not a site allocation, species classification, sulfur speciation, nor a
claim that Cu/As/Au or any trace element is incorporated in the lattice.
"""
from math import fsum, isfinite
import re

from .analyte_dictionary import recognize_analyte
from .import_preview import ImportCommandError

# CIAAW abridged standard atomic weights (table incorporating the 2024 revision).
# No oxide molecular masses and no charge assumptions.
_WEIGHTS = {
    "S":32.06, "Zn":65.38, "Fe":55.845, "Mn":54.938, "Cd":112.41,
    "Cu":63.546, "Co":58.933, "Ni":58.693, "As":74.922, "Se":78.971,
    "Ag":107.87, "Au":196.97, "Sb":121.76, "Ga":69.723, "Ge":72.630,
    "In":114.82, "Sn":118.71, "Pb":207.2, "Hg":200.59, "Te":127.60,
}

SPHALERITE_S = {
    "method_id": "formula.sphalerite.1s",
    "name": "Сфалерит · атомные отношения на 1 S",
    "version": "1.0.0",
    "input_unit": "wt.%",
    "input_kind": "elemental_wt_percent",
    "sulfur_basis": 1,
    "oxygen_basis": None,
    "cation_basis": None,
    "independent_element_ratios": True,
    "required_components": ["S", "Zn"],
    "components": {element: {"species": element, "atomic_weight": weight, "molar_mass": weight}
                   for element, weight in _WEIGHTS.items()},
    "iron_policy": "Fe только как измеренная массовая доля элемента. FeO, FeOt или Fe₂O₃ не подставляются; "
                   "валентность Fe и других элементов не определяется.",
    "oh_basis": "Отношения nᵢ/n(S) на основе измеренной общей серы. Не распределяет элементы по позициям, "
                "не определяет формулу идеального кристалла, валентность либо наличие включений.",
    "missing_policy": "S и Zn должны быть строго положительными числовыми измерениями. "
                      "Неизмеренные, цензурированные и невыбранные элементы не приравниваются к нулю; "
                      "для них атомное отношение не вычисляется.",
    "end_member_rules": {},
    "applicability_checks": {},
    "references": [
        "https://ciaaw.org/abridged-atomic-weights.htm",
        "https://cnmnc.units.it/files/editor/IMA_Master_List_%282026-01%29.pdf",
        "https://doi.org/10.2973/odp.proc.sr.193.203.2004",
        "https://doi.org/10.1594/PANGAEA.779008",
    ],
    "independent_benchmarks": [
        "Stoichiometric ZnS (ideal 1:1 atomic ratio)",
        "Pinto et al. (2004), Table T10, sample IDs 485, 277, 278; independent elemental mole ratios",
    ],
}


def elemental_source_mismatch(row):
    """Check that the raw header reports the selected element, not its oxide."""
    header = row.get("source_header") or row.get("source_column_name")
    field = row.get("canonical_field", row.get("field"))
    if not isinstance(header, str):
        return True
    normalized = re.sub(r"\[\s*%\s*\]", " (wt.%)", header)
    token = re.sub(r"\s*\(\s*(?:wt\.\s*%|%)\s*\)\s*$", "", normalized, flags=re.I).strip()
    # TS (capital letters) is the PANGAEA total-sulfur label, not IUPAC Ts.
    if field == "S" and (token == "TS" or token.casefold() in {"total s", "total sulfur", "total sulphur"}):
        detected = "S"
    else:
        detected = recognize_analyte(normalized)["canonical_field"]
    if detected != field:
        return True
    return field == "Fe" and row.get("reported_fe_form") not in {None, "Fe", "unresolved", "elemental"}


def validate_elemental_sources(rows):
    for row in rows:
        if elemental_source_mismatch(row):
            field = row.get("canonical_field", row.get("field"))
            raise ImportCommandError(
                "FORMULA_ELEMENT_BASIS_MISMATCH",
                f"{field}: нужен исходный заголовок измеренной массовой доли элемента, не оксида.",
                {"field": field, "source_header": row.get("source_header") or row.get("source_column_name")},
            )


def calculate_sphalerite_ratios(values, method=SPHALERITE_S):
    components = method["components"]
    if not set(method["required_components"]) <= values.keys() or values.keys() - components.keys():
        raise ImportCommandError("FORMULA_UNSUPPORTED_COMPONENTS",
                                 "Нужны количественные измерения S и Zn в мас.%; остальные элементы необязательны.")
    if any(type(value) not in (int,float) or not isfinite(value) or not 0 <= value <= 100 for value in values.values()):
        raise ImportCommandError("FORMULA_INVALID_MEASUREMENT", "Некорректная массовая доля элемента.")
    if values["S"] <= 0 or values["Zn"] <= 0:
        raise ImportCommandError("FORMULA_INVALID_MEASUREMENT", "S и Zn должны быть положительными измерениями.")
    sulfur_moles = values["S"] / components["S"]["atomic_weight"]
    if sulfur_moles <= 0:
        raise ImportCommandError("FORMULA_INVALID_MEASUREMENT", "Знаменатель S ниже числовой точности.")
    ratios = {element: (value / components[element]["atomic_weight"]) / sulfur_moles
              for element, value in values.items()}
    if not all(isfinite(value) for value in ratios.values()):
        raise ImportCommandError("FORMULA_INVALID_MEASUREMENT", "Атомное отношение вне числовой точности.")
    selected_mass_sum = fsum(values.values())
    return {
        "apfu": ratios,
        "sulfur_basis": method["sulfur_basis"],
        "selected_element_sum_wt_pct": selected_mass_sum,
        "unmodelled_optional_elements": sorted(components.keys() - values.keys()),
        "warnings": [{
            "kind": "elemental_ratio_not_site_formula", "field": "sulfur_atom_basis",
            "message": "Только атомные отношения к измеренной S; не структурная формула, "
                       "не валентность и не доказательство вхождения элементов в сфалерит.",
        }, *([{
            "kind": "selected_mass_sum_warning", "field": "selected_element_sum",
            "message": f"Сумма включённых массовых долей {selected_mass_sum:.3g}% превышает 100%; "
                       "проверьте аналитическую сумму. Нормировки к 100% нет.",
        }] if selected_mass_sum > 100 else [])],
    }

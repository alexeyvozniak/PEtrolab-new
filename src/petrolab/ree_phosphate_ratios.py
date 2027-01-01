"""Elemental ratios per one measured P for confirmed REE phosphate phases.

These are atom/P ratios, NOT structural APFU. Oxygen, anion/site allocation,
oxidation state and huttonite/cheralite endmember amounts are not inferred.
"""
from math import fsum, isfinite
from .import_preview import ImportCommandError

# CIAAW abridged normal-material atomic weights (2024 revision).
_WEIGHTS = {
    "P":30.974, "Al":26.982, "Si":28.085, "Ca":40.078, "Pb":207.2,
    "Th":232.04, "U":238.03, "Sc":44.956, "As":74.922, "Y":88.906,
    "La":138.91, "Ce":140.12, "Pr":140.91, "Nd":144.24, "Sm":150.36,
    "Eu":151.96, "Gd":157.25, "Tb":158.93, "Dy":162.50, "Ho":164.93,
    "Er":167.26, "Tm":168.93, "Yb":173.05, "Lu":174.97,
    "Ba":137.33, "Sr":87.62, "Fe":55.845, "Mn":54.938, "Zr":91.222, "Hf":178.49,
    "Na":22.990, "K":39.098, "Ti":47.867, "S":32.06, "F":18.998,
}
_REE = frozenset("Y La Ce Pr Nd Sm Eu Gd Tb Dy Ho Er Tm Yb Lu".split())


def _definition(phase, title):
    return {
        "method_id": "formula." + phase + ".1p", "version": "1.0.0",
        "name": title + " · атомные отношения на 1 P",
        "input_unit": "wt.%", "input_kind": "elemental_wt_percent",
        "phosphorus_basis": 1, "oxygen_basis": None, "cation_basis": None,
        "formula_axis_unit": "atom/P", "formula_axis_series": "element_ratio",
        "independent_element_ratios": True,
        "required_components": ["P"],
        "positive_groups": [sorted(_REE)],
        "components": {element: {"species": element, "atomic_weight": weight, "molar_mass": weight}
                       for element, weight in _WEIGHTS.items()},
        "iron_policy": "Только измеренные массовые доли элементов; формы Fe, Th, U, Ce, Eu и других элементов "
                       "не распределяются по валентностям. Оксиды не заменяют элементные значения.",
        "oh_basis": "Отношения nᵢ/n(P) на основе измеренного фосфора, atom/P (не структурные APFU). "
                    "O, OH, заряд, позиции и мольные доли чералита/хаттонита не рассчитываются. "
                    "Si и As могут замещать P, поэтому единица P не равна неизменной формульной единице.",
        "missing_policy": "P должен быть положительным измерением и нужен хотя бы один положительный измеренный РЗЭ/Y. "
                          "Неизмеренные, цензурированные и невыбранные элементы не заменяются нулём.",
        "end_member_rules": {}, "applicability_checks": {},
        "references": ["https://ciaaw.org/abridged-atomic-weights.htm",
                       "https://doi.org/10.1007/s00126-023-01240-5",
                       "https://pubs.geoscienceworld.org/msa/ammin/article-abstract/83/3-4/259/43422/The-chemical-composition-of-REE-Y-Th-U-rich",
                       "https://pubs.geoscienceworld.org/msa/ammin/article-abstract/83/11-12_Part_1/1302/43438/The-chemical-composition-of-REE-Y-Th-U-rich"],
        "independent_benchmarks": ["Ideal CePO4 or YPO4 has elemental metal/P ratio 1",
                                   "Taylor et al. (2024) Supplement S1, physical rows 3, 5 and 8; independent mole ratios"],
    }


MONAZITE_P = _definition("monazite", "Монацит")
XENOTIME_P = _definition("xenotime", "Ксенотим")
PHOSPHATE_RATIO_METHODS = (MONAZITE_P, XENOTIME_P)
PHOSPHATE_RATIO_METHOD_IDS = frozenset(m["method_id"] for m in PHOSPHATE_RATIO_METHODS)


def calculate_ree_phosphate_ratios(values, method):
    components = method["components"]
    if method["method_id"] not in PHOSPHATE_RATIO_METHOD_IDS:
        raise ImportCommandError("FORMULA_METHOD_UNAVAILABLE", "Неизвестный метод элементных отношений P.")
    if "P" not in values or values.keys() - components.keys():
        raise ImportCommandError("FORMULA_UNSUPPORTED_COMPONENTS",
                                 "Нужны количественные измерения элемента P (не P₂O₅) и выбранных элементов в мас.%.")
    if any(type(value) not in (int,float) or not isfinite(value) or not 0 <= value <= 100 for value in values.values()):
        raise ImportCommandError("FORMULA_INVALID_MEASUREMENT", "Некорректная массовая доля элемента.")
    if values["P"] <= 0 or not any(values.get(element, 0) > 0 for element in _REE):
        raise ImportCommandError("FORMULA_INVALID_MEASUREMENT", "Нужен положительный P и хотя бы один положительный измеренный РЗЭ/Y.")
    phosphorus_moles = values["P"] / components["P"]["atomic_weight"]
    if phosphorus_moles <= 0:
        raise ImportCommandError("FORMULA_INVALID_MEASUREMENT", "Знаменатель P ниже числовой точности.")
    ratios = {element: (value / components[element]["atomic_weight"]) / phosphorus_moles
              for element, value in values.items()}
    if not all(isfinite(value) for value in ratios.values()):
        raise ImportCommandError("FORMULA_INVALID_MEASUREMENT", "Атомное отношение вне числовой точности.")
    selected_mass_sum = fsum(values.values())
    return {
        "element_ratio": ratios, "phosphorus_basis": 1,
        "selected_element_sum_wt_pct": selected_mass_sum,
        "unmodelled_optional_elements": sorted(components.keys() - values.keys()),
        "warnings": [{
            "kind": "elemental_ratio_not_site_formula", "field": "phosphorus_atom_basis",
            "message": "Атомы на 1 измеренный P (atom/P), не структурные APFU. Si/As могут замещать P; "
                       "Th/U/Ca/Si не распределяются по позициям, валентностям или минальным компонентам. "
                       "O и аналитическая сумма не входят в нормировку.",
        }, *([{
            "kind": "selected_mass_sum_warning", "field": "selected_element_sum",
            "message": f"Сумма включённых массовых долей {selected_mass_sum:.3g}% превышает 100%; "
                       "проверьте аналитическую сумму. Нормировки к 100% нет.",
        }] if selected_mass_sum > 100 else [])],
    }

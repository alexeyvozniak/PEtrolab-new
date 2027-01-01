"""Fixed measured-S atomic ratios for three independently identified sulfides.

No site/valence/sulfur speciation or species determination is implied. Ideal
formulae are independent numerical controls, never constraints on measured data.
"""
from copy import deepcopy
from math import fsum, isfinite
from .import_preview import ImportCommandError
from .sphalerite_formula import SPHALERITE_S
from .ree_phosphate_ratios import PHOSPHATE_RATIO_METHODS


def _definition(phase,title,required,dataset,benchmark,ideal):
    return {
        "method_id": "formula."+phase+".1s", "version":"1.0.0",
        "name": title+" · атомные отношения на 1 S",
        "input_unit":"wt.%", "input_kind":"elemental_wt_percent",
        "sulfur_basis":1, "oxygen_basis":None, "cation_basis":None,
        "formula_axis_unit":"atom/S", "formula_axis_series":"element_ratio",
        "independent_element_ratios":True, "required_components":["S",*required],
        "components":deepcopy(SPHALERITE_S["components"]),
        "iron_policy":"Fe только как измеренная массовая доля элемента. FeO, FeOt и Fe₂O₃ не подставляются; "
                      "валентности Fe, Cu, S и других элементов не определяются.",
        "oh_basis":"Молярное отношение к измеренной общей сере, atom/S (не структурные APFU). "
                   "Не распределяет элементы по позициям, валентностям или фазам включений, "
                   "не различает моно- и дисульфидную серу; не устанавливает вид минерала. "
                   "Номинальные атомные массы CIAAW; Pb/S зависит и от изотопного состава Pb.",
        "missing_policy": "Положительные измеренные массовые доли "+", ".join(["S",*required])+
                          " обязательны. ND, невыбранные и неопределённые элементы не заменяются нулём.",
        "end_member_rules":{}, "applicability_checks":{},
        "references":["https://ciaaw.org/abridged-atomic-weights.htm",
                      "https://cnmnc.units.it/files/editor/IMA_Master_List_%282026-03%29.pdf",
                      "https://doi.org/10.2973/odp.proc.sr.193.203.2004",
                      "https://doi.org/10.1594/PANGAEA."+dataset],
        "independent_benchmarks":[ideal,benchmark],
    }


PYRITE_S=_definition("pyrite","Пирит",["Fe"],"779006",
    "Pinto et al. (2004), Table T3, sample IDs 568 and 569; Fe/S from measured Fe and total S",
    "Ideal FeS2: Fe/S=0.5")
CHALCOPYRITE_S=_definition("chalcopyrite","Халькопирит",["Fe","Cu"],"779007",
    "Pinto et al. (2004), Table T7, sample IDs 578 and 581; Cu/S and Fe/S from independent elemental ratios",
    "Ideal CuFeS2: Cu/S=Fe/S=0.5")
GALENA_S=_definition("galena","Галенит",["Pb"],"779009",
    "Pinto et al. (2004), Table T11, sample IDs 381 and 383; Pb/S from independently computed molar ratios",
    "Ideal PbS at nominal Pb atomic weight: Pb/S=1")
SULFIDE_RATIO_METHODS=(PYRITE_S,CHALCOPYRITE_S,GALENA_S)
SULFIDE_RATIO_METHOD_IDS=frozenset(method["method_id"] for method in SULFIDE_RATIO_METHODS)
ELEMENT_RATIO_METHODS={m["method_id"]:m for m in (*PHOSPHATE_RATIO_METHODS,*SULFIDE_RATIO_METHODS)}


def elemental_ratio_unit(method_id):
    return ELEMENT_RATIO_METHODS.get(method_id,{}).get("formula_axis_unit","APFU")


def calculate_sulfide_element_ratios(values,method):
    required=set(method["required_components"]);components=method["components"]
    if method["method_id"] not in SULFIDE_RATIO_METHOD_IDS or not required <= values.keys() or values.keys()-components.keys():
        raise ImportCommandError("FORMULA_UNSUPPORTED_COMPONENTS","Нужны количественные измерения "+", ".join(method["required_components"])+" в мас.%.")
    if any(type(value) not in (int,float) or not isfinite(value) or not 0<=value<=100 for value in values.values()) or any(values[f]<=0 for f in required):
        raise ImportCommandError("FORMULA_INVALID_MEASUREMENT","Обязательные элементы должны быть положительными измерениями в мас.%; остальные от 0 до 100.")
    denominator=values["S"]/components["S"]["atomic_weight"]
    if denominator<=0:raise ImportCommandError("FORMULA_INVALID_MEASUREMENT","Знаменатель S ниже числовой точности.")
    ratios={element:(value/components[element]["atomic_weight"])/denominator for element,value in values.items()}
    if not all(isfinite(value) for value in ratios.values()):
        raise ImportCommandError("FORMULA_INVALID_MEASUREMENT","Атомное отношение вне числовой точности.")
    selected=fsum(values.values())
    return {"element_ratio":ratios,"sulfur_basis":1,"selected_element_sum_wt_pct":selected,
            "unmodelled_optional_elements":sorted(components.keys()-values.keys()),
            "warnings":[{"kind":"elemental_ratio_not_site_formula","field":"sulfur_atom_basis",
                         "message":"Атомы на 1 измеренную S (atom/S), не структурные APFU. "
                                   "Не выводит валентность, положение в структуре, минеральный вид или вхождение примесей. "
                                   "Использованы номинальные атомные массы CIAAW; неопределенность не распространяется."},
              *([{"kind":"selected_mass_sum_warning","field":"selected_element_sum",
                  "message":f"Сумма включённых массовых долей {selected:.3g}% превышает 100%; "
                            "проверьте аналитическую сумму. Нормировки к 100% нет."}] if selected>100 else [])]}

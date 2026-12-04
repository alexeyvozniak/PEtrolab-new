"""Published Li et al. (2020) workbook PCR models; no model training at runtime."""
from math import fsum

from .import_preview import ImportCommandError
from .li_pcr_coefficients import COEFFICIENTS

# Keep the original workbook molecular weights so outputs are reproducible.
_INPUTS = {
    "Si": ("SiO2", 60.0843, 1), "Ti": ("TiO2", 79.8788, 1),
    "Al": ("Al2O3", 101.9612, 2), "Cr": ("Cr2O3", 151.9904, 2),
    "Fe": ("FeOt", 71.8464, 1), "Mn": ("MnO", 70.9375, 1),
    "Mg": ("MgO", 40.3044, 1), "Ca": ("CaO", 56.0774, 1),
    "Na": ("Na2O", 61.979, 2), "K": ("K2O", 94.196, 2),
    "F": ("F", 18.998, 1), "Cl": ("Cl", 35.45, 1),
    "Li": ("Li2O", 29.88, 2), "Ni": ("NiO", 74.692, 1),
    "Zn": ("ZnO", 81.39, 1), "Ba": ("BaO", 153.33, 1),
}
_AMPH_X = "Si Ti Al Cr Fe Mn Mg Ca Na K F Cl".split()
_MICA_X = "Si Ti Al Cr Fe Mn Mg Ba Ca Na K F Cl".split()
_MODEL_VARS = {
    "amphibole_li_free": (_AMPH_X, ("Ni", "Zn", "Li")),
    "amphibole_li_bearing": ([*_AMPH_X, "Li"], ("Ni", "Zn")),
    "biotite": (_MICA_X, ("Ni", "Li")),
}


def _method(kind, name, workbook_doi, article_doi, workbook_sha):
    required, optional = _MODEL_VARS[kind]
    numerics = {oxide: {"species": symbol, "molar_mass": mass, "cations": count}
                for symbol in (*required, *optional) for oxide, mass, count in [_INPUTS[symbol]]}
    oxides = [_INPUTS[symbol][0] for symbol in required]
    return {
        "method_id": "formula." + kind.replace("_", ".") + ".li2020.pcr",
        "name": name, "version": "1.0.0", "input_unit": "wt.%",
        "required_components": oxides, "components": numerics,
        "explicit_zero_allowed": [oxide for oxide in oxides if oxide != "SiO2"],
        "oxygen_basis": None, "cation_basis": None,
        "oh_basis": "W = F + Cl + OH + O²⁻. OH и O²⁻ здесь оценки модели, а не измерения.",
        "iron_policy": "Нужен FeOt, суммарное железо в пересчёте на FeO. Fe²⁺ и Fe³⁺ оценивает модель.",
        "missing_policy": "Required predictors must be explicitly numeric, including zero; unreported optional trace inputs are zero only in the model.",
        "references": [article_doi, workbook_doi] + (
            ["https://doi.org/10.1016/j.lithos.2020.105506", "https://doi.org/10.1007/s00410-021-01814-4"] if kind == "biotite" else []),
        "independent_benchmarks": ["Parity with cached outputs in published workbook reference examples"],
        "end_member_rules": {}, "applicability_checks": {},
        "pcr_model": kind, "workbook_sha256": workbook_sha,
        "coefficient_version": "Zhang 2020, workbook v1",
    }


_AMPH_SHA = "e29d02e79ac6475f21043f853d786de86f17de3a0cf483039b362379dc4e8e51"
_AMPH_WORKBOOK = "https://doi.org/10.17632/xdrxhjkkjr.1"
_AMPH_ARTICLE = "https://doi.org/10.1016/j.lithos.2020.105469"
LI_PCR_METHODS = (
    _method("amphibole_li_free", "Амфибол, Li et al. PCR (без Li)", _AMPH_WORKBOOK, _AMPH_ARTICLE, _AMPH_SHA),
    _method("amphibole_li_bearing", "Амфибол, Li et al. PCR (измеренный Li)", _AMPH_WORKBOOK, _AMPH_ARTICLE, _AMPH_SHA),
    _method("biotite", "Биотит, Li et al. PCR (модельная оценка)", "https://doi.org/10.17632/vj4w5zfvty.1",
            "https://doi.org/10.1016/j.lithos.2020.105371",
            "6af5799c9c15ce3cdf103845aabdeb1a2cf22a86cd1ada349b718b13784605cc"),
)


def _detection_limit_variant(method):
    # Identifiable opt-in variant: keep all old versions and fingerprints intact.
    quantitative_only = {"SiO2", "Al2O3", "MgO", "FeOt"}
    if method["pcr_model"] == "amphibole_li_bearing":
        quantitative_only.add("Li2O")
    return {
        **method,
        "method_id": method["method_id"] + ".bdl",
        "name": method["name"] + " · с пределом обнаружения",
        "missing_policy": "Explicit below-detection inputs use half their stated limit, or zero when no limit is given. Missing and undetermined required inputs are not substituted.",
        "detection_limit_policy": {
            "eligible_components": sorted(method["components"].keys() - quantitative_only),
            "with_limit": "half_limit", "without_limit": "zero",
        },
    }


LI_PCR_DETECTION_LIMIT_METHODS = tuple(map(_detection_limit_variant, LI_PCR_METHODS))


def _amphibole(x, p, li_bearing):
    si, al_site, f3, f2, mn, mg, ti, *tail = p
    if li_bearing:
        b_li, b_ca, b_na, a_k, f, oh = tail
    else:
        b_ca, b_na, a_k, f, cl, oh = tail
        b_li = 0
    scale = si / x["Si"]
    scaled = {k: v * scale for k, v in x.items()}
    al_site = max(0, al_site) if x["Al"] > 0 else 0
    t_al, c_al = ((max(0, scaled["Al"] - al_site), al_site) if li_bearing
                  else (al_site, max(0, scaled["Al"] - al_site)))
    c_ti = max(0, ti) if x["Ti"] > 0 else 0
    c_mg = max(0, mg) if x["Mg"] > 0 else 0
    if not li_bearing:
        c_mg = min(c_mg, scaled["Mg"])
    c_mn = max(0, mn) if x["Mn"] > 0 else 0
    c_f3, c_f2 = (max(0, f3), max(0, f2)) if x["Fe"] > 0 else (0, 0)
    b_li = max(0, b_li) if x["Li"] > 0 else 0
    b_ca = max(0, b_ca) if x["Ca"] > 0 else 0
    b_na = max(0, b_na) if x["Na"] > 0 else 0
    if li_bearing:
        cl = scaled["Cl"]
    f = max(0, f) if x["F"] > 0 else 0
    cl = max(0, cl) if x["Cl"] > 0 else 0
    oh = min(2, max(0, oh))
    return {
        "T": {"Si": si, "Al": t_al, "Ti": max(0, scaled["Ti"] - c_ti)},
        "C": {"Al": c_al, "Ti": c_ti, "Fe3+": c_f3, "Fe2+": c_f2, "Cr": scaled["Cr"],
              "Ni": scaled["Ni"], "Zn": scaled["Zn"], "Mn": c_mn, "Mg": c_mg,
              "Li": max(0, scaled["Li"] - b_li)},
        "B": {"Mn": max(0, scaled["Mn"] - c_mn), "Fe2+": max(0, scaled["Fe"] - c_f3 - c_f2),
              "Mg": max(0, scaled["Mg"] - c_mg), "Li": b_li, "Ca": b_ca, "Na": b_na},
        "A": {"Ca": max(0, scaled["Ca"] - b_ca), "Na": max(0, scaled["Na"] - b_na),
              "K": max(0, a_k) if x["K"] > 0 else 0},
        "W": {"OH": oh, "F": f, "Cl": cl, "O2-": max(0, 2 - oh - f - cl)},
    }


def _biotite(x, p):
    si, al, mg, fe2, ti, k, f, oh = p
    scale = si / x["Si"]
    scaled = {key: value * scale for key, value in x.items()}
    def present(key, value):
        return max(0, value) if x[key] > 0 else 0
    al = present("Al", al)
    fe2 = present("Fe", fe2)
    t_f3 = present("Fe", 4 - si - al)
    m_f3 = max(0, scaled["Fe"] - t_f3 - fe2)
    f = present("F", f)
    cl = scaled["Cl"]
    oh = max(0, oh)
    return {
        "T": {"Si": si, "Al": al, "Fe3+": t_f3},
        "M": {"Al": max(0, scaled["Al"] - al), "Mg": present("Mg", mg), "Fe2+": fe2,
              "Fe3+": m_f3, "Ti": present("Ti", ti),
              **{name: scaled[name] for name in ("Cr", "Mn", "Ni", "Li")}},
        "A": {"K": present("K", k), **{name: scaled[name] for name in ("Na", "Ba", "Ca")}},
        "W": {"F": f, "Cl": cl, "OH": oh, "O2-": max(0, 2 - f - cl - oh)},
    }


def calculate_li_pcr(values, method):
    kind = method["pcr_model"]
    required = set(method["required_components"])
    if required - values.keys() or values.keys() - method["components"].keys():
        raise ImportCommandError("FORMULA_UNSUPPORTED_COMPONENTS",
                                 "Для PCR нужны количественные значения всех обязательных компонентов в мас.%.")
    if any(type(x) not in (int, float) or not 0 <= x <= 100 for x in values.values()) or values["SiO2"] <= 0:
        raise ImportCommandError("FORMULA_INVALID_MEASUREMENT", "Некорректная массовая доля для модели PCR.")
    if kind == "amphibole_li_free" and values.get("Li2O", 0) > 0:
        raise ImportCommandError("FORMULA_INVALID_MEASUREMENT", "Выберите вариант PCR, соответствующий измеренному Li₂O.")
    features, optional = _MODEL_VARS[kind]
    x = {name: values.get(oxide, 0) * count / mass
         for name in (*features, *optional) for oxide, mass, count in [_INPUTS[name]]}
    predictions = []
    for row_index, (constant, *weights) in enumerate(COEFFICIENTS[kind]):
        model_input = [x[name] for name in features]
        extra = 0
        if kind == "biotite" and row_index == 2:
            # Published calculation sheet cell CC11 omits Mn for M.Mg.
            model_input[features.index("Mn")] = 0
        if kind == "biotite" and row_index == 3:
            # Published sheet CD11 explicitly reuses the F weight for Li.
            extra = weights[features.index("F")] * x["Li"]
        predictions.append(fsum([constant, extra, *(a * b for a, b in zip(weights, model_input, strict=True))]))
    if predictions[0] <= 0:
        raise ImportCommandError("FORMULA_INVALID_MEASUREMENT", "Модель PCR дала неположительный коэффициент нормировки.")
    sites = _biotite(x, predictions) if kind == "biotite" else _amphibole(x, predictions, kind.endswith("bearing"))
    estimated = {f"{site}.{ion}": value for site, ions in sites.items() for ion, value in ions.items()}
    sums = {f"{site}.sum": fsum(ions.values()) for site, ions in sites.items()}
    if kind == "biotite":
        sums.update({"M.vacancy": max(0, 3 - sums["M.sum"]), "A.vacancy": max(0, 1 - sums["A.sum"])})
    cations = {ion: fsum(ions.get(ion, 0) for site, ions in sites.items() if site != "W")
               for site, ions in sites.items() if site != "W" for ion in ions}
    warnings = [{"kind": "model_estimate_not_measured", "field": "Fe³⁺, OH, O²⁻; Li et al. PCR"}]
    if abs(sums["W.sum"] - 2) > 1e-8:
        warnings.append({"kind": "outside_model_check", "field": "W.sum", "value": sums["W.sum"], "range": [2, 2]})
    total_fe = cations["Fe2+"] + cations["Fe3+"]
    expected_fe = x["Fe"] * predictions[0] / x["Si"]
    if abs(total_fe - expected_fe) > .01:
        warnings.append({"kind": "outside_model_check", "field": "Fe.apfu", "value": total_fe,
                         "range": [max(0, expected_fe - .01), expected_fe + .01]})
    if values["FeOt"] < 5 and kind != "biotite":
        warnings.append({"kind": "outside_model_check", "field": "FeOt", "value": values["FeOt"], "range": [5, 100]})
    indices = {"Fe3+/ΣFe": cations["Fe3+"] / total_fe} if total_fe else {}
    fe3_oxide = values["FeOt"] * indices.get("Fe3+/ΣFe", 0) / 71.8464 * 159.69 / 2
    return {"apfu": cations, "site_occupancy_apfu": estimated, "site_sum_apfu": sums,
            "estimated_anions_apfu": sites["W"], "indices": indices,
            "iron_partition_apfu": {key: cations[key] for key in ("Fe2+", "Fe3+")},
            "estimated_oxides_wt_pct": {"Fe2O3": fe3_oxide, "FeO": values["FeOt"] - fe3_oxide * 71.8464 / 159.69 * 2},
            "oxide_sum_wt_pct": fsum(v for k, v in values.items() if k not in {"F", "Cl"}),
            "cation_sum_apfu": fsum(cations.values()),
            "unmodelled_optional_oxides": sorted(method["components"].keys() - values.keys()), "warnings": warnings}

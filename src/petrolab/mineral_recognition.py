from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from petrolab.analyte_dictionary import ELEMENTS

from petrolab.mineral_reference import MINERAL_REFERENCE_VERSION, catalog_hash, references_by_target


MINERAL_RECOGNITION_RULESET_VERSION = "2027.01.9"
MINERAL_RECOGNITION_CATALOG_HASH = catalog_hash()


@dataclass(frozen=True)
class MineralCandidate:
    target: str
    score: float
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class MineralRecognition:
    target: str
    confidence: str
    reasons: tuple[str, ...]
    candidates: tuple[MineralCandidate, ...]
    ruleset_version: str = MINERAL_RECOGNITION_RULESET_VERSION
    reference_version: str = MINERAL_REFERENCE_VERSION
    catalog_hash: str = MINERAL_RECOGNITION_CATALOG_HASH


def _value(row: Mapping[str, Any], *keys: str) -> float:
    for key in keys:
        try:
            value = float(row.get(key, np.nan))
        except (TypeError, ValueError):
            continue
        if np.isfinite(value):
            return value
    return float("nan")


def _sum(row: Mapping[str, Any], *keys: str) -> float:
    values = [_value(row, key) for key in keys]
    return float(sum(value for value in values if np.isfinite(value)))


def _between(value: float, low: float, high: float) -> bool:
    return np.isfinite(value) and low <= value <= high


def _gt(value: float, limit: float) -> bool:
    return np.isfinite(value) and value > limit


def _lt(value: float, limit: float) -> bool:
    return np.isfinite(value) and value < limit


def _fraction(*values: float) -> tuple[float, ...]:
    arr = np.asarray(values, dtype=float)
    arr[~np.isfinite(arr)] = 0.0
    total = float(arr.sum())
    if total <= 0:
        return tuple(0.0 for _ in arr)
    return tuple(float(value / total) for value in arr)



def divalent_element_amounts(row: Mapping[str, Any]) -> tuple[float, ...]:
    """Elemental molar amounts from reported oxide-equivalent masses, not valence/site calls.

    Used only for exploratory candidate ratios. Missing components contribute no
    known amount to the sum; they are not imputed as source measurements.
    The import gate rejects overlapping iron bases independently.
    """
    fe_total = _value(row, "FeOt")
    fe2o3_total = _value(row, "Fe2O3t")
    if np.isfinite(fe_total):
        fe = fe_total / 71.8444
    elif np.isfinite(fe2o3_total):
        fe = 2 * fe2o3_total / 159.6882
    else:
        fe = _sum(row, "FeO") / 71.8444 + 2 * _sum(row, "Fe2O3") / 159.6882
    return (_sum(row, "CaO") / 56.0774, _sum(row, "MgO") / 40.3044, fe,
            _sum(row, "MnO") / 70.9374, _sum(row, "SrO") / 103.6194, _sum(row, "BaO") / 153.3264)


def carbonate_compatible_matrix(row: Mapping[str, Any]) -> bool:
    """Reject positive quantified incompatible chemistry; missing anions stay unknown."""
    for key, limit in (("SiO2", 8), ("P2O5", 5), ("SO3", 8), ("TiO2", 5),
                       ("Cr2O3", 5), ("Al2O3", 8), ("ZrO2", 5), ("Nb2O5", 5), ("Ta2O5", 5), ("Fe2O3", 5)):
        value = _value(row, key)
        if np.isfinite(value) and value >= limit:
            return False
    divalent_moles = sum(divalent_element_amounts(row))
    known_halogens = _sum(row, "F") / 18.9984 + _sum(row, "Cl") / 35.45
    # Quantified substantial halogen/cation ratio contradicts ordinary carbonate chemistry.
    return divalent_moles > 0 and known_halogens / divalent_moles < 0.35


# Sulfide recognition is a distinct, elemental wt.% chemical-family path. It
# neither converts oxide equivalents nor computes/reuses a normalized S=1 formula.
SULFIDE_METALS = {"Fe": 55.845, "Cu": 63.546, "Zn": 65.38, "Pb": 207.2,
                  "Mn": 54.938, "Co": 58.933, "Ni": 58.693, "Cd": 112.414}
ELEMENTAL_SULFIDE_FIELDS = frozenset(ELEMENTS) | {"Total"}


def elemental_sulfide_requested(fields, numeric=None) -> bool:
    fields = set(fields)
    if "S" not in fields or not (fields & SULFIDE_METALS.keys()):
        return False
    if fields <= ELEMENTAL_SULFIDE_FIELDS:
        return True
    # A routine oxide table with trace elemental S/Cu must not be re-routed.
    # Conversely positive diagnostic elemental sulfide mass in a mixed basis
    # is intentionally rejected, never silently projected to oxides.
    return bool(numeric is not None and _gt(_value(numeric, "S"), 8)
                and any(_gt(_value(numeric, key), 10) for key in SULFIDE_METALS))


def known_sulfide_mass(row: Mapping[str, Any]) -> float:
    return _sum(row, "S", *SULFIDE_METALS)


def sulfide_mass_supported(row: Mapping[str, Any]) -> bool:
    fields = {k for k in row if np.isfinite(_value(row, k))}
    return (elemental_sulfide_requested(fields, row) and fields <= ELEMENTAL_SULFIDE_FIELDS
            and _between(_value(row, "S"), 8, 65)
            and 90 <= known_sulfide_mass(row) <= 108
            and _sum(row, *sorted(fields - {"Total"})) <= 110
            and all(_value(row, k) >= 0 for k in fields)
            and not _gt(_value(row, "O"), 3)
            and _sum(row, "As", "Sb", "Se", "Te") <= 5)


def score_elemental_sulfides(row: Mapping[str, Any]) -> dict[str, MineralCandidate]:
    if not sulfide_mass_supported(row):
        return {}
    sulfur = _value(row, "S") / 32.06  # explicitly measured elemental sulfur
    metal_moles = {k: _sum(row, k) / mass for k, mass in SULFIDE_METALS.items()}
    total_metals = sum(metal_moles.values())
    if total_metals <= 0:
        return {}
    fe, cu, zn, pb = (metal_moles[k] for k in ("Fe", "Cu", "Zn", "Pb"))
    total_ratio = total_metals / sulfur
    fe_group = fe + metal_moles["Co"] + metal_moles["Ni"]
    reason = f"quantified elemental S + diagnostic metals sum {known_sulfide_mass(row):.3g} wt.%; unquantified components not substituted"
    target = detail = None
    if pb / total_metals >= 0.88 and _between(pb / sulfur, 0.80, 1.20):
        target, detail = "Pb-dominant sulfide-like", f"measured elemental Pb/S molar ratio {pb/sulfur:.3g}"
    elif zn / total_metals >= 0.60 and _between(total_ratio, 0.80, 1.20):
        target, detail = "Zn-dominant sulfide-like", f"Zn-dominant quantified metal inventory; metal/S molar ratio {total_ratio:.3g}"
    elif ((fe + cu) / total_metals >= 0.85 and _between(fe / sulfur, 0.35, 0.68)
          and _between(cu / sulfur, 0.30, 0.68) and _between((fe + cu) / sulfur, 0.80, 1.20)):
        target, detail = "Cu-Fe sulfide-like", f"both Fe/S {fe/sulfur:.3g} and Cu/S {cu/sulfur:.3g} measured; mixtures/structure unresolved"
    elif (fe / total_metals >= 0.80 and _between(fe_group / sulfur, 0.40, 0.63)
          and _between(total_ratio, 0.40, 0.68)):
        target, detail = "Fe-disulfide-like", f"Fe-dominant elemental metal/S molar ratio {total_ratio:.3g}; polymorph unresolved"
    elif fe / total_metals >= 0.80 and _between(total_ratio, 0.80, 1.15):
        target, detail = "Fe-rich monosulfide-like", f"Fe-dominant elemental metal/S molar ratio {total_ratio:.3g}; structure/redox unresolved"
    if not target:
        return {}
    return {target: MineralCandidate(target, 8.5, (reason, detail, "chemical family only; no species, valence, or structural formula inferred"))}


def known_major_oxide_mass(row: Mapping[str, Any]) -> float:
    """Observed oxide subtotal, not H2O/CO2 by difference or source Total."""
    return _sum(row, "SiO2", "TiO2", "Al2O3", "FeO", "FeOt", "Fe2O3", "Fe2O3t",
                "Cr2O3", "MnO", "MgO", "CaO", "Na2O", "K2O", "NiO", "P2O5",
                "BaO", "SrO", "ZnO", "ZrO2", "Nb2O5", "Ta2O5", "SO3")


def zeolite_like_target(row: Mapping[str, Any]) -> tuple[str, str] | None:
    """Compatible low-subtotal framework; does NOT establish hydration.
    Na versus Ca dominance requires both Na and Ca quantitative.
    """
    sio2, al2o3, na2o, cao, k2o = (_value(row, k) for k in ("SiO2", "Al2O3", "Na2O", "CaO", "K2O"))
    if not (_between(sio2, 40, 68) and _between(al2o3, 17, 34)):
        return None
    if not (75 <= known_major_oxide_mass(row) <= 96 and
            _sum(row, "MgO", "FeO", "FeOt", "Fe2O3", "Fe2O3t", "MnO", "TiO2", "Cr2O3") < 4):
        return None
    si = sio2 / 60.0843
    al = 2 * al2o3 / 101.9613
    na = 2 * _sum(row, "Na2O") / 61.9789
    ca = _sum(row, "CaO") / 56.0774
    k = 2 * _sum(row, "K2O") / 94.196
    charge = na + 2 * ca + k
    if not (na + ca > 0 and 0.40 <= al / si <= 0.85 and 0.75 <= charge/al <= 1.25 and k/charge <= 0.15):
        return None
    reason = f"Na/Ca-Al-Si framework balance, Al/Si {al/si:.3g}, known oxide subtotal {known_major_oxide_mass(row):.3g} wt.%; hydration/structure unverified"
    if np.isfinite(na2o) and np.isfinite(cao):
        na_fraction = na / (na + 2*ca)
        if na_fraction >= 0.75:
            return "Na-dominant zeolite-like framework", reason + f"; measured Na charge fraction {na_fraction:.3g}"
        if na_fraction <= 0.25:
            return "Ca-dominant zeolite-like framework", reason + f"; measured Na charge fraction {na_fraction:.3g}"
    return "Na-Ca zeolite-like framework", reason + "; Na/Ca endmember or dominance not established"

def score_candidates(row: Mapping[str, Any]) -> dict[str, MineralCandidate]:
    """Score conservative EPMA chemical targets.

    The output target is deliberately a chemical phase/family when routine EPMA chemistry
    cannot distinguish crystallographic polymorphs or volatile/Li-dependent species. The
    caller must treat the result as a suggestion, never as an IMA species determination.
    """
    present_fields = {key for key in row if np.isfinite(_value(row, key))}
    if elemental_sulfide_requested(present_fields, row):
        return score_elemental_sulfides(row)
    sio2 = _value(row, "SiO2")
    tio2 = _value(row, "TiO2")
    al2o3 = _value(row, "Al2O3")
    cr2o3 = _value(row, "Cr2O3")
    feo = _value(row, "FeOt", "FeO")
    fe2o3 = _value(row, "Fe2O3t", "Fe2O3")
    mno = _value(row, "MnO")
    mgo = _value(row, "MgO")
    cao = _value(row, "CaO")
    sro = _value(row, "SrO")
    bao = _value(row, "BaO")
    na2o = _value(row, "Na2O")
    k2o = _value(row, "K2O")
    p2o5 = _value(row, "P2O5")
    zro2 = _value(row, "ZrO2")
    y2o3 = _value(row, "Y2O3")
    so3 = _value(row, "SO3")
    f = _value(row, "F")
    cl = _value(row, "Cl")

    scores: dict[str, list[Any]] = defaultdict(lambda: [0.0, []])

    def add(target: str, points: float, reason: str) -> None:
        scores[target][0] += float(points)
        scores[target][1].append(reason)

    mafic = _sum(row, "MgO", "FeO", "FeOt", "MnO")
    alkalis = _sum(row, "Na2O", "K2O")
    trivalent = _sum(row, "Al2O3", "Cr2O3", "Fe2O3", "Fe2O3t")
    divalent = _sum(row, "CaO", "MgO", "FeO", "FeOt", "MnO")
    ree = _sum(row, "La2O3", "Ce2O3", "CeO2", "Nd2O3", "Pr2O3", "Sm2O3", "Gd2O3")

    if _gt(p2o5, 20) and _gt(cao, 20):
        add("apatite", 10, "high P2O5 + CaO")
    if _gt(p2o5, 20) and ree > 20:
        add("monazite", 10, "REE-rich phosphate")
    if _gt(p2o5, 20) and (_gt(y2o3, 15) or _sum(row, "Y2O3", "Yb2O3", "Dy2O3", "Er2O3") > 20):
        add("xenotime", 10, "Y-HREE-rich phosphate")
    if _gt(zro2, 45) and (not np.isfinite(sio2) or sio2 < 10):
        add("baddeleyite", 11, "ZrO2-dominant, Si-poor")
    if _gt(zro2, 45) and _between(sio2, 20, 40):
        add("zircon", 11, "ZrO2-rich silicate")
    if _gt(tio2, 45) and _gt(cao, 25) and (not np.isfinite(sio2) or sio2 < 10):
        add("perovskite", 11, "Ca-Ti oxide, Si-poor")
    if _between(tio2, 20, 45) and _between(cao, 18, 35) and _between(sio2, 20, 42):
        add("titanite", 10, "Ca-Ti silicate")
    if _gt(tio2, 80) and (not np.isfinite(sio2) or sio2 < 5):
        add("TiO2 phase", 11, "TiO2-dominant oxide")
    if _gt(so3, 25) and _gt(bao, 35):
        add("barite", 11, "Ba-S sulfate")
    if _gt(so3, 25) and _gt(sro, 25):
        add("celestine", 11, "Sr-S sulfate")
    if _gt(so3, 30) and _gt(cao, 25) and (not np.isfinite(sio2) or sio2 < 5):
        add("Ca-sulfate", 10, "Ca-S sulfate; hydration state unresolved by EPMA")
    if ree > 35 and _gt(f, 2) and (not np.isfinite(sio2) or sio2 < 10):
        add("REE-fluorocarbonate", 9, "REE-rich F-bearing non-silicate")

    # CaF2 requires quantitative F/Ca near 2 using explicitly oxide-equivalent CaO.
    ca_moles, mg_moles, fe_moles, mn_moles, sr_moles, ba_moles = divalent_element_amounts(row)
    all_cation_moles = ca_moles + mg_moles + fe_moles + mn_moles + sr_moles + ba_moles
    f_ca = (f / 18.9984) / ca_moles if ca_moles > 0 and np.isfinite(f) else float("nan")
    if (_gt(f, 20) and _gt(cao, 40) and _between(f_ca, 1.65, 2.35)
            and ca_moles / all_cation_moles > 0.9
            and _sum(row, "SiO2", "Al2O3", "P2O5", "SO3", "TiO2", "ZrO2", "Nb2O5", "Ta2O5") < 5
            and alkalis < 3 and not _gt(cl, 5) and ree < 5):
        add("Ca-F fluoride", 10, f"quantitative F/Ca elemental molar ratio {f_ca:.3g}; Ca-F fluoride chemical phase")

    if carbonate_compatible_matrix(row):
        ca_f, mg_f, fe_f, mn_f, sr_f, ba_f = _fraction(ca_moles, mg_moles, fe_moles, mn_moles, sr_moles, ba_moles)
        carbonate_oxide_mass = divalent + _sum(row, "SrO", "BaO", "Fe2O3", "Fe2O3t")
        if ca_f > 0.80 and carbonate_oxide_mass > 35:
            add("Ca-carbonate", 8, "Ca-dominant carbonate-like cation chemistry; CO2 and structure not inferred")
        if ca_f > 0.30 and mg_f > 0.25 and carbonate_oxide_mass > 35:
            add("Ca-Mg carbonate", 8, "Ca-Mg-dominant carbonate-like molar cation balance")
        if ca_f > 0.25 and fe_f > 0.20 and carbonate_oxide_mass > 35:
            add("Ca-Fe-Mg carbonate", 7.5, "Ca-Fe-Mg carbonate-like molar cation balance; Fe valence unresolved")
        if mg_f > 0.75 and carbonate_oxide_mass > 30:
            # Mg-rich low-Si compositions may instead contain brucite or periclase.
            if _gt(_value(row, "CO2"), 10) or (not _gt(mgo, 55) and not _gt(sio2, 5)):
                add("Mg-carbonate", 8, "Mg-dominant carbonate-like molar cation balance")
            elif _gt(mgo, 55) and _between(sio2, 0, 5):
                add("Mg-rich non-silicate", 8, "Mg-rich low-Si phase; oxide/hydroxide/carbonate state unresolved")
        if fe_f > 0.70 and carbonate_oxide_mass > 30:
            add("Fe-carbonate", 8, "Fe-dominant carbonate-like molar cation balance; Fe valence unresolved")
        if mn_f > 0.65 and carbonate_oxide_mass > 30:
            add("Mn-carbonate", 8, "Mn-dominant carbonate-like molar cation balance")
        if sr_f > 0.55 and carbonate_oxide_mass > 25:
            add("Sr-carbonate", 8.5, "Sr-dominant carbonate-like molar cation balance; CO2 not inferred")

    if (not np.isfinite(sio2) or sio2 < 7) and _sum(row, "Al2O3", "Cr2O3", "FeO", "FeOt", "Fe2O3", "Fe2O3t", "MgO", "TiO2") > 70:
        if _gt(cr2o3, 20):
            add("Cr-spinel", 8, "Cr-rich spinel oxide")
        if _gt(tio2, 12) and _sum(row, "FeO", "FeOt", "Fe2O3", "Fe2O3t") > 25:
            add("Fe-Ti oxide", 8, "Fe-Ti oxide")
        if _sum(row, "FeO", "FeOt", "Fe2O3", "Fe2O3t") > 55 and (not np.isfinite(tio2) or tio2 < 12):
            add("Fe-oxide", 7.5, "Fe-dominant oxide")
        if _gt(al2o3, 20) and _sum(row, "MgO", "FeO", "FeOt") > 10:
            add("spinel-group oxide", 7, "Al-rich spinel-group oxide")

    if _gt(sio2, 92) and _sum(row, "Al2O3", "MgO", "FeO", "FeOt", "CaO", "Na2O", "K2O") < 5:
        add("silica", 11, "SiO2-dominant phase")
    if _between(sio2, 34, 42) and _between(al2o3, 55, 66) and mafic < 5 and alkalis < 3 and (not np.isfinite(cao) or cao < 3):
        add("Al2SiO5 phase", 11, "Al2SiO5 stoichiometry; polymorph unresolved")

    framework = zeolite_like_target(row)

    # Analcime is a hydrous Na-Al-Si framework phase. In volatile-free normalized EPMA totals it
    # overlaps Na feldspar, so high Al2O3 and sub-albite SiO2 are required before it can outrank
    # plagioclase. This deliberately avoids trying to distinguish hydration state from EPMA alone.
    if (
        framework is None
        and _between(sio2, 58, 66.5)
        and _between(al2o3, 22, 30)
        and _between(na2o, 7, 16.5)
        and (not np.isfinite(k2o) or k2o < 2)
        and (not np.isfinite(cao) or cao < 2)
        and mafic < 5
    ):
        add("analcime", 8, "analcime-like Na-Al-Si chemistry; hydration/structure unresolved")

    if framework is None and _between(sio2, 55, 72) and _between(al2o3, 16, 32) and mafic < 8:
        na_f, k_f, ca_f = _fraction(na2o, k2o, cao)
        # Ordinary (K,Na,Ca)-aluminosilicate feldspar stoichiometry has
        # no F-bearing anion site. Several wt.% measured elemental F
        # contradicts a confident ordinary-feldspar interpretation even
        # if the measured major oxides overlap feldspar. Keep the candidate
        # for review: neither fluorine-bearing phase identity nor a mixture
        # can be established here. Missing/censored F is NOT treated as
        # quantified F, and this is not a trace-F exclusion threshold.
        f_rich = _gt(f, 2.0)
        feldspar_score = 6.0 if f_rich else 9.0
        f_limit = f"feldspar-like alkali-Al-Si chemistry with quantified F {f:.3g} wt.%; F-bearing or mixed phase unresolved"
        if k_f > 0.65 and alkalis > 8:
            add("K-feldspar", feldspar_score, f_limit if f_rich else "K-dominant feldspar chemistry")
        if na_f + ca_f > 0.65 and (na2o if np.isfinite(na2o) else 0) + (cao if np.isfinite(cao) else 0) > 5:
            add("plagioclase", feldspar_score, f_limit if f_rich else "Na-Ca feldspar chemistry")
    if (framework is None and _between(sio2, 36, 48) and _between(al2o3, 25, 40) and alkalis > 12
            and mafic < 7 and 2 * al2o3 / 101.9613 / (sio2 / 60.0843) >= 0.82):
        na_f, k_f = _fraction(na2o, k2o)
        if na_f >= 0.55:
            add("nepheline", 9, "Na-dominant alkali feldspathoid chemistry")
        elif k_f > 0.70 and sio2 < 40:
            add("kalsilite", 9, "K-rich low-Si feldspathoid chemistry")
    if _between(sio2, 48, 58) and _between(al2o3, 20, 28) and _gt(k2o, 15) and mafic < 5:
        add("leucite", 9, "K-rich feldspathoid with leucite-like Si/Al")
    if _between(sio2, 30, 42) and _between(al2o3, 25, 38) and _gt(na2o, 15) and (_gt(cl, 0.5) or _gt(so3, 0.5)):
        add("sodalite-group", 8, "Na-rich feldspathoid with Cl/S")

    # The Ca(Mg,Fe,Mn)SiO4 target needs both Ca/Si and other divalent-cation/Si
    # close to unity. A broad weight-percent gate alone mistakes calcic Fe-Ti
    # garnet for monticellite when iron is published as FeOt. Here total Fe is
    # used only to count elemental cations, NOT assigned to a valence or site.
    si_amount = sio2 / 60.0843 if np.isfinite(sio2) and sio2 > 0 else float("nan")
    ca_amount = cao / 56.0774 if np.isfinite(cao) else 0.0
    iron_forms = [key for key in ("FeO", "FeOt", "Fe2O3", "Fe2O3t") if np.isfinite(_value(row, key))]
    iron_overlap = any(key in iron_forms for key in ("FeOt", "Fe2O3t")) and len(iron_forms) > 1
    iron_amount = (_sum(row, "FeO", "FeOt") / 71.8444 + 2 * _sum(row, "Fe2O3", "Fe2O3t") / 159.6882)
    mg_mn_amount = _sum(row, "MgO") / 40.3044 + _sum(row, "MnO") / 70.9374
    ca_ratio = ca_amount / si_amount
    mafic_ratio = (mg_mn_amount + iron_amount) / si_amount
    oxide_mass = known_major_oxide_mass(row)
    al_ratio = 2 * _sum(row, "Al2O3") / 101.9613 / si_amount
    charge = (2 * _sum(row, "Na2O") / 61.9789 + 2 * _sum(row, "K2O") / 94.196 + 2*ca_amount)
    # Independent ideal elemental ratios: M2SiO4 = 2; M3Si2O5(OH)4 = 1.5.
    if (not iron_overlap and _between(sio2, 28, 46) and mafic > 35
            and _between(mafic_ratio, 1.75, 2.30) and 93 <= oxide_mass <= 105
            and (not np.isfinite(cao) or cao < 8) and (not np.isfinite(al2o3) or al2o3 < 8)):
        add("olivine", 9 if mafic_ratio <= 2.25 else 8.5,
            f"near-M2SiO4 elemental ratio {mafic_ratio:.3g} and high known oxide subtotal")
    if (not iron_overlap and _between(sio2, 33, 50) and _gt(mgo, 18)
            and _between(mafic_ratio, 1.30, 1.70) and _between(al_ratio, 0, 0.20)
            and cao < 5 and alkalis < 3 and not _gt(tio2, 3)):
        add("serpentine-like silicate", 8.5, f"Mg-Fe/Si elemental ratio {mafic_ratio:.3g}; serpentine-like chemistry, OH/polymorph/mixing unresolved")
    chlorite_like = (not iron_overlap and _between(sio2, 22, 43) and _between(al2o3, 10, 30)
                     and _between(mafic_ratio, 1.20, 2.0) and _between(al_ratio, 0.40, 1.05)
                     and mafic > 20 and ca_ratio < 0.15 and alkalis < 4
                     and _between(charge / (al_ratio * si_amount), 0, 0.30)
                     and 75 <= oxide_mass <= 95 and not _gt(tio2, 3)) if al_ratio > 0 else False
    if chlorite_like:
        add("chlorite-smectite-like phyllosilicate", 8.5, f"Mg-Fe-Al-Si elemental ratios and known oxide subtotal {oxide_mass:.3g} wt.%; layering/OH unresolved")
    if (
        not iron_overlap and _between(sio2, 30, 43) and _between(cao, 20, 40)
        and _between(ca_ratio, 0.78, 1.22) and _between(mafic_ratio, 0.78, 1.22)
        and 93 <= oxide_mass <= 105  # no inference from incomplete anhydrous matrix
        and _sum(row, "Al2O3", "TiO2", "Cr2O3") < 5
        and _sum(row, "Fe2O3") < 2 and alkalis < 3
    ):
        add("monticellite", 8, "Ca(Mg,Fe,Mn)SiO4-like elemental cation proportions; valence not estimated")
    # Independent ideal cation ratios: Ca2M5Si8 (calcic amphibole) has Ca/Si=.25,
    # M/Si=.625 and (Ca+M)/Si=.875; CaMSi2 pyroxene has .5, .5 and 1.
    # The low-Ca M7Si8 amphibole ratio is .875 versus 1 in MSiO3 pyroxene.
    # Real substitutions, anhydrous normalization, alteration and beam mixtures
    # can overlap. Do not infer OH, Fe valence, A/B/T sites or species; only
    # favor the medium amphibole-family hypothesis with concordant measured ratios.
    ca_m_ratio = ca_ratio + mafic_ratio
    alkali_ratio = (2 * _sum(row, "Na2O") / 61.9789 + 2 * _sum(row, "K2O") / 94.196) / si_amount
    common_amph = (not iron_overlap and np.isfinite(cao) and np.isfinite(mgo)
                   and _between(sio2, 39, 64) and 88 <= oxide_mass <= 105
                   and _between(alkali_ratio, 0, 0.10) and _between(al_ratio, 0, 0.35))
    calcic_amph = (common_amph and _between(ca_ratio, 0.17, 0.34)
                   and _between(mafic_ratio, 0.54, 0.82) and _between(ca_m_ratio, 0.78, 1.04))
    mg_fe_amph = (common_amph and _between(ca_ratio, 0, 0.16)
                  and _between(mafic_ratio, 0.74, 0.92) and _between(ca_m_ratio, 0.75, 0.97)
                  and _between(al_ratio, 0, 0.25)
                  and (oxide_mass < 99 or ca_m_ratio <= 0.91))
    # A nearly full oxide subtotal is compatible with anhydrous normalization
    # and makes the competing pyroxene interpretation harder to exclude.
    # For nearly full low-Ca oxides, require a ratio near the .875 amphibole
    # endmember rather than confusing ordinary near-one pyroxene chemistry.
    # An oxide deficit is NOT a quantitative water measurement. Broad bounds are
    # applied uniformly, independently of the reported mineral or source.
    prefer_calcic = calcic_amph and ca_m_ratio <= 0.96 and oxide_mass < 99
    prefer_mg_fe = mg_fe_amph and ca_m_ratio <= 0.94 and oxide_mass < 99
    if calcic_amph:
        name = "Ti-rich calcic amphibole" if _gt(tio2, 3) else "calcic amphibole"
        add(name, 8.5 if prefer_calcic else 7.5,
            f"calcic amphibole-like elemental Ca/Si {ca_ratio:.3g}, Mg+Fe+Mn/Si {mafic_ratio:.3g}; OH/structure unresolved")
    elif mg_fe_amph:
        add("Mg-Fe amphibole-like", 8.5 if prefer_mg_fe else 7.5,
            f"Mg-Fe amphibole-like elemental (Ca+Mg+Fe+Mn)/Si {ca_m_ratio:.3g}; OH/structure unresolved")
    if not (prefer_calcic or prefer_mg_fe) and _between(sio2, 45, 58) and _between(cao, 10, 28) and mafic > 8 and (not np.isfinite(k2o) or k2o < 2):
        if _gt(na2o, 5) and _gt(al2o3, 8):
            add("Na-Ca clinopyroxene", 7.5, "Na-Ca-Al clinopyroxene chemistry")
        elif _gt(na2o, 7) and (_gt(fe2o3, 8) or (_gt(feo, 8) and _lt(mgo, 8))):
            add("Na-clinopyroxene", 8, "Na-Fe/Al clinopyroxene chemistry")
        else:
            # A quantified Ca/Si near .25 is compatible with ordinary
            # calcic amphibole rather than the CaMSi2 pyroxene endmember
            # (.5). If the known matrix is too incomplete for the existing
            # calcic-amphibole gate and the known other mafic ratio is also
            # deficient, a weight-only pyroxene suggestion is not diagnostic.
            # Do NOT infer missing Fe, OH or a phase: retain ambiguity.
            partial_overlap = (oxide_mass < 88 and _between(ca_ratio, 0.17, 0.34)
                               and _between(mafic_ratio, 0, 0.54))
            add("clinopyroxene", 6 if partial_overlap else 7,
                f"incomplete Ca-Mg silicate matrix ({oxide_mass:.3g} wt.%, Ca/Si {ca_ratio:.3g}); pyroxene/amphibole unresolved"
                if partial_overlap else "Ca-Mg-Fe pyroxene chemistry")
    if not (prefer_calcic or prefer_mg_fe) and _between(sio2, 48, 60) and mafic > 20 and (not np.isfinite(cao) or cao < 5) and (not np.isfinite(na2o) or na2o < 2.5):
        add("orthopyroxene", 8, "low-Ca Mg-Fe pyroxene chemistry")
    if not (prefer_calcic or prefer_mg_fe) and _between(sio2, 45, 58) and _between(cao, 4, 10) and mafic > 18:
        add("low-Ca pyroxene", 6.5, "intermediate-Ca pyroxene chemistry")
    if not calcic_amph and not mg_fe_amph and _between(sio2, 36, 56) and _between(al2o3, 4, 22) and _between(cao, 5, 16) and _sum(row, "Na2O", "K2O") > 1.0 and mafic > 8:
        if _gt(tio2, 3):
            add("Ti-rich calcic amphibole", 7, "Ti-rich calcic amphibole-like chemistry")
        else:
            add("calcic amphibole", 6.5, "Ca-bearing hydrous mafic silicate chemistry")
    if _between(sio2, 45, 60) and _gt(na2o, 5) and (not np.isfinite(cao) or cao < 7) and mafic > 8:
        add("sodic amphibole", 6.5, "Na-rich low-Ca amphibole-like chemistry")
    if _between(sio2, 45, 58) and _gt(na2o, 3) and _between(cao, 4, 10) and mafic > 8:
        add("sodic-calcic amphibole", 6, "Na-Ca amphibole-like chemistry")

    na_k_total = (na2o if np.isfinite(na2o) else 0.0) + (k2o if np.isfinite(k2o) else 0.0)
    k_alkali_fraction = (k2o / na_k_total) if np.isfinite(k2o) and na_k_total > 0 else 0.0
    if _between(sio2, 30, 52) and _gt(k2o, 5) and k_alkali_fraction >= 0.60 and _between(al2o3, 0.3, 35):
        if mafic > 10:
            # Hydrous mica legitimately has a low oxide subtotal, so do not
            # require anhydrous mass closure. But a known major subtotal below
            # 80 wt.% without positive quantified Fe leaves a substantial
            # unresolved inventory; a K-bearing partial matrix may also be
            # mixed/interlayered. Preserve the exploratory candidate, not a
            # selected target or inferred Fe/OH. Zero Fe does not repair mass.
            partial_mica = oxide_mass < 80 and iron_amount <= 0
            add("trioctahedral mica", 6.0 if partial_mica else 9.0,
                (f"K-dominant mica-like chemistry; known major oxide subtotal {oxide_mass:.3g} wt.% "
                 "without positive quantified Fe; incomplete or mixed phase unresolved")
                if partial_mica else "K-dominant Mg-Fe mica chemistry")
        elif al2o3 > 20:
            add("dioctahedral mica", 8, "K-dominant Al-rich mica chemistry")

    # The nominal framework of ordinary garnet X3Y2Si3O12 is anhydrous and
    # alkali-poor. The old broad oxide weight gate also fitted pargasitic
    # amphibole, especially if Fe was withheld as unquantified. Retain the
    # competing chemistry as a low-score candidate but do not claim a mineral
    # target from an incomplete matrix or substantial Na/K. This does not
    # exclude unusual alkali-bearing or hydrated garnet; it requests review.
    # Independent Ca-Al hydrogarnet-like extension is not subject to this gate.
    garnet_supported = 93 <= oxide_mass <= 105 and alkali_ratio <= 0.10
    garnet_limit = (f"limited garnet-like chemistry; known oxide subtotal {oxide_mass:.3g} wt.%, "
                    f"Na+K/Si {alkali_ratio:.3g}; competing/unknown phase requires review")
    if not iron_overlap and not chlorite_like and _between(sio2, 32, 45) and trivalent > 12 and divalent > 20 and alkalis < 4:
        if _gt(tio2, 5) and _gt(cao, 15):
            add("Ti-rich garnet", 7.5 if garnet_supported else 6.0,
                "Ca-Ti-rich garnet chemistry" if garnet_supported else garnet_limit)
        else:
            add("garnet", 8 if garnet_supported else 6.0,
                "alkali-poor divalent + trivalent garnet balance" if garnet_supported else garnet_limit)
    # Garnets have eight cations per three Si-site units in Ca3Y2Si3O12 (Y/Si
    # ~2/3). FeOt does not establish ferric iron, so only a medium-confidence
    # family suggestion is allowed. Allow modest substitutions in Si and Y;
    # require the *total* elemental cation balance, not a reported mineral name.
    y_ratio = (iron_amount + 2 * _sum(row, "Al2O3") / 101.9613
               + 2 * _sum(row, "Cr2O3") / 151.9904
               + _sum(row, "TiO2") / 79.866
               + _sum(row, "ZrO2") / 123.222) / si_amount
    total_ratio = ca_ratio + y_ratio + mg_mn_amount / si_amount
    if ("garnet" not in scores and "Ti-rich garnet" not in scores and not iron_overlap
            and _between(sio2, 30, 43) and _between(cao, 25, 40) and alkalis < 4
            and _between(ca_ratio, 0.80, 1.15) and _between(y_ratio, 0.50, 0.85)
            and _between(total_ratio, 1.45, 1.90) and _lt(mgo, 5) and _lt(mno, 5)
            and ("FeOt" in iron_forms or "Fe2O3t" in iron_forms or "Fe2O3" in iron_forms)):
        add("garnet", 8 if garnet_supported else 6.0,
            "Ca-rich garnet-like elemental cation balance; Fe valence and species unresolved" if garnet_supported else garnet_limit)
    if _between(sio2, 34, 42) and _between(cao, 15, 28) and _between(al2o3, 18, 35) and trivalent > 20 and mafic < 20:
        if ree > 5:
            add("REE-epidote", 7.5, "REE-bearing epidote-group chemistry")
        else:
            add("epidote-group", 7, "Ca-Al-Fe epidote-group chemistry")

    if _between(sio2, 42, 52) and _between(al2o3, 28, 38) and _between(mgo, 5, 18) and mafic < 25 and alkalis < 5:
        add("cordierite", 7, "Mg-Al silicate with cordierite-like chemistry")
    if _between(sio2, 25, 35) and _gt(al2o3, 45) and _sum(row, "FeO", "FeOt", "MgO") > 8:
        add("staurolite", 6.5, "Al-rich Fe-Mg silicate")
    if _between(sio2, 28, 42) and _between(al2o3, 20, 38) and _sum(row, "FeO", "FeOt", "MgO", "CaO", "Na2O") > 8 and _value(row, "B2O3") > 3:
        add("tourmaline-group", 8, "B-bearing complex silicate")

    return {
        target: MineralCandidate(target=target, score=float(score), reasons=tuple(reasons))
        for target, (score, reasons) in scores.items()
        if score > 0
    }


def recognize_mineral(row: Mapping[str, Any]) -> MineralRecognition:
    scores = score_candidates(row)
    if not scores:
        return MineralRecognition("", "unresolved", ("no diagnostic chemical target matched",), ())
    ranked = tuple(sorted(scores.values(), key=lambda item: (-item.score, item.target)))
    best = ranked[0]
    second_score = ranked[1].score if len(ranked) > 1 else 0.0
    margin = best.score - second_score
    if best.score >= 9 and margin >= 2:
        confidence = "high"
        target = best.target
    elif best.score >= 7 and margin >= 1.5:
        confidence = "medium"
        target = best.target
    else:
        confidence = "ambiguous"
        target = ""
    reasons = best.reasons
    if confidence == "ambiguous" and len(ranked) > 1:
        reasons = reasons + (f"competing candidate: {ranked[1].target}",)
    return MineralRecognition(target, confidence, reasons, ranked[:5])


def recognize_dataframe(dataframe: pd.DataFrame) -> pd.DataFrame:
    out = dataframe.copy()
    results = [recognize_mineral(row) for row in out.to_dict(orient="records")]
    out["Suggested Mineral"] = [item.target for item in results]
    out["Mineral suggestion confidence"] = [item.confidence for item in results]
    out["Mineral suggestion reason"] = ["; ".join(item.reasons) for item in results]
    out["Mineral suggestion ruleset"] = MINERAL_RECOGNITION_RULESET_VERSION
    out["Mineral reference version"] = MINERAL_REFERENCE_VERSION
    out["Mineral reference hash"] = MINERAL_RECOGNITION_CATALOG_HASH
    out["Mineral candidate ranking"] = [
        "; ".join(f"{candidate.target}:{candidate.score:g}" for candidate in item.candidates)
        for item in results
    ]
    return out


def chemically_resolvable_targets() -> tuple[str, ...]:
    return tuple(sorted(references_by_target()))

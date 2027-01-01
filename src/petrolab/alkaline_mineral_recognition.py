from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

import math

from petrolab.mineral_recognition import (carbonate_compatible_matrix, divalent_element_amounts,
    known_major_oxide_mass, zeolite_like_target)


ALKALINE_EXTENSION_VERSION = "2027.01.4"


@dataclass(frozen=True)
class AlkalineCandidate:
    target: str
    score: float
    reasons: tuple[str, ...]


def _value(row: Mapping[str, Any], *keys: str) -> float:
    for key in keys:
        try:
            value = float(row.get(key, float("nan")))
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            return value
    return float("nan")


def _sum(row: Mapping[str, Any], *keys: str) -> float:
    return sum(v for v in (_value(row, key) for key in keys) if math.isfinite(v))


def _finite_lt(value: float, limit: float) -> bool:
    return (not math.isfinite(value)) or value < limit


def score_alkaline_candidates(row: Mapping[str, Any]) -> dict[str, AlkalineCandidate]:
    """Conservative alkaline/carbonatite EPMA recognition layer.

    These rules intentionally return chemical targets, not IMA species, where routine
    EPMA cannot resolve site occupancy, H2O/OH, oxidation state, structural polymorphs,
    or light elements. They are designed as additive suggestions for the main PetroLab
    recognizer and therefore use strong gates to avoid stealing common rock-forming phases.
    """

    sio2 = _value(row, "SiO2")
    tio2 = _value(row, "TiO2")
    al2o3 = _value(row, "Al2O3")
    feo = _value(row, "FeOt", "FeO")
    mgo = _value(row, "MgO")
    cao = _value(row, "CaO")
    na2o = _value(row, "Na2O")
    k2o = _value(row, "K2O")
    mno = _value(row, "MnO")
    p2o5 = _value(row, "P2O5")
    nbo = _value(row, "Nb2O5", "Nb2O5 [wt.%]")
    ta2o5 = _value(row, "Ta2O5", "Ta2O5 [wt.%]")
    zro2 = _value(row, "ZrO2")
    sro = _value(row, "SrO")
    bao = _value(row, "BaO")
    f = _value(row, "F")
    cl = _value(row, "Cl")
    ree = _sum(row, "La2O3", "Ce2O3", "CeO2", "Pr2O3", "Nd2O3", "Sm2O3", "Gd2O3", "Y2O3")

    out: dict[str, AlkalineCandidate] = {}

    def add(target: str, score: float, *reasons: str) -> None:
        previous = out.get(target)
        candidate = AlkalineCandidate(target, float(score), tuple(reasons))
        if previous is None or candidate.score > previous.score:
            out[target] = candidate

    # Nb-Ta-rich oxide chemistry does not identify a structure.
    nbta = sum(v for v in (nbo, ta2o5) if math.isfinite(v))
    if nbta >= 35 and _finite_lt(sio2, 8) and _finite_lt(p2o5, 8):
        def amount(key, mass, multiplicity=1):
            return _sum(row, key) * multiplicity / mass
        ca, mg, fe, mn, sr, ba = divalent_element_amounts(row)
        nb_ta = ((nbo / 265.8128 if math.isfinite(nbo) else 0.0)
                 + (ta2o5 / 441.8926 if math.isfinite(ta2o5) else 0.0)) * 2
        b_like = nb_ta + amount("TiO2", 79.866) + amount("ZrO2", 123.222) + amount("HfO2", 210.488)
        na = amount("Na2O", 61.9789, 2)
        large = (ca + na + sr + ba + amount("PbO", 223.199) + amount("UO2", 270.027)
                 + amount("ThO2", 264.037) + amount("La2O3", 325.809, 2)
                 + amount("Ce2O3", 328.230, 2) + amount("CeO2", 172.114)
                 + amount("Pr2O3", 329.813, 2) + amount("Nd2O3", 336.481, 2)
                 + amount("Sm2O3", 348.719, 2))
        large_ratio = large / b_like
        fe_mn_ratio = (fe + mn) / b_like
        ca_na_ratio = (ca + na) / b_like
        f_ratio = (f / 18.9984) / b_like if math.isfinite(f) else float("nan")
        if (0.32 <= fe_mn_ratio <= 0.82 and large_ratio < 0.20 and nb_ta / b_like >= 0.65
                and fe + mn > 0):
            add("Fe-Mn Nb-Ta oxide", 8.5,
                f"elemental (Fe+Mn)/(Nb+Ta+Ti+Zr+Hf) {fe_mn_ratio:.3g}; columbite-tantalite-like oxide, structure unresolved")
        elif (0.65 <= large_ratio <= 1.25 and fe_mn_ratio < 0.22 and ca_na_ratio >= 0.30
              and ((math.isfinite(cao) and cao >= 1 and math.isfinite(na2o) and na2o >= 1)
                   or (math.isfinite(f_ratio) and f_ratio >= 0.20))):
            add("pyrochlore-supergroup", 8.5,
                f"Nb/Ta-rich oxide with supporting Ca/Na or quantitative F; large/B-like elemental ratio {large_ratio:.3g}; sites/anion/structure unresolved")
        else:
            add("Nb-Ta oxide", 7.5, "Nb/Ta-rich, Si/P-poor oxide; available chemistry does not resolve structural family")

    # Loparite/perovskite-related REE-Na titanate. We deliberately avoid a species
    # call because loparite-(Ce), perovskite and related members form broad solid solutions.
    if math.isfinite(tio2) and tio2 >= 35 and ree >= 8 and math.isfinite(na2o) and na2o >= 4 and _finite_lt(sio2, 8):
        add(
            "REE-Na titanate (loparite-type)",
            11.5,
            "TiO2-rich, REE-bearing, Na-bearing, Si-poor oxide",
        )

    # Melilite group (akermanite-gehlenite solid solutions and related members).
    # For Ca2(Mg1-x Alx)(Si2-x Alx)O7, (Mg+Al)/Si = 1.5*Ca/Si - 1.
    # This rejects CaMgSiO4 (monticellite) rather than promoting it to melilite.
    # Allow modest Na/Ca and Fe/Mn substitutions; no missing oxide is persisted as 0.
    si_moles = sio2 / 60.0843 if math.isfinite(sio2) and sio2 > 0 else float("nan")
    large_site = (_sum(row, "CaO") / 56.0774 + 2 * _sum(row, "Na2O") / 61.9789) / si_moles
    iron_forms = {key for key in ("FeO", "FeOt", "Fe2O3", "Fe2O3t")
                  if math.isfinite(_value(row, key))}
    iron_overlap = len(iron_forms) > 1 and bool(iron_forms & {"FeOt", "Fe2O3t"})
    _, _, fe_amount, _, _, _ = divalent_element_amounts(row)
    tetrahedral = _sum(row, "MgO") / 40.3044 + 2 * _sum(row, "Al2O3") / 101.9613 + fe_amount
    melilite_ratio = (tetrahedral + _sum(row, "MnO") / 70.9374) / si_moles
    balance_error = abs(melilite_ratio - (1.5 * large_site - 1.0))
    oxide_mass = known_major_oxide_mass(row)
    # Melilite is an anhydrous Ca silicate. A large measured oxide deficit may
    # hide Fe or another major component: the partial molar ratio alone cannot
    # exclude monticellite. The supplied Total does NOT certify completeness.
    # Never infer the missing mass's composition, valence, or structural sites.
    # This gate applies only to melilite, not hydrous or carbonate candidates.
    if (
        math.isfinite(sio2)
        and 20 <= sio2 <= 45
        and math.isfinite(cao)
        and 30 <= cao <= 50
        and _sum(row, "MgO", "Al2O3") >= 8
        and not iron_overlap
        and 93 <= oxide_mass <= 105
        and balance_error <= 0.30
        and _finite_lt(na2o, 8)
        and _finite_lt(k2o, 5)
    ):
        add("melilite-group", 9.0 if oxide_mass >= 97 and balance_error <= 0.20 else 8.5,
            f"Ca-rich Mg-Al silicate with known oxide subtotal {oxide_mass:.3g} wt.% and melilite-like elemental balance; structure unresolved")

    # Pectolite / Na-Ca pyroxenoid chemistry. H cannot be measured by routine EPMA,
    # therefore the target is explicitly chemical unless OH/H2O is independently known.
    if (
        math.isfinite(sio2)
        and 48 <= sio2 <= 58
        and math.isfinite(cao)
        and 28 <= cao <= 38
        and math.isfinite(na2o)
        and 5 <= na2o <= 12
        and _sum(row, "MgO", "FeO", "FeOt", "Al2O3") < 8
    ):
        add("pectolite-like Na-Ca pyroxenoid", 10.0, "Si-Ca-Na pyroxenoid chemistry; H not resolved by EPMA")

    # Wollastonite and related CaSiO3 chemistry. The rule is intentionally narrow so
    # calcic pyroxenes with substantial Mg/Fe/Al are not captured.
    if (
        math.isfinite(sio2)
        and 48 <= sio2 <= 56
        and math.isfinite(cao)
        and 42 <= cao <= 50
        and _sum(row, "MgO", "FeO", "FeOt", "Al2O3", "Na2O", "K2O") < 6
    ):
        add("wollastonite-type Ca silicate", 10.0, "near-CaSiO3 chemistry")

    # Hydrogarnet chemistry: Ca-Al-rich garnet-like compositions can be recognised,
    # but hydrogarnet substitution itself requires H/OH information not measured by EPMA.
    if (
        math.isfinite(cao)
        and 30 <= cao <= 40
        and math.isfinite(al2o3)
        and 18 <= al2o3 <= 30
        and math.isfinite(sio2)
        and 15 <= sio2 <= 35
        and _sum(row, "MgO", "FeO", "FeOt", "MnO") < 10
    ):
        add("Ca-Al garnet / hydrogarnet-like", 8.5, "Ca-Al garnet-like chemistry; OH substitution unresolved")

    # Shared Na/Ca framework discriminants avoid high feldspar or nepheline calls.
    zeolite = zeolite_like_target(row)
    if zeolite:
        add(zeolite[0], 8.5, zeolite[1])

    # Sr/Ba-rich Ca carbonates are common in evolved carbonatite systems; the broad target
    # is preferable to species names when CO2 is not directly analysed.
    if carbonate_compatible_matrix(row) and _finite_lt(sio2, 5) and _finite_lt(p2o5, 5) and _sum(row, "CaO", "SrO", "BaO") >= 35:
        ca, mg, fe, mn, sr, ba = divalent_element_amounts(row)
        ca_fraction = ca / (ca + mg + fe + mn + sr + ba)
        if ca_fraction >= 0.50 and math.isfinite(sro) and sro >= 10 and math.isfinite(cao) and cao >= 10:
            add("Sr-rich Ca carbonate", 8.5, "Sr-Ca-rich, Si/P-poor carbonate-like chemistry")
        if ca_fraction >= 0.50 and math.isfinite(bao) and bao >= 10 and math.isfinite(cao) and cao >= 10:
            add("Ba-rich Ca carbonate", 8.5, "Ba-Ca-rich, Si/P-poor carbonate-like chemistry")

    # Eudialyte-group-like Na-Ca-Zr silicate. Exact group-member classification is
    # structurally and compositionally complex, so this target stays broad.
    if (
        math.isfinite(zro2)
        and zro2 >= 8
        and math.isfinite(sio2)
        and 35 <= sio2 <= 55
        and math.isfinite(na2o)
        and na2o >= 8
        and math.isfinite(cao)
        and cao >= 5
    ):
        add("eudialyte-group-like Na-Ca-Zr silicate", 9.0, "Na-Ca-Zr-rich silicate chemistry")

    # Lamprophyllite/astrophyllite-like Ti-bearing alkaline silicates are kept at a broad
    # family level because Fe/Mn/K/Na/Ba end-member relations require formula-based work.
    if (
        math.isfinite(tio2)
        and 8 <= tio2 <= 25
        and math.isfinite(sio2)
        and 25 <= sio2 <= 45
        and _sum(row, "Na2O", "K2O") >= 5
        and _sum(row, "FeO", "FeOt", "MnO", "MgO") >= 8
        and _finite_lt(cao, 15)
    ):
        add("alkaline Ti-silicate (astrophyllite/lamprophyllite-like)", 7.5, "alkali-Ti-Fe/Mn silicate chemistry")

    return out

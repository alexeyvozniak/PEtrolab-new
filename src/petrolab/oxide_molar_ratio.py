"""Two measured-oxide molar ratios, not structural formulae.

The selected mass concentrations are reported oxide equivalents. No iron
speciation, oxygen-basis adjustment, volatile inference, or site assignment.
"""
from math import isfinite
import re
from .analyte_dictionary import recognize_analyte

# Nominal CIAAW abridged weights (2024); exact versioned stoichiometric factors.
_NUMERATOR = {
    "Al2O3": ("Al/Si (molar)", "Al", 2, 101.961),
    "MgO": ("Mg/Si (molar)", "Mg", 1, 40.304),
}
DENOMINATOR = "SiO2"


def molar_basis(numerator):
    label, element, cations, molar_mass = _NUMERATOR[numerator]
    return {"method_id":"measured_oxide_cation_ratio_v1","unit":"mol/mol","label":label,
            "numerator":{"oxide":numerator,"element":element,"cations_per_oxide":cations,"molar_mass_g_mol":molar_mass},
            "denominator":{"oxide":DENOMINATOR,"element":"Si","cations_per_oxide":1,"molar_mass_g_mol":60.083},
            "reference":"https://ciaaw.org/abridged-atomic-weights.htm",
            "basis_note":"Molar ratio of independently measured oxide mass percentages; no structural APFU, "
                         "oxygen/site balance, Fe/B/Li/H inference, or normalization to 100%."}


def measured_oxide_label(numerator):
    return _NUMERATOR[numerator][0] if numerator in _NUMERATOR else None


def source_oxide_matches(row,field):
    # Source-preserved PANGAEA titles use exact oxide [%] and optional method
    # suffix. The registry already validates their analytical mass unit.
    keys=row.keys()
    header=row["source_header"] if "source_header" in keys else row["source_column_name"] if "source_column_name" in keys else None
    if not isinstance(header,str):return False
    recognized=recognize_analyte(header)
    if recognized["canonical_field"]==field and recognized.get("unit") in (None,"wt.%"):return True
    return bool(re.fullmatch(re.escape(field)+r"\s*\[\s*%\s*\](?:\s*\(Electron microprobe \(EMP\)\))?",header.strip()))


def molar_cation_ratio(numerator,values):
    if any(not isfinite(v) or not 0<=v<=100 for v in values):
        return None,"outside_composition_domain"
    if values[1]<=0:return None,"zero_denominator"
    _,_,cations,molar_mass=_NUMERATOR[numerator]
    try:
        value=(values[0]/values[1])*(cations*60.083/molar_mass)
    except (OverflowError,ZeroDivisionError):
        return None,"calculation_out_of_range"
    return (value,None) if isfinite(value) else (None,"calculation_out_of_range")

"""Conservative, versioned phase eligibility for literature APFU.

A reported (or user-assigned) phase identity is distinct from composition-based
recognition and from formula applicability. This module does not classify minerals.
Only exact labels from the local IMA-based inventory and audited aliases qualify.
"""
from copy import deepcopy
from dataclasses import dataclass
import json
import unicodedata

from .alkaline_mineral_reference import ALKALINE_MINERALS, ALKALINE_REFERENCE_VERSION
from .mineral_reference import MINERALS, MINERAL_REFERENCE_VERSION, catalog_hash

PHASE_GUARD_VERSION = "1.4.0"
_INVENTORY_SHA256 = catalog_hash()

# New formula methods/versions fail closed until reviewed. The domain is a
# calculation applicability family, not a mineral species determination.
MODEL_DOMAINS = {
    ("formula.olivine.4o", "1.0.1"): "olivine",
    ("formula.feldspar.8o", "1.1.0"): "feldspar",
    ("formula.pyroxene.6o", "1.0.1"): "pyroxene",
    ("formula.pyroxene.6o.droop", "1.0.0"): "pyroxene",
    ("formula.spinel.4o", "1.0.1"): "spinel",
    ("formula.spinel.4o.droop", "1.0.0"): "spinel",
    ("formula.ilmenite.3o", "1.0.1"): "ilmenite",
    ("formula.ilmenite.3o.droop", "1.0.0"): "ilmenite",
    ("formula.zircon.4o", "1.0.1"): "zircon",
    ("formula.perovskite.3o", "1.0.1"): "perovskite",
    ("formula.carbonate.1cat", "1.0.0"): "calcite_series",
    ("formula.carbonate.2cat", "1.0.0"): "dolomite_series",
    ("formula.garnet.12o", "1.0.1"): "dry_silicate_garnet",
    ("formula.garnet.12o.droop", "1.0.0"): "dry_silicate_garnet",
    ("formula.garnet.12o.grew_mco4", "1.0.1"): "titanian_garnet",
    ("formula.garnet.12o.grew_mco4.droop", "1.0.0"): "titanian_garnet",
    ("formula.nepheline.32o", "1.0.1"): "nepheline",
    ("formula.apatite.25oeq", "1.0.1"): "apatite",
    ("formula.titanite.2cat", "1.0.1"): "titanite",
    ("formula.mica.11oeq", "1.0.1"): "mica",
    ("formula.mica.22oeq", "1.0.1"): "mica",
    ("formula.amphibole.23oeq", "1.0.1"): "amphibole",
    ("formula.amphibole.li.free.li2020.pcr", "1.0.0"): "amphibole_pcr",
    ("formula.amphibole.li.bearing.li2020.pcr", "1.0.0"): "amphibole_pcr",
    ("formula.biotite.li2020.pcr", "1.0.0"): "biotite_pcr",
    ("formula.monazite.4o", "1.0.0"): "monazite",
    ("formula.xenotime.4o", "1.0.0"): "xenotime",
    ("formula.baddeleyite.2o", "1.0.0"): "baddeleyite",
    ("formula.barite.4o", "1.0.1"): "barite",
    ("formula.analcime.6o", "1.0.1"): "analcime",
    ("formula.epidote.12_5oeq", "1.0.1"): "clinozoisite_subgroup",
    ("formula.sphalerite.1s", "1.0.0"): "sphalerite",
    ("formula.melilite.7o", "1.0.1"): "melilite_ca_7o",
    ("formula.monazite.1p", "1.0.0"): "monazite",
    ("formula.xenotime.1p", "1.0.0"): "xenotime",
    ("formula.pyrite.1s", "1.0.0"): "pyrite",
    ("formula.chalcopyrite.1s", "1.0.0"): "chalcopyrite",
    ("formula.galena.1s", "1.0.0"): "galena",
}


def _key(label):
    if not isinstance(label, str):
        return ""
    return " ".join(unicodedata.normalize("NFKC", label).casefold().replace("–", "-").replace("−", "-").split())


@dataclass(frozen=True)
class _Phase:
    identity: str
    family: str
    target: str
    domains: frozenset[str]
    group_label: bool = False
    family_label: bool = False


def _domains(item):
    name, family, target = _key(item.name), _key(item.family), _key(item.chemical_target)
    # Accessory, oxide, phosphate, feldspathoid, carbonate, and epidote are too
    # broad for an APFU model. Use the actual target/name, not those umbrella groups.
    if family == "melilite":
        return {"melilite_ca_7o"} if name in {"akermanite", "gehlenite", "soda-melilite"} else set()
    if family in {"olivine", "feldspar", "spinel", "apatite"}:
        return {family}
    if family == "pyroxene":
        return {"pyroxene"} if target != "li-pyroxene" else set()
    if family == "amphibole":
        return {"amphibole", "amphibole_pcr"}
    if family == "mica":
        if target == "li-mica":
            return set()  # fixed oxide model has no Li; generic PCR is not a Li-mica model
        return {"mica", "biotite_pcr"} if name in {"phlogopite", "annite", "biotite"} else {"mica"}
    if family == "garnet":
        # Grew et al. (2013): OH-bearing and non-silicate supergroup members
        # are not the anhydrous Si-bearing 12 O model.
        if target == "garnet":
            return {"dry_silicate_garnet"}
        if target == "ti-rich garnet":
            return {"dry_silicate_garnet", "titanian_garnet"}
        return set()
    if family == "carbonate":
        if name in {"calcite", "magnesite", "siderite", "rhodochrosite", "sr-rich calcite", "ba-rich calcite"}:
            return {"calcite_series"}
        if name in {"dolomite", "ankerite"}:
            return {"dolomite_series"}
        return set()
    if family == "epidote":
        return {"clinozoisite_subgroup"} if name in {"epidote", "clinozoisite", "zoisite"} else set()
    if target in {"zircon", "perovskite", "nepheline", "titanite", "monazite", "xenotime", "baddeleyite", "barite", "analcime"}:
        return {target}
    return {"ilmenite"} if name == "ilmenite" else set()


# The inventory contains conservative chemical targets; it is deliberately not
# an exhaustive IMA species list. Group labels may name a valid model domain
# without asserting a species. The exact source names below are from the
# inventory, published group nomenclature, and audited reference-pack adapters.
_PHASES = {
    _key(item.name): _Phase(_key(item.name), _key(item.family), _key(item.chemical_target),
                           frozenset(_domains(item)),
                           group_label=_key(item.name) in {"biotite", "spinel"})
    for item in (*MINERALS, *ALKALINE_MINERALS)
}


# Additional explicitly documented species relevant to alkaline rocks. These are
# applicability labels, not additions to the chemical recognition classifier.
# IMA CNMNC 2018 newsletter 42 (2017-102), IMA master list Jan 2026:
# https://pubs.geoscienceworld.org/ejm/eurjmin/article/30/2/403/531984/
# https://cnmnc.units.it/files/editor/IMA_Master_List_%282026-01%29.pdf
# Celsian and hyalophane: published EDS/XRD feldspar analyses,
# https://pubs.geoscienceworld.org/msa/ammin/article-abstract/99/11-12/2272/46042/
for name, family, target, domains in (
    ("potassic-richterite", "amphibole", "sodic-calcic amphibole", {"amphibole", "amphibole_pcr"}),
    ("tetraferriphlogopite", "mica", "trioctahedral mica", {"mica"}),
    ("tetraferriannite", "mica", "trioctahedral mica", {"mica"}),
    ("celsian", "feldspar", "barian feldspar", {"feldspar"}),
    ("hyalophane", "feldspar", "barian feldspar", {"feldspar"}),
    ("sphalerite", "sulfide", "sphalerite", {"sphalerite"}),
    ("wurtzite", "sulfide", "wurtzite", set()),
    ("pyrite", "sulfide", "pyrite", {"pyrite"}),
    ("chalcopyrite", "sulfide", "chalcopyrite", {"chalcopyrite"}),
    ("galena", "sulfide", "galena", {"galena"}),
):
    _PHASES[name] = _Phase(name, family, target, frozenset(domains))


def _group(name, family, target, domains, *, family_label=False):
    key = _key(name)
    _PHASES[key] = _Phase(key, family, target, frozenset(domains), True, family_label)


_group("melilite", "melilite", "melilite-group", {"melilite_ca_7o"}, family_label=True)
_group("melilite-group", "melilite", "melilite-group", {"melilite_ca_7o"}, family_label=True)
_group("olivine", "olivine", "olivine", {"olivine"}, family_label=True)
_group("pyroxene", "pyroxene", "pyroxene", {"pyroxene"}, family_label=True)
for target in ("orthopyroxene", "clinopyroxene", "low-Ca pyroxene", "Na-clinopyroxene", "Na-Ca clinopyroxene"):
    _group(target, "pyroxene", _key(target), {"pyroxene"})
_group("amphibole", "amphibole", "amphibole", {"amphibole", "amphibole_pcr"}, family_label=True)
for target in ("calcic amphibole", "Ti-rich calcic amphibole", "sodic amphibole", "sodic-calcic amphibole", "hornblende"):
    _group(target, "amphibole", _key(target), {"amphibole", "amphibole_pcr"})
_group("mica", "mica", "mica", {"mica"}, family_label=True)
for target in ("trioctahedral mica", "dioctahedral mica"):
    _group(target, "mica", target, {"mica"})
_group("feldspar", "feldspar", "feldspar", {"feldspar"}, family_label=True)
for target in ("plagioclase", "K-feldspar", "alkali feldspar"):
    _group(target, "feldspar", _key(target), {"feldspar"})
_group("garnet", "garnet", "garnet", {"dry_silicate_garnet"}, family_label=True)
_group("Ti-rich garnet", "garnet", "ti-rich garnet", {"dry_silicate_garnet", "titanian_garnet"})
_group("spinel", "spinel", "spinel-group oxide", {"spinel"}, family_label=True)
_group("spinel-group oxide", "spinel", "spinel-group oxide", {"spinel"}, family_label=True)
_group("Cr-spinel", "spinel", "cr-spinel", {"spinel"})
_group("apatite", "apatite", "apatite", {"apatite"}, family_label=True)
_group("monazite", "phosphate", "monazite", {"monazite"})
_group("xenotime", "phosphate", "xenotime", {"xenotime"})
_group("clinozoisite subgroup", "epidote", "epidote-group", {"clinozoisite_subgroup"})
_group("calcite series", "carbonate", "calcite series", {"calcite_series"})
_group("dolomite series", "carbonate", "dolomite series", {"dolomite_series"})

# Narrow, exact aliases only. No prefix, substring, fuzzy or chemistry-based
# inference. These source-specific qualifiers occur in verified public packs;
# cpxb etc. remain unverified instead of being decoded heuristically.
_ALIASES = {
    "ol": "olivine", "fo": "forsterite", "picked olivine": "olivine",
    "cpx": "clinopyroxene", "opx": "orthopyroxene",
    "amp": "amphibole", "edenitric hornblende": "hornblende",
    "k-richterite": "potassic-richterite", "potassium richterite": "potassic-richterite", "krt": "potassic-richterite",
    "tetra-ferriphlogopite": "tetraferriphlogopite", "tetra-ferriannite": "tetraferriannite",
    "тетраферрифлогопит": "tetraferriphlogopite", "тетраферрианнит": "tetraferriannite",
    "к-рихтерит": "potassic-richterite", "калиевый рихтерит": "potassic-richterite",
    "цельзиан": "celsian", "гиалофан": "hyalophane",
    "phl": "phlogopite", "bt": "biotite", "ms": "muscovite",
    "phlogopite grains": "phlogopite", "megacryst phlogopite": "phlogopite", "late mica": "mica",
    "kfs": "k-feldspar", "pl": "plagioclase", "late albite": "albite",
    "grt": "garnet", "titanian garnet": "ti-rich garnet", "titaniferous garnet": "ti-rich garnet",
    "spl": "spinel", "ilm": "ilmenite", "ap": "apatite",
    "zrn": "zircon", "ttn": "titanite", "cal": "calcite", "calcite grains": "calcite",
    "sp": "sphalerite", "сфалерит": "sphalerite",
    "mel": "melilite", "åkermanite": "akermanite", "soda melilite": "soda-melilite",
    "мелилит": "melilite", "окерманит": "akermanite", "акерманит": "akermanite",
    "геленит": "gehlenite", "содовый мелилит": "soda-melilite",
    "dol": "dolomite", "ne": "nepheline", "mnz": "monazite", "xtm": "xenotime",
    "bdy": "baddeleyite", "brt": "barite", "anl": "analcime", "ep": "epidote",
    "оливин": "olivine", "форстерит": "forsterite", "фаялит": "fayalite", "пироксен": "pyroxene",
    "клинопироксен": "clinopyroxene", "ортопироксен": "orthopyroxene", "диопсид": "diopside", "авгит": "augite",
    "эгирин": "aegirine", "амфибол": "amphibole", "роговая обманка": "hornblende",
    "каэрсутит": "kaersutite", "паргасит": "pargasite", "тремолит": "tremolite",
    "флогопит": "phlogopite", "биотит": "biotite", "аннит": "annite", "мусковит": "muscovite",
    "слюда": "mica", "полевой шпат": "feldspar", "калиевый полевой шпат": "k-feldspar", "кпш": "k-feldspar",
    "плагиоклаз": "plagioclase", "альбит": "albite", "анортит": "anorthite", "ортоклаз": "orthoclase",
    "гранат": "garnet", "пироп": "pyrope", "альмандин": "almandine", "андрадит": "andradite",
    "гроссуляр": "grossular", "шорломит": "schorlomite", "титанистый гранат": "ti-rich garnet",
    "шпинель": "spinel", "магнетит": "magnetite", "хромит": "chromite", "ильменит": "ilmenite",
    "циркон": "zircon", "перовскит": "perovskite", "кальцит": "calcite", "доломит": "dolomite",
    "анкерит": "ankerite", "магнезит": "magnesite", "сидерит": "siderite", "родохрозит": "rhodochrosite",
    "нефелин": "nepheline", "апатит": "apatite", "фторапатит": "fluorapatite", "титанит": "titanite",
    "сфен": "titanite", "монацит": "monazite", "ксенотим": "xenotime", "бадделеит": "baddeleyite",
    "барит": "barite", "анальцим": "analcime", "аналцим": "analcime", "эпидот": "epidote",
    "клиноцоизит": "clinozoisite", "цоизит": "zoisite", "алланит-(ce)": "allanite-(ce)",
}


def _phase(value):
    key = _key(value)
    return _PHASES.get(_ALIASES.get(key, key))


def _concordant(left, right):
    if left.identity == right.identity:
        return True
    if left.family != right.family:
        return False
    if left.family_label or right.family_label:
        return True
    if (left.group_label or right.group_label) and left.target == right.target:
        return True
    # Conventional subgroups with broader, but still explicit, family names.
    if left.family == "pyroxene" and (left.group_label or right.group_label):
        targets = {left.target, right.target}
        return "clinopyroxene" in targets and bool(targets & {"na-clinopyroxene", "na-ca clinopyroxene", "low-ca pyroxene"})
    if left.family == "amphibole" and (left.group_label or right.group_label):
        targets = {left.identity, right.identity}
        return ("hornblende" in targets and
                bool(targets & {"magnesio-hornblende", "ferro-hornblende", "calcic amphibole", "ti-rich calcic amphibole"}))
    if left.family == "carbonate" and (left.group_label or right.group_label):
        return bool(left.domains & right.domains)
    if left.family == "feldspar" and (left.group_label or right.group_label):
        return {left.target, right.target} == {"alkali feldspar", "k-feldspar"}
    return False


# Source packs may use these broader families ONLY as metadata supporting an
# independently resolved phase; these labels never authorize APFU by themselves.
_UMBRELLA_GROUPS = {
    "phosphate": {"apatite", "phosphate"},
    "oxide": {"oxide", "spinel", "nb-ta oxide", "perovskite-related"},
    "accessory": {"accessory", "apatite", "phosphate", "epidote"},
    "zeolite": {"zeolite"}, "feldspathoid": {"feldspathoid"},
    "carbonate": {"carbonate"}, "sulfate": {"sulfate"}, "epidote": {"epidote"},
}


def _group_consistent(phase, value):
    group = _key(value)
    if not group:
        return True
    if group == phase.family:
        return True
    if group == "zeolite" and phase.identity == "analcime":
        return True
    if group in _UMBRELLA_GROUPS:
        return phase.family in _UMBRELLA_GROUPS[group]
    other = _phase(value)
    return bool(other and _concordant(phase, other))


_RESOLVED_STATUSES = {"resolved", "confirmed", "verified", "canonical", "normalized", "source_reported"}


def _proof(phase, method, domain):
    # The new domains add eligibility only for three new method IDs; retain
    # historical provenance for unchanged formula comparisons.
    guard_version = PHASE_GUARD_VERSION if method["method_id"] in {"formula.pyrite.1s","formula.chalcopyrite.1s","formula.galena.1s"} else "1.3.0"
    return {"phase_guard_version": guard_version,
            "inventory_version": MINERAL_REFERENCE_VERSION, "inventory_sha256": _INVENTORY_SHA256,
            "alkaline_inventory_version": ALKALINE_REFERENCE_VERSION,
            "phase_identity": phase.identity, "phase_family": phase.family,
            "phase_target": phase.target, "formula_domain": domain,
            "method_id": method["method_id"], "method_version": method["version"],
            "phase_evidence_is_not_species_determination": True}


def _maronia_source_alias(record, phase):
    """Exact source-scoped aliases of the independently audited v2 FeOt pack.

    Do not recognize mt/il globally or extend evidence to the old version or
    another source. Dataset/version are attached from the installed manifest.
    """
    aliases={"mt":"magnetite","il":"ilmenite"}
    original=_key(record.get("phase_original"))
    meta=record.get("source_metadata") or {}
    if not isinstance(meta,dict):return None,None
    ordinal=meta.get("source_ordinal")
    if (not phase or aliases.get(original)!=phase.identity
            or record.get("dataset_id")!="pangaea-922960"
            or record.get("version")!="verified-snapshot-2027-01-01-v2-feot"
            or _key(record.get("reference_doi"))!="10.1594/pangaea.922960"
            or meta.get("source_publication_doi")!="10.1016/j.lithos.2020.105911"
            or not isinstance(ordinal,str) or not ordinal.isdecimal()
            or record.get("source_record_id")!="922960-ordinal-"+ordinal
            or meta.get("source_sha256")!="16b3b8f5552ea7bb47e90e2604dde2d14e21cd8b8bcfea12124a6b8db3914101"):
        return None,None
    fe=[m for m in record.get("measurements",[]) if m["field"]=="FeOt" and m.get("reported_fe_form")=="FeOt"]
    if len(fe)!=1:return None,None
    evidence=fe[0].get("source_metadata") or {}
    if not isinstance(evidence,dict):return None,None
    if (evidence.get("reported_fe_basis")!="author_apfu_total_fe_numeric_audit"
            or evidence.get("source_apfu_sha256")!="2312246c5fc7256e2a5c75c291aad27b00e718081f2affc8a6da566fe0787759"):
        return None,None
    return phase,{"phase_guard_version":"1.5.0","source_alias_proof":{
        "dataset_id":record["dataset_id"],"version":record["version"],"doi":record["reference_doi"],
        "ordinal":ordinal,"literal_source_phase":record["phase_original"],"canonical_phase":phase.identity,
        "source_apfu_sha256":evidence["source_apfu_sha256"],"alias_is_not_iron_valence_evidence":True}}


def reference_phase_evidence(record, method):
    """Return (evidence, reason); no numeric input is considered."""
    domain = MODEL_DOMAINS.get((method["method_id"], method["version"]))
    if domain is None:
        return None, "reference_phase_model_unreviewed"
    phase, original = _phase(record.get("phase")), _phase(record.get("phase_original"))
    alias_proof=None
    if not original:
        original,alias_proof=_maronia_source_alias(record,phase)
    status = _key(record.get("phase_status"))
    if (not phase or not original or (status and status not in _RESOLVED_STATUSES)):
        return None, "reference_phase_unverified"
    if not _concordant(phase, original) or not _group_consistent(phase, record.get("phase_group")):
        return None, "reference_phase_metadata_conflict"
    if domain not in phase.domains or domain not in original.domains:
        return None, "reference_phase_model_mismatch"
    return {**_proof(phase, method, domain), **(alias_proof or {}), "kind": "source_phase_label",
            "source_phase": record["phase"], "source_phase_original": record["phase_original"],
            "source_phase_group": record.get("phase_group"), "source_phase_status": record.get("phase_status"),
            "source_phase_vocabulary": record.get("phase_vocabulary")}, None


def _reported_text(evidence):
    return evidence.get("value") if isinstance(evidence, dict) else None


def _assignment_is_current(assignment, analysis, run):
    if not isinstance(assignment, dict) or assignment.get("origin") != "user_assigned" or (
            assignment.get("confidence") != "explicit_assignment" or not assignment.get("annotation_id")
            or assignment.get("source_fingerprint") != run["source"]["source_fingerprint_sha256"]
            or assignment.get("sheet_name") != analysis["sheet_name"]):
        return False
    bounds = assignment.get("range")
    if not isinstance(bounds, dict):
        return False
    if analysis["source_orientation"] == "columns_are_analyses":
        position, start, end = analysis["source_column_number"] - 1, "start_column", "end_column"
    else:
        position, start, end = analysis["source_row_number"], "start_row", "end_row"
    return type(bounds.get(start)) is int and type(bounds.get(end)) is int and bounds[start] <= position <= bounds[end]


def _accepted_phase(connection, analysis_id, reported, assignment, stored):
    # Revalidate the actual persisted acceptance fingerprint, not a classifier
    # confidence score. The source label remains required, and no new prediction
    # can become phase evidence by itself.
    if not isinstance(stored, dict) or not isinstance(stored.get("accepted"), dict):
        return None
    from .mineral_verification import verify_record
    measurements = [dict(row) for row in connection.execute("""
        SELECT canonical_field AS field, unit, raw_token, qualifier, detection_limit,
               value_status, reported_fe_form, fe_handling, source_column_name AS source_header,
               source_column_index, source_row_number AS physical_source_row_number,
               physical_source_column_index, source_cell, measurement_set, method
        FROM measurement WHERE analysis_id = ? ORDER BY rowid
        """, (analysis_id,))]
    accepted = stored["accepted"]
    result = verify_record({"preview_id": analysis_id, "measurements": measurements,
                            "reported_mineral": reported, "mineral_assignment": assignment}, accepted)
    if (result["status"] != "verified" or result.get("accepted") != accepted
            or accepted.get("target") != result.get("prediction")):
        return None
    return accepted


def project_phase_evidence(connection, run, method):
    """Require an explicit, source-bound user phase assignment/acceptance.

    A plain source label, a guessed mineral, or selection of a formula model is
    not equivalent to confirmation. Conflicting stored labels fail closed.
    """
    domain = MODEL_DOMAINS.get((method["method_id"], method["version"]))
    if domain is None:
        return None, "project_phase_model_unreviewed"
    row = connection.execute("""
        SELECT a.source_row_number, a.source_column_number, a.source_orientation, a.sheet_name,
               e.reported_mineral_json, e.mineral_assignment_json, e.mineral_verification_json
        FROM analysis a LEFT JOIN analysis_import_semantics e USING(analysis_id)
        WHERE a.analysis_id = ?
        """, (run["analysis_id"],)).fetchone()
    if not row:
        return None, "project_phase_unconfirmed"
    try:
        reported, assignment, verification = [json.loads(row[name] or "null") for name in
            ("reported_mineral_json", "mineral_assignment_json", "mineral_verification_json")]
        explicit = _assignment_is_current(assignment, row, run)
    except (ValueError, KeyError, TypeError):
        return None, "project_phase_unconfirmed"
    reported_phase = _phase(_reported_text(reported))
    if explicit:
        phase = _phase(_reported_text(assignment))
        evidence = {"kind": "user_assigned_phase", "assignment": deepcopy(assignment)}
        if not phase:
            return None, "project_phase_unconfirmed"
        if reported and (not reported_phase or not _concordant(phase, reported_phase)):
            return None, "project_phase_metadata_conflict"
    else:
        if assignment is not None or not reported_phase:
            return None, "project_phase_unconfirmed"
        accepted = _accepted_phase(connection, run["analysis_id"], reported, assignment, verification)
        phase = _phase(accepted.get("target")) if accepted else None
        if not phase:
            return None, "project_phase_unconfirmed"
        if not _concordant(phase, reported_phase):
            return None, "project_phase_metadata_conflict"
        evidence = {"kind": "user_accepted_phase", "acceptance": deepcopy(accepted)}
    if domain not in phase.domains:
        return None, "project_phase_model_mismatch"
    if reported_phase and domain not in reported_phase.domains:
        # Explicit assignment may refine a genuinely broader reported group,
        # but cannot erase a specifically identified, incompatible phase.
        if not explicit or not reported_phase.group_label:
            return None, "project_phase_model_mismatch"
    return {**_proof(phase, method, domain), **evidence, "analysis_id": run["analysis_id"],
            "reported_mineral": deepcopy(reported)}, None

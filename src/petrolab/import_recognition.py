"""Deterministic structural recognition for import review.

This module proposes roles/fields from source headers. It never persists data and
never guesses an unstated unit from chemistry alone. Automatic recognition may
suggest Ignore, but populated physical source fields remain reviewable.
"""

from __future__ import annotations

import re
from typing import Any
from .analyte_dictionary import (REPORTED_INDICES, REPORTED_INDEX_UNITS, recognize_analyte,
                                 ADDITIONAL_REPORTED_OXIDES, ADDITIONAL_RAW_OXIDE_UNITS, exact_additional_oxide_header)


IDENTITY_FIELDS = {
    "analysis": "Analysis",
    "анализ": "Analysis",
    "spectrum": "Analysis",
    "спектр": "Analysis",
    "sample": "Sample",
    "sampleid": "Sample",
    "smpno": "Sample",
    "образец": "Sample",
    "образца": "Sample",
    "образецid": "Sample",
    "point": "Point",
    "spot": "Point",
    "точка": "Point",
    "analyticalno": "Analysis",
    "аналитическийномер": "Analysis",
    "меткаспектра": "Analysis",
    "анализаepma": "Analysis",
    "анализаэпма": "Analysis",
    "epma": "Analysis",
    "epmanumber": "Analysis",
    "epmaanalysis": "Analysis",
    "epmaanalysisnumber": "Analysis",
    "epmaномер": "Analysis",
    "epmaанализа": "Analysis",
    "epmaanalyzis": "Analysis",
    "анализа": "Analysis",
    "dotno": "Point",
    "точкасims": "Point",
    "точкассимс": "Point",
    "номеробразца": "Sample",
    "образцаномер": "Sample",
}

METADATA_FIELDS = {
    "samplename": "Sample name",
    "названиеобразца": "Sample name",
    "mineral": "Mineral",
    "mineralname": "Mineral",
    "mineralphase": "Mineral",
    "названиеминерала": "Mineral",
    "минеральнаяфаза": "Mineral",
    "method": "Method",
    "метод": "Method",
    "минерал": "Mineral",
    "generation": "Generation",
    "генерация": "Generation",
    "zone": "Generation",
    "зона": "Generation",
    "порода": "Rock",
    "rock": "Rock",
    "источник": "Source",
    "source": "Source",
    "comment": "Comment",
    "commentlena": "Comment",
    "commentgalya": "Comment",
    "position": "Position",
    "sampleposition": "Position",
    "samplelocation": "Position",
    "samplepositionwithindyke": "Position",
    "photono": "Photo number",
    "sizeµm": "Size (µm)",
    "sizeum": "Size (µm)",
}

MEASUREMENT_FIELDS = {
    "sio2": "SiO2", "tio2": "TiO2", "al2o3": "Al2O3", "feo": "FeO", "feot": "FeOt",
    "fe2o3": "Fe2O3", "fe2o3t": "Fe2O3t", "mno": "MnO", "mgo": "MgO", "cao": "CaO",
    "na2o": "Na2O", "k2o": "K2O", "p2o5": "P2O5", "cr2o3": "Cr2O3", "nio": "NiO",
    "f": "F", "cl": "Cl", "o": "O", "na": "Na", "mg": "Mg", "al": "Al", "si": "Si", "p": "P", "s": "S", "k": "K", "ca": "Ca", "ti": "Ti", "mn": "Mn", "fe": "Fe",
    "li": "Li", "rb": "Rb", "ba": "Ba", "sr": "Sr", "ni": "Ni", "cr": "Cr", "co": "Co",
    "sc": "Sc", "v": "V", "cu": "Cu", "zn": "Zn", "ga": "Ga", "y": "Y", "zr": "Zr", "nb": "Nb",
    "mo": "Mo", "cs": "Cs", "la": "La", "ce": "Ce", "pr": "Pr", "nd": "Nd", "sm": "Sm", "eu": "Eu",
    "gd": "Gd", "tb": "Tb", "dy": "Dy", "ho": "Ho", "er": "Er", "tm": "Tm", "yb": "Yb", "lu": "Lu",
    "hf": "Hf", "ta": "Ta", "w": "W", "pb": "Pb", "th": "Th", "u": "U",
    "br": "Br", "b": "B", "as": "As", "se": "Se", "be": "Be", "bi": "Bi",
    "feot": "FeOt", "feotot": "FeOt", "feototal": "FeOt", "feotot": "FeOt",
    "total": "Total", "всего": "Total",
}

DIMENSIONLESS_FIELDS = {
    "87sr86sr0": ("87Sr/86Sr(0)", "ratio"),
    "esrt": ("εSr(t)", "epsilon"),
    "endt": ("εNd(t)", "epsilon"),
}

IRON_FIELDS = {"FeO", "FeOt", "Fe2O3", "Fe2O3t", "Fe"}
VALID_UNITS = {"wt.%", "ppm", "ppb", "apfu", "mol%", "at.%", "ratio", "epsilon", "permil"}


def normalized(value: str | None) -> str:
    if not value:
        return ""
    value = value.lower().replace("₂", "2").replace("₃", "3")
    return "".join(character for character in value if character.isalnum())


def field_token(header: str) -> str:
    text = header.strip()
    text = re.sub(r"\([^)]*\)", "", text)
    text = re.split(r"\s+", text, maxsplit=1)[0]
    return normalized(text)


def unit_from_header(header: str) -> str | None:
    lowered = header.lower().replace("\u00a0", " ")
    compact = re.sub(r"\s+", "", lowered)
    if "ppb" in compact:
        return "ppb"
    if "ppm" in compact or "мкг/г" in compact:
        return "ppm"
    if "apfu" in compact or "а.е.ф." in lowered:
        return "apfu"
    if any(marker in compact for marker in ("at.%", "at%", "atomic%", "атом.%", "атом%", "ат.%", "ат%")):
        return "at.%"
    if any(marker in compact for marker in ("mol%", "мол.%", "мол%")):
        return "mol%"
    if any(marker in compact for marker in ("wt.%", "wt%", "mass%", "мас.%", "мас%", "weight%", "вес%")):
        return "wt.%"
    if compact in {"атом", "атом.", "atomic"}:
        return "at.%"
    return None


def _index_key(source_axis: str) -> str:
    return "source_column_index" if source_axis == "column" else "source_row_index"


def ignored_mapping(source_index: int, *, source_axis: str, source_header: str | None) -> dict[str, Any]:
    """Return an explicit reversible Ignore mapping for a physical source field."""
    return {
        "source_axis": source_axis,
        _index_key(source_axis): source_index,
        "source_header": source_header,
        "target_role": "ignore",
        "canonical_field": source_header or "",
        "unit": None,
        "measurement_semantics": "ignored",
        "review_decision": "unresolved",
    }


def mapping_for_header(
    source_index: int,
    header: str,
    *,
    source_axis: str = "column",
    context_unit: str | None = None,
    project_aliases: dict | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    normalized_header = normalized(header)
    token = field_token(header)
    # An explicit position describes where a sample was taken, not its identifier.
    identity = IDENTITY_FIELDS.get(normalized_header)
    if METADATA_FIELDS.get(normalized_header) != "Position":
        identity = identity or IDENTITY_FIELDS.get(token)
    index_key = _index_key(source_axis)
    base = {"source_axis": source_axis, index_key: source_index, "source_header": header}

    if identity:
        return ({
            **base,
            "target_role": "identity",
            "canonical_field": identity,
            "unit": None,
            "measurement_semantics": "identity",
        }, None)

    metadata = METADATA_FIELDS.get(normalized_header) or METADATA_FIELDS.get(token)
    if metadata:
        return ({
            **base,
            "target_role": "metadata",
            "canonical_field": metadata,
            "unit": None,
            "measurement_semantics": "metadata",
        }, None)

    dimensionless = DIMENSIONLESS_FIELDS.get(normalized_header) or DIMENSIONLESS_FIELDS.get(token)
    if dimensionless:
        field, unit = dimensionless
        return ({
            **base,
            "target_role": "measurement",
            "canonical_field": field,
            "unit": unit,
            "measurement_semantics": "source_derived" if unit == "epsilon" else "measured",
            "review_decision": "recognized",
        }, None)

    recognition = recognize_analyte(header, project_aliases)
    measurement = recognition['canonical_field'] or MEASUREMENT_FIELDS.get(normalized_header) or MEASUREMENT_FIELDS.get(token)
    from .import_preview import reported_fe_form
    form = reported_fe_form(header)
    if form and form != "unresolved":
        measurement = form
    if measurement:
        reported_index = measurement in REPORTED_INDICES
        unit = recognition['unit'] or unit_from_header(header)
        if reported_index:
            unit = unit if unit in REPORTED_INDEX_UNITS else None
        elif measurement in ADDITIONAL_REPORTED_OXIDES:
            literal,explicit=exact_additional_oxide_header(header)
            unit=explicit if literal==measurement and explicit in ADDITIONAL_RAW_OXIDE_UNITS else None
        else:
            unit = unit or context_unit
        if unit:
            return ({
                **base,
                "target_role": "measurement",
                "canonical_field": measurement,
                "unit": unit,
                "measurement_semantics": "source_derived" if reported_index or unit == "epsilon" else "measured",
                "review_decision": "recognized",
                "recognition": recognition,
            }, None)
        ignored = ignored_mapping(source_index, source_axis=source_axis, source_header=header)
        ignored["suggested_target"] = "measurement"
        ignored["suggested_canonical_field"] = measurement
        ignored["recognition"] = recognition
        return (ignored, {
            "code": "UNIT_REQUIRES_REVIEW",
            "source_header": header,
            index_key: source_index,
            "source_axis": source_axis,
            "canonical_field": measurement,
        })

    return (ignored_mapping(source_index, source_axis=source_axis, source_header=header), None)


def mappings_for_row_header(header: tuple[str | None, ...], context_unit: str | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compatibility helper for a header row only.

    New block-based code should use `mappings_for_row_block` so populated blank-
    header columns remain visible.
    """
    mappings: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    for column, raw_header in enumerate(header):
        if raw_header in (None, ""):
            continue
        mapping, warning = mapping_for_header(column, str(raw_header), source_axis="column", context_unit=context_unit)
        mappings.append(mapping)
        if warning:
            warnings.append(warning)
    return mappings, warnings


def _field_mapping(rows, index, header, axis, context_unit, cell):
    """Keep the original header and an independent physical unit reference."""
    from .import_preview import standalone_unit, _column_letters
    if not cell:
        return mapping_for_header(index, header, source_axis=axis, context_unit=context_unit)
    row, col = cell
    raw = rows[row - 1][col]
    unit = standalone_unit(re.sub(r"^all results in\s+", "", raw.strip(), flags=re.I))
    mapping, warning = mapping_for_header(index, header, source_axis=axis, context_unit=unit)
    literal,header_unit=exact_additional_oxide_header(header)
    # A *physical* unit cell is affirmative source evidence, unlike the
    # context_unit fallback in mapping_for_header. Keep original header and
    # cell/token provenance; do not inherit neighboring inferred units.
    if (literal in ADDITIONAL_REPORTED_OXIDES and header_unit is None
            and unit in ADDITIONAL_RAW_OXIDE_UNITS and mapping["target_role"]=="ignore"):
        recognition=mapping.get("recognition",recognize_analyte(header))
        mapping={**ignored_mapping(index,source_axis=axis,source_header=header),
                 "target_role":"measurement","canonical_field":literal,"unit":unit,
                 "measurement_semantics":"measured","review_decision":"recognized","recognition":recognition}
        warning=None
    if "recognition" in mapping:
        recognition = mapping["recognition"]
        recognition["unit_evidence"] = {"source_cell": f"{_column_letters(col)}{row}", "raw_token": raw}
        if mapping["target_role"] == "measurement" and unit and mapping["unit"] != unit:
            field = mapping["canonical_field"]
            mapping = ignored_mapping(index, source_axis=axis, source_header=header)
            mapping.update(suggested_target="measurement", suggested_canonical_field=field, recognition=recognition)
            warning = {"code": "UNIT_REQUIRES_REVIEW", "source_header": header, _index_key(axis): index,
                       "source_axis": axis, "canonical_field": field}
    return mapping, warning


def mappings_for_row_block(
    rows: tuple[tuple[str | None, ...], ...],
    header_row: int,
    data_start_row: int,
    data_end_row: int,
    context_unit: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build mappings for every populated physical column in a row-oriented block."""
    from .import_preview import field_unit_cells
    header = rows[header_row - 1]
    units = field_unit_cells(rows, header_row, data_start_row)
    bounded_end = min(len(rows), data_end_row)
    max_columns = max(
        [len(header), *(len(rows[index - 1]) for index in range(data_start_row, bounded_end + 1))],
        default=0,
    )
    mappings: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    for column in range(max_columns):
        raw_header = header[column] if column < len(header) else None
        has_data = any(
            column < len(rows[row_number - 1]) and rows[row_number - 1][column] not in (None, "")
            for row_number in range(data_start_row, bounded_end + 1)
        )
        if raw_header in (None, "") and not has_data:
            continue
        if raw_header in (None, ""):
            mappings.append(ignored_mapping(column, source_axis="column", source_header=None))
            continue
        mapping, warning = _field_mapping(rows, column, str(raw_header), "column", context_unit, units.get(column))
        mappings.append(mapping)
        if warning:
            warnings.append(warning)
    return mappings, warnings


def mappings_for_column_header(
    rows: tuple[tuple[str | None, ...], ...],
    header_column: int,
    field_start_row: int,
    field_end_row: int,
    context_unit: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compatibility helper for transposed field labels only."""
    mappings: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    column_index = header_column - 1
    for row_number in range(field_start_row, field_end_row + 1):
        row = rows[row_number - 1]
        raw_header = row[column_index] if column_index < len(row) else None
        if raw_header in (None, ""):
            continue
        mapping, warning = mapping_for_header(row_number - 1, str(raw_header), source_axis="row", context_unit=context_unit)
        mappings.append(mapping)
        if warning:
            warnings.append(warning)
    return mappings, warnings


def _published_caption_unit_hints(rows, header_row, header_column, start, end):
    """Field-scoped typed units from two explicit publication caption patterns.

    Do not use free-text citations or a general block default. Only the first
    captioned, vertical Sample table near the top of a sheet is eligible.
    Distinguish oxide wt.% from trace ppm and from separate structural APFU.
    Unknown, calculated/starred, totals, summaries and structural rows
    do not receive inferred units. The cached-formula commit gate still
    applies to every assigned measured field. Preserve the original caption.
    """
    from .import_preview import _column_letters, _header_token, _row_value
    from .analyte_dictionary import COMPONENTS, ELEMENTS
    if not header_row or not 2 <= header_row <= 8:
        return {}
    if _header_token(_row_value(rows[header_row - 1], header_column - 1)) not in {"sample", "sampleid", "samplenumber", "analysis", "образец", "анализ"}:
        return {}
    caption = None
    for number in range(1, min(3, header_row)):
        cells = [(i, str(v).strip()) for i, v in enumerate(rows[number - 1]) if v and str(v).strip()]
        if not cells:
            continue
        if len(cells) != 1 or not re.match(r"(?:Supplementary\s+)?Table\s+\d+\s*[.:]", cells[0][1], re.I):
            return {}
        col, text = cells[0]
        caption = (number, col, text, rows[number - 1][col])
        break
    if caption is None:
        return {}
    number, col, text, raw = caption
    # A previous table header between caption and selected header conflicts.
    if any(_header_token(_row_value(rows[n - 1], header_column - 1)) in {"sample", "sampleid", "samplenumber", "analysis", "образец", "анализ"}
           for n in range(number + 1, header_row)):
        return {}
    mixed = bool(re.search(r"whole[-– ]rock\s+major[-– ]elements?\s*\(\s*wt\.?\s*%\s*\)\s+and\s+trace[-– ]elements?\s*\(\s*ppm\s*\)", text, re.I))
    epma = bool(re.search(r"oxide concentrations are reported in\s+wt\.?\s*%\s+and structural formulae? in\s+a\.?p\.?f\.?u\.?", text, re.I))
    if mixed == epma:
        return {}
    evidence = {"source_cell": f"{_column_letters(col)}{number}", "raw_token": raw}
    components = set(COMPONENTS) - {"Total", "LOI", "H2O", "H2O+", "H2O-", "CO2", "Li2O", "B2O3"}
    def label(n):
        return str(_row_value(rows[n - 1], header_column - 1) or "").strip()
    def analyte(n):
        raw_label = label(n)
        if re.search(r"[*†‡]|\bcalc(?:ulated)?\b", raw_label, re.I):
            return None
        found = recognize_analyte(raw_label)
        return found["canonical_field"] if found["automatic"] else None
    first = next((n for n in range(start, min(end, len(rows)) + 1) if analyte(n) in components), None)
    if first is None:
        return {}
    result = {}
    if mixed:
        # A physical blank separator must divide the major oxide group
        # and a contiguous recognized trace-element group.
        separator = next((n for n in range(first + 1, min(end, len(rows)) + 1)
                          if not any(v and str(v).strip() for v in rows[n - 1])), None)
        if separator is None:
            return {}
        major = [n for n in range(first, separator) if analyte(n) in components]
        if len(major) < 2:
            return {}
        trace = []
        for n in range(separator + 1, min(end, len(rows)) + 1):
            if analyte(n) not in ELEMENTS:
                break
            trace.append(n)
        if len(trace) < 2:
            return {}
        result.update({n: ("wt.%", evidence) for n in major})
        result.update({n: ("ppm", evidence) for n in trace})
    else:
        # A separate Total or structural-formula marker bounds the oxide
        # fraction before APFU rows. Never assign APFU or ions from a title.
        boundary = next((n for n in range(first + 1, min(end, len(rows)) + 1)
                         if _header_token(label(n)) in {"total", "totalpercent", "всего", "сумма"}
                         or any(re.search(r"structural formula|atoms of oxygen", str(v or ""), re.I) for v in rows[n - 1])), None)
        if boundary is None:
            return {}
        major = [n for n in range(first, boundary) if analyte(n) in components]
        if len(major) < 2:
            return {}
        result.update({n: ("wt.%", evidence) for n in major})
    return result


def mappings_for_column_block(
    rows: tuple[tuple[str | None, ...], ...],
    header_column: int,
    field_start_row: int,
    field_end_row: int,
    data_start_column: int,
    data_end_column: int,
    context_unit: str | None = None,
    *,
    header_row: int | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build mappings for every populated physical field row in a transposed block."""
    from .import_preview import aligned_unit_column
    unit_column = aligned_unit_column(rows, header_row, header_column, field_start_row, field_end_row) if header_row else None
    caption_hints = _published_caption_unit_hints(rows, header_row, header_column, field_start_row, field_end_row) if not context_unit else {}
    mappings: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    header_column_index = header_column - 1
    first_data_index = max(0, data_start_column - 1)
    last_data_index = max(first_data_index, data_end_column - 1)
    for row_number in range(field_start_row, min(field_end_row, len(rows)) + 1):
        row = rows[row_number - 1]
        raw_header = row[header_column_index] if header_column_index < len(row) else None
        has_data = any(
            column < len(row) and row[column] not in (None, "")
            for column in range(first_data_index, last_data_index + 1)
        )
        if raw_header in (None, "") and not has_data:
            continue
        source_index = row_number - 1
        if raw_header in (None, ""):
            mappings.append(ignored_mapping(source_index, source_axis="row", source_header=None))
            continue
        unit_cell = None
        if unit_column and unit_column < data_start_column and unit_column <= len(row) and row[unit_column - 1]:
            unit_cell = (row_number, unit_column - 1)
        if row_number in caption_hints and unit_cell is None:
            unit, evidence = caption_hints[row_number]
            mapping, warning = mapping_for_header(source_index, str(raw_header), source_axis="row", context_unit=unit)
            if "recognition" in mapping:
                recognition = mapping["recognition"]
                recognition["unit_evidence"] = dict(evidence)
                if mapping["target_role"] == "measurement" and mapping["unit"] != unit:
                    field = mapping["canonical_field"]
                    mapping = ignored_mapping(source_index, source_axis="row", source_header=str(raw_header))
                    mapping.update(suggested_target="measurement", suggested_canonical_field=field, recognition=recognition)
                    warning = {"code": "UNIT_REQUIRES_REVIEW", "source_header": str(raw_header),
                               "source_row_index": source_index, "source_axis": "row", "canonical_field": field}
        else:
            mapping, warning = _field_mapping(rows, source_index, str(raw_header), "row", context_unit, unit_cell)
            if row_number in caption_hints and unit_cell and mapping.get("target_role") == "measurement" and mapping.get("unit") != caption_hints[row_number][0]:
                recognition = mapping.get("recognition", {})
                recognition["caption_unit_evidence"] = dict(caption_hints[row_number][1])
                field = mapping["canonical_field"]
                mapping = ignored_mapping(source_index, source_axis="row", source_header=str(raw_header))
                mapping.update(suggested_target="measurement", suggested_canonical_field=field, recognition=recognition)
                warning = {"code": "UNIT_REQUIRES_REVIEW", "source_header": str(raw_header),
                           "source_row_index": source_index, "source_axis": "row", "canonical_field": field}
        mappings.append(mapping)
        if warning:
            warnings.append(warning)
    return mappings, warnings

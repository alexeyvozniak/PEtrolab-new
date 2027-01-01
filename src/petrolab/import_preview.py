"""Read-only analytical import inspection, validation and planning.

Workbook semantics stay in Python. Logical blocks may be row- or column-oriented,
but source files are never rewritten and planned values retain physical cell
coordinates.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import json
import re
import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from .analyte_dictionary import UNIT_PATTERNS, recognize_analyte


XLSX_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
XLSX_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = {"x": XLSX_MAIN, "r": XLSX_REL, "pr": PACKAGE_REL}
KNOWN_HEADER_TOKENS = {
    "analysis", "sample", "point", "spot", "mineral", "generation",
    "анализ", "образец", "точка", "минерал", "генерация", "спектр",
    "sio2", "mgo", "tio2", "al2o3", "feo", "feot", "fe2o3", "cao", "na2o", "k2o", "f",
    "li", "rb", "ba", "sr", "la", "ce", "nd", "u", "th",
}
IRON_FIELDS = {"feo", "feot", "fe2o3", "fe2o3t", "fetotal"}
VALID_UNITS = {"wt.%", "mass%", "at.%", "ppm", "ppb", "apfu", "mol%", "ratio", "epsilon", "permil"}
VALID_ORIENTATIONS = {"rows_are_analyses", "columns_are_analyses"}
OLE_COMPOUND_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
VALID_OWNERSHIP_MODES = {"linked_external", "managed_copy"}
ROLE_SEMANTICS = {
    "identity": {"identity"},
    "metadata": {"metadata"},
    "interpretation": {"source_interpretation"},
    "ignore": {"ignored"},
    "measurement": {"measured", "source_derived"},
}


class ImportCommandError(ValueError):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    def projection(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}


@dataclass(frozen=True)
class SheetInspection:
    name: str
    rows: tuple[tuple[str | None, ...], ...]
    header_rows: tuple[int, ...]
    warnings: tuple[dict[str, Any], ...] = ()
    cached_formula_cells: frozenset[str] = frozenset()

    def projection(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "used_range": {
                "rows": len(self.rows),
                "columns": max((len(row) for row in self.rows), default=0),
            },
            "candidate_header_rows": list(self.header_rows),
        }


@dataclass(frozen=True)
class SourceInspection:
    path: Path
    source_format: str
    fingerprint: str
    sheets: tuple[SheetInspection, ...]
    warnings: tuple[dict[str, Any], ...] = ()

    def projection(self) -> dict[str, Any]:
        blocks = [
            {"sheet_name": sheet.name, **block}
            for sheet in self.sheets
            for block in candidate_blocks(sheet)
        ]
        return {
            "source_path": self.path.name,
            "source_format": self.source_format,
            "source_fingerprint": self.fingerprint,
            "sheets": [sheet.projection() for sheet in self.sheets],
            "candidate_blocks": blocks,
            "warnings": [*self.warnings, *(warning for sheet in self.sheets for warning in sheet.warnings)],
        }


def _fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def semantic_fingerprint(recipe: dict[str, Any]) -> str:
    projection = {
        "source_format": recipe.get("source_format"),
        "ownership_mode": recipe.get("ownership_mode"),
        "sections": recipe.get("sections"),
        "global_decisions": recipe.get("global_decisions"),
    }
    raw = json.dumps(projection, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _column_index(reference: str) -> int:
    match = re.match(r"([A-Z]+)", reference)
    if not match:
        return 0
    result = 0
    for letter in match.group(1):
        result = result * 26 + ord(letter) - ord("A") + 1
    return result - 1


def _column_letters(index: int) -> str:
    value = index + 1
    result = ""
    while value:
        value, remainder = divmod(value - 1, 26)
        result = chr(ord("A") + remainder) + result
    return result


def _header_token(value: str | None) -> str:
    if not value:
        return ""
    value = value.lower().replace("₂", "2").replace("₃", "3")
    return re.sub(r"[^a-zа-яё0-9]", "", value)


def _number(value: str | None) -> float | None:
    if value is None:
        return None
    token = str(value).strip().replace("\u00a0", "").replace(",", ".")
    if not token or token.startswith("<"):
        return None
    try:
        return float(token.rstrip("%"))
    except ValueError:
        return None


def _header_signature(row: tuple[str | None, ...] | list[str | None]) -> tuple[str, ...]:
    return tuple(_header_token(value) for value in row if value not in (None, ""))


def _looks_like_generic_header(rows: list[list[str | None]], index: int) -> bool:
    """Detect unfamiliar tables without turning ordinary data rows into headers.

    Generic fallback is deliberately strict: all populated header cells must be
    textual labels, then at least two following non-empty rows must be numeric in
    at least two of those columns. Known geochemical/identity headers use the
    separate vocabulary path and do not need this fallback.
    """
    row = rows[index]
    # Formula errors in calculated columns are never evidence of another
    # table header. Keep those cells in the raw sheet and provenance.
    excel_errors = {"#div/0!", "#ref!", "#value!", "#n/a", "#name?", "#num!", "#null!", "#spill!", "#calc!"}
    populated = [(column, value) for column, value in enumerate(row)
                 if value not in (None, "") and value.strip().casefold() not in excel_errors]
    if len(populated) < 3:
        return False
    if any(_number(value) is not None or _qualifier(value)[0] == "below_detection_limit"
           for _, value in populated):
        return False
    if _unit_band(row) or _method_band(row):
        return False
    if any(len(str(value).strip()) > 120 for _, value in populated):
        return False

    following: list[list[str | None]] = []
    for candidate in rows[index + 1:index + 8]:
        if any(value not in (None, "") for value in candidate):
            following.append(candidate)
        if len(following) == 3:
            break
    if len(following) < 2:
        return False

    numeric_rows = 0
    threshold = min(3, max(2, len(populated) // 2))
    for candidate in following:
        numeric = sum(
            1 for column, _ in populated
            if column < len(candidate) and _number(candidate[column]) is not None
        )
        if numeric >= threshold:
            numeric_rows += 1
    return numeric_rows >= 2


def _field_label(value: str | None) -> str:
    return (value or "").strip().casefold().replace("₂", "2").replace("₃", "3")


def _repeated_field_end(rows: list[list[str | None]], index: int) -> int:
    """Find a transposed block before duplicate field names split it into rows."""
    axis = rows[index]
    if not axis or _field_label(axis[0]) not in {"field", "поле", "компонент", "показатель", "элемент"}:
        return index
    axis_name = _field_label(axis[0])
    repeated = [i for i in range(2, len(axis)) if _field_label(axis[i]) == axis_name]
    if not repeated:
        return index
    labels: set[str] = set()
    numeric_rows = 0
    end = index
    for position in range(index + 1, len(rows)):
        row = rows[position]
        if not row or not row[0] or _field_label(row[0]) == axis_name:
            break
        field = recognize_analyte(row[0])["canonical_field"]
        if not field:
            break
        if any(_number(value) is not None for value in row[1:]):
            numeric_rows += 1
        if any(recognize_analyte(_row_value(row, i) or "")["canonical_field"] for i in repeated):
            labels.add(field)
        end = position
    return end if len(labels) >= 2 and numeric_rows >= 2 else index


def _numeric_oxide_axis(rows, index):
    """Recognize a vertical WDS oxide block with a labelled percent caption
    and a physical row of unique integer point numbers.

    'Oxides %' says the values are percentages but NOT which basis. Detect
    boundaries only; no unit assignment, phase inference or duplicate merge.
    Omit a trailing dash placeholder and stop before totals or a new caption.
    """
    from .analyte_dictionary import COMPONENTS
    if index < 1:
        return None
    caption = rows[index - 1]
    labels = [(i, str(v).strip()) for i, v in enumerate(caption) if _has_cell_content(v)]
    if len(labels) != 1:
        return None
    column, text = labels[0]
    if column >= 4 or not re.fullmatch(r"(?:oxides?|оксиды)\s*(?:\(\s*)?(?:wt\.?\s*%|mass\s*%|мас\.?\s*%|%)(?:\s*\))?", text, re.I):
        return None
    header = rows[index]
    if _has_cell_content(_row_value(header, column)):
        return None
    point_columns = []
    point_ids = set()
    for c in range(column + 1, len(header)):
        raw = str(_row_value(header, c) or "").strip()
        if re.fullmatch(r"[1-9]\d*", raw):
            if raw in point_ids:
                return None
            point_ids.add(raw)
            point_columns.append(c)
        elif raw in {"", "-", "—"}:
            # Only a trailing placeholder is safe; don't bridge a new table.
            if any(_has_cell_content(v) and str(v).strip() not in {"-", "—"} for v in header[c + 1:]):
                return None
            break
        else:
            return None
    if len(point_columns) < 2:
        return None
    allowed = set(COMPONENTS) - {"Total", "LOI"}
    oxide_count = 0
    end = index
    for i in range(index + 1, len(rows)):
        row = rows[i]
        field = recognize_analyte(_row_value(row, column) or "")
        name = field["canonical_field"]
        if not field["automatic"] or name not in allowed | {"F", "Cl"}:
            break
        values = [value_status(_row_value(row, c)) for c in point_columns]
        if not any(v in {"numeric", "below_detection_limit"} for v in values):
            break
        if name in allowed:
            oxide_count += 1
        end = i
    return (column, point_columns, end) if oxide_count >= 2 and end - index >= 3 else None


def _element_isotope_axis(rows, index):
    """Exact adjacent Elements / Isotopes captions identify a metadata axis.

    Isotope mass labels describe ICP-MS channels, not a second analysis
    column or an isotope ratio. Detect only matching elemental field/channel
    pairs with quantified data. Leave %- or ppm-basis and sample grouping for
    explicit review; never shift a value across a merged row.
    """
    from .analyte_dictionary import ELEMENTS
    row = rows[index]
    for column, label in enumerate(row[:4]):
        if _header_token(label) not in {"element", "elements"} or _header_token(_row_value(row, column + 1)) not in {"isotope", "isotopes"}:
            continue
        ids = [c for c in range(column + 2, len(row)) if _has_cell_content(row[c])]
        if len(ids) < 2:
            continue
        detected = []
        for i in range(index + 1, min(len(rows), index + 257)):
            following = rows[i]
            raw_field = _row_value(following, column) or ""
            raw_isotope = _row_value(following, column + 1) or ""
            if _header_token(raw_field) in {"element", "elements"} and _header_token(raw_isotope) in {"isotope", "isotopes"}:
                break
            name = recognize_analyte(raw_field)["canonical_field"]
            isotope = re.fullmatch(r"\s*[1-9]\d{0,2}\s*([A-Z][a-z]?)\s*", raw_isotope)
            if name in ELEMENTS and isotope and isotope[1] == name and sum(
                    value_status(_row_value(following, c)) == "numeric" for c in ids) >= 2:
                detected.append(i)
        if len(detected) >= 3:
            return column, ids, detected[0], detected[-1], len(detected)
    return None


def _transposed_axis(rows, index):
    """Strong vertical evidence even with numeric IDs or intervening captions."""
    isotope_axis = _element_isotope_axis(rows, index)
    if isotope_axis is not None:
        return isotope_axis[0]
    row = rows[index]
    for column, label in enumerate(row[:4]):
        if _header_token(label) not in {"sample", "analysis", "образец", "анализ", "field", "element", "элемент"}:
            continue
        ids = [j for j in range(column + 1, len(row)) if _has_cell_content(row[j])]
        if len(ids) < 2:
            continue
        if sum(recognize_analyte(row[j])["automatic"] for j in ids[:8]) >= 2:
            continue
        fields = 0
        for following in rows[index + 1:index + 10]:
            field = _row_value(following, column)
            if field and recognize_analyte(field)["automatic"] and sum(
                _number(_row_value(following, j)) is not None
                or _qualifier(_row_value(following, j))[0] == "below_detection_limit"
                for j in ids
            ) >= 2:
                fields += 1
                if fields >= 3:
                    return column
    return None


def _header_candidates(rows: list[list[str | None]]) -> tuple[int, ...]:
    result: list[int] = []
    short_tokens = {token for token in KNOWN_HEADER_TOKENS if len(token) <= 2}
    long_tokens = tuple(token for token in KNOWN_HEADER_TOKENS if len(token) > 2)
    missing_markers = {"n.d.", "n/d", "n.a.", "n/a", "#div/0!", "#value!"}
    axis = None
    field_end = -1
    for index, row in enumerate(rows):
        if index <= field_end:
            continue
        numeric_axis = _numeric_oxide_axis(rows, index)
        if numeric_axis is not None:
            result.append(index + 1)
            axis = None
            field_end = numeric_axis[2]
            continue
        field_end = _repeated_field_end(rows, index)
        if field_end > index:
            axis = None
            result.append(index + 1)
            continue
        if len(row) >= 3:
            candidate = _transposed_axis(rows, index)
            if candidate is not None:
                axis = candidate
                result.append(index + 1)
                continue
        matches = 0
        for value in row:
            if not value or str(value).strip().lower() in missing_markers:
                continue
            normalized = _header_token(value)
            # Exact match for short symbols, prefix for longer headers:
            # identical evidence to the previous vocabulary loop.
            if normalized in short_tokens or normalized.startswith(long_tokens):
                matches += 1
                if matches >= 2:
                    break
        # A mirrored analyte label at the far edge of a transposed table
        # (La ... La, Ce ... Ce) is not a new block. Nor is an unlabelled
        # description row between the sample IDs and the first measurements.
        if axis is not None:
            label = _row_value(row, axis)
            if matches < 2 and not _has_cell_content(label):
                continue
            if label and _header_token(label) in KNOWN_HEADER_TOKENS and any(
                _number(v) is not None for v in row
            ) and sum(_header_token(v) == _header_token(label) for v in row if v) >= 2:
                continue
        if matches >= 2 or _looks_like_generic_header(rows, index):
            result.append(index + 1)
            axis = None
    # Narrow fallback for an otherwise unrecognized two-column labelled table.
    # Do not change block boundaries in already recognized complex workbooks.
    if not result:
        for index, row in enumerate(rows):
            identity = any(_header_token(value) in {"analysis", "sample", "point", "spot"} for value in row)
            measurement = any(value and _unit_from_text(value) for value in row)
            if identity and measurement:
                result.append(index + 1)
                break
    return tuple(result)


def _unit_from_text(text: str) -> str | None:
    lowered = text.lower().replace("\u00a0", " ")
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
    # Instrument exports often put the Russian label «вес» in a separate
    # unit row above an elemental table.  It is an explicit source label, not
    # a composition-based unit guess.
    if compact in {"вес", "вес.", "weight", "mass"}:
        return "wt.%"
    if compact in {"атом", "атом.", "atomic"}:
        return "at.%"
    return None


def standalone_unit(value: str | None) -> str | None:
    """A complete unit label, never a substring of a citation or sample name."""
    text = (value or "").strip().lower()
    if not text:
        return None
    if (text[0], text[-1]) in {("(", ")"), ("[", "]")}:
        text = text[1:-1].strip()
    if re.fullmatch(r"ppm\s*\(г\s*/\s*т\)", text):
        return "ppm"
    for unit, pattern in UNIT_PATTERNS:
        if re.fullmatch(pattern, text):
            return unit
    if text in {"вес", "вес.", "weight", "mass", "атом", "атом.", "atomic"}:
        return _unit_from_text(text)
    return None


def _unit_band(row) -> bool:
    """Recognize aligned unit labels; '%' alone says nothing about the basis."""
    labels = 0
    for index, cell in enumerate(row):
        if not cell or not cell.strip():
            continue
        if standalone_unit(cell) or cell.strip() in {"%", "(%)", "[%]"}:
            labels += 1
        elif cell.strip().upper() in {"LREE", "HREE"}:
            continue
        elif index != 0 or _number(cell) is not None or cell.strip().startswith("<"):
            return False
    return labels >= 2


def aligned_unit_row(rows, header_row, data_start_row):
    """Return a physical unit row, or None if absent/ambiguous."""
    bands = [n for n in (header_row - 1, header_row + 1)
             if 1 <= n < data_start_row and n <= len(rows) and _unit_band(rows[n - 1])]
    return bands[0] if len(bands) == 1 else None


def field_unit_cells(rows, header_row, data_start_row):
    """Physical (row, column) of each field's unit, never forward-fill a gap."""
    unit_row = aligned_unit_row(rows, header_row, data_start_row)
    if unit_row:
        return {i: (unit_row, i) for i, v in enumerate(rows[unit_row - 1]) if _has_cell_content(v)}

    # Some instrument exports put separate result panels side by side.
    # Require a full set of declarations aligned to repeated Spectrum headers.
    header = rows[header_row - 1]
    starts = [i for i, v in enumerate(header) if _header_token(v) in {"spectrum", "меткаспектра"}]
    if len(starts) < 2:
        return {}
    for number in range(header_row - 1, max(0, header_row - 6), -1):
        row = rows[number - 1]
        positions = [i for i, v in enumerate(row) if _has_cell_content(v)]
        if not positions:
            continue
        if positions != starts or not all(re.match(r"all results in\s+", row[i].strip(), re.I) for i in starts):
            return {}
        return {i: (number, first) for first, last in zip(starts, starts[1:] + [len(header)])
                for i in range(first, last)}
    return {}


def aligned_unit_column(rows, header_row, header_column, start, end):
    """Recognize only a labelled unit axis immediately after the field names."""
    label = _row_value(rows[header_row - 1], header_column)
    if _header_token(label) not in {"unit", "units", "едизм", "единицы", "единица"}:
        return None
    cells = [_row_value(row, header_column) for row in rows[start - 1:end]]
    return header_column + 1 if _unit_band([None, *cells]) else None


def _method_band(row) -> bool:
    """Grouped method captions are not analyte names or per-field units."""
    labels = [v.strip() for v in row if v and v.strip()]
    return len(labels) >= 2 and all(
        re.fullmatch(r"(?:XRF|LA-ICP-MS|ICP-MS|ICP-OES|EDS|WDS|EPMA)\s+(?:data\s+)?\([^)]+\)", v, re.I)
        and _unit_from_text(v) for v in labels
    )


def _unit_context(rows: tuple[tuple[str | None, ...], ...], header_row: int) -> dict[str, Any] | None:
    # A previous table, a citation naming several units or a set of aligned
    # per-field labels must never become a single default for the whole block.
    for number in range(header_row - 1, max(0, header_row - 6), -1):
        values = [v.strip() for v in rows[number - 1] if v and v.strip()]
        if not values:
            continue
        header_start = next((i for i, v in enumerate(rows[header_row - 1]) if _has_cell_content(v)), 0)
        if len(values) != 1 or not _has_cell_content(_row_value(rows[number - 1], header_start)):
            return None
        text = values[0]
        label = re.sub(r"^(?:all results in\s+|units?\s*:\s*)", "", text, flags=re.I)
        unit = standalone_unit(label)
        if unit:
            return {"unit": unit, "row_number": number, "text": text[:240]}
        return None
    return None


def _has_cell_content(value: str | None) -> bool:
    """Only for detecting blank data positions; retain raw tokens on records."""
    return value is not None and bool(value.strip())


def _next_nonempty_row(rows: tuple[tuple[str | None, ...], ...], start: int, stop: int) -> int | None:
    for row_number in range(start, min(stop, len(rows) + 1)):
        if any(_has_cell_content(value) for value in rows[row_number - 1]):
            return row_number
    return None


def _last_nonempty_row(rows: tuple[tuple[str | None, ...], ...], start: int, end: int) -> int:
    for row_number in range(min(end, len(rows)), start - 1, -1):
        if any(_has_cell_content(value) for value in rows[row_number - 1]):
            return row_number
    return start


def isolated_sample_code(sheet: SheetInspection, header_row: int) -> tuple[int, str] | None:
    if header_row < 2:
        return None
    fields = [(column, value) for column, value in enumerate(sheet.rows[header_row - 2])
              if value and value.strip()]
    if len(fields) != 1:
        return None
    if header_row > 2 and any(value and value.strip() for value in sheet.rows[header_row - 3]):
        return None
    column, value = fields[0]
    return (column, value) if re.fullmatch(r"\d{2,4}[A-Za-zА-Яа-я]{1,6}\d{1,5}", value.strip()) else None


def candidate_blocks(sheet: SheetInspection) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    headers = list(sheet.header_rows)
    for position, header_row in enumerate(headers):
        next_header = headers[position + 1] if position + 1 < len(headers) else len(sheet.rows) + 1
        next_heading = position + 1 < len(headers) and isolated_sample_code(sheet, next_header)
        boundary = next_header - 1 if next_heading else next_header
        data_start = _next_nonempty_row(sheet.rows, header_row + 1, boundary)
        if data_start is None:
            continue
        # A grouped method caption may follow a citation and a rock-group
        # caption. Skip only a text-only, single-cell preamble ending in that
        # explicit band, never infer that a unit spans neighbouring columns.
        for number in range(data_start, min(data_start + 4, boundary)):
            row = sheet.rows[number - 1]
            if _method_band(row) or (number == data_start and _unit_band(row)):
                following = _next_nonempty_row(sheet.rows, number + 1, boundary)
                if following is not None:
                    data_start = following
                break
            values = [v for v in row if _has_cell_content(v)]
            if len(values) > 1 or any(_number(v) is not None or v.startswith("<") for v in values):
                break
        data_end = _last_nonempty_row(sheet.rows, data_start, boundary - 1)
        numeric_axis = _numeric_oxide_axis(sheet.rows, header_row - 1)
        if numeric_axis is not None:
            data_end = min(data_end, numeric_axis[2] + 1)
        isotope_axis = _element_isotope_axis(sheet.rows, header_row - 1)
        if isotope_axis is not None and isotope_axis[2] + 1 <= data_end:
            data_start = max(data_start, isotope_axis[2] + 1)
            data_end = min(data_end, isotope_axis[3] + 1)
        blocks.append({
            "block_id": f"{sheet.name}:{header_row}",
            "header_row": header_row,
            "data_start_row": data_start,
            "data_end_row": data_end,
            "orientation": "rows_are_analyses",
            "unit_context": _unit_context(sheet.rows, header_row),
        })
    return blocks


def _read_worksheet(stream, shared):
    """Stream rows. Excel can style 1,048,576 rows even for small exports."""
    rows: list[list[str | None]] = []
    hidden_rows: list[int] = []
    uncached_formula_cells: list[str] = []
    cached_formula_cells: set[str] = set()
    sheet_data = None
    sheet_data_tag, row_tag = f"{{{XLSX_MAIN}}}sheetData", f"{{{XLSX_MAIN}}}row"
    row_number = 0
    events = ET.iterparse(stream, events=("start", "end"))
    for event, row in events:
        if row.tag == sheet_data_tag:
            sheet_data = row if event == "start" else None
            continue
        if event != "end" or row.tag != row_tag or sheet_data is None:
            continue
        # Release completed row elements, but retain sibling metadata
        # (merged ranges, drawings) before and after the sheet data.
        sheet_data.clear()
        row_number = int(row.get("r") or row_number + 1)
        if row.get("hidden") in {"1", "true"}:
            hidden_rows.append(row_number)
        # A style-only cell has no child nodes. Even empty <is>, <v> and
        # uncached <f> are data-bearing markup and must not be discarded.
        if not any(len(cell) for cell in row):
            continue
        # Materialize blank positions only if another real row follows.
        while len(rows) < row_number - 1:
            rows.append([])
        cells: list[str | None] = []
        for cell in row.findall("x:c", NS):
            index = _column_index(cell.attrib.get("r", "A1"))
            while len(cells) <= index:
                cells.append(None)
            value_node = cell.find("x:v", NS)
            value = value_node.text if value_node is not None else None
            cell_type = cell.attrib.get("t")
            if cell_type == "inlineStr":
                inline = cell.find("x:is", NS)
                value = "".join(inline.itertext()) if inline is not None else None
            elif cell_type == "s" and value is not None:
                value = shared[int(value)]
            if cell.find("x:f", NS) is not None:
                address = f"{_column_letters(index)}{row_number}"
                if value is None:
                    uncached_formula_cells.append(address)
                else:
                    cached_formula_cells.add(address)
            cells[index] = value
        rows.append(cells)
    return events.root, rows, hidden_rows, uncached_formula_cells, frozenset(cached_formula_cells)


def _read_xlsx(path: Path | io.BytesIO) -> tuple[SheetInspection, ...]:
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise ImportCommandError("SOURCE_UNREADABLE", "Cannot read XLSX source.") from exc
    with archive:
        if any(info.flag_bits & 0x1 for info in archive.infolist()):
            raise ImportCommandError("WORKBOOK_ENCRYPTED", "Password-protected XLSX files cannot be inspected.")
        try:
            workbook = ET.fromstring(archive.read("xl/workbook.xml"))
            rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        except (KeyError, ET.ParseError) as exc:
            raise ImportCommandError("SOURCE_UNREADABLE", "Workbook metadata is invalid.") from exc
        targets = {relation.attrib["Id"]: relation.attrib["Target"].lstrip("/") for relation in rels.findall("pr:Relationship", NS)}
        shared: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = ["".join(item.itertext()) for item in root.findall("x:si", NS)]
        inspections: list[SheetInspection] = []
        embedded_media_count = sum(name.startswith('xl/media/') and not name.endswith('/') for name in archive.namelist())
        for sheet in workbook.findall("x:sheets/x:sheet", NS):
            relation_id = sheet.attrib.get(f"{{{XLSX_REL}}}id")
            target = targets.get(relation_id or "")
            if not target:
                raise ImportCommandError("SOURCE_UNREADABLE", "Worksheet relationship is missing.")
            sheet_path = "xl/" + target if not target.startswith("xl/") else target
            try:
                with archive.open(sheet_path) as stream:
                    root, rows, hidden_rows, uncached_formula_cells, cached_formula_cells = _read_worksheet(stream, shared)
            except (KeyError, ET.ParseError) as exc:
                raise ImportCommandError("SOURCE_UNREADABLE", "Worksheet XML is invalid.") from exc
            warnings: list[dict[str, Any]] = []
            if root.find('x:drawing', NS) is not None or root.find('x:legacyDrawing', NS) is not None:
                warnings.append({'code': 'EMBEDDED_DRAWINGS_NOT_PREVIEWED', 'sheet_name': sheet.attrib['name'],
                                 'workbook_embedded_media_count': embedded_media_count})
            merged_ranges = [item.attrib.get("ref") for item in root.findall("x:mergeCells/x:mergeCell", NS)]
            if merged_ranges:
                warnings.append({"code": "MERGED_HEADERS", "sheet_name": sheet.attrib["name"], "ranges": merged_ranges})
            if hidden_rows:
                warnings.append({"code": "HIDDEN_ROWS", "sheet_name": sheet.attrib["name"], "row_numbers": hidden_rows})
            if uncached_formula_cells:
                warnings.append({"code": "FORMULA_WITHOUT_CACHED_VALUE", "sheet_name": sheet.attrib["name"], "cells": uncached_formula_cells})
            inspections.append(SheetInspection(sheet.attrib["name"], tuple(tuple(row) for row in rows), _header_candidates(rows), tuple(warnings), cached_formula_cells))
        return tuple(inspections)


def _read_delimited(content: bytes, sheet_name: str, delimiter: str) -> tuple[SheetInspection, ...]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportCommandError("UNSUPPORTED_ENCODING", "Delimited source must be UTF-8 encoded.") from exc
    rows = [[cell if cell != "" else None for cell in row] for row in csv.reader(io.StringIO(text, newline=None), delimiter=delimiter)]
    return (SheetInspection(sheet_name, tuple(tuple(row) for row in rows), _header_candidates(rows)),)


def _biff_formula_cells(workbook, content: bytes) -> list[frozenset[str]]:
    """Locate physical FORMULA records; xlrd exposes only their cached values.

    For BIFF5+ use the absolute worksheet positions already resolved by xlrd
    (including OLE2 stream layout and non-worksheet filtering). Ancient BIFF
    files release their backing stream during open, so inspect that stream
    separately. Fail closed if formula provenance cannot be established.
    """
    from xlrd.biffh import XL_EOF, XL_FORMULA_OPCODES, XL_SHEETHDR, XL_WORKSHEET, bofcodes

    def bad_stream() -> ImportCommandError:
        return ImportCommandError(
            "SOURCE_UNREADABLE", "Cannot verify formula provenance in the legacy Excel workbook."
        )

    def read_record(mem, position, end):
        if position < 0 or position + 4 > end:
            raise bad_stream()
        code, length = struct.unpack_from("<HH", mem, position)
        start = position + 4
        if start + length > end:
            raise bad_stream()
        return code, start, start + length

    mem = workbook.mem
    if mem is not None:
        base = workbook.base
        end = base + workbook.stream_len
    else:
        # xlrd <= BIFF4W is necessarily eager; the original bytes are still available.
        if content.startswith(OLE_COMPOUND_SIGNATURE):
            try:
                from xlrd.compdoc import CompDoc, CompDocError
                doc = CompDoc(content)
                mem = doc.get_named_stream("Workbook") or doc.get_named_stream("Book")
            except CompDocError as exc:
                raise bad_stream() from exc
            if mem is None:
                raise bad_stream()
        else:
            mem = content
        base, end = 0, len(mem)
    if not 0 <= base <= end <= len(mem):
        raise bad_stream()

    if workbook.biff_version >= 50:
        # xlrd 2.x sheet offsets are absolute in its shared workbook stream.
        offsets = getattr(workbook, "_sh_abs_posn", ())
        if workbook.mem is None:
            raise bad_stream()
    elif workbook.biff_version == 45:
        # Excel 4W embeds each sheet substream immediately after SHEETHDR.
        offsets = []
        position = base
        while position < end and len(offsets) < workbook.nsheets:
            code, start, position = read_record(mem, position, end)
            if code == XL_SHEETHDR:
                if position - start < 4:
                    raise bad_stream()
                length, = struct.unpack_from("<I", mem, start)
                if length < 4 or position + length > end:
                    raise bad_stream()
                offsets.append(position)
                position += length
    else:
        # BIFF2-4 contains one worksheet (no workbook globals).
        offsets = [base]

    if len(offsets) != workbook.nsheets:
        raise bad_stream()
    result = []
    for offset in offsets:
        if not base <= offset < end:
            raise bad_stream()
        depth = 0
        formulas = set()
        position = offset
        while position < end:
            code, start, position = read_record(mem, position, end)
            if depth == 0:
                if code not in bofcodes or position - start < 4:
                    raise bad_stream()
                stream_type, = struct.unpack_from("<H", mem, start + 2)
                if stream_type != XL_WORKSHEET:
                    raise bad_stream()
            if code in bofcodes:
                depth += 1
            elif code == XL_EOF:
                depth -= 1
                if depth == 0:
                    break
            elif depth == 1 and code in XL_FORMULA_OPCODES:
                if position - start < 4:
                    raise bad_stream()
                row, column = struct.unpack_from("<HH", mem, start)
                formulas.add(f"{_column_letters(column)}{row + 1}")
        else:
            raise bad_stream()
        result.append(frozenset(formulas))
    return result


MAX_CLIPBOARD_BYTES = 8 * 1024 * 1024
MAX_CLIPBOARD_CELLS = 250_000
MAX_CLIPBOARD_COLUMNS = 4096


def _read_clipboard_tsv(content: bytes, sheet_name: str) -> tuple[SheetInspection, ...]:
    """Parse only the user-captured text/plain rectangle, never the clipboard itself."""
    if not content or len(content) > MAX_CLIPBOARD_BYTES or b"\x00" in content:
        raise ImportCommandError("CLIPBOARD_SOURCE_INVALID", "Пустой или слишком большой диапазон Excel.")
    try:
        # Keep the captured bytes immutable. TSV quoting may preserve tabs,
        # quotes and newlines inside a cell; no delimiter guessing or filling.
        text = content.decode("utf-8")
        rows = []
        width = None
        for row in csv.reader(io.StringIO(text, newline=""), delimiter="\t", strict=True):
            if width is None:
                width = len(row)
                if width < 2 or width > MAX_CLIPBOARD_COLUMNS:
                    raise ValueError("the selection needs a rectangular table with at least two columns")
            if len(row) != width:
                raise ValueError("inconsistent row width")
            if (len(rows) + 1) * width > MAX_CLIPBOARD_CELLS:
                raise ValueError("clipboard exceeds cell limit")
            rows.append(tuple(value if value != "" else None for value in row))
        if not rows or len(rows) < 2:
            raise ValueError("the selection needs a header and data")
    except (UnicodeDecodeError, csv.Error, ValueError) as error:
        raise ImportCommandError(
            "CLIPBOARD_SOURCE_INVALID",
            "Нужен прямоугольный диапазон Excel с заголовками и хотя бы одной строкой данных. "
            "Проверьте размер, разделители и строки. Ничего не импортировано.",
        ) from error
    return (SheetInspection(sheet_name, tuple(rows), _header_candidates(rows)),)


def clipboard_measurement_fingerprint(recipe: dict[str, Any]) -> str:
    """Bind the attestation to source bytes and exact current physical field/range decisions."""
    # Additional sample/group/duplicate decisions do not alter the copied measurements.
    decisions = recipe["global_decisions"]
    payload = {
        "source_file_sha256": recipe.get("source_file_sha256"),
        "sections": recipe["sections"],
        "semantic_annotations": decisions.get("semantic_annotations", []),
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def _clipboard_issues(inspection, recipe, entries):
    if inspection.source_format != "clipboard_tsv":
        return []
    expected = clipboard_measurement_fingerprint(recipe)
    acknowledgement = recipe["global_decisions"].get("clipboard_measurement_review")
    issues = []
    if (not isinstance(acknowledgement, dict)
            or set(acknowledgement) != {"confirmed", "confirmation_fingerprint", "decided_at"}
            or acknowledgement.get("confirmed") is not True
            or acknowledgement.get("confirmation_fingerprint") != expected
            or not isinstance(acknowledgement.get("decided_at"), str)
            or not acknowledgement["decided_at"]):
        issues.append({
            "code": "CLIPBOARD_MEASUREMENT_REVIEW_REQUIRED", "severity": "error", "blocking": True,
            "confirmation_fingerprint": expected,
            "message": "Из Excel скопированы отображаемые значения, а не формулы и не исходные файлы. "
                       "Подтвердите, что выбранные поля измерений содержат исходные измерения, "
                       "а не результаты вычислений. Неизвестные и вычисленные поля исключите.",
        })
    # Literal Excel formula text is not a displayed numeric measurement.
    # A user acknowledgement cannot override this concrete evidence.
    seen = set()
    for record in entries:
        for item in record["measurements"]:
            token = item["raw_token"]
            if not isinstance(token, str) or not token.lstrip().startswith(("=", "{=")):
                continue
            key = (record["block_id"], item["source_column_index"])
            if key in seen:
                continue
            seen.add(key)
            issues.append({
                "code": "CLIPBOARD_LITERAL_FORMULA", "severity": "error", "blocking": True,
                "sheet_name": record["sheet_name"], "block_id": record["block_id"],
                "source_header": item["source_header"], "source_cell": item["source_cell"],
                "row_number": item["physical_source_row_number"],
                "source_column_index": item["physical_source_column_index"],
                "message": f"В {item['source_cell']} скопирован текст формулы, а не измерение. Исключите поле или диапазон.",
            })
    return issues


def _read_xls(content: bytes) -> tuple[SheetInspection, ...]:
    """Read legacy BIFF workbooks without converting or rewriting the source."""
    try:
        import xlrd
    except ImportError as exc:  # pragma: no cover - packaging contract installs xlrd
        raise ImportCommandError(
            "LEGACY_XLS_SUPPORT_UNAVAILABLE",
            "Legacy Excel support is not included in this PetroLab build.",
        ) from exc

    try:
        workbook = xlrd.open_workbook(file_contents=content, on_demand=True, formatting_info=True)
    except (OSError, xlrd.XLRDError, xlrd.compdoc.CompDocError) as exc:
        message = str(exc).lower()
        code = "WORKBOOK_ENCRYPTED" if "encrypt" in message or "password" in message else "SOURCE_UNREADABLE"
        raise ImportCommandError(code, "Legacy Excel workbook could not be inspected.", {"reason": str(exc)}) from exc

    inspections: list[SheetInspection] = []
    try:
        formula_cells = _biff_formula_cells(workbook, content)
        for sheet_index, sheet in enumerate(workbook.sheets()):
            rows: list[list[str | None]] = []
            for row_index in range(sheet.nrows):
                values: list[str | None] = []
                for cell in sheet.row(row_index):
                    if cell.ctype in {xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK}:
                        value = None
                    elif cell.ctype == xlrd.XL_CELL_NUMBER:
                        value = format(float(cell.value), ".15g")
                    elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                        value = "TRUE" if cell.value else "FALSE"
                    elif cell.ctype == xlrd.XL_CELL_ERROR:
                        value = xlrd.error_text_from_code.get(cell.value, f"#ERROR {cell.value}")
                    else:
                        value = str(cell.value)
                    values.append(value)
                while values and values[-1] is None:
                    values.pop()
                rows.append(values)

            warnings: list[dict[str, Any]] = []
            merged_ranges = [
                f"{_column_letters(column_start)}{row_start + 1}:{_column_letters(column_end - 1)}{row_end}"
                for row_start, row_end, column_start, column_end in sheet.merged_cells
            ]
            if merged_ranges:
                warnings.append({"code": "MERGED_HEADERS", "sheet_name": sheet.name, "ranges": merged_ranges})
            hidden_rows = [
                row_index + 1
                for row_index, row_info in sheet.rowinfo_map.items()
                if row_info.hidden
            ]
            if hidden_rows:
                warnings.append({"code": "HIDDEN_ROWS", "sheet_name": sheet.name, "row_numbers": hidden_rows})
            inspections.append(SheetInspection(sheet.name, tuple(tuple(row) for row in rows), _header_candidates(rows), tuple(warnings), formula_cells[sheet_index]))
    finally:
        workbook.release_resources()
    return tuple(inspections)


def inspect_source(source_path: str | Path) -> SourceInspection:
    path = Path(source_path)
    if not path.is_file():
        raise ImportCommandError("SOURCE_UNREADABLE", "Source file does not exist.", {"path": str(path)})
    suffix = path.suffix.lower()
    readers = {
        ".xlsx": ("xlsx", lambda data: _read_xlsx(io.BytesIO(data))),
        ".xls": ("xls", _read_xls),
        ".csv": ("csv", lambda data: _read_delimited(data, path.stem, ",")),
        ".tsv": ("tsv", lambda data: _read_delimited(data, path.stem, "\t")),
        ".cliptsv": ("clipboard_tsv", lambda data: _read_clipboard_tsv(data, path.stem)),
    }
    if suffix not in readers:
        raise ImportCommandError("SOURCE_UNREADABLE", "Only XLS, XLSX, CSV and TSV are supported by this import build.", {"suffix": suffix})
    try:
        if suffix == ".cliptsv" and path.stat().st_size > MAX_CLIPBOARD_BYTES:
            raise ImportCommandError("CLIPBOARD_SOURCE_INVALID", "Скопированный диапазон слишком большой.")
        content = path.read_bytes()
    except OSError as exc:
        raise ImportCommandError("SOURCE_UNREADABLE", "Cannot read source file.", {"path": str(path)}) from exc
    if suffix == ".xlsx" and content.startswith(OLE_COMPOUND_SIGNATURE):
        raise ImportCommandError("WORKBOOK_ENCRYPTED", "Password-protected XLSX files cannot be inspected.")
    source_format, reader = readers[suffix]
    return SourceInspection(path, source_format, hashlib.sha256(content).hexdigest(), reader(content))


def _sheet(inspection: SourceInspection, name: str) -> SheetInspection:
    for sheet in inspection.sheets:
        if sheet.name == name:
            return sheet
    raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Recipe refers to an absent worksheet.", {"sheet_name": name})


def preview_source_window(source_path: str | Path, sheet_name: str, start_row: int, row_count: int = 12, start_column: int = 0, column_count: int = 24) -> dict[str, Any]:
    return preview_inspection_window(inspect_source(source_path), sheet_name, start_row, row_count, start_column, column_count)


def preview_inspection_window(inspection: SourceInspection, sheet_name: str, start_row: int, row_count: int = 12, start_column: int = 0, column_count: int = 24) -> dict[str, Any]:
    """Project a small window from an already inspected source."""
    sheet = _sheet(inspection, sheet_name)
    start_row = max(1, int(start_row))
    row_count = max(1, min(int(row_count), 60))
    start_column = max(0, int(start_column))
    column_count = max(1, min(int(column_count), 80))
    end_row = min(len(sheet.rows), start_row + row_count - 1)
    max_columns = max((len(row) for row in sheet.rows), default=0)
    rows = []
    end_column = min(max_columns, start_column + column_count)
    for row_number in range(start_row, end_row + 1):
        row = sheet.rows[row_number - 1]
        rows.append({
            "row_number": row_number,
            "values": [row[column] if column < len(row) else None for column in range(start_column, end_column)],
        })
    return {
        "sheet_name": sheet.name,
        "start_row": start_row,
        "end_row": end_row,
        "start_column": start_column,
        "end_column": end_column,
        "column_labels": [_column_letters(index) for index in range(start_column, end_column)],
        "rows": rows,
        "used_range": {"rows": len(sheet.rows), "columns": max_columns},
        "warnings": list(sheet.warnings),
    }


def _mapping_axis(mapping: dict[str, Any]) -> str:
    axis = mapping.get("source_axis")
    if axis in {"column", "row"}:
        return str(axis)
    return "column" if "source_column_index" in mapping else "row"


def _mapping_index(mapping: dict[str, Any]) -> int:
    axis = _mapping_axis(mapping)
    key = "source_column_index" if axis == "column" else "source_row_index"
    index = mapping.get(key)
    if not isinstance(index, int) or index < 0:
        raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Source mapping index is invalid.", {"axis": axis})
    return index


def _observed_header(sheet: SheetInspection, section: dict[str, Any], mapping: dict[str, Any]) -> str | None:
    index = _mapping_index(mapping)
    if section.get("orientation", "rows_are_analyses") == "rows_are_analyses":
        row = sheet.rows[int(section["header_row"]) - 1]
        return row[index] if index < len(row) else None
    header_column = int(section.get("header_column", 1)) - 1
    return sheet.rows[index][header_column] if index < len(sheet.rows) and header_column < len(sheet.rows[index]) else None


def recipe_sheet_layout(sheet: SheetInspection, sections: list[dict[str, Any]]) -> dict[str, Any]:
    """Physical structure that must match before rebinding a saved recipe."""
    header_rows = set(sheet.header_rows)
    transposed_headers = []
    unit_bands = []
    for section in sections:
        if section["sheet_name"] != sheet.name:
            continue
        if section.get("orientation") == "columns_are_analyses":
            column = section.get("header_column", 1) - 1
            unit_column = aligned_unit_column(
                sheet.rows, section["header_row"], column + 1, section["data_start_row"], section["data_end_row"]
            ) if section["header_row"] <= len(sheet.rows) else None
            if unit_column is not None:
                unit_bands.append([_row_value(r, unit_column - 1)
                                   for r in sheet.rows[section["data_start_row"] - 1:section["data_end_row"]]])
            transposed_headers.append([
                row[column] if column < len(row) else None
                for row in sheet.rows[section["data_start_row"] - 1:section["data_end_row"]]
            ])
        else:
            header_rows.add(section["header_row"])
            if section["header_row"] <= len(sheet.rows):
                cells = field_unit_cells(sheet.rows, section["header_row"], section["data_start_row"])
                unit_bands.extend((row, col, sheet.rows[row - 1][col]) for row, col in sorted(set(cells.values())))
    return {
        "extent": (len(sheet.rows), max((len(row) for row in sheet.rows), default=0)),
        "blocks": candidate_blocks(sheet),
        "headers": [
            (number, sheet.rows[number - 1] if number <= len(sheet.rows) else None,
             _unit_context(sheet.rows, number) if number <= len(sheet.rows) else None)
            for number in sorted(header_rows)
        ],
        "transposed_headers": transposed_headers,
        "unit_bands": unit_bands,
        "warnings": sheet.warnings,
    }


def validate_recipe(inspection: SourceInspection, recipe: dict[str, Any]) -> dict[str, Any]:
    version = recipe.get("schema_version", 1)
    if type(version) is not int or version not in (1, 2):
        raise ImportCommandError("RECIPE_VERSION_UNSUPPORTED", "Import recipe schema version is unsupported.",
                                 {"schema_version": version, "supported_versions": [1, 2]})
    if recipe.get("source_file_sha256") not in (None, inspection.fingerprint):
        raise ImportCommandError("SOURCE_FINGERPRINT_MISMATCH", "Recipe belongs to another source revision.")
    if recipe.get("source_format") != inspection.source_format:
        raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Recipe source format differs from inspected source.")
    if recipe.get("ownership_mode") not in VALID_OWNERSHIP_MODES:
        raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Recipe ownership mode must be explicit.")
    if inspection.source_format == "clipboard_tsv" and (version != 2 or recipe.get("ownership_mode") != "managed_copy"
            or recipe.get("source_file_sha256") != inspection.fingerprint):
        raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Скопированные значения требуют локальной неизменяемой копии.")
    sections = recipe.get("sections")
    decisions = recipe.get("global_decisions")
    if not isinstance(sections, list) or not sections or not isinstance(decisions, dict):
        raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Recipe requires sections and global decisions.")

    normalized_sections: list[dict[str, Any]] = []
    iron_found = False
    enabled_count = 0
    for section in sections:
        if not isinstance(section, dict):
            raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Recipe section must be an object.")
        sheet = _sheet(inspection, str(section.get("sheet_name", "")))
        enabled = section.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Block enabled state must be boolean.")
        orientation = section.get("orientation", "rows_are_analyses")
        if orientation not in VALID_ORIENTATIONS:
            raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Unknown block orientation.", {"orientation": orientation})
        identity_policy = section.get("analysis_identity_policy")
        if identity_policy not in (None, "source_row", "source_column"):
            raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Unknown analysis identity policy.")
        if identity_policy == "source_row" and orientation != "rows_are_analyses":
            raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Source-row identity is only valid for row-oriented blocks.")
        if identity_policy == "source_column" and (
                orientation != "columns_are_analyses" or section.get("analysis_axis_field") not in {"Sample", "Sample ID"}
                or section.get("analysis_axis_role", "Analysis") == "Ignore"):
            raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Source-column identity requires a transposed Sample axis.")
        if enabled:
            enabled_count += 1

        header_row = section.get("header_row")
        if not isinstance(header_row, int) or header_row < 1 or header_row > len(sheet.rows):
            raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Recipe header row is outside the inspected sheet.")
        if orientation == "rows_are_analyses":
            start = section.get("data_start_row")
            end = section.get("data_end_row")
            if not isinstance(start, int) or not isinstance(end, int) or start < 1 or end < start or end > len(sheet.rows):
                raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Recipe data rows are outside the inspected sheet.")
        else:
            max_columns = max((len(row) for row in sheet.rows), default=0)
            header_column = section.get("header_column", 1)
            start_column = section.get("data_start_column", 2)
            end_column = section.get("data_end_column", max_columns)
            field_start = section.get("data_start_row")
            field_end = section.get("data_end_row")
            if not isinstance(header_column, int) or header_column < 1 or header_column > max_columns:
                raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Transposed block header column is outside the sheet.")
            if not isinstance(start_column, int) or not isinstance(end_column, int) or start_column < 1 or end_column < start_column or end_column > max_columns:
                raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Transposed block analysis columns are outside the sheet.")
            if not isinstance(field_start, int) or not isinstance(field_end, int) or field_start < 1 or field_end < field_start or field_end > len(sheet.rows):
                raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Transposed block field rows are outside the sheet.")
            if identity_policy == "source_column" and _header_token(_row_value(sheet.rows[header_row - 1], header_column - 1)) not in {
                    "sample", "samplenumber", "sampleid", "smpno", "образец", "номеробразца"}:
                raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Source-column identity requires an explicit Sample heading.")

        mappings = section.get("mappings")
        if not isinstance(mappings, list) or not mappings:
            raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Recipe section has no mappings.")
        seen: set[tuple[str, int]] = set()
        for mapping in mappings:
            axis = _mapping_axis(mapping)
            index = _mapping_index(mapping)
            expected_axis = "column" if orientation == "rows_are_analyses" else "row"
            if axis != expected_axis:
                raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Mapping axis does not match block orientation.")
            if (axis, index) in seen:
                raise ImportCommandError("DUPLICATE_MAPPING", "A source field can be mapped only once per block.")
            seen.add((axis, index))
            source_header = mapping.get("source_header")
            observed = _observed_header(sheet, section, mapping)
            role = mapping.get("target_role")
            # Automatic recipes use null for unnamed, ignored fields. XLSX can
            # encode the same empty header as an explicit zero-length string.
            ignored_empty_header = role == "ignore" and observed in (None, "") and source_header in (None, "")
            if observed != source_header and not ignored_empty_header:
                raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Source header differs from recipe.", {"expected": source_header, "observed": observed})
            if role not in ROLE_SEMANTICS:
                raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Recipe mapping role is unknown.", {"role": role})
            semantics = mapping.get("measurement_semantics")
            if semantics not in ROLE_SEMANTICS[role]:
                raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Mapping semantics do not match its role.", {"target_role": role, "measurement_semantics": semantics})
            if enabled and role == "measurement":
                unit = mapping.get("unit")
                if unit not in VALID_UNITS:
                    raise ImportCommandError("UNKNOWN_UNIT", "Every mapped measurement needs an explicit recognized unit.", {"header": source_header, "unit": unit})
                if not isinstance(mapping.get("canonical_field"), str) or not mapping["canonical_field"]:
                    raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Every imported measurement needs a canonical field.")
                iron_found = iron_found or _header_token(mapping.get("canonical_field")) in IRON_FIELDS

        normalized_sections.append({
            "sheet_name": sheet.name,
            "block_id": section.get("block_id"),
            "enabled": enabled,
            "orientation": orientation,
            "header_row": header_row,
            "mapping_count": len(mappings),
        })

    if enabled_count == 0:
        raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "At least one logical block must be enabled.")
    if iron_found and decisions.get("fe_semantics") in (None, "not_present"):
        raise ImportCommandError("IRON_SEMANTICS_REQUIRED", "Mapped iron measurements need an explicit Fe decision.")
    if decisions.get("censored_value_policy") != "preserve_original_token_and_detection_limit":
        raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Import must preserve censored tokens and limits.")
    if decisions.get("duplicate_policy") not in {"review_each", "keep_all", "skip_exact_after_review"}:
        raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Duplicate policy is required.")
    if decisions.get("unit_policy") != "explicit_per_measurement_column":
        raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Each measurement field must declare its unit.")
    from .semantic_import import validate_annotation
    annotations = decisions.get('semantic_annotations', [])
    if not isinstance(annotations, list):
        raise ImportCommandError('INVALID_SEMANTIC_RANGE', 'Annotations must be a list.')
    annotation_ids = set()
    for annotation in annotations:
        validate_annotation(inspection, recipe, annotation, replacing=annotation.get('id') if isinstance(annotation, dict) else None)
        if annotation['id'] in annotation_ids:
            raise ImportCommandError('INVALID_SEMANTIC_RANGE', 'Annotation IDs must be unique.')
        annotation_ids.add(annotation['id'])
    calculated = semantic_fingerprint(recipe)
    if recipe.get("semantic_fingerprint") != calculated:
        raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Recipe semantic fingerprint does not match its current decisions.", {"expected": calculated, "observed": recipe.get("semantic_fingerprint")})
    return {"source_fingerprint": inspection.fingerprint, "sections": normalized_sections, "warnings": []}


BELOW_DETECTION_MARKERS = frozenset({"<dl", "<dl>", "bdl", "b.d.l.", "b.d.", "<mdl", "<по", "belowlod", "below lod"})


def is_below_detection_marker(token: str) -> bool:
    """Match complete markers only; keep the original spelling on measurement records."""
    value = token.strip().lower()
    return value in BELOW_DETECTION_MARKERS or bool(re.fullmatch(r"<\s+(?:mdl|по)", value))


def _qualifier(token: str | None) -> tuple[str | None, float | None]:
    if token is None or not token.strip():
        return "missing", None
    match = re.fullmatch(r"\s*<\s*((?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)(?:[eE][+-]?[0-9]+)?)\s*", token)
    if match:
        numeric_token = match.group(1).replace(",", ".")
        limit = float(numeric_token)
        # A nonzero textual limit can underflow to 0.0 in binary floating point.
        mantissa = re.split(r"[eE]", numeric_token, maxsplit=1)[0]
        underflow = limit == 0 and any(char in "123456789" for char in mantissa)
        return "below_detection_limit", limit if math.isfinite(limit) and not underflow else None
    if is_below_detection_marker(token):
        return "below_detection_limit", None
    return None, None


def value_status(token: str | None) -> str:
    """Classify notation, without substituting a concentration or guessing ND's meaning."""
    qualifier, _ = _qualifier(token)
    return _value_status_from_qualifier(token, qualifier)


def _value_status_from_qualifier(token: str | None, qualifier: str | None) -> str:
    if qualifier:
        return qualifier
    if str(token).strip().lower() in {"n.d.", "nd"}:
        return "not_determined"
    number = _number(token)
    return "numeric" if number is not None and math.isfinite(number) else "non_numeric"


def reported_fe_form(header: str | None) -> str | None:
    """Only the source header is evidence of the reported form. Never convert Fe."""
    text = str(header or "").lower().replace("₂", "2").replace("₃", "3")
    if not re.search(r"\bfe", text):
        return None
    # The versioned dictionary recognizes exact total-oxide aliases, e.g.
    # FeO*, FeO(t), Fe2O3* and Fe2O3(T). Do not override that evidence with
    # a substring match for the split-valence oxide.
    canonical = recognize_analyte(header)["canonical_field"]
    if canonical in {"FeO", "Fe2O3", "FeOt", "Fe2O3t"}:
        return canonical
    total = bool(re.search(r"total|tot\b|feot\b|fe2o3t\b", text))
    if "fe2o3" in text:
        return "Fe2O3t" if total else "Fe2O3"
    if "feo" in text:
        return "FeOt" if total else "FeO"
    return "unresolved"


def _preview_id(fingerprint: str, sheet_name: str, primary: int, block_id: str, orientation: str) -> str:
    raw = f"{fingerprint}:{sheet_name}:{orientation}:{primary}:{block_id}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def _row_value(row: tuple[str | None, ...], index: int) -> str | None:
    return row[index] if index < len(row) else None


def _is_repeated_header(sheet: SheetInspection, section: dict[str, Any], row_number: int) -> bool:
    header = sheet.rows[int(section["header_row"]) - 1]
    row = sheet.rows[row_number - 1]
    return bool(_header_signature(header)) and _header_signature(row) == _header_signature(header)


def _measurement_template(mapping: dict[str, Any]) -> dict[str, Any]:
    """Resolve immutable mapping evidence once per field in the logical block."""
    fe_form = reported_fe_form(mapping.get("source_header"))
    if fe_form is None and _header_token(mapping.get("canonical_field")) in IRON_FIELDS | {"fe"}:
        fe_form = "unresolved"
    return {
        "field": mapping["canonical_field"],
        "unit": mapping["unit"],
        "reported_fe_form": fe_form,
        "fe_handling": "strictly_as_reported_no_conversion" if fe_form else None,
        "source_header": mapping["source_header"],
        "source_column_index": _mapping_index(mapping),
        "measurement_set": mapping.get("measurement_set"),
        "method": mapping.get("method"),
    }


def _measurement_from_template(template: dict[str, Any], token: str | None, physical_row: int, physical_column: int) -> dict[str, Any]:
    qualifier, detection_limit = _qualifier(token)
    return {
        "field": template["field"],
        "unit": template["unit"],
        "raw_token": token,
        "qualifier": qualifier,
        "detection_limit": detection_limit,
        "value_status": _value_status_from_qualifier(token, qualifier),
        "reported_fe_form": template["reported_fe_form"],
        "fe_handling": template["fe_handling"],
        "source_header": template["source_header"],
        "source_column_index": template["source_column_index"],
        "physical_source_row_number": physical_row,
        "physical_source_column_index": physical_column,
        "source_cell": f"{_column_letters(physical_column)}{physical_row}",
        "measurement_set": template["measurement_set"],
        "method": template["method"],
    }


def _measurement(mapping: dict[str, Any], token: str | None, physical_row: int, physical_column: int) -> dict[str, Any]:
    return _measurement_from_template(_measurement_template(mapping), token, physical_row, physical_column)


def _plan_rows(inspection: SourceInspection, sheet: SheetInspection, section: dict[str, Any], duplicate_keys: dict[tuple[str, ...], list[str]]) -> list[dict[str, Any]]:
    mappings = section["mappings"]
    identities = [item for item in mappings if item["target_role"] == "identity"]
    fields = [(_mapping_index(item), _measurement_template(item)) for item in mappings if item["target_role"] == "measurement"]
    result: list[dict[str, Any]] = []
    header_signature = _header_signature(sheet.rows[int(section["header_row"]) - 1])
    for row_number in range(int(section["data_start_row"]), int(section["data_end_row"]) + 1):
        row = sheet.rows[row_number - 1]
        if header_signature and _header_signature(row) == header_signature:
            continue
        relevant = [_row_value(row, _mapping_index(item)) for item in mappings if item["target_role"] != "ignore"]
        if not any(_has_cell_content(value) for value in relevant):
            continue
        identity = tuple(str(_row_value(row, _mapping_index(item)) or "") for item in identities)
        if not identity and section.get("analysis_identity_policy") == "source_row":
            identity = (f"Source row {row_number}",)
        measurements = [
            _measurement_from_template(template, _row_value(row, index), row_number, index)
            for index, template in fields
        ]
        preview_id = _preview_id(inspection.fingerprint, sheet.name, row_number, section["block_id"], "rows_are_analyses")
        duplicate_keys.setdefault(identity, []).append(preview_id)
        result.append({
            "preview_id": preview_id,
            "sheet_name": sheet.name,
            "row_number": row_number,
            "source_column_number": None,
            "orientation": "rows_are_analyses",
            "block_id": section["block_id"],
            "identity": identity,
            "measurements": measurements,
        })
    return result


def repeated_field_columns(sheet: SheetInspection, header_row: int, header_index: int,
                           field_start: int, field_end: int) -> set[int]:
    """Return zero-based repeated labels only where every physical field agrees."""
    axis = sheet.rows[header_row - 1]
    axis_label = _field_label(_row_value(axis, header_index))
    fields = sheet.rows[field_start - 1:field_end]
    labels = [_field_label(_row_value(row, header_index)) for row in fields]
    if not any(labels):
        return set()
    return {
        index for index, value in enumerate(axis)
        if index != header_index and _field_label(value) == axis_label
        and all(_field_label(_row_value(row, index)) == label for row, label in zip(fields, labels))
    }


def _concentration_field_rows(section: dict[str, Any]) -> set[int]:
    from .analyte_dictionary import COMPONENTS, ELEMENTS
    chemical_fields = set(COMPONENTS + ELEMENTS) - {"Total", "LOI"}
    return {_mapping_index(m) for m in section["mappings"]
            if m["target_role"] == "measurement" and m["measurement_semantics"] == "measured"
            and m["canonical_field"] in chemical_fields and m["unit"] in {"wt.%", "ppm", "ppb", "at.%"}}


def _column_concentration_supported(sheet: SheetInspection, field_rows: set[int], measurements: list[dict[str, Any]]) -> bool:
    return any(m["source_column_index"] in field_rows and m["value_status"] == "numeric"
               and m["source_cell"] not in sheet.cached_formula_cells for m in measurements)


def _plan_columns(inspection: SourceInspection, sheet: SheetInspection, section: dict[str, Any], issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    mappings = section["mappings"]
    header_row = int(section["header_row"])
    header_index = int(section.get("header_column", 1)) - 1
    axis = sheet.rows[header_row - 1]
    axis_label = _field_label(_row_value(axis, header_index))
    start, end = int(section["data_start_row"]), int(section["data_end_row"])
    repeated = repeated_field_columns(sheet, header_row, header_index, start, end)
    fields = [(_mapping_index(item), _measurement_template(item)) for item in mappings if item["target_role"] == "measurement"]
    source_column_policy = section.get("analysis_identity_policy") == "source_column"
    measured_rows = _concentration_field_rows(section) if source_column_policy else set()
    result: list[dict[str, Any]] = []
    first_column = int(section["data_start_column"])
    conflict = None
    # A range can start after a second field column. Find the governing
    # header even when that column is outside the selected analysis range.
    for column_number in range(1, int(section["data_end_column"]) + 1):
        column_index = column_number - 1
        if column_index == header_index or column_index in repeated:
            conflict = None
            continue
        axis_value = _row_value(axis, column_index)
        if _field_label(axis_value) == axis_label:
            mismatch = None
            paired_fields = 0
            # Neighbouring rows in this block can identify a field column
            # even if only one measurement is selected for import.
            next_header = next((n for n in sheet.header_rows if n > header_row), len(sheet.rows) + 1)
            for number in range(min(start, header_row + 1), max(end + 1, next_header)):
                row = sheet.rows[number - 1]
                original = _row_value(row, header_index) or ""
                candidate = _row_value(row, column_index) or ""
                if start <= number <= end and mismatch is None and _field_label(original) != _field_label(candidate):
                    mismatch = number
                if paired_fields < 2 and recognize_analyte(original)["canonical_field"] and recognize_analyte(candidate)["canonical_field"]:
                    paired_fields += 1
                if paired_fields >= 2 and mismatch is not None:
                    conflict = (column_index, mismatch)
                    break
        if column_number < first_column:
            continue
        if conflict is not None:
            issues.append({
                "code": "TRANSPOSED_FIELDS_DIFFER", "severity": "error", "blocking": True,
                "sheet_name": sheet.name, "block_id": section["block_id"],
                "row_number": conflict[1], "source_column_index": conflict[0],
                "message": "Поля отличаются от выбранных. Проверьте колонку названий полей и диапазон анализов.",
            })
            break
        values = [_row_value(sheet.rows[_mapping_index(item)], column_index) for item in mappings]
        if not _has_cell_content(axis_value) and not any(_has_cell_content(value) for value in values):
            continue
        # A blank-axis column repeating three or more physical field labels
        # and nothing else is a mirrored legend, not an anonymous analysis.
        if not _has_cell_content(axis_value):
            field_column = int(section.get("header_column", 1)) - 1
            populated = [row for row in sheet.rows[section["data_start_row"] - 1:section["data_end_row"]]
                         if _has_cell_content(_row_value(row, column_index))]
            if len(populated) >= 3 and all(
                _row_value(row, field_column) == _row_value(row, column_index)
                and recognize_analyte(row[column_index])["automatic"] for row in populated
            ):
                continue
        identity_values: list[str] = []
        if section.get("analysis_axis_role", "Analysis") != "Ignore":
            identity_values.append(str(axis_value or ""))
        identity_values.extend(
            str(_row_value(sheet.rows[_mapping_index(item)], column_index) or "")
            for item in mappings if item["target_role"] == "identity"
        )
        measurements = [
            _measurement_from_template(template, _row_value(sheet.rows[index], column_index), index + 1, column_index)
            for index, template in fields
        ]
        if source_column_policy:
            # Only actual mapped quantified chemistry can authorize a local
            # identity. A caption, summary, formula, or empty column cannot.
            support = _column_concentration_supported(sheet, measured_rows, measurements)
            if not support and measured_rows and not any(
                    _has_cell_content(m["raw_token"]) for m in measurements):
                # Empty selected chemistry columns (even under a caption)
                # are not separate physical analyses.
                continue
            identity_values.append(f"{sheet.name}!{_column_letters(column_index)}{header_row}" if support else "")
        identity = tuple(identity_values)
        preview_id = _preview_id(inspection.fingerprint, sheet.name, column_number, section["block_id"], "columns_are_analyses")
        result.append({
            "preview_id": preview_id,
            "sheet_name": sheet.name,
            "row_number": header_row,
            "source_column_number": column_number,
            "orientation": "columns_are_analyses",
            "block_id": section["block_id"],
            "identity": identity,
            "identity_axis_field": section.get("analysis_axis_field", "Analysis"),
            "measurements": measurements,
        })
    return result


def _formula_issues(inspection, recipe, entries):
    """Report the first cached formula per measured field after range exclusions."""
    formulas = {s.name: s.cached_formula_cells for s in inspection.sheets if s.cached_formula_cells}
    if not formulas:
        return
    measured = {
        (section["block_id"], _mapping_index(mapping))
        for section in recipe["sections"] if section.get("enabled", True)
        for mapping in section["mappings"]
        if mapping["target_role"] == "measurement" and mapping["measurement_semantics"] == "measured"
    }
    for record in entries:
        cells = formulas.get(record["sheet_name"])
        if not cells:
            continue
        for item in record["measurements"]:
            key = record["block_id"], item["source_column_index"]
            if key not in measured or item["source_cell"] not in cells:
                continue
            measured.remove(key)
            yield {
                "code": "FORMULA_IN_MEASURED_FIELD", "severity": "error", "blocking": True,
                "sheet_name": record["sheet_name"], "block_id": record["block_id"],
                "source_header": item["source_header"], "source_cell": item["source_cell"],
                "row_number": item["physical_source_row_number"],
                "source_column_index": item["physical_source_column_index"],
                "message": f"В ячейке {item['source_cell']} формула. Уточните диапазон или измените роль поля.",
            }


def create_import_plan(inspection: SourceInspection, recipe: dict[str, Any]) -> dict[str, Any]:
    validation = validate_recipe(inspection, recipe)
    issues = []
    entries: list[dict[str, Any]] = []
    duplicate_keys: dict[tuple[str, ...], list[str]] = {}
    block_summaries: list[dict[str, Any]] = []
    for section in recipe["sections"]:
        if not section.get("enabled", True):
            block_summaries.append({"block_id": section["block_id"], "enabled": False, "analysis_count": 0, "measurement_count": 0})
            continue
        sheet = _sheet(inspection, section["sheet_name"])
        if section.get("orientation", "rows_are_analyses") == "rows_are_analyses":
            block_entries = _plan_rows(inspection, sheet, section, duplicate_keys)
        else:
            block_entries = _plan_columns(inspection, sheet, section, issues)
        entries.extend(block_entries)
        block_summaries.append({
            "block_id": section["block_id"],
            "enabled": True,
            "analysis_count": len(block_entries),
            "measurement_count": sum(len(record["measurements"]) for record in block_entries),
        })
    from .semantic_import import interpret_records
    entries = interpret_records(inspection, recipe, entries)
    # Semantic range exclusions can remove the concentration evidence after
    # physical planning. Do not retain a fabricated local Analysis then.
    source_column_sections = {s["block_id"]: (_sheet(inspection, s["sheet_name"]), _concentration_field_rows(s))
                              for s in recipe["sections"] if s.get("enabled", True)
                              and s.get("analysis_identity_policy") == "source_column"}
    for record in entries:
        evidence = source_column_sections.get(record["block_id"])
        if evidence and not _column_concentration_supported(*evidence, record["measurements"]):
            record["identity"] = (*record["identity"][:-1], "")
    issues.extend(_formula_issues(inspection, recipe, entries))
    clipboard_issues = _clipboard_issues(inspection, recipe, entries)
    issues.extend(clipboard_issues)
    counts_by_block: dict[str, list[int]] = {}
    for record in entries:
        counts = counts_by_block.setdefault(record['block_id'], [0, 0])
        counts[0] += 1
        counts[1] += len(record['measurements'])
    for block in block_summaries:
        block['analysis_count'], block['measurement_count'] = counts_by_block.get(block['block_id'], (0, 0))
    duplicate_keys = {}
    for record in entries:
        duplicate_keys.setdefault(tuple(record['identity']), []).append(record['preview_id'])
    duplicates = [ids for key, ids in duplicate_keys.items() if key and any(key)]
    duplicates = [ids for ids in duplicates if len(ids) > 1]
    warnings = []
    from .import_domains import qualify_plan
    domain_issues, domain_counts = qualify_plan(inspection, recipe, entries, block_summaries)
    issues.extend(domain_issues)
    if recipe['global_decisions'].get('mineral_verification_enabled') and not clipboard_issues:
        from .mineral_verification import add_verification
        add_verification(entries, recipe)
    for record in entries:
        if not any(str(value).strip() for value in record["identity"]):
            issues.append({
                "code": "ANALYSIS_IDENTITY_REQUIRED", "severity": "error", "blocking": True,
                "sheet_name": record["sheet_name"], "block_id": record["block_id"],
                "row_number": record["row_number"],
                "source_column_index": (record.get("source_column_number") or 1) - 1,
                "message": "Нет идентичности Analysis: назначьте заполненное поле Analysis, Sample или Point.",
            })
    for section in recipe["sections"]:
        if not section.get("enabled", True):
            continue
        for mapping in section["mappings"]:
            if mapping["target_role"] != "measurement":
                continue
            form = reported_fe_form(mapping.get("source_header"))
            if form == "unresolved" or (form is None and _header_token(mapping.get("canonical_field")) in IRON_FIELDS | {"fe"}):
                warnings.append({
                    "code": "FE_STRICTLY_REPORTED", "severity": "warning", "blocking": False,
                    "sheet_name": section["sheet_name"], "block_id": section["block_id"],
                    "source_header": mapping.get("source_header"), "source_axis": _mapping_axis(mapping),
                    "source_column_index": _mapping_index(mapping) if _mapping_axis(mapping) == "column" else int(section.get("header_column", 1)) - 1,
                    "row_number": int(section["header_row"]) if _mapping_axis(mapping) == "column" else _mapping_index(mapping) + 1,
                    "message": "Форма Fe не определена. Сохранение только как сообщено источником; без пересчёта и без подтверждённой валентности.",
                })
    for section in recipe["sections"]:
        if section.get("enabled", True) and section.get("analysis_identity_policy") == "source_column":
            warnings.append({"code": "SOURCE_COLUMN_IDENTITY_ASSIGNED", "sheet_name": section["sheet_name"],
                             "block_id": section["block_id"], "message": "Объединённые Sample не являются номерами точек. Анализы различаются по исходным колонкам; пустые имена образцов не заполняются."})
    if duplicates:
        warnings.append({"code": "DUPLICATE_CANDIDATES", "preview_ids": duplicates, "policy": recipe["global_decisions"]["duplicate_policy"]})
    return {
        "source_fingerprint": inspection.fingerprint,
        "validation": validation,
        "planned_records": entries,
        "summary": {
            "planned_analysis_count": len(entries),
            "planned_measurement_count": sum(len(record["measurements"]) for record in entries),
            "duplicate_candidate_groups": len(duplicates),
            "analysis_domain_counts": domain_counts,
            "enabled_block_count": sum(1 for section in recipe["sections"] if section.get("enabled", True)),
        },
        "block_summaries": block_summaries,
        "warnings": warnings,
        "issues": issues,
        "ready_to_commit": not issues,
    }


def _run(operation: Any) -> dict[str, Any]:
    try:
        return {"result": operation()}
    except ImportCommandError as exc:
        return exc.projection()


def run_import_inspect_source(source_path: str | Path) -> dict[str, Any]:
    return _run(lambda: inspect_source(source_path).projection())


def run_import_preview_window(source_path: str | Path, sheet_name: str, start_row: int, row_count: int = 12, start_column: int = 0, column_count: int = 24) -> dict[str, Any]:
    return _run(lambda: preview_source_window(source_path, sheet_name, start_row, row_count, start_column, column_count))


def run_import_recipe_validate(source_path: str | Path, recipe: dict[str, Any]) -> dict[str, Any]:
    return _run(lambda: validate_recipe(inspect_source(source_path), recipe))


def run_import_plan_create(source_path: str | Path, recipe: dict[str, Any]) -> dict[str, Any]:
    return _run(lambda: create_import_plan(inspect_source(source_path), recipe))

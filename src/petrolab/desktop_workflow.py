"""Desktop-facing application services for the live PetroLab import slice.

Python owns structural recognition and project projections. The UI receives
logical blocks and explicit review warnings; it does not infer import semantics.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from contextlib import closing
from decimal import Decimal, InvalidOperation
import hashlib
import math
from pathlib import Path
from typing import Any

from .import_apply import latest_active_import, open_project
from .import_preview import (
    ImportCommandError, SourceInspection, candidate_blocks, inspect_source,
    repeated_field_columns, semantic_fingerprint, validate_recipe, value_status,
)
from .import_recognition import (
    IRON_FIELDS,
    mappings_for_column_block,
    mappings_for_column_header,
    mappings_for_row_block,
)
from .manual_mapping import revise_import_mappings


SERVICE_PREAMBLE_PREFIXES = (
    "project:",
    "owner:",
    "site:",
    "sample:",
    "type:",
    "id:",
    "processing option:",
    "processing option :",
)


def _meaningful_row_values(row: Any) -> list[str]:
    return [str(value).strip() for value in row if value is not None and str(value).strip()]


def _looks_like_service_preamble(row: Any) -> bool:
    """Keep instrument metadata/context rows out of logical table sections."""
    values = _meaningful_row_values(row)
    if not values:
        return False
    first = values[0].lower()
    if first.startswith("all results in"):
        return len(values) <= 2
    if len(values) <= 2 and any(first.startswith(prefix) for prefix in SERVICE_PREAMBLE_PREFIXES):
        return True
    return False


def _merged_sample_analysis_columns(sheet, header_row, header_column_index, field_start, field_end):
    """Expand only explicit merged Sample headings over oxide-bearing columns.

    A merged sample caption is not a unique point ID. Never fill its blank
    cells or infer a unit from the caption. Preserve a positional Analysis
    identity in addition to the actual (possibly blank) Sample token.
    """
    import re
    from .import_preview import _column_index, _column_letters, _header_token, _row_value
    from .analyte_dictionary import COMPONENTS, recognize_analyte
    header = sheet.rows[header_row - 1]
    if _header_token(_row_value(header, header_column_index)) not in {"sample", "samplenumber", "sampleid", "smpno", "образец", "номеробразца"}:
        return set()
    oxide_fields = []
    for number in range(field_start, field_end + 1):
        field = recognize_analyte(_row_value(sheet.rows[number - 1], header_column_index) or "")
        if field["automatic"] and field["canonical_field"] in COMPONENTS and field["canonical_field"] not in {"Total", "LOI"}:
            oxide_fields.append(number)
    if len(oxide_fields) < 3:
        return set()
    result = set()
    for warning in sheet.warnings:
        for reference in warning.get("ranges", []) if warning.get("code") == "MERGED_HEADERS" else []:
            match = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", reference)
            if not match:
                continue
            left, top, right, bottom = _column_index(match[1]), int(match[2]), _column_index(match[3]), int(match[4])
            if top != header_row or bottom != header_row or left <= header_column_index or right <= left:
                continue
            if not str(_row_value(header, left) or "").strip():
                continue
            for column in range(left, right + 1):
                statuses = [value_status(_row_value(sheet.rows[n - 1], column))
                            for n in oxide_fields if f"{_column_letters(column)}{n}" not in sheet.cached_formula_cells]
                if statuses.count("numeric") >= 2:
                    result.add(column)
    return result


def _transposed_candidate(sheet: Any, block: dict[str, Any], context_unit: str | None) -> dict[str, Any] | None:
    """Return conservative structural evidence for a column-oriented block."""
    from .import_preview import aligned_unit_column, _transposed_axis, _numeric_oxide_axis, _element_isotope_axis
    header_row = int(block["header_row"])
    numeric_axis = _numeric_oxide_axis(sheet.rows, header_row - 1)
    if numeric_axis is not None:
        column, points, field_end_index = numeric_axis
        return {"header_column": column + 1, "data_start_column": points[0] + 1,
                "data_end_column": points[-1] + 1, "analysis_column_count": len(points),
                "field_evidence_count": field_end_index - (header_row - 1),
                "score": (field_end_index - (header_row - 1), len(points), -column)}
    isotope_axis = _element_isotope_axis(sheet.rows, header_row - 1)
    if isotope_axis is not None:
        # A merged sample heading can cover a data-bearing blank column,
        # including one beyond the last literal ID. Show its physical cells
        # and require identity review; do not move values to the merge anchor.
        import re
        from .import_preview import _column_index, _column_letters, _row_value
        from .analyte_dictionary import ELEMENTS, recognize_analyte
        column, ids, first, last, evidence = isotope_axis
        extra = set()
        for warning in sheet.warnings:
            for reference in warning.get("ranges", []) if warning.get("code") == "MERGED_HEADERS" else []:
                match = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", reference)
                if not match:
                    continue
                left, top, right, bottom = _column_index(match[1]), int(match[2]), _column_index(match[3]), int(match[4])
                if top != header_row or bottom != header_row or left not in ids or right <= left:
                    continue
                for c in range(left + 1, right + 1):
                    support = sum(recognize_analyte(_row_value(sheet.rows[n], column) or "")["canonical_field"] in ELEMENTS
                                  and value_status(_row_value(sheet.rows[n], c)) == "numeric"
                                  and f"{_column_letters(c)}{n + 1}" not in sheet.cached_formula_cells
                                  for n in range(first, last + 1))
                    if support >= 2:
                        extra.add(c)
        ids = sorted(set(ids) | extra)
        return {"header_column": column + 1, "data_start_column": min(ids) + 1,
                "data_end_column": max(ids) + 1, "analysis_column_count": len(ids),
                "field_evidence_count": evidence, "score": (evidence, len(ids), -column)}
    strong_axis = _transposed_axis(sheet.rows, header_row - 1)
    field_start = int(block["data_start_row"])
    field_end = int(block["data_end_row"])
    header = sheet.rows[header_row - 1]
    max_columns = max((len(row) for row in sheet.rows), default=0)
    if max_columns < 3:
        return None

    best: dict[str, Any] | None = None
    for header_column_index in range(min(max_columns, 4)):
        mappings, mapping_warnings = mappings_for_column_header(
            sheet.rows,
            header_column_index + 1,
            field_start,
            field_end,
            context_unit,
        )
        if not mappings:
            continue
        recognized = sum(1 for mapping in mappings if mapping.get("target_role") != "ignore")
        unit_pending = sum(1 for warning in mapping_warnings if warning.get("code") == "UNIT_REQUIRES_REVIEW")
        evidence_count = recognized + unit_pending
        if evidence_count < 3 or (evidence_count / len(mappings) < 0.6 and strong_axis != header_column_index):
            continue

        unit_column = aligned_unit_column(sheet.rows, header_row, header_column_index + 1, field_start, field_end)
        repeated = repeated_field_columns(sheet, header_row, header_column_index, field_start, field_end)
        analysis_columns = [
            column_index
            for column_index in range(header_column_index + 1, len(header))
            if column_index + 1 != unit_column and column_index not in repeated and header[column_index] not in (None, "")
            and (header[column_index].strip() or any(
                column_index < len(row) and (row[column_index] or "").strip()
                for row in sheet.rows[field_start - 1:field_end]
            ))
        ]
        # Do not extend an explicit sample axis across an empty divider
        # into a separate calculation area full of cached Excel errors.
        if strong_axis == header_column_index:
            for i in range(2, len(analysis_columns)):
                left, right = analysis_columns[i - 1:i + 1]
                if right - left > 2 and header[right].strip().upper() in {"#DIV/0!", "#REF!", "#VALUE!", "#N/A"}:
                    analysis_columns = analysis_columns[:i]
                    break
        merged_columns = _merged_sample_analysis_columns(sheet, header_row, header_column_index, field_start, field_end)
        merged_columns.difference_update(repeated)
        if unit_column is not None:
            merged_columns.discard(unit_column - 1)
        if merged_columns:
            analysis_columns = sorted(set(analysis_columns) | merged_columns)
        if len(analysis_columns) < 2:
            continue

        candidate = {
            "header_column": header_column_index + 1,
            "data_start_column": min(analysis_columns) + 1,
            "data_end_column": max(analysis_columns) + 1,
            "analysis_column_count": len(analysis_columns),
            "field_evidence_count": evidence_count,
            "merged_sample_columns": bool(merged_columns),
        }
        score = (evidence_count, len(analysis_columns), -header_column_index)
        if best is None or score > best["score"]:
            best = {**candidate, "score": score}
    return best


def _isotope_export_bounds(rows: tuple, block: dict[str, Any]) -> tuple[int, int, int] | None:
    """Propose one labelled instrument stream, not adjacent independent series.

    A VSMOW reference by itself identifies neither isotope nor scale. Only
    suggest the local analysis label and the paired signal's physical range.
    """
    header = rows[block["header_row"] - 1]
    labels = [str(value or "").strip().casefold() for value in header]
    signature = ["identifier 1", "area all", "delta vsmow"]
    if any(labels.count(label) != 1 for label in signature):
        return None
    column = labels.index(signature[0])
    if labels[column:column + 3] != signature:
        return None
    start, end = block["data_start_row"], block["data_end_row"]
    first = start
    leading = rows[start - 1]
    # Accept only an isolated run year and an optional unlabelled index.
    if start < end and not _meaningful_row_values(rows[start]):
        prefix = _meaningful_row_values(leading[:column])
        year = leading[column] if len(leading) > column else None
        isolated_year = year and len(year) == 4 and year.isdecimal() and 1900 <= int(year) <= 2099
        index_only = not prefix or (len(prefix) == 1 and prefix[0].isdigit())
        if (isolated_year and index_only and not _meaningful_row_values(leading[column + 1:])
                and not _meaningful_row_values(header[:column])):
            first += 2
    paired = []
    for number in range(first, end + 1):
        fields = rows[number - 1][column:column + 3]
        if not _meaningful_row_values(fields):
            continue
        if (len(fields) != 3 or not (fields[0] or "").strip()
                or any(value_status(v) != "numeric" for v in fields[1:])):
            return None
        paired.append(number)
    if len(paired) < 2 or paired[0] != first:
        return None
    last = paired[-1]
    # Never crop a second series or a measurement-only row as a footer.
    if last < end:
        if _meaningful_row_values(rows[last]):
            return None
        for row in rows[last:end]:
            values = _meaningful_row_values(row)
            if values and (len(values) != 1 or not values[0][0].isalpha()
                           or value_status(values[0]) != "non_numeric"):
                return None
    return column, first, last


def _compound_report_data_end(rows, block):
    """Exclude the separated summary footer of a labelled compound-% report."""
    header = block["header_row"]
    prefix = tuple(str(v or "").strip().casefold() for v in rows[header - 1][:2])
    if prefix != ("spectrum", "in stats."):
        return None
    if not any(_meaningful_row_values(row) == ["All results in compound%"]
               for row in rows[max(0, header - 6):header - 1]):
        return None
    last = block["data_end_row"]
    footer = {"mean", "std. deviation", "max.", "min."}
    matched = []
    while last > block["data_start_row"]:
        row = rows[last - 1]
        if (len(row) < 3 or str(row[0] or "").strip().casefold() not in footer
                or str(row[1] or "").strip() or not _meaningful_row_values(row[2:])):
            break
        matched.append(str(row[0]).strip().casefold())
        last -= 1
    if len(matched) < 2 or len(set(matched)) != len(matched) or _meaningful_row_values(rows[last - 1]):
        return None
    while last > block["data_start_row"] and not _meaningful_row_values(rows[last - 1]):
        last -= 1
    return last


def suggest_import_recipe(source_path: str | Path) -> dict[str, Any]:
    """Create a conservative block-based recipe from a real source."""
    inspection = inspect_source(source_path)
    sections: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = list(inspection.projection()["warnings"])
    mapped_iron = False

    for sheet in inspection.sheets:
        blocks = candidate_blocks(sheet)
        if not blocks:
            warnings.append({"code": "HEADER_NOT_DETECTED", "sheet_name": sheet.name})
            continue
        for block in blocks:
            header_row = int(block["header_row"])
            header = sheet.rows[header_row - 1]
            if _looks_like_service_preamble(header):
                continue
            context = block.get("unit_context")
            if isinstance(context, dict) and context.get("row_number") == header_row:
                context = None
            context_unit = context.get("unit") if isinstance(context, dict) else None

            compound_end = _compound_report_data_end(sheet.rows, block)
            if compound_end is not None:
                block = {**block, "data_end_row": compound_end}
            instrument = _isotope_export_bounds(sheet.rows, block)
            if instrument is not None:
                column, first, last = instrument
                block = {**block, "data_start_row": first, "data_end_row": last}
            row_mappings, row_mapping_warnings = mappings_for_row_block(
                sheet.rows,
                header_row,
                int(block["data_start_row"]),
                int(block["data_end_row"]),
                context_unit,
            )
            if instrument is not None:
                label = next(mapping for mapping in row_mappings if mapping["source_column_index"] == column)
                label.update(target_role="identity", canonical_field="Analysis",
                             measurement_semantics="identity", review_decision="recognized")
            row_has_identity = any(mapping.get("target_role") == "identity" for mapping in row_mappings)
            row_measurement_evidence = sum(
                mapping.get("target_role") == "measurement" or mapping.get("suggested_target") == "measurement"
                for mapping in row_mappings
            )
            # A wide table with an explicit identity column and several
            # measurement-like headers is already structurally decisive. Do
            # not transpose it merely because its first column also contains
            # many analysis labels (for example "Спектр 1", "Спектр 2").
            transposed = None if row_has_identity and row_measurement_evidence >= 2 else _transposed_candidate(sheet, block, context_unit)
            if transposed is not None:
                mappings, mapping_warnings = mappings_for_column_block(
                    sheet.rows,
                    transposed["header_column"],
                    int(block["data_start_row"]),
                    int(block["data_end_row"]),
                    transposed["data_start_column"],
                    transposed["data_end_column"],
                    context_unit,
                    header_row=header_row,
                )
                section: dict[str, Any] = {
                    "sheet_name": sheet.name,
                    "block_id": block["block_id"],
                    "enabled": True,
                    "orientation": "columns_are_analyses",
                    "header_row": header_row,
                    "header_column": transposed["header_column"],
                    "data_start_row": int(block["data_start_row"]),
                    "data_end_row": int(block["data_end_row"]),
                    "data_start_column": transposed["data_start_column"],
                    "data_end_column": transposed["data_end_column"],
                    "analysis_axis_role": "Analysis",
                    "analysis_axis_field": "Analysis",
                    "unit_context": context,
                    "mappings": mappings,
                }
                if transposed.get("merged_sample_columns"):
                    section.update(analysis_identity_policy="source_column",
                                   analysis_axis_role="Sample", analysis_axis_field="Sample")
                warnings.append({
                    "code": "TRANSPOSED_TABLE_LIKELY",
                    "sheet_name": sheet.name,
                    "block_id": block["block_id"],
                    "header_column": transposed["header_column"],
                    "analysis_column_count": transposed["analysis_column_count"],
                    "field_evidence_count": transposed["field_evidence_count"],
                })
            else:
                mappings, mapping_warnings = row_mappings, row_mapping_warnings
                section = {
                    "sheet_name": sheet.name,
                    "block_id": block["block_id"],
                    "enabled": True,
                    "orientation": "rows_are_analyses",
                    "header_row": header_row,
                    "data_start_row": int(block["data_start_row"]),
                    "data_end_row": int(block["data_end_row"]),
                    "unit_context": context,
                    "mappings": mappings,
                }

            if not mappings:
                warnings.append({"code": "NO_COLUMNS_DETECTED", "sheet_name": sheet.name, "block_id": block["block_id"]})
                continue
            # A measurement-only export (for example an isotope data table)
            # often has no analytical name column at all.  Use its immutable
            # physical source row as a transparent local identifier instead of
            # creating thousands of anonymous Analyses.  This is provenance,
            # not a scientific classification.
            has_identity = any(mapping.get("target_role") == "identity" for mapping in mappings)
            has_measurement = any(mapping.get("target_role") == "measurement" for mapping in mappings)
            if section["orientation"] == "rows_are_analyses" and not has_identity and has_measurement:
                section["analysis_identity_policy"] = "source_row"
                warnings.append({
                    "code": "SOURCE_ROW_IDENTITY_ASSIGNED",
                    "sheet_name": sheet.name,
                    "block_id": block["block_id"],
                    "identity_field": "Source row",
                })
            for warning in mapping_warnings:
                warnings.append({"sheet_name": sheet.name, "block_id": block["block_id"], **warning})
            warned_coordinates = {
                (
                    warning.get("source_axis", "column"),
                    warning.get("source_column_index") if warning.get("source_axis", "column") == "column" else warning.get("source_row_index"),
                )
                for warning in mapping_warnings
            }
            for mapping in mappings:
                axis = mapping.get("source_axis", "column")
                index_key = "source_column_index" if axis == "column" else "source_row_index"
                coordinate = (axis, mapping.get(index_key))
                if (
                    mapping.get("target_role") == "ignore"
                    and mapping.get("review_decision") == "unresolved"
                    and coordinate not in warned_coordinates
                ):
                    warnings.append({
                        "code": "UNMAPPED_FIELD_REQUIRES_REVIEW",
                        "sheet_name": sheet.name,
                        "block_id": block["block_id"],
                        "source_axis": axis,
                        index_key: mapping.get(index_key),
                        "source_header": mapping.get("source_header"),
                    })
            mapped_iron = mapped_iron or any(
                mapping["target_role"] == "measurement" and mapping["canonical_field"] in IRON_FIELDS
                for mapping in mappings
            )
            sections.append(section)

    if not sections:
        raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "No importable table blocks were detected in the selected file.")

    recipe: dict[str, Any] = {
        "schema_version": 2,
        "source_file_sha256": inspection.fingerprint,
        "source_format": inspection.source_format,
        "ownership_mode": "managed_copy",
        "sections": sections,
        "global_decisions": {
            "fe_semantics": "preserve_reported_form_for_review" if mapped_iron else "not_present",
            "censored_value_policy": "preserve_original_token_and_detection_limit",
            "duplicate_policy": "review_each",
            "unit_policy": "explicit_per_measurement_column",
        },
    }
    recipe["semantic_fingerprint"] = semantic_fingerprint(recipe)
    return {"recipe": recipe, "warnings": warnings}


def bulk_unit_scopes(source_path: str | Path, recipe: dict[str, Any]) -> dict[str, Any]:
    return bulk_unit_scopes_for_inspection(inspect_source(source_path), recipe)


def bulk_unit_scopes_for_inspection(inspection: SourceInspection, recipe: dict[str, Any]) -> dict[str, Any]:
    """Return server-issued scopes for one explicit unit decision.

    A scope contains only blocks with the same orientation and the same ordered
    set of unresolved recognised measurements.  The client cannot broaden it
    by filename, sheet name or prior choices.
    """
    validate_recipe(inspection, recipe)
    grouped: dict[tuple[str, tuple[tuple[str, str, str], ...]], list[tuple[dict[str, Any], list[dict[str, Any]]]]] = defaultdict(list)
    for section in recipe.get("sections", []):
        if not section.get("enabled", True):
            continue
        targets = [
            mapping for mapping in section.get("mappings", [])
            if mapping.get("target_role") == "ignore"
            and mapping.get("review_decision") == "unresolved"
            and mapping.get("suggested_target") == "measurement"
            and isinstance(mapping.get("suggested_canonical_field"), str)
            and mapping.get("suggested_canonical_field")
        ]
        if not targets:
            continue
        signature = tuple(sorted(
            (
                str(mapping.get("source_axis", "column")),
                str(mapping.get("source_header") or ""),
                str(mapping["suggested_canonical_field"]),
            )
            for mapping in targets
        ))
        grouped[(str(section.get("orientation", "rows_are_analyses")), signature)].append((section, targets))

    scopes: list[dict[str, Any]] = []
    recipe_fingerprint = semantic_fingerprint(recipe)
    for (orientation, signature), grouped_targets in sorted(grouped.items(), key=lambda item: min(str(pair[0].get("block_id")) for pair in item[1])):
        targets = [
            {
                "block_id": section["block_id"],
                "source_axis": mapping.get("source_axis", "column"),
                "source_index": mapping.get("source_column_index") if mapping.get("source_axis", "column") == "column" else mapping.get("source_row_index"),
                "canonical_field": mapping["suggested_canonical_field"],
            }
            for section, mappings in grouped_targets for mapping in mappings
        ]
        identity = {
            "source_fingerprint": inspection.fingerprint,
            "recipe_fingerprint": recipe_fingerprint,
            "orientation": orientation,
            "signature": signature,
            "targets": targets,
        }
        scope_id = hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()[:24]
        scopes.append({
            "bulk_scope_id": scope_id,
            "decision_kind": "measurement_unit",
            "orientation": orientation,
            "block_count": len(grouped_targets),
            "field_count": len(targets),
            "sheet_names": sorted({str(section["sheet_name"]) for section, _ in grouped_targets}),
            "fields": sorted({target["canonical_field"] for target in targets}),
            "targets": targets,
        })
    return {"source_fingerprint": inspection.fingerprint, "recipe_fingerprint": recipe_fingerprint, "scopes": scopes}


def apply_bulk_unit_scope(source_path: str | Path, recipe: dict[str, Any], bulk_scope_id: str, unit: str) -> dict[str, Any]:
    if not isinstance(bulk_scope_id, str) or not bulk_scope_id:
        raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Bulk scope identifier is required.")
    scopes = bulk_unit_scopes(source_path, recipe)["scopes"]
    scope = next((item for item in scopes if item["bulk_scope_id"] == bulk_scope_id), None)
    if scope is None:
        raise ImportCommandError("STALE_BULK_SCOPE", "Bulk scope no longer matches the current source and recipe.")
    decisions = [
        {
            "block_id": target["block_id"],
            "source_axis": target["source_axis"],
            "source_index": target["source_index"],
            "target": "Measurement",
            "canonical_field": target["canonical_field"],
            "unit": unit,
        }
        for target in scope["targets"]
    ]
    revised = revise_import_mappings(source_path, recipe, decisions)
    return {**revised, "bulk_scope_id": bulk_scope_id, "applied_decision_count": len(decisions)}


def bulk_ignore_scopes(source_path: str | Path, recipe: dict[str, Any]) -> dict[str, Any]:
    return bulk_ignore_scopes_for_inspection(inspect_source(source_path), recipe)


def bulk_ignore_scopes_for_inspection(inspection: SourceInspection, recipe: dict[str, Any]) -> dict[str, Any]:
    """Return the exact current set of unrecognized fields for explicit skip.

    Measurement candidates never enter this scope. The user may therefore
    skip all genuinely unrecognized fields once, after reviewing their names,
    without repeating the same Ignore decision for every physical block. The
    scope is bound to every coordinate and becomes stale after any recipe edit.
    """
    validate_recipe(inspection, recipe)
    targets: list[dict[str, Any]] = []
    for section in recipe.get("sections", []):
        if not section.get("enabled", True):
            continue
        for mapping in section.get("mappings", []):
            if not (
                mapping.get("target_role") == "ignore"
                and mapping.get("review_decision") == "unresolved"
                and mapping.get("suggested_target") != "measurement"
            ):
                continue
            axis = str(mapping.get("source_axis", "column"))
            index = mapping.get("source_column_index") if axis == "column" else mapping.get("source_row_index")
            targets.append({
                "block_id": section["block_id"],
                "sheet_name": section["sheet_name"],
                "source_axis": axis,
                "source_index": int(index),
                "source_header": str(mapping.get("source_header") or ""),
            })

    recipe_fingerprint = semantic_fingerprint(recipe)
    if not targets:
        return {"source_fingerprint": inspection.fingerprint, "recipe_fingerprint": recipe_fingerprint, "scopes": []}
    identity = {
        "source_fingerprint": inspection.fingerprint,
        "recipe_fingerprint": recipe_fingerprint,
        "decision_kind": "explicit_ignore_all_unrecognized",
        "targets": targets,
    }
    scope_id = hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()[:24]
    scope = {
        "bulk_scope_id": scope_id,
        "decision_kind": "explicit_ignore_all_unrecognized",
        "block_count": len({target["block_id"] for target in targets}),
        "field_count": len(targets),
        "sheet_names": sorted({str(target["sheet_name"]) for target in targets}),
        "fields": sorted({target["source_header"] or "Без заголовка" for target in targets}),
        "targets": targets,
    }
    return {"source_fingerprint": inspection.fingerprint, "recipe_fingerprint": recipe_fingerprint, "scopes": [scope]}


def apply_bulk_ignore_scope(source_path: str | Path, recipe: dict[str, Any], bulk_scope_id: str) -> dict[str, Any]:
    if not isinstance(bulk_scope_id, str) or not bulk_scope_id:
        raise ImportCommandError("RECIPE_SCHEMA_INCOMPATIBLE", "Bulk scope identifier is required.")
    scopes = bulk_ignore_scopes(source_path, recipe)["scopes"]
    scope = next((item for item in scopes if item["bulk_scope_id"] == bulk_scope_id), None)
    if scope is None:
        raise ImportCommandError("STALE_BULK_SCOPE", "Bulk scope no longer matches the current source and recipe.")
    decisions = [
        {
            "block_id": target["block_id"],
            "source_axis": target["source_axis"],
            "source_index": target["source_index"],
            "target": "Ignore",
        }
        for target in scope["targets"]
    ]
    revised = revise_import_mappings(source_path, recipe, decisions)
    return {**revised, "bulk_scope_id": bulk_scope_id, "applied_decision_count": len(decisions)}


def _active_import_filter() -> str:
    return "b.status = 'applied' AND x.import_batch_id IS NULL"


def _measurement_numeric_value(measurement):
    token = measurement["raw_token"]
    if measurement["qualifier"] or (measurement["value_status"] or value_status(token)) != "numeric":
        return None
    try:
        value = Decimal(str(token).strip().replace("\u00a0", "").replace(",", ".").rstrip("%"))
        number = float(value)
    except (InvalidOperation, OverflowError):
        return None
    return number if math.isfinite(number) and (number != 0 or value.is_zero()) else None


def analysis_identity(row, *, recipe=None):
    identity_values = json.loads(row["identity_json"])
    if recipe is None:
        recipe = json.loads(row["recipe_json"])
    identity_names: list[str] = []
    headers: list[str] = []
    for section in recipe.get("sections", []):
        if section.get("sheet_name") != row["sheet_name"] or section.get("block_id") != row["block_id"]:
            continue
        if section.get("orientation", "rows_are_analyses") == "columns_are_analyses" and section.get("analysis_axis_role", "Analysis") != "Ignore":
            identity_names.append(section.get("analysis_axis_field") or "Analysis")
        elif section.get("analysis_identity_policy") == "source_row":
            identity_names.append("Source row")
        headers.extend(identity_names)
        for mapping in section.get("mappings", []):
            if mapping.get("target_role") == "identity":
                name = str(mapping.get("canonical_field") or mapping.get("source_header"))
                identity_names.append(name)
                headers.append(str(mapping.get("source_header") or name))
        if section.get("analysis_identity_policy") == "source_column":
            identity_names.append("Source column")
            headers.append("Source column")
        break
    # A saved recipe can map multiple physical columns to the same identity role.
    # Reserve unique canonical names before expanding repeated roles by source header.
    counts = Counter(identity_names)
    reserved = {name for name, count in counts.items() if count == 1}
    identity = {}
    for index, name in enumerate(identity_names):
        key = name
        if counts[name] > 1:
            base = headers[index]
            key = base
            suffix = 2
            while key in identity or key in reserved:
                key = f"{base} [{suffix}]"
                suffix += 1
        identity[key] = identity_values[index] if index < len(identity_values) else ""
    return identity


def analysis_identities(connection, rows):
    """Resolve each immutable recipe once while projecting the supplied analyses."""
    recipes: dict[str, dict[str, Any]] = {}
    for row in rows:
        recipe_id = row["recipe_revision_id"]
        if recipe_id not in recipes:
            recipe_json = connection.execute(
                "SELECT recipe_json FROM import_recipe_revision WHERE recipe_revision_id = ?", (recipe_id,),
            ).fetchone()[0]
            recipes[recipe_id] = {"sections": json.loads(recipe_json).get("sections", [])}
        yield row, analysis_identity(row, recipe=recipes[recipe_id])


def list_project_analyses(database_path: str | Path, limit: int = 500, offset: int = 0, *, analysis_id=None) -> dict[str, Any]:
    """Return active Analysis/Measurement rows plus lossless source metadata."""
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    connection = open_project(database_path)
    try:
        active_filter = _active_import_filter()
        requested_filter = " AND a.analysis_id = ?" if analysis_id else ""
        requested_parameters = (analysis_id,) if analysis_id else ()
        total = connection.execute(
            f"""SELECT COUNT(*)
                FROM analysis a
                JOIN import_batch b ON b.import_batch_id = a.import_batch_id
                LEFT JOIN import_batch_retraction x ON x.import_batch_id = b.import_batch_id
                WHERE {active_filter}{requested_filter}""",
            requested_parameters,
        ).fetchone()[0]
        rows = connection.execute(
            f"""SELECT a.analysis_id, a.source_id, a.sheet_name, a.source_row_number,
                       a.source_column_number, a.source_orientation, a.block_id,
                       a.identity_json, a.created_at, s.display_name AS source_name, r.recipe_revision_id,
                       g.id AS generation_id, g.name AS generation_name, ag.revision AS generation_revision
                FROM analysis a
                JOIN source_file s ON s.source_id = a.source_id
                JOIN import_batch b ON b.import_batch_id = a.import_batch_id
                JOIN import_recipe_revision r ON r.recipe_revision_id = b.recipe_revision_id
                LEFT JOIN import_batch_retraction x ON x.import_batch_id = b.import_batch_id
                LEFT JOIN analysis_generation ag ON ag.analysis_id = a.analysis_id
                LEFT JOIN generation g ON g.id = ag.generation_id
                WHERE {active_filter}{requested_filter}
                ORDER BY a.created_at DESC, a.sheet_name, a.source_row_number, a.source_column_number, a.analysis_id
                LIMIT ? OFFSET ?""",
            (*requested_parameters, limit, offset),
        ).fetchall()
        result: list[dict[str, Any]] = []
        for row, identity in analysis_identities(connection, rows):
            source_metadata_rows = connection.execute(
                """SELECT canonical_field, raw_token, source_header, source_row_number,
                          source_column_index, source_cell
                   FROM analysis_source_metadata
                   WHERE analysis_id = ? ORDER BY source_column_index, rowid""",
                (row["analysis_id"],),
            ).fetchall()
            source_metadata_list = [
                {
                    "field": metadata["canonical_field"],
                    "raw_token": metadata["raw_token"],
                    "source_header": metadata["source_header"],
                    "source_row_number": metadata["source_row_number"],
                    "source_column_index": metadata["source_column_index"],
                    "source_cell": metadata["source_cell"],
                }
                for metadata in source_metadata_rows
            ]
            source_metadata: dict[str, Any] = {}
            for metadata in source_metadata_list:
                field = metadata["field"]
                key = field if field not in source_metadata else f"{field} · {metadata['source_header']}"
                source_metadata[key] = metadata["raw_token"]

            measurement_rows = connection.execute(
                """SELECT measurement_id, canonical_field, unit, raw_token, qualifier, detection_limit,
                          source_column_name, source_column_index, measurement_set, method, source_cell,
                          value_status, reported_fe_form, fe_handling
                   FROM measurement WHERE analysis_id = ? ORDER BY source_column_index, rowid""",
                (row["analysis_id"],),
            ).fetchall()
            measurement_list = [
                {
                    "field": measurement["canonical_field"],
                    "measurement_id": measurement["measurement_id"],
                    "raw_token": measurement["raw_token"],
                    "unit": measurement["unit"],
                    "qualifier": measurement["qualifier"],
                    "detection_limit": measurement["detection_limit"],
                    "value_status": measurement["value_status"],
                    "numeric_value": _measurement_numeric_value(measurement),
                    "reported_fe_form": measurement["reported_fe_form"],
                    "fe_handling": measurement["fe_handling"],
                    "source_header": measurement["source_column_name"],
                    "source_index": measurement["source_column_index"],
                    "source_cell": measurement["source_cell"],
                    "measurement_set": measurement["measurement_set"],
                    "method": measurement["method"],
                }
                for measurement in measurement_rows
            ]
            totals = Counter(item["field"] for item in measurement_list)
            numeric_count = sum(item["numeric_value"] is not None for item in measurement_list)
            weight_items = [item for item in measurement_list
                            if item["unit"] == "wt.%" and item["field"] != "Total"
                            and item["numeric_value"] is not None]
            # Do not silently add replicates, or total Fe alongside another Fe form.
            # Separately reported FeO and Fe2O3 can be independent components.
            weight_fields = {item["field"] for item in weight_items}
            iron_fields = weight_fields & IRON_FIELDS
            overlaps = len(weight_fields) < len(weight_items) or (
                len(iron_fields) > 1 and iron_fields != {"FeO", "Fe2O3"}
            )
            weight_total = sum(item["numeric_value"] for item in weight_items) if weight_items and not overlaps else None
            seen: Counter[str] = Counter()
            measurement_map: dict[str, dict[str, Any]] = {}
            for measurement in measurement_list:
                field = measurement["field"]
                seen[field] += 1
                if totals[field] == 1:
                    key = field
                else:
                    context = measurement.get("measurement_set") or measurement.get("method") or measurement["source_header"]
                    key = f"{field} · {context}"
                    if key in measurement_map:
                        key = f"{key} [{seen[field]}]"
                measurement_map[key] = measurement
            semantic_row = connection.execute('SELECT * FROM analysis_import_semantics WHERE analysis_id = ?', (row['analysis_id'],)).fetchone()
            semantic_evidence = {key.removesuffix('_json'): json.loads(semantic_row[key]) for key in semantic_row.keys() if key.endswith('_json') and semantic_row[key]} if semantic_row else {}
            result.append({
                **semantic_evidence,
                "composition_summary": {
                    "measurement_count": len(measurement_list),
                    "numeric_count": numeric_count,
                    "weight_percent_count": len(weight_items),
                    "non_numeric_count": len(measurement_list) - numeric_count,
                    "reported_weight_percent_total": weight_total if weight_total is not None and math.isfinite(weight_total) else None,
                },
                "analysis_id": row["analysis_id"],
                "generation": {"id": row["generation_id"], "name": row["generation_name"],
                               "revision": row["generation_revision"]} if row["generation_id"] else None,
                "source_id": row["source_id"],
                "source_name": row["source_name"],
                "sheet_name": row["sheet_name"],
                "source_row_number": row["source_row_number"],
                "source_column_number": row["source_column_number"],
                "source_orientation": row["source_orientation"] or "rows_are_analyses",
                "identity": identity,
                "source_metadata": source_metadata,
                "source_metadata_list": source_metadata_list,
                "measurements": measurement_map,
                "measurement_list": measurement_list,
                "created_at": row["created_at"],
            })

        source_count = connection.execute(
            """SELECT COUNT(DISTINCT b.source_id)
               FROM import_batch b
               LEFT JOIN import_batch_retraction x ON x.import_batch_id = b.import_batch_id
               WHERE b.status = 'applied' AND x.import_batch_id IS NULL"""
        ).fetchone()[0]
        batch_count = connection.execute(
            """SELECT COUNT(*)
               FROM import_batch b
               LEFT JOIN import_batch_retraction x ON x.import_batch_id = b.import_batch_id
               WHERE b.status = 'applied' AND x.import_batch_id IS NULL"""
        ).fetchone()[0]
        latest_import = latest_active_import(connection)
        return {
            "total": total,
            "returned": len(result),
            "offset": offset,
            "has_more": offset + len(result) < total,
            "source_count": source_count,
            "import_batch_count": batch_count,
            "has_work_groups": connection.execute("SELECT 1 FROM work_group LIMIT 1").fetchone() is not None,
            "has_table_views": connection.execute("SELECT 1 FROM table_view LIMIT 1").fetchone() is not None,
            "latest_import": latest_import,
            "analyses": result,
        }
    finally:
        connection.close()


def list_project_mineral_identifications(database_path: str | Path, limit: int = 500, offset: int = 0) -> dict[str, Any]:
    """Re-evaluate active imported analyses without changing stored source data.

    This is an explicit review projection: suggestions are calculated from the
    lossless Measurement rows and never silently become accepted assignments.
    """
    projection = list_project_analyses(database_path, limit, offset)
    from .mineral_verification import verify_record

    scope = json.dumps([analysis["analysis_id"] for analysis in projection["analyses"]])
    with closing(open_project(database_path)) as connection:
        connection.execute("BEGIN")
        semantics = {row["analysis_id"]: row for row in connection.execute("""
            SELECT analysis_id, reported_mineral_json, mineral_assignment_json, mineral_verification_json
            FROM analysis_import_semantics WHERE analysis_id IN (SELECT value FROM json_each(?))
        """, (scope,))}
        domains = {row['analysis_id']: row['domain'] for row in connection.execute("""
            SELECT analysis_id, domain FROM analysis_domain_current WHERE analysis_id IN (SELECT value FROM json_each(?))
        """, (scope,))}
        measurements = defaultdict(list)
        # Use the original import field names and write order so an existing
        # acceptance is checked against exactly the evidence it approved.
        for row in connection.execute("""
            SELECT analysis_id, canonical_field AS field, unit, raw_token, qualifier, detection_limit,
                   value_status, reported_fe_form, fe_handling, source_column_name AS source_header,
                   source_column_index, source_row_number AS physical_source_row_number,
                   physical_source_column_index, source_cell, measurement_set, method
            FROM measurement WHERE analysis_id IN (SELECT value FROM json_each(?)) ORDER BY rowid
        """, (scope,)):
            evidence = dict(row)
            measurements[evidence.pop("analysis_id")].append(evidence)

    identifications: list[dict[str, Any]] = []
    for analysis in projection["analyses"]:
        analysis_id = analysis["analysis_id"]
        stored = semantics.get(analysis_id)
        reported = json.loads(stored["reported_mineral_json"] or "null") if stored else None
        assignment = json.loads(stored["mineral_assignment_json"] or "null") if stored else None
        saved_review = json.loads(stored["mineral_verification_json"] or "null") if stored else None
        accepted = (saved_review or {}).get("accepted")
        if not reported and accepted is None:
            for field, value in analysis.get("source_metadata", {}).items():
                if str(field).split(" · ", 1)[0].casefold() == "mineral" and value not in (None, ""):
                    reported = {"value": value, "origin": "source_metadata"}
                    break
        verification = verify_record({
            "preview_id": analysis_id,
            "measurements": measurements[analysis_id],
            "reported_mineral": reported,
            "mineral_assignment": assignment,
            "analysis_domain": domains.get(analysis_id, "unknown"),
        }, accepted=accepted)
        if accepted is not None and verification["accepted"] is None:
            verification.update(status="stale", previous_acceptance=accepted)
        identifications.append({
            "analysis_id": analysis["analysis_id"],
            "source_id": analysis["source_id"],
            "source_name": analysis["source_name"],
            "sheet_name": analysis["sheet_name"],
            "source_row_number": analysis["source_row_number"],
            "source_column_number": analysis["source_column_number"],
            **verification,
        })
    counts = Counter(item["status"] for item in identifications)
    return {
        "total": projection["total"],
        "returned": len(identifications),
        "offset": projection["offset"],
        "has_more": projection["has_more"],
        "identifications": identifications,
        "status_counts": dict(sorted(counts.items())),
    }

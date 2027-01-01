"""One read-only snapshot of measured fields, assay provenance and linked Rock/Sample scope."""
from collections import defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from .desktop_workflow import _measurement_numeric_value
from .import_preview import value_status
from .statistics_service import _resolve_input


def read_rock_measurement_snapshot(database_path, requested, fields, *, include_source_header=False):
    with closing(sqlite3.connect(Path(database_path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='view' AND name='rock_active_analysis'").fetchone():
            raise ValueError("rock_registry_migration_required")
        resolved, encoded = _resolve_input(db, requested)
        contexts = {row["analysis_id"]: dict(row) for row in db.execute("""
            SELECT a.analysis_id, a.sample_id, a.association_status, a.domain, a.domain_revision,
                   a.source_id, a.sheet_name, a.block_id, a.source_row_number, a.import_batch_id,
                   b.source_fingerprint_sha256, b.recipe_revision_id,
                   json_extract(e.reported_mineral_json, '$.value') AS reported_mineral
            FROM rock_active_analysis a JOIN json_each(?) j ON j.value=a.analysis_id
            JOIN import_batch b ON b.import_batch_id=a.import_batch_id
            LEFT JOIN analysis_import_semantics e ON e.analysis_id=a.analysis_id
        """, (encoded,))}
        if set(contexts) != set(resolved["analysis_ids"]):
            raise ValueError("unavailable_or_retracted_analysis")
        measurements = defaultdict(list)
        # New major-oxide review needs original header evidence; leave historical
        # snapshots for trace/trend consumers unchanged.
        header_column = ", m.source_column_name" if include_source_header else ""
        for row in db.execute(f"""
            SELECT m.analysis_id, m.measurement_id, m.canonical_field, m.unit, m.measurement_set,
                   m.method, m.raw_token, m.value_status, m.qualifier, m.detection_limit, m.source_cell,
                   m.reported_fe_form, m.fe_handling{header_column}
            FROM measurement m JOIN json_each(?) j ON j.value=m.analysis_id
            WHERE m.canonical_field IN (SELECT value FROM json_each(?)) ORDER BY m.measurement_id
        """, (encoded, json.dumps(fields))):
            measurements[row["analysis_id"]].append(dict(row))
        return resolved, contexts, measurements


def _axis_observation(rows, key):
    candidates = [m for m in rows if (m["canonical_field"], m["unit"], m["measurement_set"], m["method"]) == key]
    ids = [m["measurement_id"] for m in candidates]
    if not candidates:
        reason = "unit_method_or_set_mismatch" if any(m["canonical_field"] == key[0] for m in rows) else "missing"
        return {"value": None, "measurement_ids": ids, "reason": reason}
    if len(candidates) != 1:
        return {"value": None, "measurement_ids": ids, "reason": "ambiguous_measurements"}
    item = candidates[0]
    if key[0] in {"FeO", "Fe2O3", "FeOt", "Fe2O3t"} and (
            item.get("reported_fe_form") != key[0] or item.get("fe_handling") != "strictly_as_reported_no_conversion"):
        return {"value": None, "measurement_ids": ids, "reason": "unconfirmed_or_different_iron_form"}
    value = _measurement_numeric_value(item)
    reason = None
    if value is None:
        status = item["value_status"] or value_status(item["raw_token"])
        if item["qualifier"] == "below_detection_limit" or status == "below_detection_limit":
            reason = "censored"
        elif not (item["raw_token"] or "").strip():
            reason = "blank"
        else:
            reason = item["qualifier"] or status or "not_numeric"
            if reason == "numeric":
                reason = "invalid_numeric_token"
    return {"value": value, "measurement_ids": ids, "reason": reason}

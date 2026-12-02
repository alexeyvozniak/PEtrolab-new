"""Reproducible import timing; run with PYTHONPATH pointing at the tested checkout."""
import argparse
import csv
import hashlib
import json
import platform
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from petrolab.import_workspace import ImportWorkspaceStore


OXIDES = ("SiO2", "TiO2", "Al2O3", "FeO", "MnO", "MgO", "CaO", "Na2O", "K2O", "Cr2O3", "NiO", "P2O5")


def rows(count, start=0, censored_first=False):
    yield ["Analysis", *[f"{oxide} [wt.%]" for oxide in OXIDES]]
    for index in range(start, start + count):
        values = [f"{(index + col) % 50 + 1}.{col:02}" for col in range(len(OXIDES))]
        if censored_first and index == start:
            values[OXIDES.index("FeO")] = "<DL>"
        yield [f"A{index + 1:07}", *values]


def fixture(directory, count, fmt, sheet_counts):
    directory.mkdir(parents=True, exist_ok=True)
    suffix = f"-{len(sheet_counts)}sheets" if len(sheet_counts) > 1 else ""
    source = directory / f"synthetic-{count}{suffix}.{fmt}"
    if not source.exists():
        if fmt == "csv":
            with source.open("w", encoding="utf-8", newline="") as stream:
                csv.writer(stream).writerows(rows(count))
        else:
            book = Workbook(write_only=True)
            start = 0
            for name, sheet_count in sheet_counts.items():
                sheet = book.create_sheet(name)
                for row in rows(sheet_count, start, censored_first=len(sheet_counts) > 1):
                    sheet.append(row)
                start += sheet_count
            book.save(source)
    return source


def expected_source_cells(sheet_counts):
    start = 0
    for sheet_name, count in sheet_counts.items():
        analyses = rows(count, start, censored_first=True)
        headers = next(analyses)
        for row_number, analysis in enumerate(analyses, start=2):
            for column_index, (header, raw) in enumerate(zip(headers[1:], analysis[1:], strict=True), start=1):
                cell = f"{get_column_letter(column_index + 1)}{row_number}"
                yield sheet_name, row_number, column_index, cell, header, raw
        start += count


def timed(operation):
    start = time.perf_counter()
    value = operation()
    return value, round(time.perf_counter() - start, 6)


def benchmark(source, count, sheet_counts):
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory() as folder:
        database = Path(folder) / "project.sqlite"
        store = ImportWorkspaceStore()
        current, create = timed(lambda: store.command("create", {
            "project_database_path": str(database), "sources": [{"staged_path": str(source)}]}))
        session = current["session"]
        readiness = session["readiness"]
        if not readiness["ready_to_commit"]:
            raise RuntimeError(f"Fixture not ready: {readiness}")
        params = {"workspace_id": session["workspace_id"], "source_id": session["active_source_id"],
                  "expected_revision": session["draft_revision"]}
        sheets = session["sources"][0]["sheets"]
        if len(sheet_counts) > 1:
            assert {sheet["physical_sheet_name"] for sheet in sheets if sheet["included"]} == sheet_counts.keys()
            assert readiness["planned_analysis_count"] == count
        _, get = timed(lambda: store.command("get", params))
        times = []
        first_analysis = 1
        for sheet in sheets:
            name = sheet["physical_sheet_name"]
            sheet_count = sheet_counts.get(name, count)
            for start_row in (2, max(2, sheet_count // 2), max(2, sheet_count - 25), 2, min(3, sheet_count + 1)):
                window, duration = timed(lambda: store.command("preview_window", {
                    **params, "sheet_name": name, "start_row": start_row, "row_count": 30}))
                first = window["rows"][0]
                assert first["row_number"] == start_row
                assert first["values"][0] == f"A{first_analysis + start_row - 2:07}"
                times.append(duration)
            first_analysis += sheet_count
        payload_bytes = len(json.dumps(current, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        try:
            from petrolab.ndjson_service import compact_workspace_review
        except ImportError:
            compact_payload_bytes = payload_bytes
        else:
            packed, pack_s = timed(lambda: compact_workspace_review(current))
            compact_payload_bytes = len(json.dumps(packed, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            del packed
        reference = {"source_id": session["active_source_id"], "plan_fingerprint": session["plans"][0]["plan_fingerprint"]}
        activation_times, activation_sizes = [], []
        block_ids = ([sheet["blocks"][0]["block_id"] for sheet in sheets] if len(sheet_counts) > 1
                     else [session["active_block_id"]])
        for block_id in block_ids:
            activated, duration = timed(lambda: store.command("apply_decision", {**params,
                "decision": {"kind": "activate", "block_id": block_id}, "known_active_plan": reference}))
            activation_times.append(duration)
            activation_sizes.append(len(json.dumps(activated, ensure_ascii=False, separators=(",", ":")).encode("utf-8")))
            if "plan_reference" in activated["active"]:
                assert activated["active"]["plan_reference"] == reference
                assert "plan" not in activated["active"]
            else:
                assert activated["active"]["plan"] == current["active"]["plan"]
            assert activated["session"]["readiness"] == readiness
            assert activated["session"]["active_block_id"] == block_id
            params["expected_revision"] = activated["session"]["draft_revision"]
        del current, activated
        saved, commit = timed(lambda: store.command("commit", params))
        assert saved["analysis_count"] == count, saved["analysis_count"]
        assert saved["measurement_count"] == count * len(OXIDES), saved["measurement_count"]
        assert hashlib.sha256(source.read_bytes()).hexdigest() == before
        connection = sqlite3.connect(database)
        try:
            assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert connection.execute("PRAGMA foreign_key_check").fetchone() is None
            if len(sheet_counts) > 1:
                assert dict(connection.execute("SELECT sheet_name, COUNT(*) FROM analysis GROUP BY sheet_name")) == sheet_counts
                cells = connection.execute("""SELECT a.sheet_name, p.source_row_number, p.source_column_index, p.source_cell,
                          p.source_header, p.raw_token
                    FROM source_cell_provenance p JOIN analysis a USING (analysis_id)
                    ORDER BY a.sheet_name, p.source_row_number, p.source_column_index""")
                for actual, expected in zip(cells, expected_source_cells(sheet_counts), strict=True):
                    assert actual == expected, (actual, expected)
                censored = connection.execute("""SELECT a.sheet_name, m.source_row_number, m.canonical_field,
                          m.raw_token, m.value_status, m.reported_fe_form
                    FROM measurement m JOIN analysis a USING (analysis_id)
                    WHERE m.value_status = 'below_detection_limit' ORDER BY a.sheet_name""").fetchall()
                assert censored == [(name, 2, "FeO", "<DL>", "below_detection_limit", "FeO") for name in sorted(sheet_counts)]
            observed = hashlib.sha256()
            for row in connection.execute("""SELECT a.sheet_name, m.source_row_number, m.physical_source_column_index,
                m.canonical_field, m.unit, m.raw_token, m.value_status, m.reported_fe_form, m.fe_handling
                FROM measurement m JOIN analysis a ON a.analysis_id = m.analysis_id
                ORDER BY a.sheet_name, m.source_row_number, m.physical_source_column_index, m.canonical_field"""):
                observed.update(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
            provenance = hashlib.sha256()
            for query in (
                """SELECT a.sheet_name, p.source_row_number, p.source_column_index, p.source_cell,
                          p.source_header, p.raw_token, p.qualifier, p.value_status
                   FROM source_cell_provenance p JOIN analysis a ON a.analysis_id = p.analysis_id
                   ORDER BY a.sheet_name, p.source_row_number, p.source_column_index, p.source_header""",
                """SELECT a.sheet_name, p.row_number, p.source_column_name, p.raw_token,
                          p.normalized_token, p.qualifier, p.value_status
                   FROM source_row_provenance p JOIN analysis a ON a.analysis_id = p.analysis_id
                   ORDER BY a.sheet_name, p.row_number, p.source_column_name""",
                """SELECT a.sheet_name, a.source_row_number, s.sample_association_json,
                          s.reported_mineral_json, s.mineral_assignment_json,
                          s.mineral_verification_json, s.analytical_method_json
                   FROM analysis_import_semantics s JOIN analysis a ON a.analysis_id = s.analysis_id
                   ORDER BY a.sheet_name, a.source_row_number""",
            ):
                for row in connection.execute(query):
                    provenance.update(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
            for table in ("source_row_provenance", "source_cell_provenance"):
                assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == saved["measurement_count"]
        finally:
            connection.close()
        return {"rows": count, "format": source.suffix[1:], "sheets": len(sheet_counts), "source_sha256": before,
                "provenance_sha256": provenance.hexdigest(),
                "measurement_sha256": observed.hexdigest(), "measurements": saved["measurement_count"],
                "create_s": create, "get_s": get, "preview_samples_s": times,
                "preview_median_s": statistics.median(times), "activate_s": statistics.median(activation_times),
                "activate_payload_bytes": max(activation_sizes), "commit_s": commit,
                "review_payload_bytes": payload_bytes, "compact_review_payload_bytes": compact_payload_bytes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--rows", type=int, nargs="+", default=[1000, 10000])
    parser.add_argument("--formats", choices=["csv", "xlsx"], nargs="+", default=["csv", "xlsx"])
    parser.add_argument("--xlsx-sheets", type=int, default=1)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.xlsx_sheets < 1 or min(args.rows) < (args.xlsx_sheets if "xlsx" in args.formats else 1):
        parser.error("each workbook must contain at least one analysis per sheet")
    results = []
    for fmt in args.formats:
        for count in args.rows:
            sheet_total = args.xlsx_sheets if fmt == "xlsx" else 1
            per_sheet, extra = divmod(count, sheet_total)
            sheet_counts = {"Analyses" if sheet_total == 1 else f"Analyses {index + 1:02}": per_sheet + (index < extra)
                            for index in range(sheet_total)}
            result = benchmark(fixture(args.fixtures, count, fmt, sheet_counts), count, sheet_counts)
            results.append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"python": platform.python_version(), "platform": platform.platform(),
                                      "results": results}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()

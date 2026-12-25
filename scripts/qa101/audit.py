import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from itertools import zip_longest

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter


def records_from_original(book):
    for sheet in book.worksheets:
        rows = sheet.values
        headers = next(rows)
        for row_number, (identity, *values) in enumerate(rows, start=2):
            for column_index, (header, raw) in enumerate(zip(headers[1:], values, strict=True), start=1):
                field, unit = header.removesuffix("]").split(" [", maxsplit=1)
                cell = get_column_letter(column_index + 1) + str(row_number)
                status = "below_detection_limit" if raw == "<DL>" else "numeric"
                fe_form = "FeO" if field == "FeO" else None
                yield (sheet.title, row_number, column_index, cell, identity, field, unit, raw, status, fe_form, header)


evidence = Path(sys.argv[1]).resolve()
source = evidence / "synthetic-10000-4sheets.xlsx"
fixture = Path("build/import-multisheet/fixtures/synthetic-10000-4sheets.xlsx")
source_bytes = source.read_bytes()
assert source_bytes == fixture.read_bytes()
book = load_workbook(fixture, read_only=True, data_only=True)
query = """
SELECT a.sheet_name, a.source_row_number, m.physical_source_column_index, m.source_cell,
       json_extract(a.identity_json, '$[0]'), m.canonical_field, m.unit, m.raw_token,
       m.value_status, m.reported_fe_form, m.source_column_name
FROM measurement AS m
JOIN analysis AS a ON a.analysis_id = m.analysis_id
ORDER BY a.sheet_name, a.source_row_number, m.physical_source_column_index
"""
digest = hashlib.sha256()
below_detection = 0
with sqlite3.connect((evidence / "AT-02.sqlite").as_uri() + "?mode=ro", uri=True) as db:
    for count, (source_record, stored_record) in enumerate(
        zip_longest(records_from_original(book), db.execute(query)), start=1
    ):
        assert source_record == stored_record, (count, source_record, stored_record)
        below_detection += source_record[8] == "below_detection_limit"
        digest.update((json.dumps(source_record, ensure_ascii=False, separators=(",", ":")) + "\n").encode())
    assert count == 120_000
    assert below_detection == 4
    (analyses,) = db.execute("SELECT COUNT(*) FROM analysis").fetchone()
    assert analyses == 10_000
    assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
book.close()
result = {"analyses": analyses, "cells_matched_to_original": count, "below_detection": below_detection,
          "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
          "provenance_projection_sha256": digest.hexdigest(), "integrity": "ok"}
(evidence / "independent-workbook-audit.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
print(json.dumps(result))

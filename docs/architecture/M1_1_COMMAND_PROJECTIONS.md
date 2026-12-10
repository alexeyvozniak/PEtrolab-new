# M1.1: projections and failures

All M1.1 commands are read-only. `source_fingerprint` is SHA-256 of the exact input bytes. A response is either `result` or `error`; a UI must never parse exception text.

| Command | Result projection | Blocking errors | Warnings that permit preview |
|---|---|---|---|
| `import.inspect_source` | sheets, used ranges, headers, candidate blocks, source fingerprint | unreadable file; encrypted workbook; unsupported encoding | hidden rows, merged headers, formula cells without cached values |
| `import.recipe.validate` | normalized mapping, recognized units, Fe decision, duplicate policy, compatibility report | fingerprint mismatch; unknown unit for a mapped Measurement; unresolved Fe semantics; recipe schema mismatch | decimal comma normalized; `<DL>` token detected; missing token detected; duplicate candidates |
| `import.plan.create` | immutable planned Analysis/Measurement counts, source-row provenance, warnings, exact duplicate candidates | any blocking validation error; ambiguous column mapped twice; invalid sample/point assignment | excluded blank rows; values below detection limit retained with qualifier; rows awaiting user assignment |
| `import.recipe.bulk_scopes` | service-issued groups of unresolved measurement fields with an identical physical-field signature | invalid recipe or source fingerprint | no source or project write |
| `import.recipe.apply_bulk_unit` | revised immutable recipe after one explicit unit decision for one scope | `STALE_BULK_SCOPE`; unknown unit; recipe/source mismatch | no project write; scope is recomputed before application |
| `import.recipe.bulk_ignore_scopes` | service-issued exact set of all currently unresolved unrecognized fields; measurement candidates are excluded | invalid recipe or source fingerprint | no source or project write |
| `import.recipe.apply_bulk_ignore` | revised immutable recipe after one explicit exclude decision for one exact repeated group | `STALE_BULK_SCOPE`; recipe/source mismatch | no project write; source values remain in the immutable source file |

Stable error codes: `SOURCE_UNREADABLE`, `SOURCE_FINGERPRINT_MISMATCH`, `WORKBOOK_ENCRYPTED`, `UNSUPPORTED_ENCODING`, `UNKNOWN_UNIT`, `IRON_SEMANTICS_REQUIRED`, `RECIPE_SCHEMA_INCOMPATIBLE`, `DUPLICATE_MAPPING`, `INVALID_ASSIGNMENT`, `IMPORT_PLAN_EMPTY`, `MAPPING_REVIEW_REQUIRED`, `STALE_BULK_SCOPE`.

Non-blocking XLSX inspection warnings are `HIDDEN_ROWS`, `MERGED_HEADERS`, and `FORMULA_WITHOUT_CACHED_VALUE`. Each names the affected sheet and exact rows, ranges or cell addresses so the UI can route the user to the decision without guessing.

## Transport envelope

The Tauri shell sends exactly one UTF-8 JSON object per stdin line to the Python child. Every normal command has `protocol_version: "1.0"`, a UUID `request_id`, `command`, and an object `payload`. The response repeats `protocol_version` and `request_id`, then contains exactly one of `result` or `error`. It has no traceback. Transport errors are `INVALID_REQUEST`, `UNKNOWN_COMMAND`, `PROTOCOL_VERSION_UNSUPPORTED`, and `INTERNAL_ERROR`.

`shutdown` is the one supervisor command outside the import command table. A valid request receives `{ "result": { "status": "shutting_down" } }`, after which the child stops reading. It is not a scientific command and creates no project data.

M1.2/1.3 add `import.plan.apply`, `import.batch.rollback`, `import.recipe.save_revision` and `source.check_linked`. The apply command receives the current source and recipe rather than a mutable cached plan; it rebuilds the plan and checks the source fingerprint immediately before one SQLite transaction. A source change therefore blocks writing rather than applying an old preview. A saved revision always receives a new immutable ID and may name only a predecessor from the same Source.

`import.recipe.open_revision` takes `project_database_path`, `recipe_revision_id` and a candidate `source_path`. It reads the saved revision and returns the verified semantic fingerprint, a report with `report_version`, source and target schema versions, changes and dropped fields, and a compatibility status. `compatible` returns the complete recipe. `review_required` returns the complete recipe and the issue to resolve before applying it. `incompatible` returns a structured issue and a null recipe. A missing revision returns `RECIPE_REVISION_NOT_FOUND`. Opening does not update the saved revision or source.

Runtime recipes with schema 1 open as schema 2 with mapping and decisions intact. Legacy duplicate decisions require explicit review for the exact candidate groups when duplicates are present. Unsupported versions return `RECIPE_VERSION_UNSUPPORTED`. A different candidate file requires the original bytes for comparison, matching format, physical worksheet structure and header data, and no populated source-bound decisions. A layout mismatch identifies the affected sheets. Source-bound decisions are reported in `issue.details.blocked_fields`. This migration drops no fields. The candidate source SHA-256 protects subsequent validation and apply.

The plan includes neither SQLite writes nor generated UUIDs persisted in the project. Its preview IDs are deterministic hashes of `source_fingerprint + sheet + row + mapped block`; `import.plan.apply` later assigns project UUIDs in one transaction.

`Import Recipe.ownership_mode` is an explicit domain choice: `linked_external` or `managed_copy`. SQLite serializes the first as `linked_reference`; this is an adapter enum, not a third ownership option. M1 accepts XLS, XLSX, CSV and TSV. Legacy `.xls` is parsed as BIFF through the dedicated reader and is never silently interpreted as an XLSX file.

`semantic_fingerprint` is SHA-256 of canonical JSON containing only `source_format`, `ownership_mode`, `sections` and `global_decisions`. It excludes recipe IDs, names, timestamps, migration report and source bytes. `source_file_sha256` separately protects the exact source revision. A stale or manually changed semantic fingerprint blocks validation and application.

`generation.list` returns the project dictionary. `generation.assign` receives explicit `analysis_ids`, `actor` and one of `generation_id` or `new_name`. The result is a domain journal entry with exact changed Analysis IDs, revisions and the prior assignments. `generation.undo` takes `operation_id` and `actor` and records its inverse as `restore_generation`. If an affected analysis has a subsequent assignment, the entire inverse returns `GENERATION_UNDO_CONFLICT`. Analysis projections include the assigned project generation independently of imported metadata.

`operation_journal.list` returns operation summaries in reverse insertion order, with optional `category`, `limit` from 1 to 100, and `before_id` from the prior page's `next_before_id`. The summary includes the operation ID, author, time, category, state, reversibility and scope count. `operation_journal.open` takes `operation_id` and returns the original entry with exact scope and inverse parameters. A missing operation or page cursor returns `OPERATION_NOT_FOUND`.

`operation_journal.undo` takes `operation_id` and `actor` and uses the same transaction and conflict checks as the individual Generation and analytical point commands. Plot visibility additionally takes the current `session_id` and `hidden_analysis_ids`. It returns the journal entry describing the inverse visibility change for the current view. History persists across restarts and visibility undo remains scoped to its original viewing session.

`workspace.template.list` returns the saved template IDs and names in name order. For a measurement table column shared with a plot or calculation, template creation uses the context already established by that plot or calculation. Table-only fields still require an unambiguous context. Application reports expected and observed units when the new dataset lacks a compatible measurement. The compatibility report also identifies omitted source filters.

`analysis.query.ids` takes the same search predicates as `analysis.query` and returns all matching active Analysis IDs in the page query order. The service computes the whole set in one read transaction. The search surface uses it for an explicit whole-result action. The visible-page action uses the rendered page IDs. Both update local marks. The selected plot input, global selection and visibility change only through their explicit actions.

`analysis.query` uses the raw bibliography fields stored with each Analysis for text and source matching. It returns `publication_metadata` with the canonical field, raw value, source cell and an optional HTTP(S) link. The exact `source_id` still identifies the imported file. A row's citation stays attached to that analysis when a file contains data from several articles.

Both search commands accept an optional `composition` criterion, such as `F > 2 мас.%`. Python resolves the analyte and explicit unit and accepts `<`, `<=`, `=`, `>=`, `>`, `≤` and `≥`, including decimal commas. An analysis matches if at least one original numeric measurement of that field and unit satisfies the comparison. Censored values and missing measurements are excluded. The unit must still be written after the threshold. For an analyte with an intrinsic unit, the explicit unit must match (for example, `87Sr/86Sr > 0.7 ratio`). The query performs no unit conversion or correction and returns `SEARCH_COMPOSITION_INVALID` for invalid syntax.

With an active composition criterion, each paged result includes `composition_matches` with the exact Measurement IDs, fields, raw tokens, original units and source cells that met the criterion. Search and its evidence use one database snapshot. The table shows the values and the focused row shows their source cells.

`analysis.query.interpret` converts a phrase of at most 300 characters into editable search parameters and does not access the project. It accepts ordinary text, labeled terms, analytical method abbreviations, a comparison with an explicit unit, and the pattern `mineral из статьи author year`. Terms are separated by a comma followed by whitespace or by a semicolon. Mineral and author spellings are kept as entered. A year filter compares the exact four digits with the analysis's reported publication year. Empty or duplicate criteria are rejected.

An explicit `analysis_ids` array makes `analysis.query` return only active records from that scope in input order. Pagination and the result count apply after unavailable records are skipped. An empty array returns no rows. The plotting dock uses this read-only scope. Plot and source visibility do not filter the dock.

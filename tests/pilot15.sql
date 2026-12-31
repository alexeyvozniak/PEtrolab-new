ALTER TABLE import_batch ADD COLUMN workspace_commit_id TEXT REFERENCES import_workspace_commit(workspace_commit_id);
CREATE TABLE "mineral_assignment_decision" (
    decision_id TEXT PRIMARY KEY,
    analysis_id TEXT NOT NULL REFERENCES analysis(analysis_id),
    decision_kind TEXT NOT NULL CHECK (decision_kind IN ('accept_suggestion', 'keep_reported', 'clear', 'manual_assignment')),
    target TEXT,
    input_fingerprint_sha256 TEXT NOT NULL,
    ruleset_version TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((decision_kind = 'clear' AND target IS NULL) OR (decision_kind != 'clear' AND target IS NOT NULL))
);
CREATE INDEX idx_mineral_assignment_decision_analysis
    ON mineral_assignment_decision(analysis_id, created_at);
CREATE TABLE formula_project (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    project_id TEXT NOT NULL UNIQUE
);
CREATE TABLE formula_run (
    run_id TEXT PRIMARY KEY,
    input_fingerprint TEXT NOT NULL UNIQUE,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE formula_derived_value (
    derived_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES formula_run(run_id),
    analysis_id TEXT NOT NULL REFERENCES analysis(analysis_id),
    payload_json TEXT NOT NULL
);
CREATE INDEX idx_formula_value_analysis ON formula_derived_value(analysis_id, run_id);
CREATE INDEX idx_formula_value_run ON formula_derived_value(run_id);
CREATE TABLE operation_journal_entry (
    operation_id TEXT PRIMARY KEY,
    action_kind TEXT NOT NULL,
    actor TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_ids_json TEXT NOT NULL,
    parameters_json TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('applied', 'undone')),
    inverse_action_kind TEXT,
    inverse_payload_json TEXT,
    undone_by_operation_id TEXT REFERENCES operation_journal_entry(operation_id),
    created_at TEXT NOT NULL
);
CREATE TABLE analytical_point_retraction (
    analytical_point_id TEXT PRIMARY KEY REFERENCES analytical_point(analytical_point_id),
    operation_id TEXT NOT NULL UNIQUE REFERENCES operation_journal_entry(operation_id),
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_operation_journal_entity ON operation_journal_entry(entity_type, created_at);
CREATE INDEX idx_operation_journal_action ON operation_journal_entry(action_kind, created_at);
CREATE TABLE import_workspace_commit (
    workspace_commit_id TEXT PRIMARY KEY,
    source_count INTEGER NOT NULL CHECK (source_count > 0),
    draft_revision INTEGER NOT NULL CHECK (draft_revision >= 0),
    status TEXT NOT NULL CHECK (status IN ('planned', 'applied', 'rolled_back', 'rejected')),
    created_at TEXT NOT NULL,
    applied_at TEXT,
    CHECK ((status = 'applied' AND applied_at IS NOT NULL) OR (status != 'applied' AND applied_at IS NULL))
);
CREATE INDEX idx_import_batch_workspace_commit ON import_batch(workspace_commit_id);
CREATE TABLE import_workspace_draft (
    workspace_id TEXT PRIMARY KEY,
    schema_version INTEGER NOT NULL,
    draft_revision INTEGER NOT NULL CHECK (draft_revision >= 0),
    draft_json TEXT NOT NULL,
    source_fingerprints_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_import_workspace_draft_updated ON import_workspace_draft(updated_at DESC);

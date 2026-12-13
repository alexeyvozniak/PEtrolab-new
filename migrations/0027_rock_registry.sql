-- Additive, empty on upgrade. Rock metadata and analytical measurements are NOT reinterpreted.
CREATE TABLE rock_type (
    rock_type_id TEXT PRIMARY KEY NOT NULL,
    scheme_id TEXT NOT NULL,
    UNIQUE (rock_type_id, scheme_id)
);
CREATE TABLE rock_type_revision (
    rock_type_id TEXT NOT NULL REFERENCES rock_type,
    revision INTEGER NOT NULL CHECK (revision > 0),
    scheme_id TEXT NOT NULL,
    scheme_version TEXT NOT NULL,
    name_ru TEXT NOT NULL,
    name_en TEXT,
    parent_id TEXT,
    source TEXT,
    synonyms_json TEXT NOT NULL,
    archived INTEGER NOT NULL CHECK (archived IN (0,1)),
    author TEXT NOT NULL,
    basis TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (rock_type_id, revision),
    FOREIGN KEY (rock_type_id, scheme_id) REFERENCES rock_type(rock_type_id, scheme_id),
    FOREIGN KEY (parent_id, scheme_id) REFERENCES rock_type(rock_type_id, scheme_id),
    CHECK (parent_id IS NULL OR parent_id <> rock_type_id)
);
CREATE VIEW rock_type_current AS SELECT t.* FROM rock_type_revision t
WHERE NOT EXISTS (SELECT 1 FROM rock_type_revision n WHERE n.rock_type_id=t.rock_type_id AND n.revision>t.revision);

CREATE TABLE rock_assignment_revision (
    sample_id TEXT NOT NULL REFERENCES sample,
    purpose TEXT NOT NULL CHECK (purpose IN ('observed','protolith')),
    scheme_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    scheme_version TEXT NOT NULL,
    rock_type_id TEXT,
    type_revision INTEGER,
    status TEXT NOT NULL CHECK (status IN ('accepted','hypothesis','retracted')),
    confidence TEXT NOT NULL,
    author TEXT NOT NULL,
    basis TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    replaces_revision INTEGER CHECK (replaces_revision IS NULL OR replaces_revision < revision),
    created_at TEXT NOT NULL,
    PRIMARY KEY(sample_id, purpose, scheme_id, revision),
    UNIQUE(sample_id, purpose, scheme_id, replaces_revision),
    FOREIGN KEY (rock_type_id,scheme_id) REFERENCES rock_type(rock_type_id,scheme_id),
    FOREIGN KEY (rock_type_id,type_revision) REFERENCES rock_type_revision(rock_type_id,revision),
    FOREIGN KEY(sample_id,purpose,scheme_id,replaces_revision)
        REFERENCES rock_assignment_revision(sample_id,purpose,scheme_id,revision),
    CHECK ((rock_type_id IS NULL) = (type_revision IS NULL)),
    CHECK (status <> 'retracted' OR (rock_type_id IS NULL AND replaces_revision IS NOT NULL))
);
CREATE VIEW rock_assignment_current AS SELECT a.* FROM rock_assignment_revision a
WHERE a.status <> 'retracted' AND NOT EXISTS (
    SELECT 1 FROM rock_assignment_revision n WHERE n.sample_id=a.sample_id AND n.purpose=a.purpose
    AND n.scheme_id=a.scheme_id AND n.replaces_revision=a.revision
);
-- Enforce accepted uniqueness even for direct SQL and concurrent writers; an acceptance
-- supersedes the active acceptance in this exact slot, never a competing hypothesis.
CREATE TRIGGER rock_accept_guard BEFORE INSERT ON rock_assignment_revision
WHEN NEW.status='accepted' AND EXISTS (
    SELECT 1 FROM rock_assignment_current c WHERE c.sample_id=NEW.sample_id AND c.purpose=NEW.purpose
    AND c.scheme_id=NEW.scheme_id AND c.status='accepted' AND c.revision IS NOT NEW.replaces_revision
) BEGIN SELECT RAISE(ABORT,'Active accepted rock assignment exists'); END;
CREATE INDEX rock_assignment_by_type ON rock_assignment_revision(rock_type_id,status);

CREATE TABLE analysis_domain_revision (
    analysis_id TEXT NOT NULL REFERENCES analysis,
    revision INTEGER NOT NULL CHECK (revision > 0),
    domain TEXT NOT NULL CHECK (domain IN ('unknown','whole-rock','mineral','other')),
    author TEXT NOT NULL,
    basis TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(analysis_id,revision)
);
CREATE VIEW analysis_domain_current AS SELECT d.* FROM analysis_domain_revision d
WHERE NOT EXISTS (SELECT 1 FROM analysis_domain_revision n WHERE n.analysis_id=d.analysis_id AND n.revision>d.revision);

-- Only an explicit, extant Sample link may group an analysis. Never use a label,
-- method, mineral identity, source file name, or concentration as a substitute.
CREATE VIEW rock_active_analysis AS
SELECT a.analysis_id, a.import_batch_id, a.source_id, a.sheet_name, a.block_id, a.source_row_number,
       s.sample_id, json_extract(e.sample_association_json,'$.status') AS association_status,
       e.sample_association_json, e.analytical_method_json, COALESCE(d.domain,'unknown') AS domain,
       COALESCE(d.revision,0) AS domain_revision, f.display_name AS source_name
FROM analysis a JOIN import_batch b USING(import_batch_id) JOIN source_file f ON f.source_id=a.source_id
LEFT JOIN import_batch_retraction r ON r.import_batch_id=a.import_batch_id
LEFT JOIN analysis_import_semantics e ON e.analysis_id=a.analysis_id
LEFT JOIN sample s ON json_extract(e.sample_association_json,'$.status')='linked'
                  AND s.sample_id=json_extract(e.sample_association_json,'$.sample_id')
LEFT JOIN analysis_domain_current d ON d.analysis_id=a.analysis_id
WHERE b.status='applied' AND r.import_batch_id IS NULL;

CREATE VIEW rock_raw_name AS SELECT a.sample_id, a.analysis_id, a.import_batch_id, a.source_id, a.source_name,
       a.sheet_name, a.block_id, a.sample_association_json, m.analysis_source_metadata_id,
       m.source_header, m.source_cell, m.source_row_number, m.source_column_index, m.raw_token
FROM analysis_source_metadata m JOIN rock_active_analysis a ON a.analysis_id=m.analysis_id
AND a.import_batch_id=m.import_batch_id WHERE m.canonical_field='Rock';

CREATE TRIGGER rock_type_revision_no_update BEFORE UPDATE ON rock_type_revision
BEGIN SELECT RAISE(ABORT,'Rock registry history is append-only'); END;

CREATE TRIGGER rock_type_revision_no_delete BEFORE DELETE ON rock_type_revision
BEGIN SELECT RAISE(ABORT,'Rock registry history is append-only'); END;

CREATE TRIGGER rock_assignment_revision_no_update BEFORE UPDATE ON rock_assignment_revision
BEGIN SELECT RAISE(ABORT,'Rock registry history is append-only'); END;

CREATE TRIGGER rock_assignment_revision_no_delete BEFORE DELETE ON rock_assignment_revision
BEGIN SELECT RAISE(ABORT,'Rock registry history is append-only'); END;

CREATE TRIGGER analysis_domain_revision_no_update BEFORE UPDATE ON analysis_domain_revision
BEGIN SELECT RAISE(ABORT,'Rock registry history is append-only'); END;

CREATE TRIGGER analysis_domain_revision_no_delete BEFORE DELETE ON analysis_domain_revision
BEGIN SELECT RAISE(ABORT,'Rock registry history is append-only'); END;

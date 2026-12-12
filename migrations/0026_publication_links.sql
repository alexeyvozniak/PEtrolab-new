CREATE TABLE publication_source (
    source_id TEXT PRIMARY KEY,
    doi TEXT UNIQUE,
    description_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE analysis_publication (
    analysis_id TEXT NOT NULL REFERENCES analysis(analysis_id),
    source_id TEXT NOT NULL REFERENCES publication_source(source_id),
    linked INTEGER NOT NULL CHECK (linked IN (0,1)),
    revision INTEGER NOT NULL CHECK (revision > 0),
    operation_id TEXT NOT NULL REFERENCES operation_journal(id),
    PRIMARY KEY (analysis_id, source_id)
);
CREATE INDEX publication_members ON analysis_publication(source_id, linked, analysis_id);

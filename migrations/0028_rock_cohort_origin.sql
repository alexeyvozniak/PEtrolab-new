-- A frozen origin for an existing, ordinary work group and binary plot.
CREATE TABLE rock_cohort_origin (
    work_group_id TEXT PRIMARY KEY REFERENCES work_group(id),
    plot_specification_id TEXT NOT NULL UNIQUE REFERENCES plot_specification(id),
    review_sha256 TEXT NOT NULL CHECK(length(review_sha256)=64),
    receipt_json TEXT NOT NULL CHECK(json_valid(receipt_json))
);
CREATE TRIGGER rock_cohort_no_update BEFORE UPDATE ON rock_cohort_origin
BEGIN SELECT RAISE(ABORT,'Rock cohort origin is immutable'); END;
CREATE TRIGGER rock_cohort_no_delete BEFORE DELETE ON rock_cohort_origin
BEGIN SELECT RAISE(ABORT,'Rock cohort origin is immutable'); END;

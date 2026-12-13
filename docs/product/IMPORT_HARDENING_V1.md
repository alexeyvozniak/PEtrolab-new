# Import hardening acceptance — 2026-09-05

Implementation of Scientific Rules and AT-02/03; no concentration substitution,
Fe conversion, mineral assignment or new Sample identity rule is introduced.

An empty identity after mapping blocks planning readiness and apply. Existing
source-row recipe identity remains a provenance label, not an invented Sample.
Both row- and column-oriented records are checked after mapping and exclusions.
A row or column containing only whitespace is not an Analysis. Whitespace atoms
are ignored for record presence, not stripped from the raw tokens of real records.

For transposed tables, an axis label repeated above an identical column of
field labels is structural. Compare physical positions, including unit suffixes.
If the same axis label heads at least two paired chemical field names and any
label differs or is absent, block commit with `TRANSPOSED_FIELDS_DIFFER` at the
first conflicting cell. Review the ranges separately before applying the plan.
When narrowing a range, check the field column preceding the chosen analysis
even outside the range. Other rows of the block may identify a repeated field
column, but only selected rows contribute measurements and conflicts.
A shared axis label alone does not remove a numeric analysis.
The same paired-field check applies to two blank corner cells. When manually
switching from rows to columns, discard the row-only source identity policy
and use the selected analysis axis.

`value_status` records notation: `numeric`, `missing`, `below_detection_limit`,
`not_determined` (literal n.d./nd, not an assertion of below detection), or
`non_numeric`. Raw tokens are retained. `<0.01` keeps its numeric limit;
`<DL`/bdl have no invented limit. No numeric concentration is imputed.
Numeric limits also accept scientific notation and decimal commas (for example
`<1e-3` and `<0,02`). A numeric limit outside the representable floating-point
range, including nonzero values that underflow to zero, stays below detection
with its original token and no invented numerical limit.
Mineral suggestions reject a nonzero measurement that underflows to floating
point zero. Input gate `import-wt-percent-complete-core-2` records this change;
acceptances created under the earlier gate are stale and require review.

Fe is strictly as reported, with no conversion. `reported_fe_form` is based on
the physical header, not a renamed canonical field. Ambiguous Fe remains
`unresolved`, accompanied by a visible nonblocking FE_STRICTLY_REPORTED warning.
The legacy recipe `preserve_reported_form_for_review` never establishes valence.

Migration 0009 only adds nullable status/Fe columns. Old imports remain unchanged
and NULL means no classification by the new parser. Existing databases receive
a SQLite backup before pending migrations. Plan JSON retains these same statuses.

Regression gates: identity Ignore/fix/apply, blank identity cells, transposed
identity, all requested tokens through plan/SQLite/provenance, Fe source forms,
unchanged source hashes, existing single-source import tests, visible UI blocker.

### Multi-table structural evidence

A single standalone unit label aligned with the first header cell or an explicit
`All results in …` declaration immediately before the header (apart from
blank lines) may supply a common unit. A citation mentioning multiple units,
the previous table's header and grouped method captions may not supply one.
Method bands do not replace analyte names. Censored measurements are data,
not generic header labels. See `tests/test_excel_structural_units.py`.

Adjacent unit rows and labelled transposed unit columns apply only at the
corresponding physical field. A bare percent sign does not establish a mass
basis. Conflicting header and adjacent-cell labels require a review. A saved
recipe cannot be rebound automatically when the unit band changes. In a
transposed block, analyte labels repeated at the right edge are not identities.

For simultaneous spectrum panels, separate declarations must match each
panel's start. The legacy three-panel fixture now maps mass and atomic
percent independently rather than imposing atomic percent on the entire
sheet. Its 807 `compound%` measurements no longer receive a guessed unit.
They remain in review (first-pass measurements 2487 → 1680, unresolved
fields 142 → 231, unit scopes 7 → 14, same 146 proposed analyses).

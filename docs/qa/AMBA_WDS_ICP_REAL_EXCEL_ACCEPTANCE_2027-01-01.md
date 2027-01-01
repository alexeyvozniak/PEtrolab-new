# Actual Amba Dongar WDS and ICP-MS Workbook Acceptance

Public staged source in Amba Dongar reference package,
3479-2_DataTables.xlsx, exact SHA256
16fd7cc2e486e694e4b5223450d910850f03c77788b25d5face703b1592e5335.
Original public workbook is not distributed in this patch. Baseline
3ecff11b90f9f0fc3662aea775f25e8946026f7d already includes the separate
merged Sample / physical source-column acceptance correction.

## Reproduced defects

The baseline actual workspace suggested only 5 planned records, 0
measurements, 3 blocks; Table 3/4 chose row 4 mineral phase labels as
headers. B-axis ICP-MS isotope mass/channel labels (e.g. 88Sr) were
mistaken for a second incompatible field axis, producing two
TRANSPOSED_FIELDS_DIFFER errors. Table 5 was altogether absent even
though it contains four separate WDS numeric point-header blocks.

The workbook actually has adjacent A2=Elements, B2=Isotopes as source
channel metadata (not isotope ratios and not analyses), Table 3 has
8 data-bearing physical analysis columns D,F:G:H:I:J:K:L (E blank),
31 elemental field rows within A8:A53, plus derived totals/category
captions. Table 4 has F13 in merged G2:H2 and data in physical H rather
than G; that geometry is not silently reconciled. A blank physical H
header must remain unresolved until the researcher explicitly reviews
the correspondence.

## Bounded correction

Require explicit adjacent Elements / Isotopes captions, at least
three matching elemental names and mass-number isotope labels with
quantified concentration values; identify the physical concentration
extent, not the isotope-channel column. Preserve data at their actual
physical cells. Trailing merged-covered blank header columns with
quantified element data remain visible and unresolved. No automatic
fill or shift of values, sample names, isotope composition, or unit.

For vertical WDS block header rows with exact preceding Oxides %
caption and blank field-name corner, require unique positive integer
point labels, at least two oxide fields and three bound chemical
rows. Ignore a trailing dash placeholder. Stop before totals or a
different caption rather than treating summaries as measured
concentrations. Percent alone is not evidence that the basis is wt.%,
so field units still require explicit review. Point captions are the
actual source tokens, not inferred point IDs; duplicate names across
WDS blocks continue to require explicit keep-all review. No automatic
phase assignment.

## Actual post-correction acceptance

- Automatic Table3 row 2, field rows 8–53, data columns D:L, 8
  physical records, zero auto-assigned measurement units.
- Table4 row 2 now correct. Physical H has values but no literal
  identifier; ANALYSIS_IDENTITY_REQUIRED remains. No source raw
  cell moves; no invented grouping. This is intentionally not an
  accepted Table4 import.
- WDS Table5 4 blocks (header, row start–end, physical columns):
  4 / 5–15 / B:K; 20 / 21–23 / B:K;
  28 / 29–31 / B:K; 36 / 37–39 / B:J.
  39 original numbered-point records previewed; last dash column,
  totals and separate phase captions not imported. Zero measured
  cells automatically assigned. WDS basis requires user review.
- Actual NDJSON: explicitly disable other six blocks, confirm the
  31 Table3 elemental fields, ppm/ICP-MS from the published caption,
  ignore non-element totals, headings and blank rows. Commit:
  8 analyses, 248 independently verified raw concentration cells
  against openpyxl, exact source addresses and units; sample identity
  tokens F1–F8 retained, no automatic sample entity links.
  Identical records after restart and exact original SHA unchanged.
- Complete public holdout plans before/after identical: C2C mixed
  whole-rock wt.%/ppm c2c-es2.xlsx plan SHA
  cf1f093581a75fdaef94716334735e9739d62b7f87cb356b572b72e5150c0ced,
  still needs user review; Tazheran merged Sample workbook plan SHA
  4c370ad3d21797da3681be669fea2c82b079df400fc3414ca13ee0725408004b.
- Reproduce:
  `python scripts/qa_real_amba_wds_icp_workbook.py . /path/to/3479-2_DataTables.xlsx`
  (verify exact original SHA, 248 cells, WDS preview, Table4 block).

Three new synthetic regressions independently cover incorrect isotope
pairing, no oxide/duplicate ID/non-oxide caption, trailing merged blank
channel requiring identity review, repeated numeric analysis IDs,
explicit unit and duplicate review then real NDJSON import/commit/
restart. Full backend suite 518 tests, 8 skipped, contracts valid.
No native Windows MSI result and no source/production updates.

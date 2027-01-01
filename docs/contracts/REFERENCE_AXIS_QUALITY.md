# Exact opt-in raw reference-axis diagnostics

The existing method filter and reference facets remain unchanged. Actual
v7→v8 library audit (48 active releases/8861 records; 49 installed after
revision upgrade) found that ordinary raw diagrams named the number excluded,
but not why. The opt-in diagnostic explains the exact selected raw comparison
without inventing data, conversions, methods, or eligibility.

## RPC
`reference.axis_quality` payload:
`{datasets:[{dataset_id,version}],filters:{domain,observation_kind,...},kind:"binary"|"ternary",axes:[{field,unit},...]}`.
Requires ordinary exact measured fields and units (no calculated axes). One
version per dataset ID; exact data duplicates rejected by existing guards;
nonidentical cross-source overlap remains warning. Pinned packs are verified
and read-only. Uses actual `ReferenceLibrary._matched` and cross-checks its
numeric eligibility with authoritative SQL `_counts_verified`. For ternary,
`_ternary_coordinates` excludes negatives and zero component sum exactly as
raw project overlay. No assumed project/literature method equivalence; this
is a reference-only diagnostic, not new project coordinates or selection.

- `total`, `eligible_axes_total` (numeric before ternary geometry),
  `plottable_total`, `excluded_count`: exact and conserved.
- `axis_status_counts` by requested field/unit: exact number of selected
  records in each status. Missing exact axes distinguished from presence of
  same field in another reported unit or another reported Fe field. These
  are explanations, **no conversion/inference**.
- `primary_exclusion_counts`: one reason per excluded record, first
  nonnumeric axis in requested order; geometry only after all axes numeric.
  Sum equals excluded_count. `exclusion_reason_counts`: all reasons as
  flags, can overlap (explicitly labeled).
- Per pinned dataset: exact selected/eligible/excluded, row method
  counts, eligible source measurement `method` + `measurement_set`
  context counts. Row-level `method` filter is not a claim that every
  component in a row shares that context. No context grouping as independent
  physical samples. Context breakdown unavailable (null and warning) above
  bounded 256 keys; total remains exact.
- Up to 3 labeled source-record IDs and locators per primary exclusion reason
  per dataset, only previously authorized reference rows, never a full
  exhaustive list claimed. The diagnostic is local and not part of graphical
  export or saved plot snapshots.
- Explicit caps: 100,000 selected records / 512 MiB cumulative scanned
  source-record JSON / common 24 MiB response. Fails and asks to narrow
  rather than partially sample or estimate.

UI: button **Почему справочные записи не построены?** in supported raw
binary/ternary reference panel, including raw point limit state; click to
run, no automatic diagnostic on every facet change. Shows exact results,
context distinction and optional axis/source examples. A changed selection,
version, field/unit, filter or project projection discards prior diagnostic.
Existing density mode has its own separate quality summary. No method/
composition conversions and no modifications to project selections or data.

Actual v8 example (verified):
Mallnock scheelite source WDS/EPMA record label EPMA, CaO–MnO wt.%: 167
selected, 46 eligible same EPMA context. CaO numeric 167; MnO numeric 46,
below detection limit 29, not applicable per source flag 92. LA-ICP-MS
Y–Nb ppm: 153 selected and 153 eligible, separate LA context. Calera revised
measured Cr–Al: 2417 selected, 2399 eligible, 18 not measured for requested
axes; existing exact density still works. Raw overlays did not silently
mix WDS/EPMA and LA source records before or after this diagnostic.

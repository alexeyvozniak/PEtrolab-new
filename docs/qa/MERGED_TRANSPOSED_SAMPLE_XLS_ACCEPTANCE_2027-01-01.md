# Actual XLS acceptance: merged transposed Sample headings

Baseline isolated integration commit 9f2138b00c54bea98fe8e0ce80f527eec7863dd1.
Public actual source: Sklyarov et al. (2021), doi:10.3390/min11060654,
Supplementary tables.xls, SHA256
0854193b61e4e2705907f946bbb76e60f24fadb903f2ba744d1b6fadb3b1b9a6.
No workbook is copied into this patch. Retrieve the exact authorized
raw file from the public Tazheran reference package.

Sheet S9 Mll, header row 6 B="Sample number", four literal sample captions
at C6,H6,K6,M6; ten merged-covered but physically blank header cells.
Actual chemistry analyses C:P (14 columns); B7:B13 are reported oxide
fields and title B/C vicinity states mineral chemistry wt%; row 14 is
Total and rows 16+ are structural calculations, not measured oxide
concentrations. Do not copy the neighboring merged sample caption or
read derived cations as oxide measurements.

## Baseline real NDJSON replay

Automatic suggestion S9 C:M only 11 analysis columns, no assigned
measurements because units require review. Entire 9-sheet mixed workbook:
268 planned rows, 0 assigned measurement cells, not ready. Explicitly
disable other 8 sheets, set S9 C:P and physical field rows 7–13, then
assign the seven oxide names B7:B13 to Measurement, wt.%, SEM-EDS via
regular workspace mapping decisions. The preview correctly produced
14 records and 98 measurements; the original blocked commit on
10 ANALYSIS_IDENTITY_REQUIRED and one duplicate-candidate review:
the same geological Sample name is not a unique point name.
Source SHA remained unchanged.

## Correction

Automatic transposed extent expands only with an explicit horizontal merged
Sample header and two or more quantified recognized oxide fields per
extended physical column. No units are assigned from a title (mixed
wt.%/APFU sheets still need review). No values filled in merged source
cells. Local identity uses a separate transparent Source column coordinate
(sheet and actual header cell), alongside the literal Sample token if any;
no cross-source spot identity or Sample physical association is inferred.
Synthetic local identity requires an actual numeric, mapped measured
concentration field, not a formula, summary, caption, apfu or blank.
Semantic exclusions can remove that support; then local identity is not
retained. A changed header requires structural review. Existing ordinary
transposed/row tables retain prior identity rules.

Explicit Sample label evidence is saved only for the four literal source
cells. Ten blank header tokens remain blank, no Sample entity linked;
user may later make an explicit sample grouping decision. Separate local
source columns do not merge records sharing a sample name. The review
shows the provenance warning and preserves Sample axis when ranges are
edited. Duplicate comparison across workbooks does not use a local-only
column coordinate as external identity.

## Actual post-correction acceptance, exact same workbook/choices

- Auto S9 C:P, 14 physical analysis columns, units still require explicit
  confirmation; whole-sheet preview 283 planned (not a complete workbook
  acceptance), 0 mapped.
- User-confirmed S9 rows 7–13, columns C:P, seven Measurement mappings
  with wt.%/SEM-EDS: 14 analyses, 98 oxide cells, zero duplicates,
  zero blocking issues, regular workspace commit succeeds.
- Independent xlrd cross-check all 98 raw values/qualifiers, physical
  cell addresses and units; all BDL remains nonnumeric, no derived Total
  or APFU imported. Four Sample captions retained; ten blanks not
  fabricated, 14 separate positional IDs; zero Sample links.
- SQLite project restart returns identical Analysis records. Original XLS
  SHA unchanged. Native Windows MSI not tested.

## Independent workbook holdouts and limitations

Amba Dongar public 3479-2_DataTables.xlsx SHA256
16fd7cc2e486e694e4b5223450d910850f03c77788b25d5face703b1592e5335
(WDS and ICP-MS mixed tables), and c2c-es2.xlsx SHA256
4eaa57c834603a900073716d61cc7fc24c118abb0c0ecb87fcb561947e10ce15
(whole-rock wt.% and trace ppm), actual workspace before and plan after:
unchanged 5 and 49 planned records respectively, zero auto-mapped
measurements, neither ready. Amba WDS table not auto-detected; C2C
whole-rock mixed units cannot be safely assigned as one default. These
are still review/workflow backlog, not passed workbook imports. This
bounded patch does not change those heuristics or claim arbitrary Excel
support.

Synthetic XLSX regressions cover merged sample groups with repeated raw
names, actual quantified fields, empty caption/APFU-only negatives,
header change; real NDJSON import/commit/restart with exact reviewed
cells. No public source XLS copied, no private source data used, no
main/push.

Reproduce with:
`python scripts/qa_real_transposed_sample_workbook.py . /path/to/Supplementary\ tables.xls`
(the exact workbook SHA and all 98 raw cells are independently verified).
18 of 98 original cells are BDL. Final backend suite: 515 tests,
8 skipped in this environment, contracts valid. Focused new React
structure test passed; existing UI import and analysis-domain suites
passed 14/14; broader integration 63/66, three diagram/export/registry
cases could not locate expected export state in this local run.
Existing static navigation contract also fails because its baseline
regex matches pre-existing onApplySampleGroups; it was not changed by
this patch. Combined QA must independently rerun those tests in its
pinned environment. No claim of full UI or Windows acceptance.

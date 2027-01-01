# Actual C2C mixed-unit and EPMA/APFU spreadsheet acceptance

Baseline 436d3af298e6207d224610dce5f065c7825f26f0 (Amba bounded
header correction). Two public source workbooks, already in the
authorized Castillejo C2C granite–pegmatite reference corpus:

- c2c-es2.xlsx, SHA256
  4eaa57c834603a900073716d61cc7fc24c118abb0c0ecb87fcb561947e10ce15,
  Supplementary Table 18 actual whole-rock source.
- 410_2026_2381_MOESM1_ESM.xlsx, SHA256
  c26a784a22c0eee13b913ab5466434543e74380c6f6a547ba7952362f68cc828,
  Supl. Table 6 tourm actual representative EMPA and structural data.
No original workbook is distributed in this patch.

## Reproduced defects

The whole-rock source title at A1 explicitly identifies major-element
(wt.%) and trace-element (ppm) chemical compositions. Physical
recognized major oxide rows precede a blank separator row 18; trace
elements are A19:A66. Baseline offered zero assigned measurements.
“Sample location” was incorrectly recognized as a Sample identity
instead of position metadata. EPMA A1 separately specifies oxide
concentrations wt.% and structural formulae a.p.f.u.; the actual
vertical table includes starred calculated Li2O*, H2O**, B2O3**,
O=F, explicit Total, misspelled Cr203, F ambiguity and the separate
structural section. None of those should be silently measured.

## Narrow typed-unit evidence

Only an explicit first publication table caption near the top of a
vertical Sample/Analysis sheet matches these specific declared scopes.
Require a real group boundary: blank divider and contiguous recognized
trace rows for mixed whole-rock, explicit Total/structural marker for
EPMA. Assign only recognized, unstarred standard oxide fields to
wt.% and recognized elemental trace fields to ppm inside the designated
mixed whole-rock trace section. Unknown/starred/calculated, potentially
calculated volatile/light-component compounds, Total/LOI/indices, and
structural/APFU or ambiguous EPMA F remain review-only. An explicit
contradictory field unit returns to review, not normalization or a
different scale. Existing cached-formula measurement protection
continues to block formulas. Caption evidence includes exact raw A1
token and physical cell; displayed source-cell tooltip includes proof.
No title-based phase or domain assignment. Exact Sample location is
Position metadata, never a new Sample entity or assimilated identifier.

Exact literal b.d.l. is the below-detection notation defined in both
published tables; preserve original spelling and null numeric value.
Unresolved caps ("> 10000"), ambiguous thousands ("1,010.00"), '-' and
other unknown tokens stay raw/non-numeric, not silently coerced.

## Actual NDJSON commit / restart, independent openpyxl checks

C2C Table 18: 20 physical analyses, 58 caption-typed chemical fields
(10 oxide wt.%, 48 elemental ppm) = 1,160 original measurement cells.
Explicitly excluded other sheets, ignored LOI/footnote rather than
assuming unit or measurement semantics, confirmed whole-rock domain
using source title. Committed 20/1,160. 987 numeric, 171 BDL,
two unqualified/capped/ambiguous nonnumeric tokens; 20 exact Position
source metadata records, no physical Sample links.

EPMA tourmaline Table 6: 22 actual physical analyses, 10 unstarred
recognized oxide wt.% fields = 220 original cells. Explicitly excluded
other blocks and ignored formula/structural/starred/unresolved fields;
confirmed mineral domain. Committed 22/220, 212 numeric, six BDL, two
unresolved dash tokens; 22 exact Position metadata records, zero Sample
links. FeO(t) stays reported total FeO basis, no conversion or inferred
valence. All selected measurement cells and position metadata independently
checked against actual physical address, unit and raw value, both
projects reopened identical, source archive SHAs unchanged.

Raw cells not selected for import remain intact in the source workbook;
they are not introduced into the measured dataset. Source replay:
python scripts/qa_real_c2c_caption_units.py . /path/to/c2c-es2.xlsx /path/to/410_2026_2381_MOESM1_ESM.xlsx

## Previous public holdouts and tests

Actual Amba prior plan SHA
6bcc47e2c254cda7e5bf9f12d643eacd597c4d730c3dcb69b53440ad7e7cdf48 and
Tazheran prior plan SHA
4c370ad3d21797da3681be669fea2c82b079df400fc3414ca13ee0725408004b
unchanged byte-equivalent canonical JSON before/after. No regression
in previous physical geometry. Four independent synthetic tests cover
caption scope, ambiguity/no separator, explicit unit conflict,
APFU/starred negative, qualifier/numeric text values, real NDJSON
commit/restart with explicit review. Full backend 522 tests,
8 skipped, contracts valid; focused React import review 1/1.
No native Windows MSI result or changes to main.

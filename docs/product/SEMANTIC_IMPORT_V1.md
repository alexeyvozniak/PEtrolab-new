# Semantic Excel import v1

Approved behavior: user extension of 2026-09-05; existing import columns/ranges
reference and Import Workspace v1 layout. Architecture: ADR 0015.

Stage 1 shows physical sources, headers, components, units, Analysis identity and
Sample association. Select a cell, row, column or rectangle (drag or Shift), then
use the visible action area or its right-click equivalent. Assign Sample,
reported Mineral, Method, a column role, header or data block; Ignore is reversible.
An annotation is visible over the table and lists origin, evidence and coordinates.
Range selection here is not the project's Analysis Selection/Filter/Work Group.

Sample ID, Sample name, Source, method and Analysis ID remain distinct. Missing
Sample is unresolved, not an import error. Source coordinates identify records;
Sample alone is never used to collapse analyses. Name matches across sources do
not create physical-sample links without explicit evidence or a user decision.

Drag the annotation extension handle, inspect the proposed bounds and confirm.
Conflicts and physical structural boundaries stop extension. Cancel/undo leaves
raw values untouched. Alternate numeric bounds make the same action accessible
without precision dragging. Decisions replan through Python before commit.

Stage 2 lists mineral conflicts, uncertain predictions and missing reported values.
Matching high-confidence results can be reviewed as a group. Predictions never
replace reported mineral. Each accepted interpretation records the classifier
version, evidence, input fingerprint and explicit user decision.

Acceptance additions: all canonical elements and supported isotope notation;
Co/Ca, S/Si, Na/Nb remain distinct; fuzzy aliases cannot auto-assign; source hashes
unchanged; unresolved Sample persists; range undo and boundary-safe extension;
raw-to-canonical evidence inspectable; classifier prediction does not overwrite
reported Mineral; real-world matrix reports unknown truth as unverified rather
than claiming no false merges from counts alone.

Compact-window acceptance: at the supported 1180 x 800 desktop size the initial
preview starts at the physical header, leaving actual analysis rows visible.
Earlier preamble rows remain available through navigation. The raw table, range
action area and commit bar remain accessible together; controls may scroll inside
their own pane. Embedded drawings are explicitly identified as not rendered;
their absence in this cell-only preview is not interpreted as missing chemistry.

Delivery boundary: v1 retains reported Sample labels, suggestions and source
evidence but does not yet offer an existing-physical-Sample picker. These records
remain explicitly unlinked. Multi-source atomic commit and disk draft restoration
remain outside ADR 0014 v1. Neither is simulated by silently committing per source.

2027-01-01 mineral recognition safety, ruleset `2027.01.1+alkaline-2027.01.1`,
input gate `import-wt-percent-complete-core-3`, label version
`reported-phase-aliases-1`: exact mineral-name aliases are applied only to the
explicit reported Mineral field. The recorded raw token and genetic/context
qualifiers stay intact; the review separately exposes `reported_chemical_target`,
`reported_mineral_family`, and `reported_compatible_targets`. No substring or
fuzzy matching of sample IDs, worksheet names or comments. A generic mica or
amphibole label supplies a broad family, not a particular species. Domain review
precedes suggestions: confirmed whole-rock or other analysis yields no mineral
candidate. Unknown domain is not inferred as mineral from chemistry; existing
explicit suggestion review remains possible. Total Fe and another iron oxide
basis together block recognition; no duplicated mass or inferred valence. Source
labels never select chemical candidates. The Ca-rich Fe-Ti silicate check uses
independent elemental cation proportions to separate monticellite-like and
Ca-rich garnet-like compositions (medium-confidence family only); the melilite
check also requires a stoichiometric balance. Any changed rules, domain, raw
evidence or label interpretation version invalidate an older acceptance, which
remains in history. See `docs/qa/MINERAL_RECOGNITION_2027-01-01.md`.

2027-01-01 accessory/hydrous/elemental sulfide follow-up (ruleset
`2027.01.3+alkaline-2027.01.3`, input gate `import-basis-specific-core-5`,
label version `reported-phase-aliases-3`): measured F/Ca elemental ratio supports
Ca-F fluoride; substantial quantified F/Cl rejects ordinary carbonate-like
chemistry; Sr-bearing carbonate-like ratios use molar cation proportions and SrO
mass. Nb-Ta chemistry is medium-confidence oxide-family suggestion only, with
separate Fe-Mn-Nb-Ta, possible pyrochlore and generic oxide groups; no structural
species is inferred. Olivine requires a near-2 M/Si ratio and high known oxide
subtotal; serpentine-like chemistry near 1.5, chlorite-smectite-like Mg-Fe-Al-Si
chemistry and Na/Ca zeolite-like framework candidates are medium confidence,
without H2O/OH or layer-structure inference. Na/Ca dominance requires both
Na and Ca quantitatively reported. Mg-rich low-Si non-silicate is not assumed to
be carbonate or brucite without further evidence.

The existing strict oxide verification gate remains. A separate elemental wt.%
sulfide review requires explicit elemental S/metal basis, positive quantified S
and diagnostic metal balance accounting for 90–108 observed wt.%, not source
Total. The candidate must meet independent supportive S/metal molar ratios;
optional missing/censored/ND fields remain unknown and are named in the review,
never filled with zero. Mixed elemental/oxide basis, header-form conflict,
insufficient diagnostic chemistry or confirmed non-mineral domain blocks the
sulfide path. Fe elemental wt.% is not FeO, FeOt or a measured valence. No S=1
formula or species identification is produced. All sulfide candidate scores are
medium, never included in an automatic/bulk high-confidence acceptance scope.
A separate source label and explicit individual acceptance remain required.
Extended catalog hash covers both reference catalogs and enters the fingerprint;
changed analysis domain, rules/categorical interpretation or input evidence makes
prior acceptance stale, preserving raw evidence and decisions.

# Mineral recognition: independent acceptance, 2027-01-01

Baseline `74cabe5` (the combined but unmerged development candidate). This local
safety patch is not a full IMA mineral classifier or a replacement for structural
formulae, independent microscopy, diffraction, light-element and redox evidence.
The existing catalogs have 97 general + 27 specialist entries and 67 distinct
chemical targets; not all catalog targets have a chemical scorer. Alias coverage
is a small explicit bilingual table, not a fuzzy IMA name database. No private
sample labels, rows, compositions or workbooks are embedded in this patch.

## Independent published-source check

Two independently staged open research datasets used for external validation,
without adding their records to the repository:

- Vlach et al. (2018), Poços de Caldas melanite-bearing nepheline syenites,
  [DOI 10.1590/2317-4889201820170095](https://doi.org/10.1590/2317-4889201820170095),
  153 reported WDS points (published supplement Sf_0095.pdf).
- Cheng (2025), Wajilitage, [DOI 10.60520/IEDA/114000](https://doi.org/10.60520/IEDA/114000),
  145 individual EPMA rows, Table S1, not SIMS/LA-ICP-MS/averages.

The direct scorer comparison below deliberately does not pretend the raw data
pass the stricter importer gate. All source-reported mineral labels remain
independent of prediction. Unknown zeros and qualifiers in reference metadata
are *not* promoted to measured zero for the strict review count. Missing/censored
components are still blocked, even where an exploratory scorer finds a target.

| Source phase | Rows | Direct score before → after | Strict review after |
|---|---:|---|---|
| Wajilitage apatite | 134 | apatite/high → same | 2 consistent, 132 insufficient |
| Wajilitage olivine | 8 | olivine/high → same | 2 consistent, 6 insufficient |
| Wajilitage phlogopite | 3 | trioctahedral mica/high → same | 2 consistent, 1 insufficient |
| Poços K-feldspar | 31 | K-feldspar/high → same | 31 insufficient |
| Poços late albite | 21 | plagioclase/high → same | 21 insufficient |
| Poços clinopyroxene | 32 | clinopyroxene/medium → same | 15 low-confidence, 17 insufficient |
| Poços garnet | 38 | monticellite/medium → garnet/medium | 38 insufficient |
| Poços phlogopite megacryst | 18 | trioctahedral mica/high → same | 3 consistent, 15 insufficient |
| Poços late mica | 13 | trioctahedral mica/high → same | 1 consistent, 12 insufficient |

Poços garnet total-elemental (Mg+Fe+Mn)/Si spans 0.587–0.638 rather than
~1 in Ca(Mg,Fe,Mn)SiO4; Ca/Si ~0.964–1.032, Fe+Ti+Al+Cr+Zr/Si
~0.679–0.783 and total non-Si cations/Si ~1.664–1.846. These are exploratory
ratios, not site assignments or estimates of Fe3+. The change uses the ideal
stoichiometric constraints independently, and synthetic ideal monticellite,
kirschsteinite, akermanite and gehlenite controls, not source names or numerical
thresholds fitted to individual reported labels. The candidate remains medium.

Existing private import QA project review (aggregate only): 286 accepted raw
analyses, 83 insufficient, 167 low-confidence, 36 high candidates without a
reported mineral in the selected ranges; no confirmed classifier assignment and
no inferred mineral from workbook/sheet title. This is coverage evidence, not
labeled accuracy. Original project files/raw books were not changed by the scorer.

## Remaining limits (do not describe them as implemented recognition)

- EPMA oxide tests do not identify structural polymorphs, OH/F/Cl state, Li
  species, garnet sites or Fe redox uniquely; report broad suggestions.
- Common silicates and selected accessory phases have rules; sulfides, chlorides,
  fluorides, many hydrous secondary phases, Nb-Ta oxides outside pyrochlore,
  complex REE phases and several rare catalog labels need independent annotated
  benchmarks and conservative chemical-family rules. Synthetic ideal FeNb2O6
  currently receives an unsupported high pyrochlore-supergroup candidate; high-F
  CaF2 (oxide-reported Ca) can receive a medium carbonate candidate and pure
  strontianite is unresolved. These are explicit follow-up blockers, not validated
  rare-accessory identification. Until then use the reported
  exact source identity and independent mineral evidence, not a nearest guess.
- LA-ICP-MS trace-only and SIMS isotope analyses lack required major-element
  information; they remain unresolved for chemical recognition.
- Re-evaluate the treatment of censored optional components only in a dedicated
  scientific policy/test cycle; do not make absent elements zero to boost coverage.

## Acceptance

`tests/test_mineral_recognition_safety.py` uses entirely synthetic material:
independent ideal formulas, complementary garnet/monticellite/melilite,
contradictory Fe basis, Russian/English/context/unknown labels and actual
NDJSON desktop subprocess import with explicit domain review, bulk acceptance,
rejection of whole-rock acceptance, SQLite raw label/cell assertions, restart,
subsequent domain change and stale prior interpretation. Native Windows display
was not run. Existing source snapshot hashes remain recorded alongside the
versioned patched SHA-256 manifest.

Follow-up: the flagged accessory counterexamples were addressed, along with
sulfides, serpentine, chlorite/smectite and zeolite-like phases, in the recovered
next cycle documented in `ACCESSORY_HYDROUS_SULFIDE_RECOVERY_2027-01-01.md`.

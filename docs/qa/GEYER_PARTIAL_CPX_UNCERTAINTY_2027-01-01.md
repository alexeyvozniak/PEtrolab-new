# Incomplete calcic silicate matrix: exploratory Cpx uncertainty

## Reproduction on public Geyer data

Exact v9 source archive SHA256
9ece037a1cda56f19f754b73615030c9472218dfd2172a189be381569f5262a0,
50 packs, 13,191 actual source observations. The Geyer EPMA-WDS
dataset contains 491 measured records published Amphibole. The
exploratory scorer gave 145 generic clinopyroxene medium predictions
despite unknown-provenance FeO being withheld. These are comparison
disagreements, not proof of the mineral phase or of publication error.
Strict production evidence was insufficient.

The 145 had known measured oxide subtotals 72.49–86.62 wt.%;
Ca/Si 0.224–0.275, other known mafic cation/Si 0.218–0.471.
The independent ideal calcic amphibole Ca2M5Si8 ratio Ca/Si=.25
contrasts with CaMSi2 pyroxene Ca/Si=.5. The existing calcic amphibole
gate requires mass >=88 and a known mafic ratio >=.54, while the
old generic Cpx weight rule could accept the same incomplete matrix
without those constraints. 204 genuine published Geyer Cpx controls
with medium Cpx predictions have Ca/Si 0.475–0.551 even when the
unquantified Fe is withheld. Do not recover Fe or assign structure
from those source labels or raw unknown values.

## Bounded correction

Only the generic Cpx score is reduced below its target threshold
when the known measured subtotal falls below the existing amphibole
matrix threshold AND the known Ca/Si lies in its pre-existing calcic
overlap band .17–.34 AND the known mafic ratio is insufficient.
Retain the chemical candidate and explicit reason, not a selected
amphibole. Complete or independently diagnostic Ca-rich pyroxene
chemistry retains its medium suggestion. No source-specific labels,
renormalization, inferred Fe/OH, species, or formula method change.

## Full 50-pack benchmark

Artifact and verified inventory unchanged. 145 Geyer disagreements
become ambiguous, not forced amphibole. 66 true calcic amphibole
medium suggestions remain unchanged, all 204 genuine Geyer Cpx
predictions unchanged, and all other phase/method/domain strata
unchanged. Direct medium disagreement 163 -> 18; strict evaluable
518 unchanged, strict high/medium disagreements remain zero, direct
high disagreements 10 unchanged. Auto-accepted assignments 0.
The other exploratory mica/chlorite conflicts require separate
investigation.

Three synthetic tests include independently constructed
Ca2(Mg2.5Fe2.5)Si8O22(OH)2 and Ca(Mg0.5Fe0.5)Si2O6, partial/complete
matrix, explicit missing Fe and BDL, unchanged raw reported labels,
real NDJSON workspace/review/commit/restart with four synthetic rows
and 28 exact chemical cells, rejected ambiguous acceptance, and no
automatic acceptance. Full backend 548 tests, 10 skipped, contracts
valid. No private source data or changes to main; Windows MSI untested.

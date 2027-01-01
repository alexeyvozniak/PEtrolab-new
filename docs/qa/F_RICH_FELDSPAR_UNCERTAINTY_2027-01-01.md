# Quantified fluorine and ordinary feldspar: exploratory uncertainty

Public v9 source SHA256 9ece037a1cda56f19f754b73615030c9472218dfd2172a189be381569f5262a0,
50 packs, 13,191 original observations. Seven measured C2C EPMA
records published Mica received high K-feldspar. All seven have
quantified measured F 4.84–10.06 wt.%. Ordinary KAlSi3O8 and NaAlSi3O8
feldspar frameworks have no nominal F anion site. Several wt.% F may
indicate a different F-bearing phase or mixed analytical volume, but
the available matrix is insufficient to establish mica, Li or structure.
Source label is not ground truth or a forced target.

The general K/Na-Ca feldspar major oxide weight gate retains its
candidate below target-selection score when quantified F exceeds 2
wt.%. The deliberately conservative substantial-F trigger does not
exclude trace substitution, and absence/censoring does not become a
measured zero. No source-specific labels, F conversion, mineral name,
species assignment or source corrections. A Mica-labelled analysis
with 98 wt.% SiO2 remains a high silica chemistry disagreement for
human review, not proof of source error.

## Exact full public audit

Previously verified Geyer base tree f41df03e19cabeb26c16a704427f4fa0b07ae115.
Classifier source SHA256 47e4d170559456c4c4b3ae0af2425ac6594624a38dc73683c68ffef721fb3f70
was identical before and after cloud reset. Exact v9 replay: direct high
disagreement 10 -> 3; seven changed C2C records now ambiguous, not
confirmed mica. Direct medium disagreement 18 unchanged. Strict
518 evaluable, 0 strict high/medium disagreements, 0 accepted. All
other per-phase strata unchanged. 110 high K-feldspar -> 103, 209
plagioclase remain. The remaining two chlorite/low-subtotal mica
conflicts and one silica/source-label conflict are intentionally
retained in this isolated correction.

Prior to the cloud reset the identical main classifier source passed
551 backend tests, ten skipped, with a four-row/32-cell real NDJSON
import-review-commit-restart test and rejected ambiguous acceptance.
The reset erased local test artifacts before they could be uploaded.
This checkpoint reconstructs byte-identical classifier source, two
focused synthetic chemistry/provenance regression tests, exact public
50-pack benchmark and independent contracts check. Do not claim the
lost full log is included; full integrated QA should be rerun. No
private data, no Windows MSI exercised and no push/main changes.

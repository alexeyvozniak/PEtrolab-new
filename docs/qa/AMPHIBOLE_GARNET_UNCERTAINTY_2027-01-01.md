# Ordinary garnet candidate uncertainty when the measured matrix is incomplete

Open actual quantitative reproduction: Sklyarov et al. (2021)
doi:10.3390/min11060654, supplementary S4 Amp columns 10, 14, 24 and 25.
Four SEM-EDS source labels amphiboles had direct medium garnet
predictions. Withheld unknown FeO 5.03–10.35 wt.% left measured major
oxide subtotal 86.37–91.16 wt.%. Na+K/Si=0.140–0.161, Ca/Si=0.330–0.345.
Ordinary garnet's broad oxide gate (score 8) beat a competing weak
calcic amphibole hypothesis (6.5); strict reviews correctly remained
insufficient. These are exploratory label discrepancies, not phase
identifications.

The nominal ordinary garnet X3Y2Si3O12 chemistry is alkali-poor and
anhydrous. Keep the existing weak chemical candidate but reduce its
score below the target threshold when its known oxide subtotal is
outside 93–105 wt.% or Na+K/Si exceeds 0.10. This is limited to the
ordinary garnet and Ti-rich garnet heuristic, not the separate Ca-Al
garnet/hydrogarnet-like suggestion or all hydrous phases. No inferred
water or Fe, normalization, species call or accepted assignment.
Independent ideal pargasite NaCa2Mg4Al3Si6O22(OH)2 and Fe-for-Mg
substitution (with and without quantified Fe) now retain competing
garnet and calcic amphibole candidates without a selected target.
The raw publication label does not select the chemical candidate.

## Exact v6 benchmark

44 packs, 5,966 observations; source archive SHA256
fa93ada1d69ac8dcc9fd51ce367238343c284c55f333388df51c627b82fbc7d6,
source inventory unchanged. 4 direct amphibole->garnet medium
disagreements become ambiguous, not forced amphibole. The one strict
EPMA chlorite->garnet disagreement from PANGAEA 779552 line 212 also
becomes ambiguous (known subtotal 86.26). Four direct prehnite->garnet
(label unmapped) predictions become ambiguous. Two real published
garnets, PANGAEA 782547 rows 015/016, previously medium now ambiguous:
the reported FeO/Fe2O3 pair was source-derived, and the measured
subtotals only 88.41% and 83.48%. Strict had already withheld these
rows. This tradeoff is intentional and explicitly reported, rather than
pretending preserved coverage from incomplete major constituents.
The other 82 medium garnet predictions and other garnet strata
remain unchanged. Other mineral/phase/method strata unchanged.

Direct medium disagreement 23->18, medium agreement 2747->2745,
strict medium disagreement 1->0; strict 518 evaluable unchanged,
strict/direct high disagreement both zero, 0 accepted. Six residual
medium garnet suggestions for publication label pyroxenes and other
unmapped hydrous phases are outside this bounded correction. They have
higher known subtotal and require separate evidence, not threshold
tuning to match a source label.

Four tests include independent pyrope, almandine, andradite,
spessartine, grossular (existing ambiguity retained), ideal
hydrogarnet-like and clinochlore-like checks, plus actual local NDJSON
import/review/commit/restart with four synthetic rows and 36 original
chemical cells. Ambiguous acceptance rejected, one medium pyrope
explicitly confirmed, BDL still nonnumeric. No automatic acceptance or
private data. No main/push or native Windows claim.

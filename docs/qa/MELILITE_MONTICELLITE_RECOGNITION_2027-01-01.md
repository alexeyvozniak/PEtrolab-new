# Monticellite versus melilite recognition: incomplete measured matrix

## Reproduced on open published data

Sklyarov et al. (2021), *Pyroxenite as a Product of Mafic-Carbonate Melt
Interaction (Tazheran Massif, West Baikal Area, Russia)*,
doi:10.3390/min11060654, supplementary S9 Mll chemistry columns 13–16.
Four records labelled Monticellite report FeO 14.02–14.58 wt.% with
analytical form/measurement kind unknown, Al2O3 and Na2O BDL. The audit
properly withholds unknown-provenance Fe from measured numeric input.
However, the old melilite score admitted the truncated elemental ratio
without checking its measured subtotal (84.72–85.97 wt.%). All four
direct, exploratory predictions became high-confidence melilite. Their
strict production reviews were already insufficient. Source Total of
99–100 wt.% is not independently measured compositional closure.

## Bounded correction, not a phase reassignment

Monticellite is Ca(Mg,Fe,Mn)SiO4, whereas melilite group examples include
Ca2MgSi2O7 and Ca2Al2SiO7. The elemental ratio
(Mg+Fe+Mn+Al)/Si = 1.5*(Ca+Na)/Si - 1 is only an approximate family
discriminant with substitutions and beam mixtures. For these two
anhydrous candidate rules only, require a known measured major oxide
subtotal of 93–105 wt.%. For melilite, subtotal below 97 or residual
above 0.20 limits the suggestion to medium rather than high. Count
elemental iron in either valid reported oxide-equivalent basis without
inferred valence; overlapping total and split iron suppress the rule.
No source mass normalization, zero imputation or structural site
assignments. Generic Melilite / мелилит exact alias names the group,
not a member; original reported label is retained.

The four source records now have no direct chemical target -- not
automatically "Monticellite". Complete synthetic Ca(Mg0.6Fe0.4)SiO4
supports medium monticellite; omission of its independently calculated
Fe (even with a supplied Total=100) supports neither candidate.
Hydrous and carbonate recognition retain their previous rules; the
mass gate is deliberately not universal.

## Public corpus before/after

- v5 39 packs, 5,584 observations, exact ZIP SHA256
  84b3c363300c253bccf6fb1a05d0725251514ad3ef77e4821b5cfe015bd8ad5b
- v6 44 packs, 5,966 observations, exact ZIP SHA256
  fa93ada1d69ac8dcc9fd51ce367238343c284c55f333388df51c627b82fbc7d6
- Both archive and verified inventory remain unchanged. Both corpora
  show 4 direct high label disagreements -> 0, nine genuine melilite
  group predictions retained and correctly mapped (instead of
  high/label-unmapped), one genuine published melilite still unresolved.
  All other phase/method/domain recognition strata unchanged.
- v6 strict evaluable 518 unchanged; strict high disagreements remain
  0; strict medium ambiguities/disagreements unchanged. Auto-accepted
  assignments remain 0. Direct scores are exploratory and compare
  published labels, not guaranteed phase identity.
- Genuine Tazheran melilite source rows measured subtotals 97.96–99.75
  wt.%; 9/10 retain previous high suggestions (all 10 strict insufficient).
  Independent ideal akermanite, gehlenite, monticellite, ferroakermanite
  mixture, wollastonite, diopside, calcic garnet ambiguity, calcite and
  scolecite-like hydrous framework controls are tested.

Five focused tests include real NDJSON import workspace for six
synthetic rows and exact 42 source chemistry-cell tokens. Below-limit
Fe remains nonnumeric, source Total cannot create a phase, wrong or
unknown reported labels cannot select a chemical candidate. Unresolved
acceptance blocked, one explicit human confirmation survives restart.
Local only; no push or main, no native Windows MSI claim.

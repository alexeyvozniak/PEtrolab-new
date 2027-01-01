# Read-only public reference recognition audit

The audit is a reusable offline quality gate for a single staged pack, a
directory of packs, or a ZIP bundle. It neither installs/modifies a pack nor
opens a user project, calculates an APFU formula, fills absent components,
changes the declared source phase, or accepts a classifier suggestion. Only an
explicitly supplied public staged pack with a supported open-licence declaration
is read. The declaration is not a new independent legal judgement. Do not pass
private project or workbook files.

Example from the repository root:

```bash
python scripts/audit_reference_recognition.py /path/to/reference_bundle.zip \
  --output /path/outside/reference_bundle/recognition_audit.json
```

Without `--output` the JSON is written to stdout. Output must be a new file, not
inside the input directory. `--max-records` (default 100,000, max 1,000,000) and
`--examples-per-group` (default 2, max 10, 0 disables examples) bound the run;
there are hard pack/member/line/byte/group/aggregate-state limits and an overall
100-example cap. Any malformed/unsafe path, unrecognized licence declaration,
checksum mismatch, invalid NDJSON record, duplicate dataset version/source ID or
resource limit rejects the whole report rather than issuing a partial success.
ZIP input is streamed and never extracted. The exact archive SHA-256, verified
manifest/data/declared raw file hashes and an archive-independent sorted inventory
SHA-256 are retained. The source schema version, catalogue/ruleset/input-gate and
exact phase-label dictionary versions/hash are recorded. The archive digest
covers the entire source; unrelated readme members are not interpreted as data.

## What the denominators mean

- **Source records** counts every validated row, including aggregate and unknown
  observations, whole-rock and isotope/trace-only rows. Schema defaults to
  mineral/measured are counted explicitly. Source measurement unit, value kind,
  qualifier, method, phase status and vocabulary counts are retained.
- **Direct attempted** uses only quantified *measured* wt.% components of measured
  mineral rows. Summary `Total`/indices are excluded. Rows with contradictory
  duplicate fields, several wt.% analytical sets, invalid negative inputs, no
  positive numeric components or no relevant wt.% measurement do not receive a
  direct suggestion. Censored/missing/unknown values and calculated Fe are never
  converted to measured zero. This is exploratory chemical scoring only.
- **Strict attempted** passes exact raw component evidence to the production
  import verifier, without accepted assignment; insufficient inputs are counted
  separately, with actual issue codes. Strict confusion and candidate-rank
  denominators use only strict-evaluable records. A strict-evaluable row can
  remain unresolved or ambiguous.
- Publication `phase_original` is comparison evidence, not perfect mineral truth.
  Exact known aliases/groups are compared first. The staged canonical `phase`
  is a *separate* fallback when the raw label is unmapped. Contradictory mapping
  or explicitly unverified phase status does not establish a comparison label.
  Agreement is with a chemical family/target, not necessarily a species. The
  bounded examples are discrepancies to review, not allegations that a source's
  authors are mistaken. A generic narrower/wider chemical target can disagree
  with the exact dictionary even when both describe compatible observations.
- `compatible_rank` is the first compatible candidate among the top five, not an
  assigned phase. Candidates of ambiguous results remain candidates. Strict and
  direct confidence/rank/confusion are separate. No reference or project
  accept operation exists in this audit, so accepted assignment count is zero.
- Iron and unknown-observation cohorts overlap with the general strata and must
  not be summed. Source-derived Fe, unknown Fe and unknown observation kinds are
  counted independently. Provenance-aware strict verification does not pass
  source-derived Fe as a measured input or turn unknown zeros into measurement.

## Actual v4 36-pack benchmark, 2027-01-01

Ran on the restored public v4 archive (archive SHA-256
`a29916c7852ce5ee5ed39ea5efe3464b63d6a283e69b07f6c1265962f4ffab20`), with
recognition successor `27f61d43f6c6504f71fae37c4f3b0f43f3c47d95`.
Verified inventory SHA-256
`9c2edb5f0a8bbcd14a023d9bbab011818ebefcfeddfe4eab09a111b2bf1b6734`.
ZIP run 1.691 s; extracted directory run 1.408 s, identical inventory, pack,
phase, strict/direct strata and overall aggregates (runtime is naturally different).

| Denominator/result | Count |
|---|---:|
| Valid source observations / source measurement cells | 2,791 / 51,065 |
| Measured mineral observations | 2,335 |
| Excluded aggregate mineral / unknown mineral observation / whole-rock | 197 / 242 / 17 |
| Measured mineral observations without component wt.% | 647 |
| Direct and strict attempted | 1,688 |
| Direct predictions (high agreement / medium agreement / medium disagreement / medium unmapped) | 1,229 (327 / 822 / 79 / 1) |
| Direct unresolved/ambiguous | 459 |
| Strict insufficient / strict evaluable | 1,179 / 509 |
| Strict predictions (high agreement / medium agreement / medium disagreement) | 462 (10 / 420 / 32) |
| Strict unresolved/ambiguous | 47 |
| Accepted assignments | 0 |

For direct scoring: compatible rank 1 = 1,166, rank 2 = 68, not in top five =
116, no candidates = 336, unmapped label = 2. Strict-evaluable: rank 1 = 437,
rank 2 = 15, not in top five = 55, no candidates = 2. These are counts, not
universal sensitivity/specificity estimates or species-level accuracy.

Calculated/source-derived iron cohort: 53 source observations, all 53 strict
insufficient; direct exploratory suggestions never used the calculated values.
Unknown iron: 285 rows, of which 239 Petyayan-Vara (Kozlov et al. 2020,
[DOI 10.3390/min10010073](https://doi.org/10.3390/min10010073)) are explicitly
unknown observation kind and not attempted, and 46 Espinhaço source rows are
strict-insufficient. A further 3 unknown observation-kind Espinhaço rows
account for all 242 unknown observation-kind records. All 312 PACMANUS
sulfide rows are strictly evaluable medium chemical-family suggestions with
source-compatible labels; optional censored/ND source values are still unknown.

No high-confidence label disagreements in the evaluated v4 sample. The biggest
remaining reproducible distinct-family issue is **amphibole vs pyroxene medium
suggestion**: 67 direct medium disagreements (57 generic amphibole→Cpx,
3 generic amphibole→Opx, 4 magnesio-hornblende→Cpx, 3 tremolite→Cpx), of which
32 strict medium disagreements (30 Cpx, 2 Opx). Useful independent source
controls: [Pito Deep amphiboles](https://doi.org/10.1594/PANGAEA.782658),
[amphibole table A5](https://doi.org/10.1594/PANGAEA.772274). Examples include
PANGAEA.782658.tab:line60 and :line77. This is a label discrepancy with
chemical overlap, not a verdict on published species. A later scientific cycle
should evaluate amphibole vs pyroxene elemental cation proportions and context
using true amphibole, genuine pyroxene and ambiguous mixed controls. Do not
promote all such rows to amphibole merely from labels. Ten spinel→Cr-spinel
and two Kovdor→generic Nb-Ta mismatches may reflect intentional subtype/broad
family distinctions rather than chemistry errors. The audit patch does not change
any recognition rules or phase definitions.

## Tests

`tests/test_reference_recognition_audit.py` uses synthetic pack fixtures only:
source-vs-strict denominators, label fallback/disagreement, elemental/censored
sulfide, calculated/unknown Fe, unknown/aggregate/whole-rock/trace-only and
multiple measurement-set exclusions, duplicate component, no acceptance,
checksum/raw tampering, ZIP/directory equivalent inventory, unsafe traversal,
licence rejection, record limit and output outside source. Native Windows not
run; no GitHub main change/push.

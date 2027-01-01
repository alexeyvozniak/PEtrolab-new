# External mineral-chemistry snapshots, offline staging

These adapters stage version-pinned literature data for the proposed independent reference library. They neither update a project database nor change the existing ideal-formula mineral dictionary, the user's measurements, or any production UI. This is a draft implementation for review. The separate staging boundary is needed because the sources have different headers, licenses and reference/qualifier conventions; ordinary project Import must not silently equate external literature rows with project samples. Existing canonical analyte dictionary is used. See ADR 0004 and Scientific Rules for derived vs. measured values, units and provenance.

## Reproduction and licenses

`python scripts/stage_reference_major.py --adapter pangaea-772275 --input fixtures/reference-major/PANGAEA.772275.tab --output NEW_DIRECTORY`

This bundled small raw TSV is exactly the openly published file, not reconstructed: Parkinson, I. J.; Pearce, J. A. (1998), Table A6, [DOI 10.1594/PANGAEA.772275](https://doi.org/10.1594/PANGAEA.772275), CC BY 3.0 ([license](https://creativecommons.org/licenses/by/3.0/)). The fixture retains the full citation and license statement, and raw bytes are unchanged. The NDJSON adaptation changes field names and explicitly marks censored/derived values, never renormalizes or recomputes chemistry.

The following seven additional source files are managed separately from the code. Fetch the original TSV at `https://doi.pangaea.de/10.1594/PANGAEA.<ID>?format=textfile`, preserving its original bytes. Then `python scripts/stage_reference_major.py --adapter pangaea-minerals --input ORIGINAL_TABLE --output NEW_DIRECTORY`. The adapter accepts only the eight known exact hashes. License statements and citations are inside each original TSV and the manifest. Each original is retained at `raw/` with SHA-256 for the entire snapshot; do not strip source footnotes, flags or origin. Published counts verified by reading downloaded original rows (2027-01-01):

| PANGAEA DOI suffix | Phase | Analyses | License | Context |
|---|---|---:|---|---|
| 772275 | Phlogopite | 5 | CC BY 3.0 | ODP Leg 125, one dunite |
| 772267 | Olivine | 32 | CC BY 3.0 | ODP Leg 125 |
| 772268 | Opx | 32 | CC BY 3.0 | ODP Leg 125 |
| 772269 | Cpx | 32 | CC BY 3.0 | ODP Leg 125 |
| 772272 | Spinel | 32 | CC BY 3.0 | ODP Leg 125 |
| 772274 | Amphibole | 11 | CC BY 3.0 | ODP Leg 125 |
| 786631 | Garnet | 16 | CC BY 3.0 | Detrital garnets, Sikhote-Alin |
| 904648 | Garnet | 18 | CC BY 4.0 | Barrovian sequence, SEM-EDS |

**178 published analyses**, 1910 staged values: 1011 numerical measured, 481 censored, 418 numerical source-derived. 37 study-specific sample labels; not 178 independent grains. The ODP tables share publication [10.1093/petroj/39.9.1577](https://doi.org/10.1093/petroj/39.9.1577), from a single forearc study (144 analyses); avoid weighting all measurements like independent samples. Spinel FeO/Fe2O3 are source-derived because the paper describes calculation/correction of ferric iron. Other ODP FeO explicitly means total Fe as FeO. Rubatto et al. [10.1594/PANGAEA.904648](https://doi.org/10.1594/PANGAEA.904648) source metadata explicitly uses `#0`/`#0.00` for b.d. for the indicated components, not measured zeros; unknown detection limit remains unknown. Endmembers/ion-count columns stay raw metadata. Keep garnet geological context and analytical method separate.

## GEOROC archived mineral composition files, access pending

Archive: [10.25625/SGFTFN](https://doi.org/10.25625/SGFTFN), 2024-12-01 version 10.0, CC BY-SA 4.0. The official MICA file is [10.25625/SGFTFN/PKXZKM](https://doi.org/10.25625/SGFTFN/PKXZKM), amph `QN6PRT`, garnet `YRWA7J`, cpx `KPTLIE`, opx `RWKB3R`, olivine `RQ7WNU`. The registered archived CSVs and license were checked via DataCite, but the official actual file/API returned HTTP 503; no bulk download or row count was claimed. Obtain from the official repository when available and then stage `python scripts/stage_reference_major.py --adapter georoc-2024-12 --group mica --input 2024-12-SGFTFN_MICA.csv --output NEW_DIRECTORY`. Only supported archived phase filenames are accepted; for a different version inspect/review the schema and license first.

The adapter handles the **documented format**, including phase/material labels and bibliography suffixes `[123]`, provenance/reference footer and blank trailing CSV column. Schema conventions were inspected at [pygeoroc](https://github.com/pofatu/pygeoroc/blob/master/src/pygeoroc/models.py); tests are synthetic format checks, not copies of unverified MICA rows. Concentration headers must explicitly specify wt%, ppm or ppb. Non-mineral rows are skipped with a report. Citation numbers cross-reference published bibliography when present; `GEOROC UNIQUE_ID` is retained. The official MICA archive still requires actual-file acceptance (including row/references counts, encoding, methods/units and representative comparison to original sources). Reject mismatched or malformed source headers. Don't pool generic pyroxenes alongside component groups without checking source IDs. Derived MIST snapshot overlaps GEOROC and does not add independent rows. GEOROC data/derived data retain CC BY-SA 4.0 and complete attribution in external packs; do not relicense as code.

## ESMD garnets, manual reviewed source map only

[ESMD–Garnet DOI 10.48484/camh-xy98](https://doi.org/10.48484/camh-xy98), CC BY 4.0 per repository; [paper and schema description](https://doi.org/10.5194/essd-15-4235-2023) report 95,650 analyses with 186 attributes. The dataset site returned 403; actual release file not downloaded or validated. **No 95,650 rows in the library.** The offline adapter supports a curator-provided local CSV or XLSX with explicit source-file checksum, original license, release label, sheet/header row, exact original headers for stable project ID and phase metadata, explicit concentration units and value kind. Unknown valence is not promoted to measured FeO/Fe2O3. A formula cell is unresolved (no cached formula replacement). Synthetic tests cover the map contract, not ESMD empirical release contents. Example map structure (replace every placeholder only after inspecting the actual file and data dictionary):

```json
{
  "source_doi": "10.48484/camh-xy98",
  "source_sha256": "EXACT_REVIEWED_SOURCE_SHA256",
  "license": "CC-BY-4.0",
  "reviewed_release": "REVIEWED_RELEASE_LABEL",
  "sheet": "ACTUAL_DATA_SHEET",
  "header_row": 1,
  "identity": {"project_id": "ACTUAL_PROJECT_ID_HEADER", "phase": "ACTUAL_ORIGINAL_MINERAL_HEADER"},
  "measurements": [{"header": "ACTUAL_SILICA_HEADER", "field": "SiO2", "unit": "wt.%", "value_kind": "measured"}]
}
```

`python scripts/stage_reference_major.py --adapter esmd-garnet --input LOCAL_ESMD_FILE --column-map REVIEWED_MAPPING.json --output NEW_DIRECTORY`.

The published ESMD count includes 47,591 GEOROC and 13,639 PetDB analyses; 10,380 points are from 10 garnet grains. Source Project ID and original references should be retained, and overlaps reviewed rather than summed. No claim of ESMD bulk acceptance without actual file.

## Checks

`PYTHONPATH=src python -m unittest discover -s tests -p test_reference_major_staging.py` verifies the original five-point file and synthetic adapter contracts. Set `PETROLAB_MAJOR_RAW_DIR=/path/to/seven/original/files` to check every separate downloaded file; file names must match `PANGAEA.<ID>.tab`. The validated 8 packs passed installation through the real PetroLab NDJSON service in the independent core integration checkout: each first install succeeded, exact re-install was a no-op, query returned 178 total analyses and 153 usable SiO2 numeric axes; 4/5 phlogopite TiO2 cells and the 18 garnet K2O cells remained censored, spinel Fe2O3 remained source-derived. This is service entry-point acceptance, not Windows/MSI/UI acceptance.

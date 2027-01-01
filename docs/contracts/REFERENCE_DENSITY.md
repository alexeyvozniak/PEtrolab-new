# Reference-only binary count-grid prototype

This is a distinct, explicit overview mode for an exact reference selection
whose eligible point count exceeds the normal 2,000-point overlay limit.
The existing point limit and point-overlay behavior are unchanged. The grid
is a count of **reported observations**, not independent samples, estimated
probability density, or synthetic measurements.

## Service

Payload for `reference.density`: the same pinned `datasets`, exact
`filters` (including explicit domain if project domain is unknown), two
raw measured `axes` (field, unit), and fresh `project_query` /
`project_projection` as `reference.project`. Optional `bins`: integer
square grid, 8–128, default 32. Only a binary linear plot without geometric
fields; calculated axes, isotope-derived axes, ternary, REE/spider,
unknown/source-derived observation scope and geometric fields are rejected.
Explicit null normalization (the real desktop binary serialization) equals omission; non-null normalization is rejected. Do not pass log or manual-range transformations. The caller must enforce
this UI limitation.

`reference.density` validates selected immutable releases, exact project
projection hash, domain and raw units/iron reporting using the ordinary
scientific projection rules. It never trusts provided coordinates. The same
exact standard pair predicate determines eligible reference observations.
Both axes must be uniquely reported, measured, numeric, unqualified,
and have matching method/measurement-set context. No ND substitution, unit
conversion, false method-equivalence claim, sampling, smoothing or estimates.
Measured and aggregate records are separate explicit selection scopes.

Result fields:
- `display_mode:"reference_density_count_grid"`,
  `sampling:"none"`, `is_measurement_points:false`, explicit legend text.
- `bounds` exact per-axis min/max including existing project points and all
  eligible reference observations; `ticks` / `project_points` same shared
  linear normalization as ordinary binary overlay; constant axis at 0.5.
- `binning`: square dimensions, normalized [0,1] coordinate space;
  each interval left-closed/right-open, final bin includes maximum. Cell
  coordinates `x,y` are integer zero-based; display edges in normalized
  units are `x/bins_x` to `(x+1)/bins_x`, analogous y (origin at min values).
- `cells:[{x,y,count}]` contains occupied cells only, exact combined counts.
  `dataset_counts` includes the same sparse cells per pinned dataset release,
  domain and observation kind, exact selected/eligible/excluded counts, per-axis
  status counts and exact row counts by exclusion reason (reasons can overlap;
  never sum as a disjoint count). Dataset DOI breakdown exact when it fits
  the bounded 512-key limit, otherwise null with explicit warning.
- `total`, `plottable_total`, `excluded_count`: exact and conserved.
  `sum(cells.count) == plottable_total`. Dataset count sums match totals.
- `dataset_metadata`, raw project axis definitions, domain scope, warnings,
  source/redistribution proof, explicit versioned discovery filter if selected,
  `density_sha256` hashes complete response before the hash field.
- 2,000,000 selected record cap across datasets, 24 MiB response cap,
  exact binned result only; refuse and ask to narrow scope rather than sample.

If eligible population does not exceed ordinary point limit, return
`REFERENCE_DENSITY_NOT_REQUIRED` with exact total and eligible count.
If it exceeds scan limit, return `REFERENCE_DENSITY_LIMIT`. The user must
choose density explicitly; never silently replace points.

`reference.density_rows`: same request and bins + exact `density_sha256`,
integer `x,y`, optional pinned `dataset:{dataset_id,version}`, `limit`
(default 100, max 1000), `offset` (default 0). Revalidate current pinned
data and project; if hash differs, fail. Returns exact total records in
that cell and selected scope, page of original reported source records with
raw tokens, matched axes, exact IDs, source locator, DOI, and discovery
metadata. Stable order = pinned dataset ordering then immutable record ID
order. No fabricated point markers, nearest-centroid values, or
synthetic data.

`reference.density_export`: same request + `density_sha256`, `output_path`
(.json). Revalidate whole density, enforce the same authoritative license
allowlist, publish only new file with complete density provenance.
Unknown-license data remains locally inspectable; no export.

## UI integration (separate tested candidate)

UI offers a clearly marked opt-in **«Плотность справочных наблюдений»**
only after point limit blocks the raw overlay. The UI renders rectangular count cells,
with an explicit count legend and source filters, not points or probabilistic
smoothing. Keep user project points selectable as before. Click a reference
cell opens exact source rows and provenance; do not make a cell an analysis
or selection item. Use common returned ticks/bounds, not rounded labels, and
display degenerate-axis caveat. Preserve license checks for all exported
graphics and report current backend hash; if a layer is density, do not export
or save it with existing point-overlay APIs. Saved density plot integration / graphical export remain explicitly blocked. Dedicated JSON export and source inspection are implemented. Production Chromium viewport checks with actual Python transport and licensed public Cr-spinel data passed; the native Tauri picker/transport was substituted for QA. Native Windows acceptance is not claimed.

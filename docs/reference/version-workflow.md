# Explicit version-aware literature library

The backend already stores immutable independent releases. A revision with the
same dataset ID and a new version is installed without replacing the old
version. Raw source SHA, data SHA and content SHA remain independently pinned.
Neither version strings nor apparent compatibility establish a scientifically
preferred release.

## Catalog
- Choose a single exact dataset version to browse its observations and counts.
- When more than one release of a dataset is installed, the general catalog
  offers one explicit version choice for each such ID. The total is not shown
  until each ambiguous group is resolved. Other unambiguous datasets remain in
  the scope. It calls ordinary `reference.coverage` with exact selected
  dataset/version selectors; no frontend scientific aggregation. Filter
  suggestions retain the union of documented names but omit counts when the
  scope is not resolved, avoiding duplicate version sums. Counts after
  resolution come from the backend.
- If a prior explicit choice is no longer available, no replacement is made.
  Select an available version again or reset the version choices.
- The evidence card displays the source's declared reason and change
  description, date, exact parent dataset/version/data SHA, match or missing /
  conflicting parent SHA status, applicable author APFU or elemental table
  evidence, DOI and license. Matching parent SHA confirms the linkage to that
  installed release, not independent review of every scientific claim.
- `revision_parent` is source metadata, not a rule that marks a version latest
  or substitutes it. Evidence fields are visible text/validated links only.

## Plotting
- A checkbox is a deliberate exact-version choice. Another version of that
  ID replaces it in the current selection, pauses an active literature layer,
  and requires the explicit **Показать литературу** action before comparison.
  Saved layouts and presets are not rewritten.
- **Все подходящие** never selects another revision of a multi-version ID,
  even if only that other version is compatible with current axes. An already
  explicitly chosen compatible version remains eligible for inclusion. A
  selected incompatible prior version is not silently switched.
- Distinct dataset IDs with identical data SHA cannot be selected together
  through the checkbox list; existing backend duplicate and one-version-per-ID
  guards remain authoritative. Nonidentical source overlap is always a warning,
  not automatic deduplication.
- Installation/refresh does not change pinned version selection or saved plots.
  Keep older pinned datasets available to reopen old layouts.

## Verified actual Maronia comparison
PANGAEA 922960 original snapshot and audited total-Fe revision: same 123
reported natural analyses and raw TSV, changed canonical Fe representation
only. Old exact TiO2–Al2O3 plot retains 119 eligible points and the same
saved projection hash. FeOt–TiO2 yields old 0 versus revised 123. A combined
same-ID selection is rejected; general coverage before choosing one version
has no doubled total. Production Chromium verified explicit selection/
switching, source evidence, old pinned reopen and no project/source mutation
at 1280×900 and 1024×768 with actual Python service; native Windows is not
claimed.

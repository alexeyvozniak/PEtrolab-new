# Rocks: synthetic acceptance fixtures

All five analyses, names and concentrations are invented exclusively for testing.
They are **not** geological reference data or a classifier training set. Common
source label `QA-17` is intentional. The explicit test decisions make two
distinct physical Samples, QA Kola and QA Tuff. QA-T2 has no confirmed Sample.
Kola XRF and EDS refer to the same Sample but different analytical material;
a method name alone does not determine the domain. The two Kola XRF rows carry
conflicting reported rock labels, preserved separately with source cells.
The altered tuff's observed rock and inferred protolith are separate decisions.

Run from repository root with project Python dependencies installed:

    python scripts/run_rocks_acceptance.py

For the isolated pre-core fixture branch only:

    python scripts/run_rocks_acceptance.py --legacy-only

The unqualified release gate fails if integrated cases were skipped.

Every test starts with its own v25 project in a temporary directory, using the
normal importer and explicit researcher assignments. No real project is used.

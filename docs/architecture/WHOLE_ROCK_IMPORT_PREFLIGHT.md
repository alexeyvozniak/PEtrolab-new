# Whole-rock import preflight (test branch)

When reviewing an Excel block, ask **what was measured**; do not infer this from an XRF or ICP-MS method, a rock name, units, the absence of a mineral or an elemental range. Importing without a decision remains valid and produces `unknown`, not a whole-rock record. Declaring a domain neither creates a Sample nor accepts a Rock Type.

## Workspace API

1. Read `active.plan` from the existing import workspace. Filter `planned_records` by `block_id`. Each has a stable preview ID, sheet, source row (or physical source column in transposed mode), identity, sample evidence, original measured values, per-cell reported rock names (`reported_rocks`), and an Analysis domain. `reported_rock` is populated only for one nonblank mapped Rock field; competing observations are not collapsed. Record order is not an identifier.
2. Show the selected records and count. Send `import.workspace.apply_decision` with existing workspace ID, source ID and expected revision. Decision example:

   ```json
   {"kind":"analysis_domain","block_id":"<current block id>","scope_fingerprint":"<domain_scope_fingerprint from block_summaries>","preview_ids":["<visible preview id>"],"domain":"whole-rock","author":"<analyst>","basis":"Powder aliquot in signed laboratory protocol"}
   ```

   Domain options: `whole-rock`, `mineral`, `other`, `unknown`. Whole-block confirmation sends the exact list, not a wildcard; mixed blocks can be qualified in subsets. Clearing a subset sets it back to unknown. Inspect `analysis_domain_counts` on both plan summary and each enabled block. Those are Analysis counts, not Sample counts.
3. Review and commit with ordinary import permissions, unit checks and duplicate checks. In one transaction, source, recipe, raw metadata, Analysis and measurements are saved, followed by domain revision 1 for confirmed Analysis IDs; unknown creates no annotation. Raw token/cell pairs, source ID, row/column and batch ID remain unchanged. Two aliquots of a Sample remain two Analyses. Keep them separate unless an independently validated comparison explicitly specifies how to aggregate.
4. The decision is bound to the exact file bytes, block definition, annotations, ordered record identities, methods and assigned Sample IDs. Any relevant edit requires new review, not auto-reapplication. To recover a stale mixed block, reset the entire current block to unknown and requalify the intended subsets. Saved domain decisions cannot be replayed automatically on a different file.
5. Opening a database claiming registry migration 27 without its registry/domain tables and views refuses it; import never repairs missing scientific history by guessing. Retraction and later manual revision use the separate project-level registry service.

This is the backend contract. It does not claim that a production desktop control, a whole-rock diagram, or verification on a real laboratory project is delivered here.

Current main uses migration 26 for publication links; the merged Rocks registry
and cohort receipt are 27 and 28. The old Rocks pilot used 26 and 27. The
combined build recognizes that pilot only by its full history and exact Rocks
schema objects. It takes a backup before adding publication links and moves the
two history records in the same transaction, without rewriting research data.
Unknown or partial schemas are not guessed or repaired.

---
name: videoforge-quality
description: Audit a VideoForge cut for wrong claims, weak pictures, timing problems and missing assets.
---

# Review the cut

1. `run_quality_control` lists missing assets, cut-off narration, recordings that may not match their line, held frames and reused pictures.
2. `inspect_visuals` checks pictures that have not been checked. Results are in each shot's `concerns`.
3. `verify_claims` compares the narration with the sources. Results are in `review` from `get_project`. Doubtful claims from the research are in `dossier.claims`.
4. `fix_flagged` redraws shots with concerns, at most twice each.

Then look and listen yourself. The local vision model overlooks small errors, and claim checks only know the supplied sources.

- Does the first half minute make you want the answer?
- Is any point made twice?
- Is each character recognisable in every chapter?
- Does any picture contradict its line, or contain writing?
- Do three shots in a row share the same distance and action?
- Does the page text promise only what the film shows?

Report blockers and suggestions separately, with shot number, reason and proposed fix. A clean list does not prove the film is right.

# Volume Segmentation Evaluation Rubric

Evaluate the segmentation over the full sampled stack, not from one favorable slice.

Inputs are: (1) a raw-CT contact sheet, (2) the matching mask contact sheet, and (3) a ground-truth/result comparison for slice 380 when available. Read `evals/volume_metrics.json` for the exact sampled slices and statistics.

For every sampled slice, inspect all corners, borders, lattice cells, thin struts, and junctions. Identify missing cells, missing/disconnected struts, false-positive material, speckle, holes, and abrupt quality changes between slices. Distinguish a real low-density strut visible in raw CT from background noise; disclose uncertainty where raw CT is ambiguous.

## Scoring

- **5:** All sampled slices agree with available ground truth and raw evidence; connectivity is preserved with no meaningful false positives or negatives.
- **4:** Consistently excellent across the stack, with only minor boundary-level errors and no missing cell, junction, or expected connection.
- **3:** Main 3D lattice topology is recognizable, but one or more sampled slices contain noticeable missing/disconnected struts, a missing cell/region, or moderate artifacts.
- **2:** Repeated or large structural omissions, substantial extra material, or connectivity failures across multiple stack regions.
- **1:** Most sampled slices have major structural failure or excessive noise.
- **0:** Blank, unrelated, or unusable result.

## Mandatory rules

- Cap at **3** if any complete lattice cell/region is absent or several expected struts are disconnected.
- Cap at **2** if those failures recur across multiple separated stack regions or break global topology.
- Do not infer pixel-perfect agreement from contact sheets. State that quantitative overlap requires pixel-aligned ground-truth masks for the complete volume.
- Base the final score on the weakest recurring structural behavior, not the best slice and not a simple average.

Return only valid JSON with exactly: `reasoning`, `score`, `slices_with_concerns`, and `limitations`. Score must be an integer from 0 through 5.

---
name: visualize-lattice-defects
description: Publish completed junction and strut scan outputs together as one interactive Crosshair dashboard with a shared registered 3D lattice, both finding layers, separate count charts, and a combined summary. Use after scan-lattice when both junction_scan_r* and strut_scan_r*_c* result pairs exist in one output directory.
---

# Visualize Lattice Defects

Combine existing junction and strut findings spatially without rescanning, changing classifications, or creating a unified manifest.

## Workflow

1. Read the `crosshair` skill completely.
2. Confirm the directory contains both scan types. If one is missing, stop and use `visualize-junction-defects` or `visualize-strut-defects` instead.
3. Let the publisher infer reviewed/final parameters only when unambiguous, or pass the selected sweep values explicitly:

   ```powershell
   python -m project_crosshair.visualize_lattice_defects <scan-dir> --snapshot --interactive
   ```

   Optional selectors are `--junction-radius <R>`, `--strut-radius <R>`, `--cap-voxels <C>`, `--registered-json "<path>"`, and `--volume "<path>"`. Keep the command open while using the click-to-inspect viewer; stop it with Ctrl+C.
4. Preserve junction classifications from `junction_defect_classification.json`. Preserve raw strut CSV status and load reviewed `systematic_missing`, `missing`, and `broken` defects from `strut_defect_classification.json`. Keep omitted non-present struts in the review queue rather than counting them as defects; accept legacy systematic/stochastic issue files only as a compatibility fallback.
5. Inspect the snapshot. Confirm that junction nodes and strut lines align in the same registered frame, each legend layer toggles cleanly, separate count charts are readable, and the shared summary records all selected parameters.
6. Report the Crosshair URL, junction radius, strut radius, cap, classification sources, junction finding count, the three reviewed strut defect counts, the strut review-queue count, `<scan-dir>/crosshair/`, and snapshot path.

## Display Contract

Create a 3x2 view: the integrated 3D lattice and an on-demand cropped axial CT page stack side by side, junction and strut count charts side by side, and a full-width shared summary. Every junction and strut classification, including present elements, must be clickable in `--interactive` mode. Keep large source arrays file-backed. Never describe an unreviewed candidate as a confirmed defect.

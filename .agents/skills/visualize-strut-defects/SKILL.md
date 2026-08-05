---
name: visualize-strut-defects
description: Publish strut-scan outputs as an interactive Crosshair dashboard with exact registered endpoints, reviewed systematic-missing, missing, and broken defects, an unreviewed measurement queue, a count chart, and a summary. Use for strut-only defect visualization when a directory contains strut_scan_r*_c*.csv and matching summary JSON files.
---

# Visualize Strut Defects

Publish one strut scan without modifying scan outputs or creating classification data.

## Workflow

1. Read the `crosshair` skill completely.
2. Inspect the scan directory. Use explicit parameters when supplied; otherwise let the publisher infer final parameters from `lattice_scan_report.md` or the sole available pair. Do not guess among sweep results.
3. Run from the repository root:

   ```powershell
   python -m project_crosshair.visualize_strut_defects <scan-dir> --snapshot --interactive
   ```

   Add `--radius <R> --cap-voxels <C>` to select a sweep result, `--registered-json "<path>"` when lattice provenance is unavailable, and `--volume "<path>"` when the CT volume cannot be inferred. Keep the command open while using the click-to-inspect viewer; stop it with Ctrl+C.
4. Preserve CSV `present` / `missing` / `partial` as raw measurement status. Load reviewed defect classes from `strut_defect_classification.json`: `systematic_missing`, `missing`, and `broken`. Leave omitted non-present measurements in the review queue, outside defect counts. When no manifest exists, legacy systematic/stochastic issue files are normalized for compatibility, but do not infer broken defects from raw partials.
5. Inspect the snapshot. Confirm that highlighted struts use their true registered endpoints, findings stand out from present geometry, axes use voxel units, and counts are readable.
6. Report the Crosshair URL, radius, cap, classification source, the three reviewed defect counts, the review-queue count, `<scan-dir>/crosshair/`, and snapshot path. State when no manifest was available and preserve the detector sensitivity warning.

## Display Contract

Create a 2x2 view: the registered 3D strut lattice at upper left, an on-demand cropped axial CT page stack at upper right, reviewed defect counts below left, and the scan summary below right. Every display group, including present and unreviewed struts, must be clickable in `--interactive` mode. Include strut ID, endpoint junction IDs, midpoint, minimum intensity, dark-segment count, raw status, defect classification, display state, issue, reason, related junction, and review note in hover text.

---
name: visualize-strut-defects
description: Publish strut-scan outputs as an interactive Crosshair dashboard with exact registered endpoints, present struts, highlighted missing and partial candidates, optional systematic or stochastic issue labels, a count chart, and a summary. Use for strut-only defect visualization when a directory contains strut_scan_r*_c*.csv and matching summary JSON files.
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
4. Use CSV status for present, missing, and partial struts. Enrich listed IDs from `strut_scan_systematic_*.json` and `strut_scan_stochastic_*.json`; leave all unlisted missing or partial struts as candidates.
5. Inspect the snapshot. Confirm that highlighted struts use their true registered endpoints, findings stand out from present geometry, axes use voxel units, and counts are readable.
6. Report the Crosshair URL, radius, cap, issue files used, displayed counts, `<scan-dir>/crosshair/`, and snapshot path. State when no issue files were available and preserve the detector sensitivity warning.

## Display Contract

Create a 2x2 view: the registered 3D strut lattice at upper left, an on-demand cropped axial CT page stack at upper right, strut counts below left, and the scan summary below right. Every strut classification, including present struts, must be clickable in `--interactive` mode. Include strut ID, endpoint junction IDs, midpoint, minimum intensity, dark-segment count, raw status, classification, and issue name in hover text.

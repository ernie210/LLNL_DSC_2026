---
name: visualize-junction-defects
description: Publish junction-scan outputs as an interactive Crosshair dashboard with the registered 3D lattice, merged junction nodes, reviewed systematic or isolated findings, candidates, a count chart, and a summary. Use for junction-only defect visualization when a directory contains junction_scan_r*.csv and matching summary JSON files.
---

# Visualize Junction Defects

Publish one junction scan without modifying its CSV, summary, report, registered JSON, or classification manifest.

## Workflow

1. Read the `crosshair` skill completely.
2. Inspect the scan directory. Use an explicit radius when the user supplies one; otherwise let the publisher infer the baseline from `junction_defect_classification.json`, the final radius in `lattice_scan_report.md`, or the sole available scan. Do not guess when a sweep remains ambiguous.
3. Run from the repository root:

   ```powershell
   python -m project_crosshair.visualize_junction_defects <scan-dir> --snapshot --interactive
   ```

   Add `--radius <R>` to select a sweep result, `--registered-json "<path>"` when lattice provenance is unavailable, and `--volume "<path>"` when the CT volume cannot be inferred. Keep the command open while using the click-to-inspect viewer; stop it with Ctrl+C.
4. Treat the existing `junction_defect_classification.json` as the reviewed source when present. Without it, keep dark nodes labelled as candidates.
5. Inspect the saved snapshot. Confirm that nodes and struts share a coordinate frame, findings stand out, labels distinguish reviewed defects from candidates, axes use voxel units, and counts are readable.
6. Report the Crosshair URL, radius, classification source, displayed counts, `<scan-dir>/crosshair/`, and snapshot path. State plainly when registered geometry or reviewed classifications were unavailable.

## Display Contract

Create a 2x2 view: the registered 3D lattice at upper left, an on-demand cropped axial CT page stack at upper right, junction counts below left, and the scan summary below right. Every junction classification, including present nodes, must be clickable in `--interactive` mode. Keep large source arrays file-backed and include junction ID, coordinates, intensity, degree, component size, classification, region, and review note in hover text.

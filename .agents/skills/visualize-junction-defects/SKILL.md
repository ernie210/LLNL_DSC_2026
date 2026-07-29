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
   python -m project_crosshair.visualize_junction_defects <scan-dir> --snapshot
   ```

   Add `--radius <R>` to select a sweep result and `--registered-json "<path>"` when provenance is unavailable.
4. Treat the existing `junction_defect_classification.json` as the reviewed source when present. Without it, keep dark nodes labelled as candidates.
5. Inspect the saved snapshot. Confirm that nodes and struts share a coordinate frame, findings stand out, labels distinguish reviewed defects from candidates, axes use voxel units, and counts are readable.
6. Report the Crosshair URL, radius, classification source, displayed counts, `<scan-dir>/crosshair/`, and snapshot path. State plainly when registered geometry or reviewed classifications were unavailable.

## Display Contract

Create a 2x2 view: a wide registered 3D lattice on the first row, junction counts below left, and a scan summary below right. Keep all large arrays file-backed and include junction ID, coordinates, intensity, degree, component size, classification, region, and review note in hover text.

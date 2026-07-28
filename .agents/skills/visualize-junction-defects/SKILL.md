---
name: visualize-junction-defects
description: Publish scan-junction outputs as an interactive Crosshair dashboard with the registered 3D lattice, all merged junction nodes, highlighted systematic and isolated findings, and a defect-count bar graph. Use after the scan-junctions skill, or when given a directory containing junction_scan_r*.csv and junction_scan_r*_summary.json files that should be explored in 3D.
---

# Visualize Junction Defects

Turn one completed junction-scan directory into a live, inspectable Crosshair
view. Keep the scan CSV, summary, report, and registered JSON unchanged.

## Inputs

Require `junction_scan_r<R>.csv` and `junction_scan_r<R>_summary.json` in one
scan output directory. Default to radius 8. Prefer the baseline radius recorded
in `junction_defect_classification.json` when it exists.

Use `junction_defect_classification.json` when present. It is the source of
reviewed labels for systematic regions and confirmed, rejected, or unresolved
candidates. Without it, show component-size-one dark nodes as isolated
*candidates* and all other dark nodes as other dark *candidates*. Never relabel
unreviewed candidates as confirmed defects.

The publisher reads the registered JSON path from summary provenance. For older
outputs, read the Registered JSON line in `junction_scan_report.md` and pass that
path with `--registered-json`. Without a registered JSON the dashboard can show
nodes, but not real struts.

## Workflow

1. Read the `crosshair` skill completely before driving the display.
2. Inspect the scan directory and choose the baseline radius.
3. If the scan review classified findings but did not write a manifest, write
   `junction_defect_classification.json` from the reviewed report:

   ```json
   {
     "schema_version": 1,
     "alignment_verdict": "PASS",
     "baseline_radius": 8,
     "systematic_regions": [
       {"name": "region name", "junction_ids": [1, 2], "review_note": "evidence"}
     ],
     "confirmed_missing_junctions": [
       {"junction_id": 9, "review_note": "slice evidence"}
     ],
     "rejected_candidates": [],
     "unresolved_candidates": []
   }
   ```

4. Run the reusable publisher from the repository root:

   ```powershell
   python -m project_crosshair.visualize_junction_defects <scan-output-dir> --radius 8 --snapshot
   ```

   Add `--registered-json "<path>"` when the summary has no registered-lattice
   provenance. The publisher writes derived reference CSVs and the verification
   snapshot under `<scan-output-dir>/crosshair/`; it never overwrites scan
   inputs.

5. Inspect the saved snapshot. Confirm that the strut wireframe and nodes share
   a coordinate frame, highlighted findings stand out, legend labels distinguish
   reviewed defects from candidates, bar counts are readable, and axes show
   voxel units.
6. Report the Crosshair URL, radius, classification source, displayed counts,
   generated-data directory, and snapshot path. State plainly if no wireframe
   was available or counts remain unreviewed.

## Display contract

Create one 2?2 Crosshair view: a wide 3D lattice panel across the first row, a
bar graph of non-present junction findings in the lower-left, and a markdown
summary in the lower-right. Use file references for node and strut arrays,
preserve 3D data aspect ratio, and include junction ID, coordinates, intensity,
degree, component size, classification, region, and review note in hover text.

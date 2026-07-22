---
name: reason-about-lattice-3d
description: Build a traceable, interactive Crosshair 3D visual-reasoning analysis from lattice CT TIFF stacks, segmentation masks, skeletons, registered design graphs, and structural defect results. Use when asked to visualize a lattice in 3D, compare raw/segmented/skeletonized data, inspect spatial defects interactively, or create the Part 2 Visual Reasoner report.
---

# Reason About a Lattice in 3D

## Workflow

1. Confirm the raw TIFF, segmented TIFF, registered JSON, and structural-defect JSON describe the same specimen.
2. Run `src/visual_reasoner_3d.py RAW_TIF MASK_TIF REGISTERED_JSON STRUCTURAL_JSON OUTPUT_DIR --downsample 5 --reviewed-annotations-json evals/structural_review/full_lattice_defect_sheet.json`.
3. Inspect `raw_segmentation_skeleton_comparison.png`, `combined_3d_views.png`, and `registered_defect_map_3d.png`.
4. Cross-check important 3D candidates against `evals/structural_review/full_lattice_defect_sheet.png` and the raw CT. Never call a faint strut missing solely because it is absent from the thresholded mask.
5. Report defect class, registered strut and junction IDs, spatial location, raw-density evidence, segmentation support, and uncertainty.

## Interactive Crosshair review

1. If `mcp__crosshair__*` tools are unavailable, tell the user to run `powershell -ExecutionPolicy Bypass -File scripts/setup_crosshair.ps1` and restart Codex from the repository root.
2. Run `scripts/build_crosshair_3d_data.py` after analysis outputs change.
3. Call `get_workspace`, then `open_ui`, and create a 2x3 view named `Part 2 — Interactive 3D Structural Review`.
4. Create a Plotly `scatter3d` panel spanning two rows and two columns. Reference Parquet columns under `reports/part2_visual_reasoner/crosshair_data/`; never inline the point arrays.
5. Show segmented material as translucent blue markers, skeleton centerlines as green markers, registered expected struts as thin gray lines, reviewed missing struts as red lines, and reviewed disconnected struts as orange lines. Include hover labels from each reviewed Parquet file.
6. Add a defect-count panel and a short markdown panel explaining orbit, zoom, hover, and legend toggles.
7. Call `snapshot(panel_id=...)` and verify geometry is visible before reporting success. A full-view snapshot may occur before WebGL finishes; retry the 3D panel directly.

## Reasoning rules

- Treat the TIFF pages as one 3D volume, not independent images.
- Use 3D views for spatial context and 2D slices for confirmation.
- Distinguish segmentation failure from physical material absence.
- Treat the registered design as expected topology, not voxel-perfect ground truth.
- Preserve the downsample factor and all input paths in the report.
- Keep missing, disconnected, and cut-short classifications separate.

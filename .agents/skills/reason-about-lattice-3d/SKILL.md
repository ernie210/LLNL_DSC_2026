---
name: reason-about-lattice-3d
description: Build a traceable, interactive Crosshair 3D visual-reasoning analysis from lattice CT TIFF stacks, segmentation masks, skeletons, registered design graphs, and structural defect results. Use when asked to visualize a lattice in 3D, compare raw/segmented/skeletonized data, inspect spatial defects interactively, or create the Part 2 Visual Reasoner report.
---

# Reason About a Lattice in 3D

## Workflow

1. Confirm the raw TIFF, segmented TIFF, registered JSON, and structural-defect JSON describe the same specimen.
2. Run `evals/evaluate_structural_defects.py RAW_TIF REGISTERED_JSON --output-dir evals/structural_review --material-threshold THRESHOLD --batch-size 128`. Add `--segmentation-volume MASK_TIF` or `--skeleton-volume SKELETON` when full-resolution, shape-matched evidence is available. Do not use a downsampled skeleton with full-resolution graph coordinates.
3. Run `evals/render_enhanced_structural_reviews.py RAW_TIF evals/structural_review/structural_defects.json evals/structural_review/enhanced_sheets`.
4. Run `src/visual_reasoner_3d.py RAW_TIF MASK_TIF REGISTERED_JSON STRUCTURAL_JSON OUTPUT_DIR --downsample 5 --reviewed-annotations-json evals/structural_review/full_lattice_defect_sheet.json`.
5. Inspect `raw_segmentation_skeleton_comparison.png`, `combined_3d_views.png`, `registered_defect_map_3d.png`, and the class-specific review sheets.
6. Cross-check important 3D candidates against the raw CT. Never call a faint strut missing solely because it is absent from the thresholded mask.
7. Report topology class, enhanced class and flags, registered IDs, spatial location, support/gap evidence, density and thickness ratios, and uncertainty.

## Interactive Crosshair review

1. If `mcp__crosshair__*` tools are unavailable, tell the user to run `powershell -ExecutionPolicy Bypass -File scripts/setup_crosshair.ps1` and restart Codex from the repository root.
2. Run `scripts/build_crosshair_3d_data.py` after analysis outputs change.
3. Call `get_workspace`, then `open_ui`, and create a 2x3 view named `Part 2 — Interactive 3D Structural Review`.
4. Create a Plotly `scatter3d` panel spanning two rows and two columns. Reference Parquet columns under `reports/part2_visual_reasoner/crosshair_data/`; never inline the point arrays.
5. Show segmented material as translucent blue markers, skeleton centerlines as green markers, and registered expected struts as thin gray lines. Show reviewed candidates by enhanced class: missing red, cut short magenta, disconnected orange, low density purple, thin yellow, and uncertain gray. Include support, density ratio, thickness ratio, and gap count in hover labels.
6. Initialize the Plotly scene with a TIFF-aligned orthographic camera: `eye={"x": 0, "y": 0, "z": 2.2}`, `up={"x": 0, "y": 1, "z": 0}`, `projection={"type": "orthographic"}`, and `yaxis.autorange="reversed"`. This keeps TIFF columns increasing to the right and TIFF rows increasing downward when the camera is reset. Do not flip the underlying voxel or registered-design X coordinates.
7. Add a defect-count panel and a short markdown panel explaining orbit, zoom, hover, legend toggles, and that resetting the camera restores the TIFF-page orientation.
8. Call `snapshot(panel_id=...)` and verify geometry is visible before reporting success. A full-view snapshot may occur before WebGL finishes; retry the 3D panel directly.

## Reasoning rules

- Treat the TIFF pages as one 3D volume, not independent images.
- Use 3D views for spatial context and 2D slices for confirmation.
- Distinguish segmentation failure from physical material absence.
- Treat the registered design as expected topology, not voxel-perfect ground truth.
- Preserve the downsample factor and all input paths in the report.
- Keep missing, disconnected, and cut-short classifications separate.
- Treat repeated short CT gaps as ambiguous imaging evidence, not a structural defect by themselves; retain their neutral gap measurements.
- Treat `classification` as the backward-compatible topology label and `enhanced_classification` plus `secondary_flags` as the richer multi-feature result.
- Do not claim low density or thinness as calibrated ground truth until ratio thresholds have been checked against verified healthy and defective struts from the same acquisition.

---
name: reason-about-lattice-3d
description: Build a traceable 3D visual-reasoning analysis from lattice CT TIFF stacks, segmentation masks, skeletons, registered design graphs, and structural defect results. Use when asked to visualize a lattice in 3D, compare raw/segmented/skeletonized data, identify spatial defects, or create the Part 2 Visual Reasoner report.
---

# Reason About a Lattice in 3D

## Workflow

1. Confirm the raw TIFF, segmented TIFF, registered JSON, and structural-defect JSON describe the same specimen.
2. Run `src/visual_reasoner_3d.py RAW_TIF MASK_TIF REGISTERED_JSON STRUCTURAL_JSON OUTPUT_DIR --downsample 5 --reviewed-annotations-json evals/structural_review/full_lattice_defect_sheet.json`.
3. Inspect `raw_segmentation_skeleton_comparison.png`, `combined_3d_views.png`, and `registered_defect_map_3d.png`.
4. Cross-check important 3D candidates against `evals/structural_review/full_lattice_defect_sheet.png` and the raw CT. Never call a faint strut missing solely because it is absent from the thresholded mask.
5. Report defect class, registered strut and junction IDs, spatial location, raw-density evidence, segmentation support, and uncertainty.

## Reasoning rules

- Treat the TIFF pages as one 3D volume, not independent images.
- Use 3D views for spatial context and 2D slices for confirmation.
- Distinguish segmentation failure from physical material absence.
- Treat the registered design as expected topology, not voxel-perfect ground truth.
- Preserve the downsample factor and all input paths in the report.
- Keep missing, disconnected, and cut-short classifications separate.

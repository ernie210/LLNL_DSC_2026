# Part 2: 3D Lattice Visual Reasoner Report

## Objective

Compare the raw CT stack, segmentation, extracted skeleton, and registered design in 3D to identify missing, disconnected, and cut-short lattice struts while retaining traceable slice-level evidence.

## Volume summary

| Item | Value |
| --- | --- |
| Original CT shape | (761, 815, 837) |
| 3D analysis shape | (153, 163, 168) |
| Downsample factor | 5 |
| Segmented fraction | 13.1375% |
| Skeleton voxels | 125,783 |
| Registered design struts | 18,468 |
| Missing candidates | 481 |
| Disconnected candidates | 464 |
| Cut-short candidates | 66 |
| Intermittent candidates | 167 |
| Low-density candidates | 261 |
| Thin candidates | 516 |

## Comparative 3D evidence

![Raw, segmented, skeletonized, and combined comparison](raw_segmentation_skeleton_comparison.png)

![Combined viewpoints](combined_3d_views.png)

![Registered 3D defect map](registered_defect_map_3d.png)

## Interpretation protocol

1. Use raw CT planes to confirm faint physical material before calling a strut absent.
2. Use the segmentation surface to locate holes and material selected by the threshold.
3. Use the skeleton/design overlay to test centerline and junction connectivity.
4. Use registered colored segments as candidates: red is missing, magenta is cut short, orange is disconnected, cyan is intermittent, purple is low density, yellow is thin, and gray is uncertain.
5. Confirm important candidates in the maintained full-lattice 2D sheet before reporting them as defects.

## Limitations

- Full-volume rendering and skeletonization are downsampled; candidate classification remains based on the full-resolution CT structural scan.
- The design graph supplies expected topology but is not complete voxel-wise material ground truth.
- Occlusion can hide internal defects, so two 3D viewpoints and targeted 2D evidence are both required.

Detailed metrics are in [metrics.json](metrics.json). The Part 1 full-resolution structural evidence remains in `evals/structural_review`.

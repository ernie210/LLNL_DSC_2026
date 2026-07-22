# Part 2: 3D Lattice Visual Reasoner Report

## Objective

Compare the raw CT stack, segmentation, extracted skeleton, and registered design in 3D to identify missing, disconnected, and cut-short lattice struts while retaining traceable slice-level evidence.

## Volume summary

| Item | Value |
| --- | --- |
| Original CT shape | (761, 815, 837) |
| 3D analysis shape | (127, 136, 140) |
| Downsample factor | 6 |
| Segmented fraction | 12.9231% |
| Skeleton voxels | 93,344 |
| Registered design struts | 18,468 |
| Missing candidates | 481 |
| Disconnected candidates | 464 |
| Cut-short candidates | 66 |

## Comparative 3D evidence

![Raw, segmented, skeletonized, and combined comparison](raw_segmentation_skeleton_comparison.png)

![Combined viewpoints](combined_3d_views.png)

![Registered 3D defect map](registered_defect_map_3d.png)

## Visual-reasoning findings

The visual-reasoning agent retained 41 reviewed candidates: 36 disconnected and 5 missing. The highest-confidence missing-strut candidates are:

| Slice | Strut IDs | Evidence |
| --- | --- | --- |
| 404 | 9778, 10003 | Registered-design expectation plus localized absence in the raw full-lattice slice |
| 499 | 13638, 13663, 13884 | Compact missing-strut cluster visible in the raw full-lattice slice and localized in the 3D defect map |

Slice 499 also contains disconnected candidate 13857, producing a mixed local cluster of three missing and one disconnected candidate. Reviewed candidates span slices 87 through 677, so they are not confined to one depth layer. The complete structured reasoning trace is in [visual_findings.json](visual_findings.json).

## Interpretation protocol

1. Use raw CT planes to confirm faint physical material before calling a strut absent.
2. Use the segmentation surface to locate holes and material selected by the threshold.
3. Use the skeleton/design overlay to test centerline and junction connectivity.
4. Use registered red, magenta, and orange segments as candidates: red is missing, magenta is cut short, and orange is disconnected.
5. Confirm important candidates in the maintained full-lattice 2D sheet before reporting them as defects.

## Limitations

- Full-volume rendering and skeletonization are downsampled; candidate classification remains based on the full-resolution CT structural scan.
- The design graph supplies expected topology but is not complete voxel-wise material ground truth.
- Occlusion can hide internal defects, so two 3D viewpoints and targeted 2D evidence are both required.

Detailed metrics are in [metrics.json](metrics.json). The Part 1 full-resolution structural evidence remains in `evals/structural_review`.

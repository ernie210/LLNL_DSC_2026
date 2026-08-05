---
name: optimize-ct-threshold
description: Compare candidate density thresholds for a 3D CT NumPy volume, save masks and a slice comparison, and recommend a threshold from foreground occupancy. Use when asked to optimize, compare, tune, or assess segmentation thresholds for a .npy CT dataset.
---

# Optimize CT Threshold

Compare thresholds reproducibly with the bundled script, then report the generated artifacts and the recommended threshold.

## Workflow

1. Confirm that the input is a three-dimensional `.npy` array.
2. Inspect the data range, choose three in-range candidates, and run `scripts/compare_thresholds.py INPUT OUTPUT_DIR --thresholds T1 T2 T3`. Add `--slice-index` and `--axis` when requested.
3. Read `threshold_comparison.json`. Recommend the candidate whose foreground fraction is closest to 10%, while clearly stating that this is a heuristic rather than ground-truth validation.
4. Return paths to the JSON summary, comparison image, and masks. Do not overwrite the input.

## Constraints

- Require every threshold to be finite and within the data range.
- Keep masks boolean and include voxel counts and fractions in the summary.
- Treat visual review or a supplied ground truth as stronger evidence than the occupancy heuristic.

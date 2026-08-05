# Lattice TIFF Segmentation Report

## Result

- Input: `C:\Users\ernes\Documents\DSI Project\llnl_data_science_challenge_2026\data\9x9x9_octet_lattice\9x9x9_octet_lattice.tif`
- Shape: (761, 815, 837); input dtype: >u2
- Method: global threshold selected through a three-iteration slice-feedback loop
- Selected threshold: 38474.050
- Iterations: 3 of 10 maximum
- Stopping reason: planned candidate set exhausted before safety limits (3 consecutive failures maximum)
- Foreground voxels: 66771772 (12.862494%)
- Background voxels: 452348183 (87.137506%)
- Slice-380 connected components: 259
- Largest slice component fraction: 27.959752%

## Artifacts

- [Executable segmentation script](segment_lattice.py)
- [Segmented TIFF mask](segmented_mask.tif)
- [Slice 380](slice_380.png)
- [Histogram](histogram.png)
- [Iteration feedback](iteration_feedback.png)
- [Iteration log](iteration_log.json)

## Limitations

Optimization uses visual/statistical feedback from slice 380; it does not constitute ground-truth validation of every slice. Global thresholding may miss spatially varying attenuation or very thin struts. The saved mask was reopened and its shape verified against the input.

## Current evaluation workflow

Use `evals/evaluate_volume.py` for a new random multi-slice pool and `evals/evaluate_structural_defects.py` for registered-design continuity over all 18,468 expected struts. The full-lattice sheet is the maintained structural review artifact.

- [Full-lattice defect sheet](../../../evals/structural_review/full_lattice_defect_sheet.png)
- [Strut-level structural results](../../../evals/structural_review/structural_defects.json)
- [Structural evaluation code](../../../evals/evaluate_structural_defects.py)

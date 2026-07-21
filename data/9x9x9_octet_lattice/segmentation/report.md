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

## Enhanced volume evaluation

A subsequent evaluation sampled 21 uniformly distributed slices across the full stack and included slice 380. The stricter volume rubric scored this segmentation **2/5** because low-density struts were repeatedly omitted or disconnected across multiple separated stack regions. Concern slices were 38, 76, 114, 152, 190, 228, 342, 380, 418, 456, 494, 532, 570, 608, 646, 684, and 722.

- [Volume-level evaluation result](../../../evals/result_segmentation_volume.json)
- [Volume metrics](../../../evals/volume_review/volume_metrics.json)
- [Raw CT contact sheet](../../../evals/volume_review/raw_contact_sheet.png)
- [Segmentation contact sheet](../../../evals/volume_review/mask_contact_sheet.png)

The earlier red intensity-difference overlay is superseded because it marked faint-but-visible material too aggressively. The current structural review follows all 18,468 expected struts in the registered design graph and tests whether CT material continues from junction to junction.

- [Structural defect gallery](../../../evals/structural_review/structural_defect_gallery.png)
- [Full-lattice defect sheet](../../../evals/structural_review/full_lattice_defect_sheet.png)
- [Strut-level structural results](../../../evals/structural_review/structural_defects.json)
- [Structural evaluation code](../../../evals/evaluate_structural_defects.py)

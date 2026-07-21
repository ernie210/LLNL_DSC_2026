# Non-Destructive Evaluation Report: Unit Cell

## Summary

The 256 x 256 x 256 simulated CT volume was segmented at a density threshold of 0.005 and skeletonized. All three arrays have compatible shapes. The mask occupies 4.3021% of the volume, and its 3,173-voxel skeleton provides a compact representation of lattice connectivity.

| Artifact | Shape | Data type | Metric |
| --- | --- | --- | --- |
| Raw CT volume | 256 x 256 x 256 | float32 | Mean intensity: 0.0005391 |
| Segmentation mask | 256 x 256 x 256 | bool | Foreground: 721,774 voxels (4.3021%) |
| Skeleton | 256 x 256 x 256 | bool | Centerline: 3,173 voxels |

The mean CT intensity inside the mask is 0.0116610, substantially above the volume-wide mean. This supports alignment between the thresholded mask and the high-density lattice material. The threshold result remains an algorithmic estimate and should be compared with ground truth before interpreting small discontinuities as physical defects.

## Visual Gallery

### View A: elevation 30 degrees, azimuth 45 degrees

![View A](view_a.png)

### View B: elevation 60 degrees, azimuth 45 degrees

![View B](view_b.png)

The translucent segmented surface shows the recovered material envelope; the red overlay is the extracted skeleton. Both views were rendered from the same compatible mask and skeleton arrays with a downsampling factor of two.

## Traceability

- Raw volume: `../../data/unitcell/unitcell.npy`
- Mask: `../../data/unitcell/segmentation_verified.npy`
- Skeleton: `../../data/unitcell/skeleton_verified.npy`
- Segmentation threshold: 0.005

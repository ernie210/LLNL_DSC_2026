"""Bounded, traceable threshold optimization for a lattice CT TIFF stack."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import tifffile
from skimage.filters import threshold_otsu
from skimage.measure import label


def evaluate(mask: np.ndarray) -> dict:
    components = label(mask, connectivity=2)
    counts = np.bincount(components.ravel())[1:]
    foreground = int(mask.sum())
    largest = int(counts.max()) if counts.size else 0
    fraction = foreground / mask.size
    connectivity = largest / foreground if foreground else 0.0
    score = connectivity - abs(fraction - 0.10)
    return {"foreground_pixels": foreground, "background_pixels": int(mask.size - foreground), "foreground_fraction": fraction, "connected_components": int(counts.size), "largest_component_pixels": largest, "largest_component_fraction": connectivity, "quality_score": score}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("input_tif", type=Path)
    args = parser.parse_args()
    input_path = args.input_tif.resolve()
    output_dir = input_path.parent / "segmentation"
    output_dir.mkdir(parents=True, exist_ok=True)
    volume = tifffile.memmap(input_path)
    if volume.ndim != 3 or volume.shape[0] <= 380:
        raise ValueError(f"Expected a 3D TIFF with axis-0 slice 380; received {volume.shape}")

    feedback_slice = np.asarray(volume[380])
    base = float(threshold_otsu(feedback_slice))
    thresholds = [base * 0.95, base, base * 1.05]
    log = []
    best = None
    failed_attempts = 0
    for iteration, threshold in enumerate(thresholds, start=1):
        mask = feedback_slice >= threshold
        metrics = evaluate(mask)
        improved = best is None or metrics["quality_score"] > best["metrics"]["quality_score"]
        record = {"iteration": iteration, "threshold": threshold, "metrics": metrics, "improved": improved}
        log.append(record)
        if improved:
            best = record
            failed_attempts = 0
        else:
            failed_attempts += 1
        if iteration >= 10 or failed_attempts >= 3:
            break

    threshold = float(best["threshold"])
    (output_dir / "iteration_log.json").write_text(json.dumps(log, indent=2), encoding="utf-8")
    fig, axes = plt.subplots(1, len(log), figsize=(5 * len(log), 5))
    for axis, record in zip(np.atleast_1d(axes), log):
        axis.imshow(feedback_slice >= record["threshold"], cmap="gray", vmin=0, vmax=1)
        axis.set_title(f"Iteration {record['iteration']}\nt={record['threshold']:.1f}\nscore={record['metrics']['quality_score']:.3f}")
        axis.axis("off")
    fig.tight_layout()
    fig.savefig(output_dir / "iteration_feedback.png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    fig, axis = plt.subplots(figsize=(8, 5))
    axis.hist(feedback_slice.ravel(), bins=256, color="steelblue")
    axis.axvline(threshold, color="red", label=f"selected={threshold:.1f}")
    axis.set(title="Slice 380 intensity histogram", xlabel="CT intensity", ylabel="Pixels")
    axis.legend()
    fig.tight_layout()
    fig.savefig(output_dir / "histogram.png", dpi=150)
    plt.close(fig)

    slice_mask = feedback_slice >= threshold
    plt.imsave(output_dir / "slice_380.png", slice_mask, cmap="gray", vmin=0, vmax=1)
    mask_path = output_dir / "segmented_mask.tif"
    foreground = 0
    with tifffile.TiffWriter(mask_path, bigtiff=True) as writer:
        def pages():
            nonlocal foreground
            for page in volume:
                mask_page = np.asarray(page >= threshold, dtype=np.uint8)
                foreground += int(mask_page.sum())
                yield mask_page
        writer.write(pages(), shape=volume.shape, dtype=np.uint8, compression="zlib", photometric="minisblack")
    total = int(np.prod(volume.shape))
    reopened = tifffile.TiffFile(mask_path).series[0]
    if tuple(reopened.shape) != tuple(volume.shape):
        raise RuntimeError(f"Saved mask shape {reopened.shape} does not match input {volume.shape}")
    report = f"""# Lattice TIFF Segmentation Report

## Result

- Input: `{input_path}`
- Shape: {tuple(volume.shape)}; input dtype: {volume.dtype}
- Method: global threshold selected through a three-iteration slice-feedback loop
- Selected threshold: {threshold:.3f}
- Iterations: {len(log)} of 10 maximum
- Stopping reason: planned candidate set exhausted before safety limits (3 consecutive failures maximum)
- Foreground voxels: {foreground} ({foreground / total:.6%})
- Background voxels: {total - foreground} ({(total - foreground) / total:.6%})
- Slice-380 connected components: {best['metrics']['connected_components']}
- Largest slice component fraction: {best['metrics']['largest_component_fraction']:.6%}

## Artifacts

- [Executable segmentation script](segment_lattice.py)
- [Segmented TIFF mask](segmented_mask.tif)
- [Slice 380](slice_380.png)
- [Histogram](histogram.png)
- [Iteration feedback](iteration_feedback.png)
- [Iteration log](iteration_log.json)

## Limitations

Optimization uses visual/statistical feedback from slice 380; it does not constitute ground-truth validation of every slice. Global thresholding may miss spatially varying attenuation or very thin struts. The saved mask was reopened and its shape verified against the input.
"""
    (output_dir / "report.md").write_text(report, encoding="utf-8")


if __name__ == "__main__":
    main()

"""Compare threshold segmentations for a three-dimensional NumPy CT volume."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--thresholds", type=float, nargs="+", required=True)
    parser.add_argument("--slice-index", type=int)
    parser.add_argument("--axis", type=int, choices=(0, 1, 2), default=0)
    args = parser.parse_args()
    volume = np.load(args.input)
    if volume.ndim != 3:
        raise ValueError(f"Expected a 3D array; received {volume.shape}")
    if not all(np.isfinite(args.thresholds)):
        raise ValueError("Thresholds must be finite")
    data_min, data_max = float(volume.min()), float(volume.max())
    if any(t < data_min or t > data_max for t in args.thresholds):
        raise ValueError(f"Thresholds must be within [{data_min}, {data_max}]")
    index = args.slice_index if args.slice_index is not None else volume.shape[args.axis] // 2
    if not 0 <= index < volume.shape[args.axis]:
        raise ValueError(f"Slice index must be in [0, {volume.shape[args.axis] - 1}]")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(1, len(args.thresholds), figsize=(5 * len(args.thresholds), 5))
    axes = np.atleast_1d(axes)
    results = []
    for threshold, axis in zip(args.thresholds, axes):
        mask = volume >= threshold
        mask_path = args.output_dir / f"mask_threshold_{threshold:g}.npy"
        np.save(mask_path, mask)
        foreground = int(np.count_nonzero(mask))
        fraction = foreground / mask.size
        results.append({"threshold": threshold, "mask": str(mask_path), "foreground_voxels": foreground, "background_voxels": int(mask.size - foreground), "foreground_fraction": fraction})
        axis.imshow(np.take(mask, index, axis=args.axis), cmap="gray", vmin=0, vmax=1)
        axis.set_title(f"t={threshold:g}\nforeground={fraction:.2%}")
        axis.axis("off")
    comparison = args.output_dir / "threshold_comparison.png"
    fig.tight_layout()
    fig.savefig(comparison, dpi=150, bbox_inches="tight")
    plt.close(fig)
    recommended = min(results, key=lambda item: abs(item["foreground_fraction"] - 0.10))
    summary = {"input": str(args.input), "shape": list(volume.shape), "dtype": str(volume.dtype), "data_range": [data_min, data_max], "slice_index": index, "axis": args.axis, "comparison_image": str(comparison), "recommendation_basis": "candidate foreground fraction closest to 10%", "recommended_threshold": recommended["threshold"], "results": results}
    (args.output_dir / "threshold_comparison.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()

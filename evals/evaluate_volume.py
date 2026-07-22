"""Create stack-wide segmentation diagnostics and matched contact sheets."""

import argparse
import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import tifffile
from skimage.measure import label


class TiffPages:
    """Lazy page access for compressed TIFF stacks."""

    def __init__(self, path: Path):
        self.file = tifffile.TiffFile(path)
        self.series = self.file.series[0]
        self.shape = self.series.shape

    def __getitem__(self, index: int) -> np.ndarray:
        return self.series.pages[index].asarray()


def slice_metrics(mask: np.ndarray) -> dict:
    labels = label(mask, connectivity=2)
    counts = np.bincount(labels.ravel())[1:]
    foreground = int(mask.sum())
    return {
        "foreground_fraction": foreground / mask.size,
        "connected_components": int(counts.size),
        "largest_component_fraction": (int(counts.max()) / foreground) if foreground and counts.size else 0.0,
        "small_component_fraction": (int(counts[counts < 25].sum()) / foreground) if foreground and counts.size else 0.0,
    }


def select_indices(depth: int, samples: int, strategy: str, seed: int | None) -> tuple[list[int], int | None]:
    """Select stack slices, always retaining challenge-required slice 380."""
    required = 380 if depth > 380 else depth // 2
    if samples > depth:
        raise ValueError(f"Cannot sample {samples} unique slices from a stack of depth {depth}")
    if strategy == "uniform":
        indices = set(np.linspace(0, depth - 1, samples, dtype=int).tolist())
        indices.add(required)
        # Preserve the requested count if adding the required slice made one extra.
        while len(indices) > samples:
            removable = [value for value in indices if value != required]
            target = min(removable, key=lambda value: abs(value - required))
            indices.remove(target)
        return sorted(indices), None
    used_seed = seed if seed is not None else int(np.random.SeedSequence().entropy)
    rng = np.random.default_rng(used_seed)
    candidates = np.delete(np.arange(depth), required)
    selected = rng.choice(candidates, size=samples - 1, replace=False).tolist()
    return sorted([required, *selected]), used_seed


def save_sheet(volume, indices, path: Path, mask: bool) -> None:
    columns = 4
    rows = math.ceil(len(indices) / columns)
    fig, axes = plt.subplots(rows, columns, figsize=(16, 4 * rows))
    for axis, index in zip(np.ravel(axes), indices):
        image = np.asarray(volume[index])
        if mask:
            axis.imshow(image > 0, cmap="gray", vmin=0, vmax=1)
        else:
            lo, hi = np.percentile(image, (2, 99.5))
            axis.imshow(image, cmap="gray", vmin=lo, vmax=hi)
        axis.set_title(f"axis 0, slice {index}")
        axis.axis("off")
    for axis in np.ravel(axes)[len(indices):]:
        axis.axis("off")
    fig.tight_layout()
    fig.savefig(path, dpi=140, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("raw_tif", type=Path)
    parser.add_argument("mask_tif", type=Path)
    parser.add_argument("--samples", type=int, default=21)
    parser.add_argument("--sampling", choices=("random", "uniform"), default="random")
    parser.add_argument("--seed", type=int, help="Repeat an exact random sample pool")
    parser.add_argument("--output-dir", type=Path, default=Path("evals/volume_review"))
    args = parser.parse_args()
    if args.samples < 5:
        raise ValueError("At least five stack samples are required")
    raw = tifffile.memmap(args.raw_tif)
    mask = TiffPages(args.mask_tif)
    if raw.ndim != 3 or raw.shape != mask.shape:
        raise ValueError(f"Raw/mask shapes must be identical 3D arrays: {raw.shape} vs {mask.shape}")
    indices, used_seed = select_indices(raw.shape[0], args.samples, args.sampling, args.seed)
    records = [{"slice_index": i, **slice_metrics(np.asarray(mask[i]) > 0)} for i in indices]
    fractions = np.array([x["foreground_fraction"] for x in records])
    components = np.array([x["connected_components"] for x in records])
    median_fraction = float(np.median(fractions))
    mad = float(np.median(np.abs(fractions - median_fraction)))
    for record in records:
        record["occupancy_outlier"] = bool(mad > 0 and abs(record["foreground_fraction"] - median_fraction) > 3 * mad)
    output = args.output_dir
    output.mkdir(parents=True, exist_ok=True)
    raw_sheet = output / "raw_contact_sheet.png"
    mask_sheet = output / "mask_contact_sheet.png"
    save_sheet(raw, indices, raw_sheet, mask=False)
    save_sheet(mask, indices, mask_sheet, mask=True)
    summary = {
        "raw_tif": str(args.raw_tif),
        "mask_tif": str(args.mask_tif),
        "shape": list(raw.shape),
        "sample_strategy": f"{args.sampling} axis-0 sampling plus required slice 380",
        "random_seed": used_seed,
        "sampled_slice_count": len(indices),
        "sampled_indices": indices,
        "aggregate": {
            "foreground_fraction_min": float(fractions.min()),
            "foreground_fraction_median": median_fraction,
            "foreground_fraction_max": float(fractions.max()),
            "connected_components_min": int(components.min()),
            "connected_components_median": float(np.median(components)),
            "connected_components_max": int(components.max()),
            "occupancy_outlier_slices": [x["slice_index"] for x in records if x["occupancy_outlier"]],
        },
        "slices": records,
        "limitations": [
            "Only slice 380 has a supplied rendered ground-truth image; full-volume Dice/IoU cannot be computed without pixel-aligned masks for every slice.",
            "Contact-sheet inspection is sampled and should be supplemented with exact metrics or more slices when a suspicious region is found.",
        ],
        "raw_contact_sheet": str(raw_sheet),
        "mask_contact_sheet": str(mask_sheet),
    }
    (output / "volume_metrics.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()

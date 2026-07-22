"""Render graph-supported defect candidates on full-lattice CT slices."""

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Circle
import numpy as np
import tifffile


def representative_point(defect: dict) -> np.ndarray:
    points = np.asarray(defect["sample_points_xyz"], dtype=float)
    start, end = defect["unsupported_run"]
    index = int(np.clip((start + end) // 2, 0, len(points) - 1))
    return points[index]


def display_class(defect: dict) -> str:
    return defect.get("enhanced_classification", defect["classification"])


def select_slices(defects: list[dict], panel_count: int, focus_slices: list[int]) -> tuple[list[int], dict[int, list[dict]]]:
    """Choose spatially distributed slices and a few severe defects per panel."""
    priority = {"missing": 0, "cut_short": 1, "disconnected": 2, "intermittent": 3, "low_density": 4, "thin": 5, "uncertain": 6, "supported": 7}
    all_points = np.array([representative_point(item) for item in defects])
    lower = all_points.min(axis=0) + 0.05 * np.ptp(all_points, axis=0)
    upper = all_points.max(axis=0) - 0.05 * np.ptp(all_points, axis=0)
    # Boundary candidates are especially sensitive to cropping and registration;
    # this overview focuses on defects surrounded by visible lattice context.
    candidates = [
        item
        for item in defects
        if np.all(representative_point(item) >= lower) and np.all(representative_point(item) <= upper)
    ]
    if not candidates:
        candidates = defects
    candidates.sort(key=lambda item: (priority[display_class(item)], -item.get("enhanced_severity", item["severity"])))
    by_slice = defaultdict(list)
    for defect in candidates:
        x, y, z = representative_point(defect)
        enriched = {**defect, "representative_xyz": [float(x), float(y), float(z)]}
        by_slice[int(round(z))].append(enriched)

    occupied = sorted(by_slice)
    if len(occupied) <= panel_count:
        selected = occupied
    else:
        targets = np.linspace(min(occupied), max(occupied), panel_count)
        selected = []
        available = set(occupied)
        for target in targets:
            choice = min(available, key=lambda value: abs(value - target))
            selected.append(choice)
            available.remove(choice)
        selected.sort()
    for focus in focus_slices:
        if focus in by_slice and focus not in selected:
            replacement = min(range(len(selected)), key=lambda index: abs(selected[index] - focus))
            selected[replacement] = focus
    selected = sorted(set(selected))

    panel_defects = {}
    for slice_index in selected:
        nearby = []
        for neighbor in range(slice_index - 2, slice_index + 3):
            nearby.extend(by_slice.get(neighbor, []))
        nearby.sort(key=lambda item: (priority[display_class(item)], -item.get("enhanced_severity", item["severity"])))
        # Deduplicate close labels so a single absent intersection remains readable.
        retained = []
        for defect in nearby:
            point = np.asarray(defect["representative_xyz"][:2])
            if all(np.linalg.norm(point - np.asarray(other["representative_xyz"][:2])) > 22 for other in retained):
                retained.append(defect)
            if len(retained) == 6:
                break
        panel_defects[slice_index] = retained
    return selected, panel_defects


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("raw_tif", type=Path)
    parser.add_argument("structural_json", type=Path)
    parser.add_argument("output_png", type=Path)
    parser.add_argument("--panels", type=int, default=12)
    parser.add_argument("--focus-slices", type=int, nargs="*", default=[])
    parser.add_argument("--classes", nargs="*", choices=["missing", "cut_short", "disconnected", "intermittent", "low_density", "thin", "uncertain"])
    args = parser.parse_args()
    raw = tifffile.memmap(args.raw_tif)
    results = json.loads(args.structural_json.read_text(encoding="utf-8"))
    defects = results["defects"]
    if args.classes:
        defects = [item for item in defects if display_class(item) in args.classes]
    if not defects:
        raise ValueError("No structural candidates match the requested classes")
    selected, panel_defects = select_slices(defects, args.panels, args.focus_slices)
    columns = 3
    rows = math.ceil(len(selected) / columns)
    fig, axes = plt.subplots(rows, columns, figsize=(18, 6 * rows))
    annotations = []
    for axis, slice_index in zip(np.ravel(axes), selected):
        image = np.asarray(raw[slice_index])
        lo, hi = np.percentile(image, (2, 99.7))
        axis.imshow(image, cmap="gray", vmin=lo, vmax=hi)
        shown = panel_defects[slice_index]
        for label_index, defect in enumerate(shown, start=1):
            x, y, _ = defect["representative_xyz"]
            axis.add_patch(Circle((x, y), radius=14, fill=False, edgecolor="red", linewidth=2.2))
            axis.annotate(
                f"{label_index}: {display_class(defect)} #{defect['strut_id']}",
                xy=(x, y),
                xytext=(12, 14 + 13 * ((label_index - 1) % 3)),
                textcoords="offset points",
                color="white",
                fontsize=7,
                bbox={"boxstyle": "round,pad=0.2", "facecolor": "darkred", "alpha": 0.82, "edgecolor": "white"},
                arrowprops={"arrowstyle": "->", "color": "red", "lw": 1.2},
            )
            annotations.append({
                "slice_index": slice_index,
                "strut_id": defect["strut_id"],
                "classification": defect["classification"],
                "enhanced_classification": display_class(defect),
                "secondary_flags": defect.get("secondary_flags", []),
                "x": x,
                "y": y,
                "support_fraction": defect["support_fraction"],
                "density_ratio": defect.get("density", {}).get("ratio_to_healthy"),
                "thickness_ratio": defect.get("thickness", {}).get("ratio_to_healthy"),
                "gap_count": defect.get("gap_count"),
            })
        axis.set_title(f"Full lattice — axis-0 slice {slice_index}\n{len(shown)} high-priority structural candidates")
        axis.axis("off")
    for axis in np.ravel(axes)[len(selected) :]:
        axis.axis("off")
    class_label = ", ".join(args.classes) if args.classes else "all enhanced classes"
    fig.suptitle(f"Full-lattice structural defect review — {class_label}\nred circles identify registered struts requiring raw-CT confirmation", fontsize=16)
    fig.tight_layout(rect=(0, 0, 1, 0.965))
    args.output_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.output_png, dpi=170, bbox_inches="tight")
    plt.close(fig)
    sidecar = args.output_png.with_suffix(".json")
    sidecar.write_text(json.dumps({"selected_slices": selected, "classes": args.classes, "annotations": annotations, "warning": "Graph-supported candidates require expert confirmation; unmarked regions are not guaranteed defect-free."}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()

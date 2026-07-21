"""Graph-aware detection of missing, disconnected, and cut-short lattice struts."""

import argparse
import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import tifffile
from skimage.filters import threshold_otsu


def longest_false_run(values: np.ndarray) -> tuple[int, int, int]:
    best_start = best_end = run_start = 0
    in_run = False
    for index, value in enumerate(np.r_[values, True]):
        if not value and not in_run:
            run_start, in_run = index, True
        elif value and in_run:
            if index - run_start > best_end - best_start:
                best_start, best_end = run_start, index
            in_run = False
    return best_start, best_end, best_end - best_start


def neighborhood_offsets(radius: int) -> np.ndarray:
    grid = np.mgrid[-radius : radius + 1, -radius : radius + 1, -radius : radius + 1]
    offsets = grid.reshape(3, -1).T
    return offsets[np.sum(offsets**2, axis=1) <= radius**2]


def sample_strut(raw, start_xyz, end_xyz, offsets, samples: int) -> tuple[np.ndarray, np.ndarray]:
    xyz = np.linspace(start_xyz, end_xyz, samples)
    zyx = xyz[:, [2, 1, 0]]
    evidence = np.empty(samples, dtype=np.float32)
    for index, center in enumerate(zyx):
        points = np.rint(center + offsets).astype(int)
        valid = np.all((points >= 0) & (points < np.asarray(raw.shape)), axis=1)
        points = points[valid]
        values = raw[points[:, 0], points[:, 1], points[:, 2]]
        evidence[index] = np.percentile(values, 90) if values.size else 0
    return xyz, evidence


def classify(support: np.ndarray) -> tuple[str, float, tuple[int, int]]:
    interior = support[2:-2]
    fraction = float(interior.mean())
    start, end, run = longest_false_run(interior)
    run_fraction = run / len(interior)
    first_quarter = float(interior[: max(2, len(interior) // 4)].mean())
    last_quarter = float(interior[-max(2, len(interior) // 4) :].mean())
    middle = float(interior[len(interior) // 4 : -len(interior) // 4].mean())
    if fraction <= 0.15:
        return "missing", 1.0 - fraction, (start + 2, end + 2)
    if middle >= 0.65 and min(first_quarter, last_quarter) <= 0.30:
        return "cut_short", max(1.0 - first_quarter, 1.0 - last_quarter), (start + 2, end + 2)
    if fraction < 0.70 and run_fraction >= 0.20:
        return "disconnected", (1.0 - fraction + run_fraction) / 2, (start + 2, end + 2)
    return "supported", 1.0 - fraction, (start + 2, end + 2)


def save_gallery(raw, defects, output_path: Path) -> None:
    selected = defects[:20]
    columns, rows = 4, math.ceil(len(selected) / 4)
    fig, axes = plt.subplots(rows, columns, figsize=(16, 4 * rows))
    for axis, defect in zip(np.ravel(axes), selected):
        points = np.asarray(defect["sample_points_xyz"])
        worst = (defect["unsupported_run"][0] + defect["unsupported_run"][1]) // 2
        worst = int(np.clip(worst, 0, len(points) - 1))
        x, y, z = points[worst]
        z_index = int(np.clip(round(z), 0, raw.shape[0] - 1))
        half = 48
        x0, x1 = max(0, int(x) - half), min(raw.shape[2], int(x) + half)
        y0, y1 = max(0, int(y) - half), min(raw.shape[1], int(y) + half)
        image = np.asarray(raw[z_index, y0:y1, x0:x1])
        lo, hi = np.percentile(image, (2, 99.7))
        axis.imshow(image, cmap="gray", vmin=lo, vmax=hi, origin="upper")
        # Project the expected design centerline into the selected CT slice.
        near = np.abs(points[:, 2] - z_index) <= 3
        axis.plot(points[:, 0] - x0, points[:, 1] - y0, "--", color="yellow", lw=1, alpha=0.7)
        axis.scatter(points[near, 0] - x0, points[near, 1] - y0, s=9, c="red")
        axis.set_title(f"strut {defect['strut_id']} — {defect['classification']}\nslice {z_index}, support {defect['support_fraction']:.0%}")
        axis.axis("off")
    for axis in np.ravel(axes)[len(selected) :]:
        axis.axis("off")
    fig.suptitle("Top graph-supported structural defect candidates\nyellow = expected strut; red = unsupported portion near this slice")
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    fig.savefig(output_path, dpi=160, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("raw_tif", type=Path)
    parser.add_argument("registered_json", type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("evals/structural_review"))
    parser.add_argument("--samples-per-strut", type=int, default=31)
    parser.add_argument("--radius", type=int, default=4)
    parser.add_argument("--material-threshold", type=float)
    args = parser.parse_args()
    raw = tifffile.memmap(args.raw_tif)
    graph = json.loads(args.registered_json.read_text(encoding="utf-8"))
    junctions = {item["id"]: np.asarray(item["position"], dtype=float) for item in graph["junctions"]}
    offsets = neighborhood_offsets(args.radius)
    analyses = []
    all_evidence = []
    for strut in graph["struts"]:
        points, evidence = sample_strut(raw, junctions[strut["junction0"]], junctions[strut["junction1"]], offsets, args.samples_per_strut)
        analyses.append((strut, points, evidence))
        all_evidence.append(evidence[2:-2])
    evidence_values = np.concatenate(all_evidence)
    automatic_threshold = float(threshold_otsu(evidence_values))
    material_threshold = args.material_threshold if args.material_threshold is not None else automatic_threshold
    defects = []
    counts = {"missing": 0, "disconnected": 0, "cut_short": 0, "supported": 0}
    for strut, points, evidence in analyses:
        support = evidence >= material_threshold
        classification, severity, unsupported_run = classify(support)
        counts[classification] += 1
        if classification != "supported":
            defects.append({
                "strut_id": strut["id"],
                "junction0": strut["junction0"],
                "junction1": strut["junction1"],
                "classification": classification,
                "severity": severity,
                "support_fraction": float(support[2:-2].mean()),
                "minimum_evidence": float(evidence[2:-2].min()),
                "material_evidence_threshold": material_threshold,
                "unsupported_run": list(unsupported_run),
                "sample_points_xyz": points.tolist(),
            })
    priority = {"missing": 0, "cut_short": 1, "disconnected": 2}
    defects.sort(key=lambda item: (priority[item["classification"]], -item["severity"]))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    gallery = args.output_dir / "structural_defect_gallery.png"
    save_gallery(raw, defects, gallery)
    summary = {
        "method": "registered-design centerline support in raw CT",
        "coordinate_mapping": "JSON (x,y,z) to TIFF [z,y,x]",
        "volume_shape": list(raw.shape),
        "struts_evaluated": len(analyses),
        "samples_per_strut": args.samples_per_strut,
        "neighborhood_radius_voxels": args.radius,
        "material_evidence": "90th percentile CT intensity within spherical neighborhood",
        "selected_material_threshold": material_threshold,
        "evidence_otsu_threshold": automatic_threshold,
        "material_threshold_source": "explicit visible-material threshold" if args.material_threshold is not None else "evidence Otsu threshold",
        "classification_counts": counts,
        "warning": "These are design-referenced defect candidates. Registration error and CT artifacts still require expert confirmation.",
        "gallery": str(gallery),
        "defects": defects,
    }
    (args.output_dir / "structural_defects.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()

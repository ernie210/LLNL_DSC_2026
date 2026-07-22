"""Generate traceable 3D visual-reasoning artifacts for a lattice CT volume."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import cm
from mpl_toolkits.mplot3d.art3d import Line3DCollection, Poly3DCollection
import numpy as np
import tifffile
from skimage.measure import marching_cubes
from skimage.morphology import skeletonize


def load_mask_downsampled(path: Path, factor: int) -> np.ndarray:
    with tifffile.TiffFile(path) as tif:
        pages = tif.series[0].pages
        return np.stack([page.asarray()[::factor, ::factor] > 0 for index, page in enumerate(pages) if index % factor == 0])


def set_equal_axes(ax, shape) -> None:
    z, y, x = shape
    limit = max(x, y, z)
    ax.set(xlim=(0, limit), ylim=(0, limit), zlim=(0, limit), xlabel="X", ylabel="Y", zlabel="Z")
    ax.set_box_aspect((1, 1, 1))


def raw_slice_planes(ax, raw: np.ndarray) -> None:
    z_size, y_size, x_size = raw.shape
    z0, y0, x0 = z_size // 2, y_size // 2, x_size // 2
    low, high = np.percentile(raw, (2, 99.7))
    norm = np.clip((raw.astype(float) - low) / max(high - low, 1), 0, 1)
    yy, xx = np.mgrid[0:y_size, 0:x_size]
    ax.plot_surface(xx, yy, np.full_like(xx, z0), facecolors=cm.gray(norm[z0]), shade=False, alpha=0.82)
    zz, xx = np.mgrid[0:z_size, 0:x_size]
    ax.plot_surface(xx, np.full_like(xx, y0), zz, facecolors=cm.gray(norm[:, y0, :]), shade=False, alpha=0.68)
    zz, yy = np.mgrid[0:z_size, 0:y_size]
    ax.plot_surface(np.full_like(yy, x0), yy, zz, facecolors=cm.gray(norm[:, :, x0]), shade=False, alpha=0.68)


def mask_surface(mask: np.ndarray):
    vertices_zyx, faces, _, _ = marching_cubes(mask.astype(np.float32), level=0.5)
    vertices_xyz = vertices_zyx[:, [2, 1, 0]]
    return vertices_xyz, faces


def add_surface(ax, vertices, faces, color, alpha=0.65) -> None:
    mesh = Poly3DCollection(vertices[faces], alpha=alpha, linewidths=0)
    mesh.set_facecolor(color)
    ax.add_collection3d(mesh)


def add_skeleton(ax, skeleton: np.ndarray, color="lime", maximum=80000, size=0.35) -> int:
    points_zyx = np.argwhere(skeleton)
    if len(points_zyx) > maximum:
        stride = int(np.ceil(len(points_zyx) / maximum))
        points_zyx = points_zyx[::stride]
    ax.scatter(points_zyx[:, 2], points_zyx[:, 1], points_zyx[:, 0], c=color, s=size, alpha=0.8)
    return len(points_zyx)


def graph_segments(graph: dict, factor: int) -> tuple[np.ndarray, dict[int, np.ndarray]]:
    junctions = {item["id"]: np.asarray(item["position"], dtype=float) / factor for item in graph["junctions"]}
    segments = np.asarray([[junctions[item["junction0"]], junctions[item["junction1"]]] for item in graph["struts"]])
    return segments, junctions


def add_design(ax, segments: np.ndarray, color="gold", alpha=0.10, width=0.25) -> None:
    ax.add_collection3d(Line3DCollection(segments, colors=color, linewidths=width, alpha=alpha))


def defect_segments(defects: dict, graph: dict, factor: int, reviewed_ids: set[int] | None, maximum=500) -> tuple[np.ndarray, list[str]]:
    junctions = {item["id"]: np.asarray(item["position"], dtype=float) / factor for item in graph["junctions"]}
    priority = {"missing": 0, "cut_short": 1, "disconnected": 2, "intermittent": 3, "low_density": 4, "thin": 5, "uncertain": 6}
    candidates = defects["defects"]
    if reviewed_ids:
        candidates = [item for item in candidates if item["strut_id"] in reviewed_ids]
    selected = sorted(candidates, key=lambda item: (priority[item.get("enhanced_classification", item["classification"])], -item.get("enhanced_severity", item["severity"])))[:maximum]
    segments = np.asarray([[junctions[item["junction0"]], junctions[item["junction1"]]] for item in selected])
    classes = [item.get("enhanced_classification", item["classification"]) for item in selected]
    return segments, classes


def add_defects(ax, segments: np.ndarray, classes: list[str]) -> None:
    colors = {"missing": "red", "cut_short": "magenta", "disconnected": "orange", "intermittent": "cyan", "low_density": "purple", "thin": "yellow", "uncertain": "gray"}
    ax.add_collection3d(Line3DCollection(segments, colors=[colors[item] for item in classes], linewidths=1.7, alpha=0.95))


def style(ax, shape, title, elev=25, azim=45) -> None:
    set_equal_axes(ax, shape)
    ax.view_init(elev=elev, azim=azim)
    ax.set_title(title)
    ax.grid(False)


def render_comparison(raw, mask, skeleton, vertices, faces, design, defects, classes, output: Path) -> None:
    fig = plt.figure(figsize=(18, 16))
    ax = fig.add_subplot(221, projection="3d")
    raw_slice_planes(ax, raw)
    style(ax, raw.shape, "Raw CT: orthogonal density slices")
    ax = fig.add_subplot(222, projection="3d")
    add_surface(ax, vertices, faces, "royalblue", 0.78)
    style(ax, raw.shape, "3D segmentation surface")
    ax = fig.add_subplot(223, projection="3d")
    add_skeleton(ax, skeleton)
    add_design(ax, design, alpha=0.08)
    style(ax, raw.shape, "Extracted skeleton (green) vs design (gold)")
    ax = fig.add_subplot(224, projection="3d")
    add_surface(ax, vertices, faces, "steelblue", 0.17)
    add_skeleton(ax, skeleton, maximum=50000, size=0.28)
    add_design(ax, design, alpha=0.055)
    add_defects(ax, defects, classes)
    style(ax, raw.shape, "Combined reasoner view: enhanced structural candidates")
    fig.suptitle("Part 2 Visual Reasoner — raw, segmented, skeletonized, and registered design", fontsize=18)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(output, dpi=170, bbox_inches="tight")
    plt.close(fig)


def render_combined_views(mask, skeleton, vertices, faces, design, defects, classes, output: Path) -> None:
    fig = plt.figure(figsize=(18, 8))
    for index, azim in enumerate((45, 135), start=1):
        ax = fig.add_subplot(1, 2, index, projection="3d")
        add_surface(ax, vertices, faces, "steelblue", 0.14)
        add_skeleton(ax, skeleton, maximum=45000, size=0.24)
        add_design(ax, design, alpha=0.05)
        add_defects(ax, defects, classes)
        style(ax, mask.shape, f"Combined view — azimuth {azim}°", elev=28, azim=azim)
    fig.tight_layout()
    fig.savefig(output, dpi=180, bbox_inches="tight")
    plt.close(fig)


def render_defect_map(shape, design, defects, classes, output: Path) -> None:
    fig = plt.figure(figsize=(16, 8))
    for index, azim in enumerate((35, 125), start=1):
        ax = fig.add_subplot(1, 2, index, projection="3d")
        add_design(ax, design, color="gray", alpha=0.13, width=0.35)
        add_defects(ax, defects, classes)
        style(ax, shape, f"Registered design defect map — azimuth {azim}°", elev=24, azim=azim)
    fig.tight_layout()
    fig.savefig(output, dpi=190, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("raw_tif", type=Path)
    parser.add_argument("mask_tif", type=Path)
    parser.add_argument("registered_json", type=Path)
    parser.add_argument("structural_defects_json", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--downsample", type=int, default=5)
    parser.add_argument("--reviewed-annotations-json", type=Path)
    args = parser.parse_args()
    if args.downsample < 2:
        raise ValueError("Use a downsample factor of at least 2 for the full lattice")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    raw_full = tifffile.memmap(args.raw_tif)
    raw = np.asarray(raw_full[:: args.downsample, :: args.downsample, :: args.downsample])
    mask = load_mask_downsampled(args.mask_tif, args.downsample)
    if raw.shape != mask.shape:
        raise ValueError(f"Downsampled raw/mask shapes differ: {raw.shape} vs {mask.shape}")
    skeleton = skeletonize(mask)
    np.save(args.output_dir / "raw_downsampled.npy", raw)
    np.save(args.output_dir / "segmentation_downsampled.npy", mask)
    np.save(args.output_dir / "skeleton_downsampled.npy", skeleton)
    graph = json.loads(args.registered_json.read_text(encoding="utf-8"))
    defect_data = json.loads(args.structural_defects_json.read_text(encoding="utf-8"))
    design, _ = graph_segments(graph, args.downsample)
    reviewed_ids = None
    if args.reviewed_annotations_json:
        reviewed = json.loads(args.reviewed_annotations_json.read_text(encoding="utf-8"))
        reviewed_ids = {item["strut_id"] for item in reviewed["annotations"]}
    defects, classes = defect_segments(defect_data, graph, args.downsample, reviewed_ids)
    vertices, faces = mask_surface(mask)
    comparison = args.output_dir / "raw_segmentation_skeleton_comparison.png"
    combined = args.output_dir / "combined_3d_views.png"
    defect_map = args.output_dir / "registered_defect_map_3d.png"
    render_comparison(raw, mask, skeleton, vertices, faces, design, defects, classes, comparison)
    render_combined_views(mask, skeleton, vertices, faces, design, defects, classes, combined)
    render_defect_map(mask.shape, design, defects, classes, defect_map)
    metrics = {
        "raw_tif": str(args.raw_tif),
        "mask_tif": str(args.mask_tif),
        "registered_json": str(args.registered_json),
        "original_shape": list(raw_full.shape),
        "downsample_factor": args.downsample,
        "analysis_shape": list(raw.shape),
        "raw_dtype": str(raw.dtype),
        "raw_range": [int(raw.min()), int(raw.max())],
        "segmentation_voxels": int(mask.sum()),
        "segmentation_fraction": float(mask.mean()),
        "skeleton_voxels": int(skeleton.sum()),
        "design_struts": len(graph["struts"]),
        "displayed_high_priority_defects": len(classes),
        "display_filter": "reviewed full-lattice annotations" if reviewed_ids else "highest-priority structural candidates",
        "displayed_defect_classes": {name: classes.count(name) for name in sorted(set(classes))},
        "structural_classification_counts": defect_data["classification_counts"],
        "limitations": [
            "Rendering and skeleton extraction use a downsampled volume for tractable full-lattice analysis.",
            "The registered design is a structural reference, not pixel-aligned material ground truth.",
            "3D renders can occlude internal features; retain targeted 2D and full-lattice slice evidence.",
        ],
        "artifacts": {"comparison": str(comparison), "combined_views": str(combined), "defect_map": str(defect_map)},
    }
    (args.output_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    report = f"""# Part 2: 3D Lattice Visual Reasoner Report

## Objective

Compare the raw CT stack, segmentation, extracted skeleton, and registered design in 3D to identify missing, disconnected, and cut-short lattice struts while retaining traceable slice-level evidence.

## Volume summary

| Item | Value |
| --- | --- |
| Original CT shape | {tuple(raw_full.shape)} |
| 3D analysis shape | {tuple(raw.shape)} |
| Downsample factor | {args.downsample} |
| Segmented fraction | {mask.mean():.4%} |
| Skeleton voxels | {int(skeleton.sum()):,} |
| Registered design struts | {len(graph['struts']):,} |
| Missing candidates | {defect_data['classification_counts']['missing']:,} |
| Disconnected candidates | {defect_data['classification_counts']['disconnected']:,} |
| Cut-short candidates | {defect_data['classification_counts']['cut_short']:,} |
| Intermittent candidates | {defect_data.get('enhanced_classification_counts', {}).get('intermittent', 0):,} |
| Low-density candidates | {defect_data.get('enhanced_classification_counts', {}).get('low_density', 0):,} |
| Thin candidates | {defect_data.get('enhanced_classification_counts', {}).get('thin', 0):,} |

## Comparative 3D evidence

![Raw, segmented, skeletonized, and combined comparison](raw_segmentation_skeleton_comparison.png)

![Combined viewpoints](combined_3d_views.png)

![Registered 3D defect map](registered_defect_map_3d.png)

## Interpretation protocol

1. Use raw CT planes to confirm faint physical material before calling a strut absent.
2. Use the segmentation surface to locate holes and material selected by the threshold.
3. Use the skeleton/design overlay to test centerline and junction connectivity.
4. Use registered colored segments as candidates: red is missing, magenta is cut short, orange is disconnected, cyan is intermittent, purple is low density, yellow is thin, and gray is uncertain.
5. Confirm important candidates in the maintained full-lattice 2D sheet before reporting them as defects.

## Limitations

- Full-volume rendering and skeletonization are downsampled; candidate classification remains based on the full-resolution CT structural scan.
- The design graph supplies expected topology but is not complete voxel-wise material ground truth.
- Occlusion can hide internal defects, so two 3D viewpoints and targeted 2D evidence are both required.

Detailed metrics are in [metrics.json](metrics.json). The Part 1 full-resolution structural evidence remains in `evals/structural_review`.
"""
    (args.output_dir / "report.md").write_text(report, encoding="utf-8")


if __name__ == "__main__":
    main()

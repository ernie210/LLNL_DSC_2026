"""Build compact file-referenced datasets for the Crosshair 3D review."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports" / "part2_visual_reasoner"
OUT = REPORT / "crosshair_data"
GRAPH = ROOT / "data" / "missing_struts" / "registered_jsons" / "210127_Brian_Tran_strut_lattices_0point5dash1 1 Slices.json"
REVIEW = ROOT / "evals" / "structural_review" / "full_lattice_defect_sheet.json"
ENHANCED_REVIEWS = ROOT / "evals" / "structural_review" / "enhanced_sheets"
STRUCTURAL = ROOT / "evals" / "structural_review" / "structural_defects.json"
CLASSES = ("missing", "cut_short", "disconnected", "intermittent", "low_density", "thin", "uncertain")


def sample_points(path: Path, limit: int, seed: int) -> pd.DataFrame:
    volume = np.load(path, mmap_mode="r")
    zyx = np.argwhere(volume)
    if len(zyx) > limit:
        rng = np.random.default_rng(seed)
        zyx = zyx[rng.choice(len(zyx), limit, replace=False)]
    xyz = zyx[:, [2, 1, 0]].astype(np.float32)
    return pd.DataFrame(xyz, columns=["x", "y", "z"])


def segment_frame(segments: list[tuple[np.ndarray, np.ndarray, str]]) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for p0, p1, label in segments:
        rows.extend(
            [
                {"x": p0[0], "y": p0[1], "z": p0[2], "label": label},
                {"x": p1[0], "y": p1[1], "z": p1[2], "label": label},
                {"x": np.nan, "y": np.nan, "z": np.nan, "label": label},
            ]
        )
    return pd.DataFrame(rows, columns=["x", "y", "z", "label"])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    metrics = json.loads((REPORT / "metrics.json").read_text())
    downsample = float(metrics["downsample_factor"])
    sample_points(REPORT / "segmentation_downsampled.npy", 30_000, 2026).to_parquet(
        OUT / "segmentation_points.parquet", index=False
    )
    sample_points(REPORT / "skeleton_downsampled.npy", 45_000, 2027).to_parquet(
        OUT / "skeleton_points.parquet", index=False
    )

    graph = json.loads(GRAPH.read_text())
    junctions = {int(j["id"]): np.asarray(j["position"], dtype=float) / downsample for j in graph["junctions"]}
    all_segments = []
    for s in graph["struts"]:
        sid = int(s["id"])
        all_segments.append((junctions[int(s["junction0"])], junctions[int(s["junction1"])], f"Expected strut {sid}"))
    segment_frame(all_segments).to_parquet(OUT / "expected_design.parquet", index=False)

    reviewed = json.loads(REVIEW.read_text())["annotations"] if REVIEW.exists() else []
    if ENHANCED_REVIEWS.exists():
        for review_path in sorted(ENHANCED_REVIEWS.glob("*_review.json")):
            reviewed.extend(json.loads(review_path.read_text())["annotations"])
    reviewed_by_id = {int(item["strut_id"]): item for item in reviewed}
    reviewed = list(reviewed_by_id.values())
    defect_lookup = {int(d["strut_id"]): d for d in json.loads(STRUCTURAL.read_text())["defects"]}
    grouped: dict[str, list[tuple[np.ndarray, np.ndarray, str]]] = {name: [] for name in CLASSES}
    for annotation in reviewed:
        sid = int(annotation["strut_id"])
        defect = defect_lookup[sid]
        points = np.asarray(defect["sample_points_xyz"], dtype=float) / downsample
        classification = defect.get("enhanced_classification", annotation.get("enhanced_classification", annotation["classification"]))
        density_ratio = defect.get("density", {}).get("ratio_to_healthy")
        thickness_ratio = defect.get("thickness", {}).get("ratio_to_healthy")
        label = (
            f"Strut {sid} | {classification} | slice {annotation['slice_index']} | "
            f"support {defect['support_fraction']:.1%} | density {density_ratio:.2f}x | "
            f"thickness {thickness_ratio:.2f}x | gaps {defect.get('gap_count', 0)}"
        )
        grouped[classification].append((points[0], points[-1], label))
    for classification, segments in grouped.items():
        segment_frame(segments).to_parquet(OUT / f"reviewed_{classification}.parquet", index=False)

    summary = {
        "downsample_factor": downsample,
        "expected_struts": len(all_segments),
        "reviewed_annotations": len(reviewed),
        "reviewed_counts": {name: len(items) for name, items in grouped.items()},
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()

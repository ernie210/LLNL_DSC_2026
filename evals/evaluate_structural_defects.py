"""Graph-aware, multi-feature detection of lattice-strut defects."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import tifffile
from skimage.filters import threshold_otsu


LEGACY_CLASSES = ("missing", "disconnected", "cut_short", "supported")
ENHANCED_CLASSES = ("missing", "cut_short", "disconnected", "intermittent", "low_density", "thin", "supported", "uncertain")


def false_runs(values: np.ndarray) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    run_start: int | None = None
    for index, value in enumerate(np.r_[values, True]):
        if not value and run_start is None:
            run_start = index
        elif value and run_start is not None:
            runs.append((run_start, index))
            run_start = None
    return runs


def longest_false_run(values: np.ndarray) -> tuple[int, int, int]:
    runs = false_runs(values)
    if not runs:
        return 0, 0, 0
    start, end = max(runs, key=lambda item: item[1] - item[0])
    return start, end, end - start


def neighborhood_offsets(radius: int) -> np.ndarray:
    grid = np.mgrid[-radius : radius + 1, -radius : radius + 1, -radius : radius + 1]
    offsets = grid.reshape(3, -1).T
    return offsets[np.sum(offsets**2, axis=1) <= radius**2]


def sample_neighborhoods(
    volume: np.ndarray,
    start_xyz: np.ndarray,
    end_xyz: np.ndarray,
    offsets: np.ndarray,
    samples: int,
    material_threshold: float | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    xyz, evidence, material_counts, valid_fractions = sample_neighborhoods_batch(
        volume, np.asarray([start_xyz]), np.asarray([end_xyz]), offsets, samples, material_threshold
    )
    return xyz[0], evidence[0], material_counts[0], valid_fractions[0]


def sample_neighborhoods_batch(
    volume: np.ndarray,
    starts_xyz: np.ndarray,
    ends_xyz: np.ndarray,
    offsets: np.ndarray,
    samples: int,
    material_threshold: float | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Sample many complete struts in one vectorized operation."""
    steps = np.linspace(0.0, 1.0, samples)[None, :, None]
    xyz = starts_xyz[:, None, :] + steps * (ends_xyz - starts_xyz)[:, None, :]
    zyx = xyz[:, :, [2, 1, 0]]
    points = np.rint(zyx[:, :, None, :] + offsets[None, None, :, :]).astype(np.int32)
    shape = np.asarray(volume.shape)
    valid = np.all((points >= 0) & (points < shape), axis=3)
    clipped = np.clip(points, 0, shape - 1)
    values = np.asarray(volume[clipped[:, :, :, 0], clipped[:, :, :, 1], clipped[:, :, :, 2]], dtype=np.float32)
    flat_values = values.reshape(-1, values.shape[-1])
    flat_valid = valid.reshape(-1, valid.shape[-1])
    flat_evidence = np.zeros(len(flat_values), dtype=np.float32)
    complete = flat_valid.all(axis=1)
    if np.any(complete):
        rank = 0.90 * (values.shape[-1] - 1)
        lower, upper = int(np.floor(rank)), int(np.ceil(rank))
        partitioned = np.partition(flat_values[complete], (lower, upper), axis=1)
        weight = rank - lower
        flat_evidence[complete] = partitioned[:, lower] * (1.0 - weight) + partitioned[:, upper] * weight
    for index in np.flatnonzero(~complete):
        selected = flat_values[index, flat_valid[index]]
        flat_evidence[index] = np.percentile(selected, 90) if selected.size else 0.0
    evidence = flat_evidence.reshape(values.shape[:2])
    valid_fractions = valid.mean(axis=2).astype(np.float32)
    material_counts = np.zeros(evidence.shape, dtype=np.int32)
    if material_threshold is not None:
        material_counts = np.count_nonzero((values >= material_threshold) & valid, axis=2).astype(np.int32)
    return xyz, evidence, material_counts, valid_fractions


def classify_legacy(support: np.ndarray) -> tuple[str, float, tuple[int, int]]:
    """Preserve the original classification contract for downstream files."""
    interior = support[2:-2]
    fraction = float(interior.mean())
    start, end, run = longest_false_run(interior)
    run_fraction = run / len(interior)
    quarter = max(2, len(interior) // 4)
    first_quarter = float(interior[:quarter].mean())
    last_quarter = float(interior[-quarter:].mean())
    middle = float(interior[len(interior) // 4 : -len(interior) // 4].mean())
    if fraction <= 0.15:
        return "missing", 1.0 - fraction, (start + 2, end + 2)
    if middle >= 0.65 and min(first_quarter, last_quarter) <= 0.30:
        return "cut_short", max(1.0 - first_quarter, 1.0 - last_quarter), (start + 2, end + 2)
    if fraction < 0.70 and run_fraction >= 0.20:
        return "disconnected", (1.0 - fraction + run_fraction) / 2, (start + 2, end + 2)
    return "supported", 1.0 - fraction, (start + 2, end + 2)


def orientation_key(start_xyz: np.ndarray, end_xyz: np.ndarray) -> str:
    vector = np.abs(np.asarray(end_xyz) - np.asarray(start_xyz))
    norm = np.linalg.norm(vector)
    normalized = vector / norm if norm else vector
    return ",".join(f"{value:.2f}" for value in normalized)


def equivalent_radius(material_counts: np.ndarray) -> np.ndarray:
    """Convert thresholded neighborhood voxel count to an equivalent sphere radius."""
    return np.cbrt(3.0 * material_counts / (4.0 * np.pi))


def enhanced_features(
    support: np.ndarray,
    evidence: np.ndarray,
    thickness: np.ndarray,
    density_baseline: float,
    thickness_baseline: float,
    valid_fractions: np.ndarray,
    legacy_class: str,
    low_density_ratio: float,
    thin_ratio: float,
) -> dict:
    interior = support[2:-2]
    interior_evidence = evidence[2:-2]
    interior_thickness = thickness[2:-2]
    runs = false_runs(interior)
    longest = max((end - start for start, end in runs), default=0)
    quarter = max(2, len(interior) // 4)
    density_ratio = float(np.median(interior_evidence) / max(density_baseline, 1e-9))
    thickness_ratio = float(np.median(interior_thickness) / max(thickness_baseline, 1e-9))
    support_fraction = float(interior.mean())
    longest_gap_fraction = longest / len(interior)
    boundary_coverage = float(valid_fractions[2:-2].mean())
    endpoint_support = {
        "start": float(interior[:quarter].mean()),
        "end": float(interior[-quarter:].mean()),
    }

    flags: list[str] = []
    if len(runs) >= 2 and (1.0 - support_fraction) >= 0.15 and longest_gap_fraction < 0.20:
        flags.append("intermittent")
    if density_ratio < low_density_ratio and support_fraction > 0.30:
        flags.append("low_density")
    if thickness_ratio < thin_ratio and support_fraction > 0.30:
        flags.append("thin")
    if boundary_coverage < 0.90:
        flags.append("boundary_uncertain")

    if legacy_class != "supported":
        enhanced_class = legacy_class
    elif "boundary_uncertain" in flags:
        enhanced_class = "uncertain"
    elif "intermittent" in flags:
        enhanced_class = "intermittent"
    elif "low_density" in flags:
        enhanced_class = "low_density"
    elif "thin" in flags:
        enhanced_class = "thin"
    else:
        enhanced_class = "supported"

    severity_components = [1.0 - support_fraction, 1.0 - density_ratio, 1.0 - thickness_ratio, longest_gap_fraction]
    return {
        "enhanced_classification": enhanced_class,
        "secondary_flags": flags,
        "support_fraction": support_fraction,
        "density": {
            "median_evidence": float(np.median(interior_evidence)),
            "mean_evidence": float(np.mean(interior_evidence)),
            "minimum_evidence": float(np.min(interior_evidence)),
            "healthy_orientation_baseline": float(density_baseline),
            "ratio_to_healthy": density_ratio,
        },
        "thickness": {
            "median_equivalent_radius_voxels": float(np.median(interior_thickness)),
            "minimum_equivalent_radius_voxels": float(np.min(interior_thickness)),
            "healthy_orientation_baseline": float(thickness_baseline),
            "ratio_to_healthy": thickness_ratio,
        },
        "gap_count": len(runs),
        "gap_runs": [[start + 2, end + 2] for start, end in runs],
        "longest_gap_fraction": longest_gap_fraction,
        "endpoint_support": endpoint_support,
        "boundary_coverage": boundary_coverage,
        "enhanced_severity": float(np.clip(max(severity_components), 0.0, 1.0)),
    }


def load_optional_volume(path: Path | None) -> np.ndarray | None:
    if path is None:
        return None
    if path.suffix.lower() == ".npy":
        return np.load(path, mmap_mode="r")
    try:
        return tifffile.memmap(path)
    except ValueError:
        return tifffile.imread(path)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("raw_tif", type=Path)
    parser.add_argument("registered_json", type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("evals/structural_review"))
    parser.add_argument("--samples-per-strut", type=int, default=31)
    parser.add_argument("--radius", type=int, default=4)
    parser.add_argument("--material-threshold", type=float)
    parser.add_argument("--segmentation-volume", type=Path)
    parser.add_argument("--skeleton-volume", type=Path)
    parser.add_argument("--low-density-ratio", type=float, default=0.75)
    parser.add_argument("--thin-ratio", type=float, default=0.70)
    parser.add_argument("--load-raw-into-memory", action="store_true", help="Use about the TIFF file size in RAM to accelerate repeated random neighborhood reads")
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--strut-limit", type=int, help="Diagnostic subset limit; omit for the complete registered design")
    args = parser.parse_args()

    raw = tifffile.memmap(args.raw_tif)
    if args.load_raw_into_memory:
        raw = np.array(raw)
    segmentation = load_optional_volume(args.segmentation_volume)
    skeleton = load_optional_volume(args.skeleton_volume)
    for name, volume in (("segmentation", segmentation), ("skeleton", skeleton)):
        if volume is not None and volume.shape != raw.shape:
            raise ValueError(f"{name} volume shape {volume.shape} does not match raw CT shape {raw.shape}")
    graph = json.loads(args.registered_json.read_text(encoding="utf-8"))
    junctions = {item["id"]: np.asarray(item["position"], dtype=float) for item in graph["junctions"]}
    offsets = neighborhood_offsets(args.radius)
    analyses = []
    all_evidence = []
    struts = graph["struts"][: args.strut_limit] if args.strut_limit else graph["struts"]
    starts = np.asarray([junctions[item["junction0"]] for item in struts])
    ends = np.asarray([junctions[item["junction1"]] for item in struts])
    for batch_start in range(0, len(struts), args.batch_size):
        batch_end = min(batch_start + args.batch_size, len(struts))
        points_batch, evidence_batch, counts_batch, valid_batch = sample_neighborhoods_batch(
            raw, starts[batch_start:batch_end], ends[batch_start:batch_end], offsets,
            args.samples_per_strut, args.material_threshold,
        )
        for local, strut in enumerate(struts[batch_start:batch_end]):
            start = starts[batch_start + local]
            end = ends[batch_start + local]
            evidence = evidence_batch[local]
            analyses.append({"strut": strut, "points": points_batch[local], "evidence": evidence, "counts": counts_batch[local] if args.material_threshold is not None else None, "valid": valid_batch[local], "orientation": orientation_key(start, end)})
            all_evidence.append(evidence[2:-2])

    evidence_values = np.concatenate(all_evidence)
    automatic_threshold = float(threshold_otsu(evidence_values))
    material_threshold = args.material_threshold if args.material_threshold is not None else automatic_threshold

    if args.material_threshold is None:
        for batch_start in range(0, len(struts), args.batch_size):
            batch_end = min(batch_start + args.batch_size, len(struts))
            _, _, counts_batch, _ = sample_neighborhoods_batch(raw, starts[batch_start:batch_end], ends[batch_start:batch_end], offsets, args.samples_per_strut, material_threshold)
            for local, item in enumerate(analyses[batch_start:batch_end]):
                item["counts"] = counts_batch[local]
    for item in analyses:
        item["support"] = item["evidence"] >= material_threshold
        item["thickness"] = equivalent_radius(item["counts"])
        item["legacy"] = classify_legacy(item["support"])
    for name, volume in (("segmentation", segmentation), ("skeleton", skeleton)):
        if volume is None:
            continue
        for batch_start in range(0, len(struts), args.batch_size):
            batch_end = min(batch_start + args.batch_size, len(struts))
            _, _, counts_batch, _ = sample_neighborhoods_batch(volume, starts[batch_start:batch_end], ends[batch_start:batch_end], offsets, args.samples_per_strut, 0.5)
            for local, item in enumerate(analyses[batch_start:batch_end]):
                item[f"{name}_support_fraction"] = float((counts_batch[local, 2:-2] > 0).mean())

    healthy_by_orientation: dict[str, list[dict]] = defaultdict(list)
    globally_healthy = []
    for item in analyses:
        if item["legacy"][0] == "supported" and float(item["support"][2:-2].mean()) >= 0.85 and float(item["valid"][2:-2].mean()) >= 0.90:
            healthy_by_orientation[item["orientation"]].append(item)
            globally_healthy.append(item)
    if not globally_healthy:
        globally_healthy = analyses
    global_density = float(np.median([np.median(item["evidence"][2:-2]) for item in globally_healthy]))
    global_thickness = float(np.median([np.median(item["thickness"][2:-2]) for item in globally_healthy]))
    orientation_baselines = {}
    for key, peers in healthy_by_orientation.items():
        if len(peers) >= 10:
            orientation_baselines[key] = (
                float(np.median([np.median(peer["evidence"][2:-2]) for peer in peers])),
                float(np.median([np.median(peer["thickness"][2:-2]) for peer in peers])),
            )

    records = []
    legacy_counts = Counter()
    enhanced_counts = Counter()
    flag_counts = Counter()
    for item in analyses:
        strut = item["strut"]
        legacy_class, legacy_severity, unsupported_run = item["legacy"]
        density_baseline, thickness_baseline = orientation_baselines.get(item["orientation"], (global_density, global_thickness))
        features = enhanced_features(
            item["support"], item["evidence"], item["thickness"], density_baseline, thickness_baseline,
            item["valid"], legacy_class, args.low_density_ratio, args.thin_ratio,
        )
        record = {
            "strut_id": strut["id"], "junction0": strut["junction0"], "junction1": strut["junction1"],
            "classification": legacy_class, "severity": legacy_severity,
            "material_evidence_threshold": material_threshold, "unsupported_run": list(unsupported_run),
            "sample_points_xyz": item["points"].tolist(), **features,
        }
        if "segmentation_support_fraction" in item:
            record["segmentation_support_fraction"] = item["segmentation_support_fraction"]
        if "skeleton_support_fraction" in item:
            record["skeleton_support_fraction"] = item["skeleton_support_fraction"]
        records.append(record)
        legacy_counts[legacy_class] += 1
        enhanced_counts[features["enhanced_classification"]] += 1
        flag_counts.update(features["secondary_flags"])

    defects = [item for item in records if item["enhanced_classification"] != "supported"]
    priority = {name: index for index, name in enumerate(ENHANCED_CLASSES)}
    defects.sort(key=lambda item: (priority[item["enhanced_classification"]], -item["enhanced_severity"]))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "schema_version": 2,
        "method": "registered-design multi-feature evidence in raw CT",
        "coordinate_mapping": "JSON (x,y,z) to TIFF [z,y,x]",
        "volume_shape": list(raw.shape), "struts_evaluated": len(analyses),
        "samples_per_strut": args.samples_per_strut, "neighborhood_radius_voxels": args.radius,
        "material_evidence": "90th percentile CT intensity within spherical neighborhood",
        "thickness_estimate": "equivalent radius from above-threshold voxel count in spherical neighborhood",
        "selected_material_threshold": material_threshold, "evidence_otsu_threshold": automatic_threshold,
        "material_threshold_source": "explicit visible-material threshold" if args.material_threshold is not None else "evidence Otsu threshold",
        "low_density_ratio_threshold": args.low_density_ratio, "thin_ratio_threshold": args.thin_ratio,
        "classification_counts": {name: legacy_counts[name] for name in LEGACY_CLASSES},
        "enhanced_classification_counts": {name: enhanced_counts[name] for name in ENHANCED_CLASSES},
        "secondary_flag_counts": dict(sorted(flag_counts.items())),
        "optional_evidence": {"segmentation_volume": str(args.segmentation_volume) if args.segmentation_volume else None, "skeleton_volume": str(args.skeleton_volume) if args.skeleton_volume else None},
        "raw_loaded_into_memory": args.load_raw_into_memory,
        "batch_size": args.batch_size,
        "warning": "Classes are registered-design candidates. Calibrate density/thickness ratios on verified healthy and defective struts before treating them as ground truth.",
        "defects": defects,
    }
    (args.output_dir / "structural_defects.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()

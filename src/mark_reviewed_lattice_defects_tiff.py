"""Paint reviewed junction and strut findings into an existing RGB TIFF.

This module is a visualization-only post-processor. It does not score the CT
volume or change any classification. The input TIFF should be the RGB marked
stack produced by ``scan_lattice_junctions(write_marked_tiff=True)``. Junction
and strut classes are read from the CSV files prepared by the Crosshair
publishers.

Junctions are hollow circles repeated through an axial slab, and struts are
hollow rectangular tubes. The grayscale CT evidence remains visible inside
both annotations. The TIFF is modified in place to avoid copying multi-gigabyte
volumes; source CT inputs should never be passed directly.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import tifffile

JUNCTION_COLORS: dict[str, tuple[int, int, int]] = {
    "systematic_missing_region": (255, 191, 0),
    "confirmed_isolated_missing": (255, 64, 64),
}

STRUT_COLORS: dict[str, tuple[int, int, int]] = {
    "systematic_missing": (255, 191, 0),
    "missing": (255, 64, 64),
    "broken": (0, 210, 220),
    "unreviewed": (224, 80, 160),
}

LABELS = {
    "systematic_missing_region": "Systematic missing-region junction",
    "confirmed_isolated_missing": "Confirmed isolated missing junction",
    "systematic_missing": "Systematic missing strut",
    "missing": "Missing strut",
    "broken": "Broken strut",
    "unreviewed": "Unreviewed strut measurement",
}

LEGACY_STRUT_CLASSIFICATIONS = {
    "systematic_missing_strut": "systematic_missing",
    "stochastic_missing_strut": "missing",
    "missing_candidate": "unreviewed",
    "partial_candidate": "unreviewed",
}


def _read_junctions(path: Path) -> dict[str, np.ndarray]:
    """Return reviewed junction coordinates grouped by classification."""
    grouped: dict[str, list[tuple[int, int, int]]] = defaultdict(list)
    with path.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            classification = row["classification"]
            if classification not in JUNCTION_COLORS:
                continue
            grouped[classification].append(
                (
                    int(round(float(row["x"]))),
                    int(round(float(row["y"]))),
                    int(round(float(row["z"]))),
                )
            )
    return {
        classification: np.asarray(points, dtype=np.int64)
        for classification, points in grouped.items()
    }


def _read_struts(
    path: Path,
) -> dict[str, list[tuple[np.ndarray, np.ndarray]]]:
    """Return reviewed strut endpoint pairs grouped by classification."""
    rows_by_id: dict[int, list[dict[str, str]]] = defaultdict(list)
    with path.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            if row.get("x"):
                rows_by_id[int(row["strut_id"])].append(row)

    grouped: dict[str, list[tuple[np.ndarray, np.ndarray]]] = defaultdict(list)
    for strut_id, rows in rows_by_id.items():
        if len(rows) != 2:
            raise ValueError(
                f"strut {strut_id} has {len(rows)} coordinate rows; expected 2"
            )
        first_row = rows[0]
        classification = (
            first_row.get("defect_classification")
            or first_row.get("display_group")
            or first_row.get("classification", "")
        )
        classification = LEGACY_STRUT_CLASSIFICATIONS.get(
            classification, classification
        )
        if classification not in STRUT_COLORS:
            continue
        second_row = rows[1]
        second_classification = (
            second_row.get("defect_classification")
            or second_row.get("display_group")
            or second_row.get("classification", "")
        )
        second_classification = LEGACY_STRUT_CLASSIFICATIONS.get(
            second_classification, second_classification
        )
        if second_classification != classification:
            raise ValueError(f"strut {strut_id} has inconsistent classifications")
        endpoints = [
            np.asarray(
                [float(row["x"]), float(row["y"]), float(row["z"])],
                dtype=np.float64,
            )
            for row in rows
        ]
        grouped[classification].append((endpoints[0], endpoints[1]))
    return dict(grouped)


def _paint_junction_circle(
    rgb: np.ndarray,
    center_xyz: np.ndarray,
    radius: int,
    color: tuple[int, int, int],
    *,
    thickness: int = 2,
) -> None:
    """Paint a hollow circle through an axial slab around one junction.

    A spherical shell contracts to a dot near its first and last TIFF pages.
    Repeating the same XY annulus through the junction's Z extent makes the
    annotation read as a circle while the grayscale evidence inside remains
    visible.
    """
    if radius < 1 or thickness < 1 or thickness > radius:
        raise ValueError(
            "circle radius and thickness must satisfy 1 <= thickness <= radius"
        )

    x, y, z = np.rint(center_xyz).astype(np.int64)
    z_size, y_size, x_size, _ = rgb.shape
    z0, z1 = max(z - radius, 0), min(z + radius + 1, z_size)
    y0, y1 = max(y - radius, 0), min(y + radius + 1, y_size)
    x0, x1 = max(x - radius, 0), min(x + radius + 1, x_size)
    if z0 >= z1 or y0 >= y1 or x0 >= x1:
        return

    yy, xx = np.ogrid[y0:y1, x0:x1]
    distance_squared = (yy - y) ** 2 + (xx - x) ** 2
    inner_radius = max(radius - thickness, 0)
    annulus = (distance_squared <= radius**2) & (
        distance_squared > inner_radius**2
    )
    slab = rgb[z0:z1, y0:y1, x0:x1]
    slab[:, annulus, :] = np.asarray(color, dtype=np.uint8)


def _paint_strut_rectangle(
    rgb: np.ndarray,
    start_xyz: np.ndarray,
    end_xyz: np.ndarray,
    radius: int,
    color: tuple[int, int, int],
    *,
    thickness: int = 1,
) -> None:
    """Paint a hollow rectangular tube around a strut segment.

    Chebyshev distance gives the tube a square cross-section. Its longitudinal
    faces therefore appear as a rectangular corridor around the strut rather
    than as a colored centerline. Only the shell is colored, leaving the CT
    voxels inside the corridor unchanged.
    """
    if radius < 1 or thickness < 1 or thickness > radius:
        raise ValueError(
            "rectangle radius and thickness must satisfy 1 <= thickness <= radius"
        )

    start = np.asarray(start_xyz, dtype=np.float64)
    end = np.asarray(end_xyz, dtype=np.float64)
    lower = np.floor(np.minimum(start, end) - radius).astype(np.int64)
    upper = np.ceil(np.maximum(start, end) + radius).astype(np.int64) + 1
    x_size = rgb.shape[2]
    y_size = rgb.shape[1]
    z_size = rgb.shape[0]
    lower = np.maximum(lower, (0, 0, 0))
    upper = np.minimum(upper, (x_size, y_size, z_size))
    if np.any(lower >= upper):
        return

    x0, y0, z0 = lower
    x1, y1, z1 = upper
    zz, yy, xx = np.meshgrid(
        np.arange(z0, z1),
        np.arange(y0, y1),
        np.arange(x0, x1),
        indexing="ij",
    )
    coordinates = np.stack((xx, yy, zz), axis=-1).astype(np.float64)
    direction = end - start
    length_squared = float(np.dot(direction, direction))
    if length_squared == 0:
        closest = np.broadcast_to(start, coordinates.shape)
    else:
        parameter = np.sum((coordinates - start) * direction, axis=-1)
        parameter = np.clip(parameter / length_squared, 0.0, 1.0)
        closest = start + parameter[..., None] * direction

    distance = np.max(np.abs(coordinates - closest), axis=-1)
    shell = (distance <= radius) & (distance > radius - thickness)
    rgb[z0:z1, y0:y1, x0:x1][shell] = np.asarray(color, dtype=np.uint8)


def paint_reviewed_findings(
    tiff_path: Path,
    junction_csv: Path,
    strut_csv: Path,
    *,
    junction_radius: int = 8,
    strut_marker_radius: int = 3,
) -> dict[str, int]:
    """Modify a derived RGB TIFF in place and return painted element counts."""
    rgb = tifffile.memmap(tiff_path, mode="r+")
    if rgb.ndim != 4 or rgb.shape[-1] != 3 or rgb.dtype != np.uint8:
        raise ValueError(
            "input must be a uint8 RGB TIFF with shape (z, y, x, 3); "
            f"got shape {rgb.shape}, dtype {rgb.dtype}"
        )

    struts = _read_struts(strut_csv)
    junctions = _read_junctions(junction_csv)
    counts: Counter[str] = Counter()

    # Paint struts first so endpoint junction circles remain visible on top.
    for classification in STRUT_COLORS:
        color = STRUT_COLORS[classification]
        for start_xyz, end_xyz in struts.get(classification, []):
            _paint_strut_rectangle(
                rgb,
                start_xyz,
                end_xyz,
                strut_marker_radius,
                color,
                thickness=1,
            )
            counts[classification] += 1

    for classification in JUNCTION_COLORS:
        points = junctions.get(classification)
        if points is None or not len(points):
            continue
        for point in points:
            _paint_junction_circle(
                rgb,
                point,
                junction_radius,
                JUNCTION_COLORS[classification],
                thickness=2,
            )
        counts[classification] += len(points)

    rgb.flush()
    del rgb
    return dict(counts)


def _write_legend(
    path: Path,
    *,
    tiff_path: Path,
    junction_csv: Path,
    strut_csv: Path,
    counts: dict[str, int],
    junction_radius: int,
    strut_marker_radius: int,
) -> None:
    legend = {
        "marked_tiff": str(tiff_path.resolve()),
        "classification_sources": [
            str(junction_csv.resolve()),
            str(strut_csv.resolve()),
        ],
        "marker_geometry": {
            "junction_axial_circle_radius_voxels": junction_radius,
            "junction_axial_circle_thickness_voxels": 2,
            "junction_axial_circle_half_depth_voxels": junction_radius,
            "strut_rectangle_half_width_voxels": strut_marker_radius,
            "strut_rectangle_shell_thickness_voxels": 1,
            "note": (
                "Junction circles and strut rectangular tubes are hollow so "
                "the CT evidence remains visible. The strut display width is "
                "not the detector radius."
            ),
        },
        "classes": {
            classification: {
                "label": LABELS[classification],
                "rgb": list(
                    JUNCTION_COLORS.get(
                        classification, STRUT_COLORS.get(classification)
                    )
                ),
                "count": counts.get(classification, 0),
            }
            for classification in (*JUNCTION_COLORS, *STRUT_COLORS)
        },
    }
    path.write_text(json.dumps(legend, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Paint reviewed lattice findings into a derived RGB TIFF."
    )
    parser.add_argument(
        "tiff",
        type=Path,
        help=(
            "Derived uint8 RGB TIFF to modify in place. Do not pass the source CT."
        ),
    )
    parser.add_argument("--junction-csv", type=Path, required=True)
    parser.add_argument("--strut-csv", type=Path, required=True)
    parser.add_argument("--junction-radius", type=int, default=8)
    parser.add_argument("--strut-marker-radius", type=int, default=3)
    parser.add_argument("--legend-json", type=Path, required=True)
    args = parser.parse_args()

    for path in (args.tiff, args.junction_csv, args.strut_csv):
        if not path.is_file():
            raise FileNotFoundError(path)
    if args.junction_radius < 1 or args.strut_marker_radius < 1:
        raise ValueError("marker radii must be positive")

    counts = paint_reviewed_findings(
        args.tiff,
        args.junction_csv,
        args.strut_csv,
        junction_radius=args.junction_radius,
        strut_marker_radius=args.strut_marker_radius,
    )
    args.legend_json.parent.mkdir(parents=True, exist_ok=True)
    _write_legend(
        args.legend_json,
        tiff_path=args.tiff,
        junction_csv=args.junction_csv,
        strut_csv=args.strut_csv,
        counts=counts,
        junction_radius=args.junction_radius,
        strut_marker_radius=args.strut_marker_radius,
    )
    print(json.dumps({"tiff": str(args.tiff), "counts": counts}, indent=2))


if __name__ == "__main__":
    main()

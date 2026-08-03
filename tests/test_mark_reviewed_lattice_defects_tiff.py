"""Tests for slice-readable reviewed-defect TIFF annotations."""

import csv

import numpy as np

from mark_reviewed_lattice_defects_tiff import (
    _paint_junction_circle,
    _paint_strut_rectangle,
    _read_struts,
)


def test_junction_marker_is_a_full_circle_on_every_page_in_its_slab() -> None:
    rgb = np.zeros((15, 15, 15, 3), dtype=np.uint8)
    color = (255, 64, 64)

    _paint_junction_circle(
        rgb,
        np.asarray((7, 7, 7)),
        radius=3,
        color=color,
        thickness=1,
    )

    for z in range(4, 11):
        assert rgb[z, 7, 10].tolist() == list(color)
        assert rgb[z, 7, 7].tolist() == [0, 0, 0]
    assert rgb[3].sum() == 0
    assert rgb[11].sum() == 0


def test_strut_marker_is_a_hollow_rectangular_corridor() -> None:
    rgb = np.zeros((15, 15, 18, 3), dtype=np.uint8)
    color = (0, 210, 220)

    _paint_strut_rectangle(
        rgb,
        np.asarray((4, 7, 7)),
        np.asarray((13, 7, 7)),
        radius=2,
        color=color,
        thickness=1,
    )

    # Long outer wall and end cap form a rectangle around the centerline.
    assert rgb[7, 9, 8].tolist() == list(color)
    assert rgb[7, 7, 2].tolist() == list(color)

    # The strut center and the evidence immediately around it remain visible.
    assert rgb[7, 7, 8].tolist() == [0, 0, 0]
    assert rgb[7, 8, 8].tolist() == [0, 0, 0]


def test_marker_geometry_rejects_invalid_thickness() -> None:
    rgb = np.zeros((5, 5, 5, 3), dtype=np.uint8)

    with np.testing.assert_raises(ValueError):
        _paint_junction_circle(rgb, np.asarray((2, 2, 2)), 2, (255, 0, 0), thickness=3)
    with np.testing.assert_raises(ValueError):
        _paint_strut_rectangle(
            rgb,
            np.asarray((1, 2, 2)),
            np.asarray((3, 2, 2)),
            2,
            (255, 0, 0),
            thickness=0,
        )


def test_reads_three_class_strut_csv_and_unreviewed_display_state(tmp_path) -> None:
    path = tmp_path / "struts.csv"
    fields = [
        "strut_id", "x", "y", "z", "defect_classification",
        "display_group",
    ]
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for strut_id, classification, display_group in (
            (1, "broken", "broken"),
            (2, "", "unreviewed"),
        ):
            for x in (1, 4):
                writer.writerow({
                    "strut_id": strut_id,
                    "x": x,
                    "y": 2,
                    "z": 3,
                    "defect_classification": classification,
                    "display_group": display_group,
                })
            writer.writerow({
                "strut_id": strut_id,
                "x": "",
                "y": "",
                "z": "",
                "defect_classification": classification,
                "display_group": display_group,
            })

    grouped = _read_struts(path)

    assert len(grouped["broken"]) == 1
    assert len(grouped["unreviewed"]) == 1

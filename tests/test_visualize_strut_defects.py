"""Tests for strut-only and combined lattice Crosshair publishers."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

import mcp_server
from project_crosshair.visualize_lattice_defects import (
    build_panels as build_lattice_panels,
    lattice_click_lookup,
    prepare_lattice_dashboard,
)
from project_crosshair.visualize_junction_defects import _load_lattice
from project_crosshair.visualize_strut_defects import (
    build_panels as build_strut_panels,
    infer_strut_parameters,
    prepare_strut_dashboard,
    strut_click_lookup,
)

RADIUS = 3
CAP = 8.0


def test_lattice_loader_matches_detector_sorted_merged_ids(tmp_path: Path) -> None:
    lattice_path = tmp_path / "registered.json"
    lattice_path.write_text(json.dumps({
        "junctions": [
            {"id": 0, "position": [10, 0, 0]},
            {"id": 1, "position": [0, 0, 0]},
            {"id": 2, "position": [10, 0, 0]},
            {"id": 3, "position": [5, 0, 0]},
        ],
        "struts": [
            {"junction0": 1, "junction1": 3},
            {"junction0": 0, "junction1": 3},
        ],
    }))

    positions, edges = _load_lattice(lattice_path)

    assert positions == [[0, 0, 0], [5, 0, 0], [10, 0, 0]]
    assert edges == [(0, 1), (2, 1)]


def _scan_both(lattice, output_dir: Path) -> None:
    junction_result = mcp_server.scan_lattice_junctions(
        str(lattice.volume_path), str(lattice.registered_json_path),
        str(output_dir), radius=RADIUS,
    )
    strut_result = mcp_server.scan_lattice_struts(
        str(lattice.volume_path), str(lattice.registered_json_path),
        str(output_dir), radius=RADIUS, cap_voxels=CAP,
    )
    assert "Error" not in junction_result
    assert "Error" not in strut_result


def test_prepares_true_strut_lines_and_unreviewed_queue(
    strut_lattice, tmp_path: Path
) -> None:
    output_dir = tmp_path / "scan"
    _scan_both(strut_lattice, output_dir)

    dashboard = prepare_strut_dashboard(
        output_dir, registered_json=strut_lattice.registered_json_path,
    )

    assert (dashboard.radius, dashboard.cap_voxels) == (RADIUS, CAP)
    assert dashboard.counts["unreviewed"] == 2
    assert dashboard.counts["systematic_missing"] == 0
    assert dashboard.counts["missing"] == 0
    assert dashboard.counts["broken"] == 0
    with dashboard.lines_file.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 3 * strut_lattice.n_struts
    missing_rows = [
        row for row in rows
        if int(row["strut_id"]) == strut_lattice.missing_strut_id
    ]
    assert {row["display_group"] for row in missing_rows} == {"unreviewed"}
    assert {row["defect_classification"] for row in missing_rows} == {""}
    assert "Endpoints:" in missing_rows[0]["hover_text"]
    assert dashboard.counts_file.read_text().splitlines() == [
        "classification,count,color"
    ]


def test_issue_files_enrich_struts_without_a_unified_manifest(
    strut_lattice, tmp_path: Path
) -> None:
    output_dir = tmp_path / "scan"
    _scan_both(strut_lattice, output_dir)
    issue_path = output_dir / "strut_scan_systematic_removed_face.json"
    issue_path.write_text(json.dumps({
        "struts": [{"strut_id": strut_lattice.missing_strut_id}]
    }))

    dashboard = prepare_strut_dashboard(
        output_dir, registered_json=strut_lattice.registered_json_path,
    )

    assert dashboard.counts["systematic_missing"] == 1
    assert dashboard.counts["unreviewed"] == 1
    assert issue_path.name in dashboard.classification_note
    assert "Systematic missing,1" in dashboard.counts_file.read_text()


def test_unified_manifest_classifies_missing_and_broken(
    strut_lattice, tmp_path: Path
) -> None:
    output_dir = tmp_path / "scan"
    _scan_both(strut_lattice, output_dir)
    (output_dir / "strut_defect_classification.json").write_text(json.dumps({
        "schema_version": 1,
        "strut_radius": RADIUS,
        "cap_voxels": CAP,
        "systematic_missing": [],
        "missing": [{
            "strut_id": strut_lattice.missing_strut_id,
            "reason": "isolated",
            "related_junction_id": None,
            "review_note": "empty scored span",
        }],
        "broken": [{
            "strut_id": strut_lattice.partial_strut_id,
            "review_note": "mid-span discontinuity",
        }],
        "rejected_candidates": [],
    }))

    dashboard = prepare_strut_dashboard(
        output_dir, registered_json=strut_lattice.registered_json_path,
    )

    assert dashboard.counts["missing"] == 1
    assert dashboard.counts["broken"] == 1
    assert dashboard.counts["unreviewed"] == 0
    assert "strut_defect_classification.json" in dashboard.classification_note
    counts = dashboard.counts_file.read_text()
    assert "Missing,1" in counts
    assert "Broken,1" in counts
    with dashboard.lines_file.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    broken = next(
        row for row in rows
        if int(row["strut_id"]) == strut_lattice.partial_strut_id
    )
    assert broken["status"] == "partial"
    assert broken["defect_classification"] == "broken"
    assert broken["display_group"] == "broken"


def test_manifest_records_missing_junction_provenance(
    strut_lattice, tmp_path: Path
) -> None:
    output_dir = tmp_path / "scan"
    _scan_both(strut_lattice, output_dir)
    with (output_dir / f"strut_scan_r{RADIUS}_c{int(CAP)}.csv").open(
        newline="", encoding="utf-8"
    ) as stream:
        row = next(
            item for item in csv.DictReader(stream)
            if int(item["strut_id"]) == strut_lattice.missing_strut_id
        )
    related_junction = int(row["junction0"])
    (output_dir / "strut_defect_classification.json").write_text(json.dumps({
        "schema_version": 1,
        "strut_radius": RADIUS,
        "cap_voxels": CAP,
        "systematic_missing": [],
        "missing": [{
            "strut_id": strut_lattice.missing_strut_id,
            "reason": "missing_junction_corroboration",
            "related_junction_id": related_junction,
            "review_note": "supports the junction finding",
        }],
        "broken": [],
        "rejected_candidates": [],
    }))

    dashboard = prepare_strut_dashboard(
        output_dir, registered_json=strut_lattice.registered_json_path,
    )
    with dashboard.lines_file.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    finding = next(
        item for item in rows
        if int(item["strut_id"]) == strut_lattice.missing_strut_id
    )
    assert finding["reason"] == "missing_junction_corroboration"
    assert finding["related_junction_id"] == str(related_junction)
    assert f"Related junction: {related_junction}" in finding["hover_text"]


def test_manifest_rejects_parameter_mismatch_and_incompatible_status(
    strut_lattice, tmp_path: Path
) -> None:
    output_dir = tmp_path / "scan"
    _scan_both(strut_lattice, output_dir)
    manifest_path = output_dir / "strut_defect_classification.json"
    manifest = {
        "schema_version": 1,
        "strut_radius": RADIUS + 1,
        "cap_voxels": CAP,
        "systematic_missing": [],
        "missing": [],
        "broken": [],
        "rejected_candidates": [],
    }
    manifest_path.write_text(json.dumps(manifest))

    with pytest.raises(ValueError, match="parameters do not match"):
        prepare_strut_dashboard(
            output_dir, registered_json=strut_lattice.registered_json_path,
        )

    manifest["strut_radius"] = RADIUS
    manifest["broken"] = [{"strut_id": strut_lattice.missing_strut_id}]
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="raw status is 'missing'"):
        prepare_strut_dashboard(
            output_dir, registered_json=strut_lattice.registered_json_path,
        )

    manifest["broken"] = [{"strut_id": strut_lattice.partial_strut_id}]
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="must include a review_note"):
        prepare_strut_dashboard(
            output_dir, registered_json=strut_lattice.registered_json_path,
        )


def test_manifest_systematic_precedence_and_ignores_legacy_files(
    strut_lattice, tmp_path: Path
) -> None:
    output_dir = tmp_path / "scan"
    _scan_both(strut_lattice, output_dir)
    (output_dir / "strut_scan_stochastic_legacy.json").write_text(json.dumps({
        "strut_ids": [strut_lattice.missing_strut_id]
    }))
    (output_dir / "strut_defect_classification.json").write_text(json.dumps({
        "schema_version": 1,
        "strut_radius": RADIUS,
        "cap_voxels": CAP,
        "systematic_missing": [{
            "strut_id": strut_lattice.partial_strut_id,
            "issue": "removed_face",
            "review_note": "systematic attribution wins",
        }],
        "missing": [{
            "strut_id": strut_lattice.missing_strut_id,
            "reason": "isolated",
            "related_junction_id": None,
            "review_note": "reviewed isolated absence",
        }],
        "broken": [],
        "rejected_candidates": [],
    }))

    dashboard = prepare_strut_dashboard(
        output_dir, registered_json=strut_lattice.registered_json_path,
    )

    assert dashboard.counts["systematic_missing"] == 1
    assert dashboard.counts["missing"] == 1
    assert dashboard.counts["broken"] == 0
    assert "legacy" not in dashboard.classification_note.lower()


def test_manifest_rejects_duplicate_and_unknown_ids(
    strut_lattice, tmp_path: Path
) -> None:
    output_dir = tmp_path / "scan"
    _scan_both(strut_lattice, output_dir)
    manifest_path = output_dir / "strut_defect_classification.json"
    manifest = {
        "schema_version": 1,
        "strut_radius": RADIUS,
        "cap_voxels": CAP,
        "systematic_missing": [{
            "strut_id": strut_lattice.missing_strut_id,
            "issue": "removed_face",
            "review_note": "reviewed systematic absence",
        }],
        "missing": [{
            "strut_id": strut_lattice.missing_strut_id,
            "reason": "isolated",
            "review_note": "reviewed isolated absence",
        }],
        "broken": [],
        "rejected_candidates": [],
    }
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="assigned more than once"):
        prepare_strut_dashboard(
            output_dir, registered_json=strut_lattice.registered_json_path,
        )

    manifest["systematic_missing"] = []
    manifest["missing"] = [{
        "strut_id": strut_lattice.n_struts + 1,
        "reason": "isolated",
    }]
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="unknown strut id"):
        prepare_strut_dashboard(
            output_dir, registered_json=strut_lattice.registered_json_path,
        )


def test_unknown_issue_id_is_rejected(strut_lattice, tmp_path: Path) -> None:
    output_dir = tmp_path / "scan"
    _scan_both(strut_lattice, output_dir)
    (output_dir / "strut_scan_stochastic_bad.json").write_text(
        json.dumps({"strut_ids": [strut_lattice.n_struts + 10]})
    )

    with pytest.raises(ValueError, match="unknown strut ids"):
        prepare_strut_dashboard(
            output_dir, registered_json=strut_lattice.registered_json_path,
        )


def test_parameter_inference_refuses_ambiguous_sweeps(tmp_path: Path) -> None:
    for stem in ("strut_scan_r3_c8", "strut_scan_r4_c8"):
        (tmp_path / f"{stem}_summary.json").write_text("{}")

    with pytest.raises(ValueError, match="multiple strut parameter pairs"):
        infer_strut_parameters(tmp_path)
    assert infer_strut_parameters(tmp_path, radius=3) == (3, 8.0)


def test_strut_panels_have_3d_lines_bar_and_summary(strut_lattice, tmp_path: Path) -> None:
    output_dir = tmp_path / "scan"
    _scan_both(strut_lattice, output_dir)
    dashboard = prepare_strut_dashboard(
        output_dir, registered_json=strut_lattice.registered_json_path,
    )

    lattice, detail, counts, summary = build_strut_panels(dashboard)

    assert lattice["row"] == 1 and lattice["col"] == 1
    assert all(trace["type"] == "scatter3d" for trace in lattice["spec"]["data"])
    assert lattice["spec"]["layout"]["scene"]["aspectmode"] == "data"
    assert counts["spec"]["data"][0]["type"] == "bar"
    assert counts["spec"]["layout"]["yaxis"]["title"]["text"] == "Number of struts"
    assert detail["type"] == "markdown"
    assert detail["row"] == 1 and detail["col"] == 2
    assert summary["type"] == "markdown"
    clicked_ids = {
        element_id
        for lookup in strut_click_lookup(dashboard).values()
        for element_id in lookup.element_ids
    }
    assert clicked_ids == set(range(strut_lattice.n_struts))


def test_combined_dashboard_integrates_both_element_types(
    strut_lattice, tmp_path: Path
) -> None:
    output_dir = tmp_path / "scan"
    _scan_both(strut_lattice, output_dir)
    dashboard = prepare_lattice_dashboard(
        output_dir, registered_json=strut_lattice.registered_json_path,
    )

    lattice, detail, junction_counts, strut_counts, summary = build_lattice_panels(
        dashboard
    )

    names = {trace["name"] for trace in lattice["spec"]["data"]}
    assert "Present" in names
    assert "Present strut" in names
    assert "Unreviewed measurement" in names
    assert lattice["row"] == 1 and lattice["col"] == 1
    assert detail["row"] == 1 and detail["col"] == 2
    assert junction_counts["row"] == 2 and junction_counts["col"] == 1
    assert junction_counts["spec"]["data"][0]["type"] == "bar"
    assert strut_counts["row"] == 2 and strut_counts["col"] == 2
    assert summary["row"] == 3 and summary["col_span"] == 2
    assert "does not create or modify classification data" in dashboard.summary_text
    lookups = lattice_click_lookup(dashboard)
    assert {lookup.element_type for lookup in lookups.values()} == {
        'junction', 'strut'
    }


def test_combined_dashboard_requires_both_scan_types(strut_lattice, tmp_path: Path) -> None:
    output_dir = tmp_path / "scan"
    result = mcp_server.scan_lattice_junctions(
        str(strut_lattice.volume_path), str(strut_lattice.registered_json_path),
        str(output_dir), radius=RADIUS,
    )
    assert "Error" not in result

    with pytest.raises(FileNotFoundError, match="no strut scan summary files"):
        prepare_lattice_dashboard(
            output_dir, registered_json=strut_lattice.registered_json_path,
        )

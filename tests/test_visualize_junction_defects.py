"""Tests for the reusable scan-junction Crosshair publisher."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import mcp_server

from project_crosshair.visualize_junction_defects import (
    build_panels,
    junction_click_lookup,
    prepare_crosshair_data,
)


def _scan(synthetic_lattice, output_dir: Path) -> None:
    result = mcp_server.scan_lattice_junctions(
        str(synthetic_lattice.volume_path),
        str(synthetic_lattice.registered_json_path),
        str(output_dir),
        radius=8,
    )
    assert "Error" not in result


def test_prepares_true_wireframe_and_unreviewed_candidate(
    synthetic_lattice, tmp_path: Path
) -> None:
    output_dir = tmp_path / "scan"
    _scan(synthetic_lattice, output_dir)

    dashboard = prepare_crosshair_data(
        output_dir,
        registered_json=synthetic_lattice.registered_json_path,
    )

    assert dashboard.has_wireframe
    assert dashboard.counts["present"] == 26
    assert dashboard.counts["isolated_candidate"] == 1
    assert dashboard.counts["confirmed_isolated_missing"] == 0
    assert dashboard.nodes_file.is_file()
    assert dashboard.counts_file.is_file()
    summary = json.loads((output_dir / 'junction_scan_r8_summary.json').read_text())
    assert Path(summary['volume']['path']) == synthetic_lattice.volume_path.resolve()
    assert Path(summary['registered_json']['path']) == (
        synthetic_lattice.registered_json_path.resolve()
    )
    # One header plus two endpoints and a separator for every real strut.
    assert len(dashboard.wireframe_file.read_text().splitlines()) == (
        1 + 3 * synthetic_lattice.n_struts
    )
    with dashboard.nodes_file.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    candidate = next(row for row in rows if row["classification"] == "isolated_candidate")
    assert int(candidate["junction_id"]) >= 0
    assert "Unreviewed scan candidate" in candidate["review_note"]


def test_classification_manifest_drives_confirmed_defect_count(
    synthetic_lattice, tmp_path: Path
) -> None:
    output_dir = tmp_path / "scan"
    _scan(synthetic_lattice, output_dir)
    with (output_dir / "junction_scan_r8_summary.json").open() as stream:
        summary = json.load(stream)
    defect_id = summary["candidates"][0]["junction_id"]
    (output_dir / "junction_defect_classification.json").write_text(json.dumps({
        "schema_version": 1,
        "alignment_verdict": "PASS",
        "baseline_radius": 8,
        "systematic_regions": [],
        "confirmed_missing_junctions": [
            {"junction_id": defect_id, "review_note": "confirmed in slice"}
        ],
        "rejected_candidates": [],
        "unresolved_candidates": [],
    }))

    dashboard = prepare_crosshair_data(
        output_dir,
        registered_json=synthetic_lattice.registered_json_path,
    )

    assert dashboard.counts["confirmed_isolated_missing"] == 1
    assert dashboard.counts["isolated_candidate"] == 0
    counts = dashboard.counts_file.read_text()
    assert "Confirmed isolated defect,1" in counts
    assert "Classification manifest loaded; alignment PASS" in dashboard.summary_text


def test_panels_include_3d_nodes_struts_bar_and_summary(
    synthetic_lattice, tmp_path: Path
) -> None:
    output_dir = tmp_path / "scan"
    _scan(synthetic_lattice, output_dir)
    dashboard = prepare_crosshair_data(
        output_dir,
        registered_json=synthetic_lattice.registered_json_path,
    )

    lattice, detail, counts, summary = build_panels(dashboard)

    assert lattice["row"] == 1 and lattice["col"] == 1
    assert lattice["spec"]["data"][0]["name"] == "Registered struts"
    assert all(trace["type"] == "scatter3d" for trace in lattice["spec"]["data"])
    assert lattice["spec"]["layout"]["scene"]["aspectmode"] == "data"
    assert counts["spec"]["data"][0]["type"] == "bar"
    assert counts["spec"]["layout"]["yaxis"]["title"]["text"] == "Number of junctions"
    assert detail["type"] == "markdown"
    assert detail["row"] == 1 and detail["col"] == 2
    assert summary["type"] == "markdown"
    click_lookup = junction_click_lookup(dashboard)
    assert 0 not in click_lookup  # registered wireframe is not selectable
    clicked_ids = {
        element_id
        for lookup in click_lookup.values()
        for element_id in lookup.element_ids
    }
    assert clicked_ids == set(range(synthetic_lattice.n_junctions))
def test_report_path_fallback_and_incomplete_manifest_stay_visible(
    synthetic_lattice, tmp_path: Path
) -> None:
    output_dir = tmp_path / "scan"
    _scan(synthetic_lattice, output_dir)
    (output_dir / "junction_scan_report.md").write_text(
        f"- Registered JSON: `{synthetic_lattice.registered_json_path}`\n"
    )
    (output_dir / "junction_defect_classification.json").write_text(json.dumps({
        "schema_version": 1,
        "alignment_verdict": "PASS",
        "baseline_radius": 8,
        "systematic_regions": [],
        "confirmed_missing_junctions": [],
        "rejected_candidates": [],
        "unresolved_candidates": [],
    }))

    dashboard = prepare_crosshair_data(output_dir)

    assert dashboard.has_wireframe
    assert dashboard.counts["unresolved_candidate"] == 1
    with dashboard.nodes_file.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    unresolved = next(
        row for row in rows if row["classification"] == "unresolved_candidate"
    )
    assert "omitted from the classification manifest" in unresolved["review_note"]

"""Publish scan-junction outputs as a live 3D Crosshair dashboard."""

from __future__ import annotations

import argparse
import asyncio
import base64
import csv
import hashlib
import json
import re
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import numpy as np

from project_crosshair.common import report_number, safe_scan_name
from project_crosshair.element_slice_viewer import (
    ElementSliceRenderer,
    TraceElementLookup,
    detail_placeholder,
    listen_for_element_clicks,
    resolve_volume_path,
)


REQUIRED_COLUMNS = {
    "junction_id", "x", "y", "z", "intensity", "degree", "dark",
    "dark_neighbor_count", "component_size",
}
CLASSIFICATIONS = (
    "present", "systematic_missing_region", "confirmed_isolated_missing",
    "isolated_candidate", "other_dark_candidate", "rejected_candidate",
    "unresolved_candidate",
)
LABELS = {
    "present": "Present",
    "systematic_missing_region": "Systematic missing region",
    "confirmed_isolated_missing": "Confirmed isolated defect",
    "isolated_candidate": "Isolated defect candidate",
    "other_dark_candidate": "Other dark candidate",
    "rejected_candidate": "Rejected candidate",
    "unresolved_candidate": "Unresolved candidate",
}
COLORS = {
    "present": "#9CA3AF", "systematic_missing_region": "#E69F00",
    "confirmed_isolated_missing": "#D55E00", "isolated_candidate": "#CC79A7",
    "other_dark_candidate": "#0072B2", "rejected_candidate": "#56B4E9",
    "unresolved_candidate": "#F0E442",
}


@dataclass(frozen=True)
class Dashboard:
    """Prepared dashboard and the generated files referenced by Crosshair."""

    view_name: str
    panel_prefix: str
    scan_dir: Path
    output_dir: Path
    radius: int
    nodes_file: Path
    wireframe_file: Path
    counts_file: Path
    summary_text: str
    counts: dict[str, int]
    has_wireframe: bool
    classification_note: str
    volume_path: Path | None
    positions: tuple[tuple[float, float, float], ...]
    edges: tuple[tuple[int, int], ...]
    element_ids_by_classification: dict[str, tuple[int, ...]]


def _read_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise ValueError(f"expected a JSON object in {path}")
    return value


def _registered_path(
    summary: dict[str, Any], scan_dir: Path, explicit: str | Path | None
) -> Path | None:
    candidate: str | Path | None = explicit
    if candidate is None:
        provenance = summary.get("registered_json")
        candidate = provenance.get("path") if isinstance(provenance, dict) else provenance
    if candidate is None:
        reports = [
            scan_dir / "lattice_scan_report.md",
            scan_dir / "junction_scan_report.md",
        ]
        report = next((path for path in reports if path.is_file()), None)
        if report is not None:
            match = re.search(
                r"^\s*(?:-\s*)?Registered JSON:\s*`?([^`\r\n]+)`?\s*$",
                report.read_text(encoding="utf-8"),
                flags=re.MULTILINE,
            )
            candidate = match.group(1).strip() if match else None
    if candidate is None:
        return None
    path = Path(candidate).expanduser()
    if not path.is_absolute():
        local = scan_dir / path
        path = local if local.is_file() else Path.cwd() / path
    path = path.resolve()
    if not path.is_file():
        raise FileNotFoundError(f"registered lattice JSON not found: {path}")
    return path


def _load_lattice(path: Path) -> tuple[list[list[float]], list[tuple[int, int]]]:
    """Merge co-located JSON entries and preserve real strut connectivity."""
    data = _read_json(path)
    junctions, struts = data.get("junctions"), data.get("struts")
    if not isinstance(junctions, list) or not isinstance(struts, list):
        raise ValueError(f"{path} must contain junctions and struts lists")
    entry_positions: list[list[float]] = []
    for expected_id, entry in enumerate(junctions):
        if entry.get("id") != expected_id:
            raise ValueError(f"junction ids in {path} must be 0..N-1")
        position = [float(value) for value in entry["position"]]
        if len(position) != 3:
            raise ValueError(f"junction {expected_id} needs an [x, y, z] position")
        entry_positions.append(position)

    # Match the detector's merge ordering exactly. np.unique sorts the rounded
    # coordinate keys lexicographically; assigning ids in first-seen JSON order
    # makes otherwise correct strut CSV endpoint ids fail validation.
    position_array = np.asarray(entry_positions, dtype=float)
    keys, entry_to_node = np.unique(
        np.round(position_array, 3), axis=0, return_inverse=True
    )
    sums = np.zeros((len(keys), 3), dtype=float)
    np.add.at(sums, entry_to_node, position_array)
    counts = np.bincount(entry_to_node, minlength=len(keys))[:, None]
    positions = (sums / counts).tolist()

    edges = []
    for strut in struts:
        edge = (
            int(entry_to_node[int(strut["junction0"])]),
            int(entry_to_node[int(strut["junction1"])]),
        )
        if edge[0] != edge[1]:
            edges.append(edge)
    return positions, edges


def _classifications(
    scan_dir: Path, rows: list[dict[str, str]]
) -> tuple[dict[int, dict[str, str]], str]:
    manifest_path = scan_dir / "junction_defect_classification.json"
    result: dict[int, dict[str, str]] = {}
    if manifest_path.is_file():
        manifest = _read_json(manifest_path)
        for region in manifest.get("systematic_regions", []):
            for junction_id in region.get("junction_ids", []):
                result[int(junction_id)] = {
                    "classification": "systematic_missing_region",
                    "region": str(region.get("name", "")),
                    "note": str(region.get("review_note", "")),
                }
        for key, label in (
            ("confirmed_missing_junctions", "confirmed_isolated_missing"),
            ("rejected_candidates", "rejected_candidate"),
            ("unresolved_candidates", "unresolved_candidate"),
        ):
            for record in manifest.get(key, []):
                result[int(record["junction_id"])] = {
                    "classification": label,
                    "region": "",
                    "note": str(record.get("review_note", "")),
                }
        for row in rows:
            junction_id = int(row["junction_id"])
            if int(row["dark"]) == 1 and junction_id not in result:
                result[junction_id] = {
                    "classification": "unresolved_candidate",
                    "region": "",
                    "note": "Dark candidate omitted from the classification manifest.",
                }
        verdict = manifest.get("alignment_verdict", "not recorded")
        return result, f"Classification manifest loaded; alignment {verdict}."
    for row in rows:
        if int(row["dark"]) != 1:
            continue
        isolated = (
            int(row["component_size"]) == 1
            and int(row["dark_neighbor_count"]) == 0
        )
        result[int(row["junction_id"])] = {
            "classification": "isolated_candidate" if isolated else "other_dark_candidate",
            "region": "",
            "note": "Unreviewed scan candidate; no classification manifest found.",
        }
    return result, (
        "No classification manifest found; dark nodes are candidates, not confirmed defects."
    )


def _write_nodes(
    path: Path, rows: list[dict[str, str]], findings: dict[int, dict[str, str]]
) -> dict[str, int]:
    counts = dict.fromkeys(CLASSIFICATIONS, 0)
    fields = [
        "junction_id", "x", "y", "z", "intensity", "degree", "component_size",
        "classification", "classification_label", "systematic_region", "review_note",
        "color", "marker_size", "hover_text",
    ]
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            junction_id = int(row["junction_id"])
            finding = findings.get(junction_id, {
                "classification": "present", "region": "", "note": "",
            })
            classification = finding["classification"]
            counts[classification] += 1
            label = LABELS[classification]
            hover = (
                f"ID: {junction_id}<br>Coordinates: ({row['x']}, {row['y']}, {row['z']})<br>"
                f"Intensity: {float(row['intensity']):.0f}<br>Degree: {row['degree']}<br>"
                f"Component size: {row['component_size']}<br>Classification: {label}<br>"
                f"Systematic region: {finding['region'] or '?'}<br>"
                f"Review note: {finding['note'] or '?'}<br>"
                "Click to inspect axial CT pages"
            )
            writer.writerow({
                **{field: row[field] for field in fields[:7]},
                "classification": classification, "classification_label": label,
                "systematic_region": finding["region"], "review_note": finding["note"],
                "color": COLORS[classification],
                "marker_size": 2.5 if classification == "present" else 7,
                "hover_text": hover,
            })
    return counts


def _write_wireframe(
    path: Path, positions: list[list[float]], edges: list[tuple[int, int]]
) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["x", "y", "z"])
        for first, second in edges:
            writer.writerow(positions[first])
            writer.writerow(positions[second])
            writer.writerow(["", "", ""])


def _write_counts(path: Path, counts: dict[str, int]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["classification", "count", "color"])
        for classification in CLASSIFICATIONS:
            if classification != "present" and counts[classification]:
                writer.writerow(
                    [LABELS[classification], counts[classification], COLORS[classification]]
                )


def infer_junction_radius(scan_dir: Path, explicit: int | None = None) -> int:
    """Choose a radius without silently selecting among sweep outputs."""
    if explicit is not None:
        if explicit <= 0:
            raise ValueError("junction radius must be positive")
        return explicit
    manifest = scan_dir / "junction_defect_classification.json"
    if manifest.is_file():
        value = _read_json(manifest).get("baseline_radius")
        if value is not None:
            return int(value)
    reported = report_number(scan_dir, "Junction sampling radius")
    if reported is not None:
        return int(reported)
    radii = sorted({
        int(match.group(1))
        for path in scan_dir.glob("junction_scan_r*_summary.json")
        if (match := re.fullmatch(r"junction_scan_r(\d+)_summary\.json", path.name))
    })
    if len(radii) == 1:
        return radii[0]
    if not radii:
        raise FileNotFoundError("no junction scan summary files found")
    raise ValueError(f"multiple junction radii are available {radii}; pass --radius")

def prepare_crosshair_data(
    scan_dir: str | Path, *, radius: int | None = None,
    registered_json: str | Path | None = None,
    volume: str | Path | None = None,
) -> Dashboard:
    """Validate a scan directory and prepare Crosshair reference CSVs."""
    directory = Path(scan_dir).expanduser().resolve()
    if not directory.is_dir():
        raise FileNotFoundError(f"scan directory not found: {directory}")
    radius = infer_junction_radius(directory, radius)
    csv_path = directory / f"junction_scan_r{radius}.csv"
    summary_path = directory / f"junction_scan_r{radius}_summary.json"
    if not csv_path.is_file() or not summary_path.is_file():
        raise FileNotFoundError(f"expected {csv_path.name} and {summary_path.name}")
    with csv_path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"{csv_path} is missing columns: {sorted(missing)}")
        rows = list(reader)
    summary = _read_json(summary_path)
    if int(summary.get("radius", -1)) != radius:
        raise ValueError(f"{summary_path} does not describe radius {radius}")
    if len(rows) != int(summary.get("n_junctions", -1)):
        raise ValueError("CSV row count does not match summary n_junctions")

    findings, classification_note = _classifications(directory, rows)
    ids_by_classification: dict[str, list[int]] = {
        classification: [] for classification in CLASSIFICATIONS
    }
    for row in rows:
        junction_id = int(row['junction_id'])
        classification = findings.get(
            junction_id, {'classification': 'present'}
        )['classification']
        ids_by_classification[classification].append(junction_id)
    output_dir = directory / "crosshair"
    output_dir.mkdir(parents=True, exist_ok=True)
    nodes = output_dir / f"junction_nodes_r{radius}.csv"
    wireframe = output_dir / "lattice_wireframe.csv"
    counts_file = output_dir / f"junction_finding_counts_r{radius}.csv"
    counts = _write_nodes(nodes, rows, findings)
    _write_counts(counts_file, counts)

    lattice_path = _registered_path(summary, directory, registered_json)
    has_wireframe = lattice_path is not None
    if lattice_path:
        positions, edges = _load_lattice(lattice_path)
        if len(positions) != len(rows):
            raise ValueError("registered JSON merged-node count does not match scan CSV")
        _write_wireframe(wireframe, positions, edges)
    else:
        positions = [
            [float(row['x']), float(row['y']), float(row['z'])] for row in rows
        ]
        edges = []
        _write_wireframe(wireframe, [], [])
    volume_path = resolve_volume_path(
        directory, explicit=volume, summaries=(summary,)
    )

    confirmed = counts["confirmed_isolated_missing"]
    systematic = counts["systematic_missing_region"]
    candidates = sum(counts[key] for key in (
        "isolated_candidate", "other_dark_candidate", "unresolved_candidate",
    ))
    summary_text = (
        f"### Junction scan at radius {radius}\n\n"
        f"- **{len(rows):,}** merged junctions\n"
        f"- **{int(summary.get('n_dark', 0)):,}** dark junctions\n"
        f"- **{confirmed:,}** confirmed isolated defects\n"
        f"- **{systematic:,}** nodes in systematic missing regions\n"
        f"- **{candidates:,}** unconfirmed or unresolved candidates\n\n"
        f"{classification_note}\n\n"
        + ("The gray wireframe is the registered design connectivity."
           if has_wireframe else "No registered JSON was available; nodes only.")
    )
    digest = hashlib.sha1(str(directory).encode()).hexdigest()[:8]
    safe_name = safe_scan_name(directory)
    return Dashboard(
        f"junction-defects-{safe_name}-r{radius}", f"junction-defects-{digest}-r{radius}",
        directory, output_dir, radius, nodes, wireframe, counts_file, summary_text,
        counts, has_wireframe, classification_note, volume_path,
        tuple(tuple(value) for value in positions), tuple(edges),
        {
            classification: tuple(ids)
            for classification, ids in ids_by_classification.items()
        },
    )


def junction_traces(
    dashboard: Dashboard, *, include_wireframe: bool = True
) -> list[dict[str, Any]]:
    """Build registered strut and junction traces."""
    traces: list[dict[str, Any]] = []
    if dashboard.has_wireframe and include_wireframe:
        traces.append({
            "type": "scatter3d", "mode": "lines", "name": "Registered struts",
            "x": {"$ref": {"file": dashboard.wireframe_file.name, "column": "x"}},
            "y": {"$ref": {"file": dashboard.wireframe_file.name, "column": "y"}},
            "z": {"$ref": {"file": dashboard.wireframe_file.name, "column": "z"}},
            "line": {"color": "#6B7280", "width": 1}, "opacity": 0.28,
            "hoverinfo": "skip",
        })
    for classification in CLASSIFICATIONS:
        if not dashboard.counts[classification]:
            continue
        query = f"classification == '{classification}'"
        ref = lambda column: {"$ref": {
            "file": dashboard.nodes_file.name, "column": column, "query": query,
        }}
        traces.append({
            "type": "scatter3d", "mode": "markers", "name": LABELS[classification],
            "x": ref("x"), "y": ref("y"), "z": ref("z"), "text": ref("hover_text"),
            "hovertemplate": "%{text}<extra></extra>",
            "marker": {
                "color": COLORS[classification],
                "size": 2.5 if classification == "present" else 7,
                "opacity": 0.35 if classification == "present" else 1.0,
            },
        })
    return traces


def junction_click_lookup(
    dashboard: Dashboard,
    *,
    include_wireframe: bool = True,
    trace_offset: int = 0,
) -> dict[int, TraceElementLookup]:
    """Map junction trace indices to their ordered element ids."""
    trace = trace_offset + int(dashboard.has_wireframe and include_wireframe)
    result: dict[int, TraceElementLookup] = {}
    for classification in CLASSIFICATIONS:
        element_ids = dashboard.element_ids_by_classification[classification]
        if not element_ids:
            continue
        result[trace] = TraceElementLookup('junction', element_ids)
        trace += 1
    return result


def build_panels(dashboard: Dashboard) -> list[dict[str, Any]]:
    """Build the four panel definitions without contacting Crosshair."""
    base_dir = str(dashboard.output_dir)
    traces = junction_traces(dashboard)
    lattice_panel = {
        "panel_id": f"{dashboard.panel_prefix}-lattice",
        "title": "Registered 3D lattice and junction findings", "type": "plotly",
        "row": 1, "col": 1, "base_dir": base_dir,
        "spec": {"data": traces, "layout": {
            "scene": {
                "xaxis": {"title": {"text": "x (voxels)"}},
                "yaxis": {"title": {"text": "y (voxels)"}},
                "zaxis": {"title": {"text": "z (voxels)"}},
                "aspectmode": "data", "camera": {"eye": {"x": 1.45, "y": 1.45, "z": 1.1}},
            },
            "legend": {"orientation": "h", "y": 1.02},
            "margin": {"l": 0, "r": 0, "t": 35, "b": 0},
        }},
    }
    count_ref = lambda column: {"$ref": {
        "file": dashboard.counts_file.name, "column": column,
    }}
    counts_panel = {
        "panel_id": f"{dashboard.panel_prefix}-counts",
        "title": "Junction findings by classification", "type": "plotly",
        "row": 2, "col": 1, "base_dir": base_dir,
        "spec": {"data": [{
            "type": "bar", "name": "Junction count",
            "x": count_ref("classification"), "y": count_ref("count"),
            "marker": {"color": count_ref("color")}, "text": count_ref("count"),
            "textposition": "outside",
            "hovertemplate": "%{x}<br>%{y:,} junctions<extra></extra>",
        }], "layout": {
            "xaxis": {"title": {"text": "Finding classification"}},
            "yaxis": {"title": {"text": "Number of junctions"}, "rangemode": "tozero"},
            "showlegend": False, "margin": {"l": 65, "r": 15, "t": 20, "b": 105},
        }},
    }
    summary_panel = {
        "panel_id": f"{dashboard.panel_prefix}-summary", "title": "Scan summary",
        "type": "markdown", "row": 2, "col": 2,
        "spec": {"text": dashboard.summary_text},
    }
    detail_panel = detail_placeholder(f'{dashboard.panel_prefix}-detail')
    return [lattice_panel, detail_panel, counts_panel, summary_panel]


async def publish_dashboard(
    dashboard: Dashboard, *, open_ui: bool = True,
    snapshot_path: str | Path | None = None,
) -> str:
    """Publish a dashboard through the sibling project_crosshair client."""
    import httpx

    from crosshair import client

    url = await client.ensure()
    dashboard_url = f"{url}/index.html?{urlencode({'view': dashboard.view_name})}"
    async with httpx.AsyncClient(timeout=5.0) as http:
        response = await http.get(f"{url}/index.html")
    if response.status_code != 200:
        raise RuntimeError(
            "Crosshair's frontend is not built. From the sibling "
            "'project_crosshair/frontend' directory, run 'npm install' and "
            "'npm run build', then restart Crosshair."
        )

    await client.call("create_view", name=dashboard.view_name, rows=2, cols=2)
    for panel in build_panels(dashboard):
        await client.call("upsert_panel", view=dashboard.view_name, **panel)
    if open_ui:
        webbrowser.open(dashboard_url, new=2)
    if snapshot_path is not None:
        for _ in range(50):
            workspace = await client.call("get_workspace")
            if workspace.get("browser_connected"):
                break
            await asyncio.sleep(0.2)
        else:
            raise RuntimeError(
                "Crosshair is ready, but no browser connected. Open "
                f"{dashboard_url} and rerun with --snapshot."
            )
        result = await client.call("snapshot", view=dashboard.view_name, timeout=45.0)
        png = result.get("png_base64")
        if not isinstance(png, str):
            raise RuntimeError("Crosshair snapshot did not return a PNG")
        output = Path(snapshot_path).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(base64.b64decode(png))
    return dashboard_url


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Publish scan-junction outputs as a Crosshair dashboard."
    )
    parser.add_argument("scan_dir", type=Path)
    parser.add_argument("--radius", type=int)
    parser.add_argument("--registered-json", type=Path)
    parser.add_argument(
        "--volume", type=Path,
        help="CT .npy/.tif/.tiff used by the interactive element viewer.",
    )
    parser.add_argument(
        "--interactive", action="store_true",
        help="Keep running and update the axial CT panel after a click.",
    )
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument(
        "--snapshot", nargs="?", const="crosshair/junction_defects_dashboard.png",
        help="Save a rendered PNG; optionally provide an output path.",
    )
    return parser


def main() -> None:
    """Prepare and publish one scan directory."""
    args = _parser().parse_args()
    dashboard = prepare_crosshair_data(
        args.scan_dir, radius=args.radius, registered_json=args.registered_json,
        volume=args.volume,
    )
    if args.interactive and dashboard.volume_path is None:
        raise FileNotFoundError(
            "interactive viewing needs the scan volume; pass --volume or place "
            "volume.npy in the scan directory"
        )
    snapshot = args.snapshot
    if snapshot and not Path(snapshot).is_absolute():
        snapshot = dashboard.scan_dir / snapshot
    async def run() -> None:
        from crosshair import client

        baseline = await client.call("get_events") if args.interactive else None
        url = await publish_dashboard(
            dashboard, open_ui=not args.no_open, snapshot_path=snapshot,
        )
        print(url, flush=True)
        print(f"Prepared reference data in {dashboard.output_dir}", flush=True)
        if not args.interactive:
            return
        assert dashboard.volume_path is not None and baseline is not None
        print("Interactive element viewer active; press Ctrl+C to stop.", flush=True)
        renderer = ElementSliceRenderer(
            dashboard.volume_path,
            dashboard.positions,
            list(dashboard.edges),
            junction_radius=dashboard.radius,
        )
        await listen_for_element_clicks(
            view_name=dashboard.view_name,
            lattice_panel_id=f"{dashboard.panel_prefix}-lattice",
            detail_panel_id=f"{dashboard.panel_prefix}-detail",
            click_lookup=junction_click_lookup(dashboard),
            renderer=renderer,
            since_seq=int(baseline["latest_seq"]),
        )

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        print("Interactive element viewer stopped.")


if __name__ == "__main__":
    main()

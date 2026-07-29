"""Publish strut-scan outputs as a live 3D Crosshair dashboard."""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from project_crosshair.common import publish_panels, report_number, safe_scan_name
from project_crosshair.element_slice_viewer import (
    ElementSliceRenderer,
    TraceElementLookup,
    detail_placeholder,
    listen_for_element_clicks,
    resolve_volume_path,
)
from project_crosshair.visualize_junction_defects import (
    _load_lattice,
    _read_json,
    _registered_path,
)

REQUIRED_COLUMNS = {
    "strut_id", "junction0", "junction1", "x", "y", "z",
    "n_dark_segments", "n_segments", "min_intensity", "status",
}
CLASSIFICATIONS = (
    "present", "systematic_missing_strut", "stochastic_missing_strut",
    "missing_candidate", "partial_candidate",
)
LABELS = {
    "present": "Present strut",
    "systematic_missing_strut": "Systematic strut defect",
    "stochastic_missing_strut": "Stochastic strut defect",
    "missing_candidate": "Missing strut candidate",
    "partial_candidate": "Partial/break candidate",
}
COLORS = {
    "present": "#9CA3AF",
    "systematic_missing_strut": "#E69F00",
    "stochastic_missing_strut": "#D55E00",
    "missing_candidate": "#CC79A7",
    "partial_candidate": "#0072B2",
}


@dataclass(frozen=True)
class StrutDashboard:
    """Prepared strut dashboard and generated Crosshair reference files."""

    view_name: str
    panel_prefix: str
    scan_dir: Path
    output_dir: Path
    radius: int
    cap_voxels: float
    lines_file: Path
    counts_file: Path
    summary_text: str
    counts: dict[str, int]
    classification_note: str
    volume_path: Path | None
    positions: tuple[tuple[float, float, float], ...]
    edges: tuple[tuple[int, int], ...]
    element_ids_by_classification: dict[str, tuple[int, ...]]


def _format_cap(value: float) -> str:
    return f"{value:g}".replace(".", "p")


def _parse_cap(value: str) -> float:
    return float(value.replace("p", "."))


def available_strut_parameters(scan_dir: Path) -> list[tuple[int, float]]:
    """Return parameter pairs having summary files in the scan directory."""
    pairs = []
    pattern = re.compile(r"strut_scan_r(\d+)_c([0-9]+(?:p[0-9]+)?)_summary\.json")
    for path in scan_dir.glob("strut_scan_r*_c*_summary.json"):
        match = pattern.fullmatch(path.name)
        if match:
            pairs.append((int(match.group(1)), _parse_cap(match.group(2))))
    return sorted(set(pairs))


def infer_strut_parameters(
    scan_dir: Path,
    radius: int | None = None,
    cap_voxels: float | None = None,
) -> tuple[int, float]:
    """Choose strut parameters without silently picking one sweep result."""
    if radius is not None and radius <= 0:
        raise ValueError("strut radius must be positive")
    if cap_voxels is not None and cap_voxels < 0:
        raise ValueError("strut cap must be non-negative")
    report_radius = report_number(scan_dir, "Strut cylinder radius")
    report_cap = report_number(scan_dir, "Strut end cap")
    chosen_radius = radius if radius is not None else (
        int(report_radius) if report_radius is not None else None
    )
    chosen_cap = cap_voxels if cap_voxels is not None else report_cap
    if chosen_radius is not None and chosen_cap is not None:
        return chosen_radius, float(chosen_cap)

    pairs = available_strut_parameters(scan_dir)
    matches = [
        pair for pair in pairs
        if (chosen_radius is None or pair[0] == chosen_radius)
        and (chosen_cap is None or pair[1] == float(chosen_cap))
    ]
    if len(matches) == 1:
        return matches[0]
    if not pairs:
        raise FileNotFoundError("no strut scan summary files found")
    raise ValueError(
        f"multiple strut parameter pairs are available {pairs}; "
        "pass --radius and --cap-voxels"
    )


def _ids_from_issue_json(value: Any) -> set[int]:
    """Extract strut ids from the issue JSON shapes used by scan reports."""
    found: set[int] = set()

    def visit(item: Any, accept_bare: bool = False) -> None:
        if isinstance(item, bool):
            return
        if isinstance(item, int) and accept_bare:
            found.add(item)
        elif isinstance(item, list):
            for child in item:
                visit(child, accept_bare)
        elif isinstance(item, dict):
            for key, child in item.items():
                if key == "strut_id":
                    visit(child, True)
                elif key in {"strut_ids", "struts"}:
                    visit(child, True)
                else:
                    visit(child, False)

    visit(value, isinstance(value, list))
    return found


def _issue_classifications(
    scan_dir: Path, valid_ids: set[int]
) -> tuple[dict[int, tuple[str, str]], str]:
    findings: dict[int, tuple[str, str]] = {}
    sources: list[str] = []
    patterns = (
        ("strut_scan_systematic_*.json", "systematic_missing_strut", "systematic"),
        ("strut_scan_stochastic_*.json", "stochastic_missing_strut", "stochastic"),
    )
    for pattern, classification, prefix in patterns:
        for path in sorted(scan_dir.glob(pattern)):
            ids = _ids_from_issue_json(json.loads(path.read_text(encoding="utf-8")))
            unknown = ids - valid_ids
            if unknown:
                raise ValueError(f"{path.name} contains unknown strut ids: {sorted(unknown)}")
            issue = re.sub(rf"^strut_scan_{prefix}_|\.json$", "", path.name)
            for strut_id in ids:
                if strut_id in findings:
                    prior = findings[strut_id]
                    raise ValueError(
                        f"strut {strut_id} is assigned by multiple issue files "
                        f"({prior[1]} and {issue})"
                    )
                findings[strut_id] = (classification, issue)
            sources.append(path.name)
    note = (
        "Issue classifications loaded from " + ", ".join(sources) + "."
        if sources else
        "No strut issue JSON files found; missing and partial struts remain candidates."
    )
    return findings, note


def _write_strut_lines(
    path: Path,
    rows: list[dict[str, str]],
    positions: list[list[float]],
    edges: list[tuple[int, int]],
    issues: dict[int, tuple[str, str]],
) -> tuple[dict[str, int], dict[str, tuple[int, ...]]]:
    counts = dict.fromkeys(CLASSIFICATIONS, 0)
    ids_by_classification: dict[str, list[int]] = {
        classification: [] for classification in CLASSIFICATIONS
    }
    fields = [
        "x", "y", "z", "strut_id", "junction0", "junction1",
        "midpoint", "min_intensity", "n_dark_segments", "n_segments",
        "status", "classification", "classification_label", "issue",
        "hover_text",
    ]
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            strut_id = int(row["strut_id"])
            first, second = edges[strut_id]
            csv_endpoints = {int(row["junction0"]), int(row["junction1"])}
            if csv_endpoints != {first, second}:
                raise ValueError(
                    f"strut {strut_id} endpoint ids do not match registered JSON"
                )
            status = row["status"].strip().lower()
            if status not in {"present", "missing", "partial"}:
                raise ValueError(f"strut {strut_id} has unknown status {status!r}")
            if strut_id in issues:
                classification, issue = issues[strut_id]
            else:
                classification = {
                    "present": "present",
                    "missing": "missing_candidate",
                    "partial": "partial_candidate",
                }[status]
                issue = ""
            counts[classification] += 1
            ids_by_classification[classification].append(strut_id)
            label = LABELS[classification]
            midpoint = f"({row['x']}, {row['y']}, {row['z']})"
            hover = (
                f"Strut ID: {strut_id}<br>Endpoints: {first} to {second}<br>"
                f"Midpoint: {midpoint}<br>Status: {status}<br>"
                f"Minimum intensity: {float(row['min_intensity']):.0f}<br>"
                f"Dark segments: {row['n_dark_segments']} / {row['n_segments']}<br>"
                f"Classification: {label}<br>Issue: {issue or '—'}<br>"
                "Click to inspect axial CT pages"
            )
            base = {
                "strut_id": strut_id, "junction0": first, "junction1": second,
                "midpoint": midpoint, "min_intensity": row["min_intensity"],
                "n_dark_segments": row["n_dark_segments"],
                "n_segments": row["n_segments"], "status": status,
                "classification": classification,
                "classification_label": label, "issue": issue,
                "hover_text": hover,
            }
            for point in (positions[first], positions[second], ("", "", "")):
                writer.writerow({**base, "x": point[0], "y": point[1], "z": point[2]})
    return counts, {
        classification: tuple(ids)
        for classification, ids in ids_by_classification.items()
    }


def _write_counts(path: Path, counts: dict[str, int]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["classification", "count", "color"])
        for classification in CLASSIFICATIONS:
            if classification != "present" and counts[classification]:
                writer.writerow([LABELS[classification], counts[classification], COLORS[classification]])


def prepare_strut_dashboard(
    scan_dir: str | Path,
    *,
    radius: int | None = None,
    cap_voxels: float | None = None,
    registered_json: str | Path | None = None,
    volume: str | Path | None = None,
) -> StrutDashboard:
    """Validate strut outputs and prepare Crosshair reference CSVs."""
    directory = Path(scan_dir).expanduser().resolve()
    if not directory.is_dir():
        raise FileNotFoundError(f"scan directory not found: {directory}")
    radius, cap_voxels = infer_strut_parameters(directory, radius, cap_voxels)
    stem = f"strut_scan_r{radius}_c{_format_cap(cap_voxels)}"
    csv_path = directory / f"{stem}.csv"
    summary_path = directory / f"{stem}_summary.json"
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
    if float(summary.get("cap_voxels", -1)) != cap_voxels:
        raise ValueError(f"{summary_path} does not describe cap {cap_voxels:g}")
    if len(rows) != int(summary.get("n_struts", -1)):
        raise ValueError("CSV row count does not match summary n_struts")
    ids = [int(row["strut_id"]) for row in rows]
    if ids != list(range(len(rows))):
        raise ValueError("strut ids must be ordered 0..n_struts-1")

    lattice_path = _registered_path(summary, directory, registered_json)
    if lattice_path is None:
        raise FileNotFoundError(
            "registered JSON is required for strut endpoints; pass --registered-json"
        )
    positions, edges = _load_lattice(lattice_path)
    if len(edges) != len(rows):
        raise ValueError("registered JSON strut count does not match scan CSV")
    if len(positions) != int(summary.get("n_junctions", -1)):
        raise ValueError("registered JSON merged-node count does not match summary")

    issues, classification_note = _issue_classifications(directory, set(ids))
    output_dir = directory / "crosshair"
    output_dir.mkdir(parents=True, exist_ok=True)
    lines_file = output_dir / f"strut_lines_r{radius}_c{_format_cap(cap_voxels)}.csv"
    counts_file = output_dir / f"strut_finding_counts_r{radius}_c{_format_cap(cap_voxels)}.csv"
    counts, ids_by_classification = _write_strut_lines(
        lines_file, rows, positions, edges, issues
    )
    _write_counts(counts_file, counts)
    volume_path = resolve_volume_path(
        directory, explicit=volume, summaries=(summary,)
    )

    candidates = counts["missing_candidate"] + counts["partial_candidate"]
    reviewed = counts["systematic_missing_strut"] + counts["stochastic_missing_strut"]
    summary_text = (
        f"### Strut scan at radius {radius}, cap {cap_voxels:g}\n\n"
        f"- **{len(rows):,}** struts\n"
        f"- **{int(summary.get('n_missing', 0)):,}** missing\n"
        f"- **{int(summary.get('n_partial', 0)):,}** partial\n"
        f"- **{reviewed:,}** issue-classified defects\n"
        f"- **{candidates:,}** unreviewed candidates\n\n"
        f"{classification_note}\n\n"
        "Thin struts and breaks entirely inside an end cap are outside this detector's sensitivity."
    )
    digest = hashlib.sha1(str(directory).encode()).hexdigest()[:8]
    safe_name = safe_scan_name(directory)
    return StrutDashboard(
        f"strut-defects-{safe_name}-r{radius}-c{_format_cap(cap_voxels)}",
        f"strut-defects-{digest}-r{radius}-c{_format_cap(cap_voxels)}",
        directory, output_dir, radius, cap_voxels, lines_file, counts_file,
        summary_text, counts, classification_note, volume_path,
        tuple(tuple(value) for value in positions), tuple(edges),
        ids_by_classification,
    )


def strut_traces(dashboard: StrutDashboard) -> list[dict[str, Any]]:
    """Build file-backed 3D traces for all strut classifications."""
    traces: list[dict[str, Any]] = []
    for classification in CLASSIFICATIONS:
        if not dashboard.counts[classification]:
            continue
        query = f"classification == '{classification}'"
        ref = lambda column: {"$ref": {
            "file": dashboard.lines_file.name, "column": column, "query": query,
        }}
        traces.append({
            "type": "scatter3d", "mode": "lines", "name": LABELS[classification],
            "x": ref("x"), "y": ref("y"), "z": ref("z"), "text": ref("hover_text"),
            "hovertemplate": "%{text}<extra></extra>",
            "line": {
                "color": COLORS[classification],
                "width": 1 if classification == "present" else 7,
            },
            "opacity": 0.22 if classification == "present" else 1.0,
        })
    return traces


def strut_click_lookup(
    dashboard: StrutDashboard, *, trace_offset: int = 0
) -> dict[int, TraceElementLookup]:
    """Map strut trace points, including separator rows, to strut ids."""
    trace = trace_offset
    result: dict[int, TraceElementLookup] = {}
    for classification in CLASSIFICATIONS:
        element_ids = dashboard.element_ids_by_classification[classification]
        if not element_ids:
            continue
        result[trace] = TraceElementLookup(
            'strut', element_ids, points_per_element=3
        )
        trace += 1
    return result


def _scene_layout() -> dict[str, Any]:
    return {
        "xaxis": {"title": {"text": "x (voxels)"}},
        "yaxis": {"title": {"text": "y (voxels)"}},
        "zaxis": {"title": {"text": "z (voxels)"}},
        "aspectmode": "data",
        "camera": {"eye": {"x": 1.45, "y": 1.45, "z": 1.1}},
    }


def strut_counts_panel(
    dashboard: StrutDashboard, *, row: int = 2, col: int = 1,
    panel_id: str | None = None,
) -> dict[str, Any]:
    ref = lambda column: {"$ref": {"file": dashboard.counts_file.name, "column": column}}
    return {
        "panel_id": panel_id or f"{dashboard.panel_prefix}-counts",
        "title": "Strut findings by classification", "type": "plotly",
        "row": row, "col": col, "base_dir": str(dashboard.output_dir),
        "spec": {"data": [{
            "type": "bar", "name": "Strut count", "x": ref("classification"),
            "y": ref("count"), "marker": {"color": ref("color")},
            "text": ref("count"), "textposition": "outside",
            "hovertemplate": "%{x}<br>%{y:,} struts<extra></extra>",
        }], "layout": {
            "xaxis": {"title": {"text": "Finding classification"}},
            "yaxis": {"title": {"text": "Number of struts"}, "rangemode": "tozero"},
            "showlegend": False, "margin": {"l": 65, "r": 15, "t": 20, "b": 105},
        }},
    }


def build_panels(dashboard: StrutDashboard) -> list[dict[str, Any]]:
    """Build strut-only dashboard panels without contacting Crosshair."""
    lattice = {
        "panel_id": f"{dashboard.panel_prefix}-lattice",
        "title": "Registered 3D lattice and strut findings", "type": "plotly",
        "row": 1, "col": 1, "base_dir": str(dashboard.output_dir),
        "spec": {"data": strut_traces(dashboard), "layout": {
            "scene": _scene_layout(), "legend": {"orientation": "h", "y": 1.02},
            "margin": {"l": 0, "r": 0, "t": 35, "b": 0},
        }},
    }
    summary = {
        "panel_id": f"{dashboard.panel_prefix}-summary", "title": "Scan summary",
        "type": "markdown", "row": 2, "col": 2,
        "spec": {"text": dashboard.summary_text},
    }
    detail = detail_placeholder(f'{dashboard.panel_prefix}-detail')
    return [lattice, detail, strut_counts_panel(dashboard), summary]


async def publish_dashboard(
    dashboard: StrutDashboard,
    *,
    open_ui: bool = True,
    snapshot_path: str | Path | None = None,
) -> str:
    return await publish_panels(
        view_name=dashboard.view_name, rows=2, cols=2,
        panels=build_panels(dashboard), open_ui=open_ui,
        snapshot_path=snapshot_path,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Publish strut-scan outputs as a Crosshair dashboard."
    )
    parser.add_argument("scan_dir", type=Path)
    parser.add_argument("--radius", type=int)
    parser.add_argument("--cap-voxels", type=float)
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
        "--snapshot", nargs="?", const="crosshair/strut_defects_dashboard.png",
        help="Save a rendered PNG; optionally provide an output path.",
    )
    return parser


def main() -> None:
    args = _parser().parse_args()
    dashboard = prepare_strut_dashboard(
        args.scan_dir, radius=args.radius, cap_voxels=args.cap_voxels,
        registered_json=args.registered_json, volume=args.volume,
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
            strut_radius=dashboard.radius,
            cap_voxels=dashboard.cap_voxels,
        )
        await listen_for_element_clicks(
            view_name=dashboard.view_name,
            lattice_panel_id=f"{dashboard.panel_prefix}-lattice",
            detail_panel_id=f"{dashboard.panel_prefix}-detail",
            click_lookup=strut_click_lookup(dashboard),
            renderer=renderer,
            since_seq=int(baseline["latest_seq"]),
        )

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        print("Interactive element viewer stopped.")


if __name__ == "__main__":
    main()

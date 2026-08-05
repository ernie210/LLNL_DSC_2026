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
DEFECT_CLASSIFICATIONS = ("systematic_missing", "missing", "broken")
DISPLAY_GROUPS = (
    "present", *DEFECT_CLASSIFICATIONS, "unreviewed", "rejected",
)
# Kept as an alias for callers that iterate the rendered trace groups.
CLASSIFICATIONS = DISPLAY_GROUPS
LABELS = {
    "present": "Present strut",
    "systematic_missing": "Systematic missing",
    "missing": "Missing",
    "broken": "Broken",
    "unreviewed": "Unreviewed measurement",
    "rejected": "Rejected measurement",
}
COLORS = {
    "present": "#9CA3AF",
    "systematic_missing": "#E69F00",
    "missing": "#D55E00",
    "broken": "#0072B2",
    "unreviewed": "#CC79A7",
    "rejected": "#56B4E9",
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


def _record_id(record: Any, field: str) -> int:
    if not isinstance(record, dict):
        raise ValueError(f"{field} entries must be objects with an integer strut_id")
    value = record.get("strut_id")
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(
            f"{field} entries must be objects with an integer strut_id"
        )
    return value


def _validate_manifest_parameters(
    manifest: dict[str, Any], radius: int, cap_voxels: float
) -> None:
    if manifest.get("schema_version") != 1:
        raise ValueError("strut classification manifest schema_version must be 1")
    try:
        manifest_radius = int(manifest["strut_radius"])
        manifest_cap = float(manifest["cap_voxels"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            "strut classification manifest must record strut_radius and cap_voxels"
        ) from exc
    if manifest_radius != radius or manifest_cap != cap_voxels:
        raise ValueError(
            "strut classification manifest parameters do not match the selected "
            f"scan: manifest r{manifest_radius}/c{manifest_cap:g}, "
            f"selected r{radius}/c{cap_voxels:g}"
        )


def _manifest_classifications(
    path: Path,
    rows_by_id: dict[int, dict[str, str]],
    radius: int,
    cap_voxels: float,
) -> dict[int, dict[str, str]]:
    manifest = _read_json(path)
    _validate_manifest_parameters(manifest, radius, cap_voxels)
    findings: dict[int, dict[str, str]] = {}

    def add(
        field: str,
        display_group: str,
        allowed_statuses: set[str],
        record: Any,
    ) -> None:
        strut_id = _record_id(record, field)
        if strut_id not in rows_by_id:
            raise ValueError(f"{path.name} contains unknown strut id {strut_id}")
        if strut_id in findings:
            raise ValueError(
                f"strut {strut_id} is assigned more than once in {path.name}"
            )
        status = rows_by_id[strut_id]["status"].strip().lower()
        if status not in allowed_statuses:
            expected = "/".join(sorted(allowed_statuses))
            raise ValueError(
                f"strut {strut_id} cannot be {display_group}: raw status is "
                f"{status!r}, expected {expected}"
            )
        issue = str(record.get("issue", ""))
        reason = str(record.get("reason", ""))
        related = record.get("related_junction_id")
        review_note = record.get("review_note")
        if not isinstance(review_note, str) or not review_note.strip():
            raise ValueError(
                f"{display_group} strut {strut_id} must include a review_note"
            )
        if display_group == "systematic_missing" and not issue:
            raise ValueError(
                f"systematic_missing strut {strut_id} must name an issue"
            )
        if display_group == "missing":
            allowed_reasons = {"isolated", "missing_junction_corroboration"}
            if reason not in allowed_reasons:
                raise ValueError(
                    f"missing strut {strut_id} reason must be one of "
                    f"{sorted(allowed_reasons)}"
                )
            if reason == "missing_junction_corroboration":
                if isinstance(related, bool) or not isinstance(related, int):
                    raise ValueError(
                        f"missing strut {strut_id} must name related_junction_id"
                    )
                endpoints = {
                    int(rows_by_id[strut_id]["junction0"]),
                    int(rows_by_id[strut_id]["junction1"]),
                }
                if related not in endpoints:
                    raise ValueError(
                        f"related junction {related} is not an endpoint of strut "
                        f"{strut_id}"
                    )
            elif related is not None:
                raise ValueError(
                    f"isolated missing strut {strut_id} cannot name a related junction"
                )
        findings[strut_id] = {
            "display_group": display_group,
            "defect_classification": (
                display_group if display_group in DEFECT_CLASSIFICATIONS else ""
            ),
            "issue": issue,
            "reason": reason,
            "related_junction_id": "" if related is None else str(related),
            "review_note": review_note,
        }

    for field, display_group, allowed in (
        ("systematic_missing", "systematic_missing", {"missing", "partial"}),
        ("missing", "missing", {"missing"}),
        ("broken", "broken", {"partial"}),
        ("rejected_candidates", "rejected", {"missing", "partial"}),
    ):
        records = manifest.get(field, [])
        if not isinstance(records, list):
            raise ValueError(f"{path.name} field {field} must be a list")
        for record in records:
            add(field, display_group, allowed, record)
    return findings


def _legacy_classifications(
    scan_dir: Path,
    rows_by_id: dict[int, dict[str, str]],
) -> tuple[dict[int, dict[str, str]], list[str]]:
    findings: dict[int, dict[str, str]] = {}
    sources: list[str] = []
    patterns = (
        ("strut_scan_systematic_*.json", "systematic_missing", "systematic"),
        ("strut_scan_stochastic_*.json", "missing", "stochastic"),
    )
    for pattern, display_group, prefix in patterns:
        for path in sorted(scan_dir.glob(pattern)):
            ids = _ids_from_issue_json(json.loads(path.read_text(encoding="utf-8")))
            unknown = ids - set(rows_by_id)
            if unknown:
                raise ValueError(f"{path.name} contains unknown strut ids: {sorted(unknown)}")
            issue = re.sub(rf"^strut_scan_{prefix}_|\.json$", "", path.name)
            for strut_id in ids:
                if strut_id in findings:
                    prior = findings[strut_id]["issue"]
                    raise ValueError(
                        f"strut {strut_id} is assigned by multiple issue files "
                        f"({prior} and {issue})"
                    )
                status = rows_by_id[strut_id]["status"].strip().lower()
                allowed = (
                    {"missing", "partial"} if prefix == "systematic" else {"missing"}
                )
                if status not in allowed:
                    raise ValueError(
                        f"legacy {prefix} issue assigns strut {strut_id} with "
                        f"incompatible raw status {status!r}"
                    )
                findings[strut_id] = {
                    "display_group": display_group,
                    "defect_classification": display_group,
                    "issue": issue if prefix == "systematic" else "",
                    "reason": "isolated" if prefix == "stochastic" else "",
                    "related_junction_id": "",
                    "review_note": f"Imported from legacy artifact {path.name}.",
                }
            sources.append(path.name)
    return findings, sources


def _review_classifications(
    scan_dir: Path,
    rows: list[dict[str, str]],
    radius: int,
    cap_voxels: float,
) -> tuple[dict[int, dict[str, str]], str]:
    rows_by_id = {int(row["strut_id"]): row for row in rows}
    manifest_path = scan_dir / "strut_defect_classification.json"
    if manifest_path.is_file():
        findings = _manifest_classifications(
            manifest_path, rows_by_id, radius, cap_voxels
        )
        return findings, f"Reviewed classifications loaded from {manifest_path.name}."
    findings, sources = _legacy_classifications(scan_dir, rows_by_id)
    if sources:
        return findings, (
            "Legacy issue files normalized to the three-class review model: "
            + ", ".join(sources)
            + ". Create strut_defect_classification.json for reviewed breaks and "
            "corroborating-junction provenance."
        )
    return {}, (
        "No strut classification manifest found; non-present measurements are "
        "in the review queue and are not counted as confirmed defects."
    )


def _write_strut_lines(
    path: Path,
    rows: list[dict[str, str]],
    positions: list[list[float]],
    edges: list[tuple[int, int]],
    findings: dict[int, dict[str, str]],
) -> tuple[dict[str, int], dict[str, tuple[int, ...]]]:
    counts = dict.fromkeys(DISPLAY_GROUPS, 0)
    ids_by_classification: dict[str, list[int]] = {
        display_group: [] for display_group in DISPLAY_GROUPS
    }
    fields = [
        "x", "y", "z", "strut_id", "junction0", "junction1",
        "midpoint", "min_intensity", "n_dark_segments", "n_segments",
        "status", "defect_classification", "display_group", "display_label",
        "issue", "reason", "related_junction_id", "review_note", "hover_text",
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
            if strut_id in findings:
                finding = findings[strut_id]
            else:
                display_group = "present" if status == "present" else "unreviewed"
                finding = {
                    "display_group": display_group,
                    "defect_classification": "",
                    "issue": "",
                    "reason": "",
                    "related_junction_id": "",
                    "review_note": (
                        "" if status == "present"
                        else "Raw non-present measurement omitted from the review manifest."
                    ),
                }
            display_group = finding["display_group"]
            counts[display_group] += 1
            ids_by_classification[display_group].append(strut_id)
            label = LABELS[display_group]
            midpoint = f"({row['x']}, {row['y']}, {row['z']})"
            hover = (
                f"Strut ID: {strut_id}<br>Endpoints: {first} to {second}<br>"
                f"Midpoint: {midpoint}<br>Status: {status}<br>"
                f"Minimum intensity: {float(row['min_intensity']):.0f}<br>"
                f"Dark segments: {row['n_dark_segments']} / {row['n_segments']}<br>"
                f"Defect classification: "
                f"{finding['defect_classification'] or 'not classified'}<br>"
                f"Display state: {label}<br>Issue: {finding['issue'] or '—'}<br>"
                f"Reason: {finding['reason'] or '—'}<br>"
                f"Related junction: {finding['related_junction_id'] or '—'}<br>"
                f"Review note: {finding['review_note'] or '—'}<br>"
                "Click to inspect axial CT pages"
            )
            base = {
                "strut_id": strut_id, "junction0": first, "junction1": second,
                "midpoint": midpoint, "min_intensity": row["min_intensity"],
                "n_dark_segments": row["n_dark_segments"],
                "n_segments": row["n_segments"], "status": status,
                "defect_classification": finding["defect_classification"],
                "display_group": display_group, "display_label": label,
                "issue": finding["issue"], "reason": finding["reason"],
                "related_junction_id": finding["related_junction_id"],
                "review_note": finding["review_note"], "hover_text": hover,
            }
            for point in (positions[first], positions[second], ("", "", "")):
                writer.writerow({**base, "x": point[0], "y": point[1], "z": point[2]})
    return counts, {
        display_group: tuple(ids)
        for display_group, ids in ids_by_classification.items()
    }


def _write_counts(path: Path, counts: dict[str, int]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["classification", "count", "color"])
        for classification in DEFECT_CLASSIFICATIONS:
            if counts[classification]:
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

    findings, classification_note = _review_classifications(
        directory, rows, radius, cap_voxels
    )
    output_dir = directory / "crosshair"
    output_dir.mkdir(parents=True, exist_ok=True)
    lines_file = output_dir / f"strut_lines_r{radius}_c{_format_cap(cap_voxels)}.csv"
    counts_file = output_dir / f"strut_finding_counts_r{radius}_c{_format_cap(cap_voxels)}.csv"
    counts, ids_by_classification = _write_strut_lines(
        lines_file, rows, positions, edges, findings
    )
    _write_counts(counts_file, counts)
    volume_path = resolve_volume_path(
        directory, explicit=volume, summaries=(summary,)
    )

    reviewed = sum(counts[name] for name in DEFECT_CLASSIFICATIONS)
    summary_text = (
        f"### Strut scan at radius {radius}, cap {cap_voxels:g}\n\n"
        f"- **{len(rows):,}** struts\n"
        f"- **{int(summary.get('n_missing', 0)):,}** missing\n"
        f"- **{int(summary.get('n_partial', 0)):,}** partial\n"
        f"- **{reviewed:,}** reviewed defects\n"
        f"- **{counts['systematic_missing']:,}** systematic missing\n"
        f"- **{counts['missing']:,}** missing\n"
        f"- **{counts['broken']:,}** broken\n"
        f"- **{counts['unreviewed']:,}** measurements awaiting review\n"
        f"- **{counts['rejected']:,}** rejected measurements\n\n"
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
    for display_group in DISPLAY_GROUPS:
        if not dashboard.counts[display_group]:
            continue
        query = f"display_group == '{display_group}'"
        ref = lambda column: {"$ref": {
            "file": dashboard.lines_file.name, "column": column, "query": query,
        }}
        traces.append({
            "type": "scatter3d", "mode": "lines", "name": LABELS[display_group],
            "x": ref("x"), "y": ref("y"), "z": ref("z"), "text": ref("hover_text"),
            "hovertemplate": "%{text}<extra></extra>",
            "line": {
                "color": COLORS[display_group],
                "width": 1 if display_group == "present" else 7,
            },
            "opacity": 0.22 if display_group == "present" else (
                0.65 if display_group == "rejected" else 1.0
            ),
        })
    return traces


def strut_click_lookup(
    dashboard: StrutDashboard, *, trace_offset: int = 0
) -> dict[int, TraceElementLookup]:
    """Map strut trace points, including separator rows, to strut ids."""
    trace = trace_offset
    result: dict[int, TraceElementLookup] = {}
    for display_group in DISPLAY_GROUPS:
        element_ids = dashboard.element_ids_by_classification[display_group]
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

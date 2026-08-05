"""Publish combined junction and strut findings in one Crosshair dashboard."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from project_crosshair.common import publish_panels, safe_scan_name
from project_crosshair.element_slice_viewer import (
    ElementSliceRenderer,
    TraceElementLookup,
    detail_placeholder,
    listen_for_element_clicks,
)
from project_crosshair.visualize_junction_defects import (
    Dashboard as JunctionDashboard,
    build_panels as build_junction_panels,
    junction_click_lookup,
    junction_traces,
    prepare_crosshair_data,
)
from project_crosshair.visualize_strut_defects import (
    DEFECT_CLASSIFICATIONS,
    StrutDashboard,
    _scene_layout,
    prepare_strut_dashboard,
    strut_click_lookup,
    strut_counts_panel,
    strut_traces,
)


@dataclass(frozen=True)
class LatticeDashboard:
    """Prepared combined dashboard composed from junction and strut results."""

    view_name: str
    panel_prefix: str
    scan_dir: Path
    output_dir: Path
    junction: JunctionDashboard
    strut: StrutDashboard
    summary_text: str


def prepare_lattice_dashboard(
    scan_dir: str | Path,
    *,
    junction_radius: int | None = None,
    strut_radius: int | None = None,
    cap_voxels: float | None = None,
    registered_json: str | Path | None = None,
    volume: str | Path | None = None,
) -> LatticeDashboard:
    """Require and prepare both scan types for one integrated dashboard."""
    directory = Path(scan_dir).expanduser().resolve()
    junction = prepare_crosshair_data(
        directory, radius=junction_radius, registered_json=registered_json,
        volume=volume,
    )
    strut = prepare_strut_dashboard(
        directory, radius=strut_radius, cap_voxels=cap_voxels,
        registered_json=registered_json, volume=volume,
    )
    if junction.output_dir != strut.output_dir:
        raise ValueError("junction and strut outputs must share one scan directory")
    digest = hashlib.sha1(str(directory).encode()).hexdigest()[:8]
    prefix = f"lattice-defects-{digest}-jr{junction.radius}-sr{strut.radius}"
    view_name = (
        f"lattice-defects-{safe_scan_name(directory)}-jr{junction.radius}-"
        f"sr{strut.radius}-c{strut.cap_voxels:g}"
    )
    junction_nonpresent = sum(
        count for label, count in junction.counts.items() if label != "present"
    )
    strut_nonpresent = sum(
        strut.counts[classification]
        for classification in DEFECT_CLASSIFICATIONS
    )
    summary_text = (
        "### Combined lattice defect view\n\n"
        f"- Junction radius: **{junction.radius} voxels**\n"
        f"- Strut radius: **{strut.radius} voxels**\n"
        f"- Strut end cap: **{strut.cap_voxels:g} voxels**\n"
        f"- Junction findings shown: **{junction_nonpresent:,}**\n"
        f"- Reviewed strut defects shown: **{strut_nonpresent:,}**\n"
        f"- Strut measurements awaiting review: "
        f"**{strut.counts['unreviewed']:,}**\n\n"
        f"{junction.classification_note}\n\n"
        f"{strut.classification_note}\n\n"
        "Junction and strut classifications come from their existing scan artifacts; "
        "this view does not create or modify classification data."
    )
    return LatticeDashboard(
        view_name, prefix, directory, junction.output_dir, junction, strut,
        summary_text,
    )


def _junction_counts_panel(
    dashboard: LatticeDashboard, *, row: int, col: int,
) -> dict[str, Any]:
    panel = build_junction_panels(dashboard.junction)[2]
    panel.update({
        "panel_id": f"{dashboard.panel_prefix}-junction-counts",
        "row": row,
        "col": col,
    })
    return panel


def build_panels(dashboard: LatticeDashboard) -> list[dict[str, Any]]:
    """Build the 3D view, CT viewer, count charts, and shared summary."""
    combined_junction_traces = junction_traces(
        dashboard.junction, include_wireframe=False
    )
    lattice = {
        "panel_id": f"{dashboard.panel_prefix}-lattice",
        "title": "Registered 3D lattice with junction and strut findings",
        "type": "plotly", "row": 1, "col": 1,
        "base_dir": str(dashboard.output_dir),
        "spec": {"data": strut_traces(dashboard.strut) + combined_junction_traces, "layout": {
            "scene": _scene_layout(), "legend": {"orientation": "h", "y": 1.02},
            "margin": {"l": 0, "r": 0, "t": 35, "b": 0},
        }},
    }
    strut_counts = strut_counts_panel(
        dashboard.strut, row=2, col=2,
        panel_id=f"{dashboard.panel_prefix}-strut-counts",
    )
    summary = {
        "panel_id": f"{dashboard.panel_prefix}-summary", "title": "Scan summary",
        "type": "markdown", "row": 3, "col": 1, "col_span": 2,
        "spec": {"text": dashboard.summary_text},
    }
    detail = detail_placeholder(f'{dashboard.panel_prefix}-detail')
    return [
        lattice, detail, _junction_counts_panel(dashboard, row=2, col=1),
        strut_counts, summary,
    ]


def lattice_click_lookup(
    dashboard: LatticeDashboard,
) -> dict[int, TraceElementLookup]:
    """Map combined strut and junction traces to their element ids."""
    result = strut_click_lookup(dashboard.strut)
    offset = len(strut_traces(dashboard.strut))
    result.update(junction_click_lookup(
        dashboard.junction,
        include_wireframe=False,
        trace_offset=offset,
    ))
    return result


async def publish_dashboard(
    dashboard: LatticeDashboard,
    *,
    open_ui: bool = True,
    snapshot_path: str | Path | None = None,
) -> str:
    return await publish_panels(
        view_name=dashboard.view_name, rows=3, cols=2,
        panels=build_panels(dashboard), open_ui=open_ui,
        snapshot_path=snapshot_path,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Publish combined junction and strut defect scan outputs."
    )
    parser.add_argument("scan_dir", type=Path)
    parser.add_argument("--junction-radius", type=int)
    parser.add_argument("--strut-radius", type=int)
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
        "--snapshot", nargs="?", const="crosshair/lattice_defects_dashboard.png",
        help="Save a rendered PNG; optionally provide an output path.",
    )
    return parser


def main() -> None:
    args = _parser().parse_args()
    dashboard = prepare_lattice_dashboard(
        args.scan_dir, junction_radius=args.junction_radius,
        strut_radius=args.strut_radius, cap_voxels=args.cap_voxels,
        registered_json=args.registered_json, volume=args.volume,
    )
    if args.interactive and dashboard.junction.volume_path is None:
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
        volume_path = dashboard.junction.volume_path
        assert volume_path is not None and baseline is not None
        print("Interactive element viewer active; press Ctrl+C to stop.", flush=True)
        renderer = ElementSliceRenderer(
            volume_path,
            dashboard.junction.positions,
            list(dashboard.strut.edges),
            junction_radius=dashboard.junction.radius,
            strut_radius=dashboard.strut.radius,
            cap_voxels=dashboard.strut.cap_voxels,
        )
        await listen_for_element_clicks(
            view_name=dashboard.view_name,
            lattice_panel_id=f"{dashboard.panel_prefix}-lattice",
            detail_panel_id=f"{dashboard.panel_prefix}-detail",
            click_lookup=lattice_click_lookup(dashboard),
            renderer=renderer,
            since_seq=int(baseline["latest_seq"]),
        )

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        print("Interactive element viewer stopped.")


if __name__ == "__main__":
    main()

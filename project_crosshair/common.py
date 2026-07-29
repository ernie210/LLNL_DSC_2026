"""Shared helpers for publishing lattice defect dashboards to Crosshair."""

from __future__ import annotations

import asyncio
import base64
import re
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import urlencode


def safe_scan_name(directory: Path) -> str:
    """Return a stable, URL-friendly label for a scan directory."""
    return re.sub(r"[^a-zA-Z0-9_-]+", "-", directory.name).strip("-")


def report_text(scan_dir: Path) -> str:
    """Read the lattice report when present."""
    for name in ("lattice_scan_report.md", "junction_scan_report.md"):
        path = scan_dir / name
        if path.is_file():
            return path.read_text(encoding="utf-8")
    return ""


def report_number(scan_dir: Path, label: str) -> float | None:
    """Read one labelled numeric parameter from a scan report."""
    match = re.search(
        rf"^\s*{re.escape(label)}\s*:\s*([0-9]+(?:\.[0-9]+)?)",
        report_text(scan_dir),
        flags=re.MULTILINE | re.IGNORECASE,
    )
    return float(match.group(1)) if match else None


async def publish_panels(
    *,
    view_name: str,
    rows: int,
    cols: int,
    panels: list[dict[str, Any]],
    open_ui: bool = True,
    snapshot_path: str | Path | None = None,
) -> str:
    """Publish prepared panels and optionally save a rendered snapshot."""
    import httpx

    from crosshair import client

    url = await client.ensure()
    dashboard_url = f"{url}/index.html?{urlencode({'view': view_name})}"
    async with httpx.AsyncClient(timeout=5.0) as http:
        response = await http.get(f"{url}/index.html")
    if response.status_code != 200:
        raise RuntimeError(
            "Crosshair's frontend is not built. From the sibling "
            "'project_crosshair/frontend' directory, run 'npm install' and "
            "'npm run build', then restart Crosshair."
        )

    await client.call("create_view", name=view_name, rows=rows, cols=cols)
    for panel in panels:
        await client.call("upsert_panel", view=view_name, **panel)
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
        result = await client.call("snapshot", view=view_name, timeout=45.0)
        png = result.get("png_base64")
        if not isinstance(png, str):
            raise RuntimeError("Crosshair snapshot did not return a PNG")
        output = Path(snapshot_path).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(base64.b64decode(png))
    return dashboard_url

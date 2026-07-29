"""On-demand axial CT slice stacks for clicked lattice elements."""

from __future__ import annotations

import asyncio
import base64
import io
import re
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
import tifffile
from matplotlib.image import imsave


ElementType = Literal["junction", "strut"]
DEFAULT_PADDING_VOXELS = 6
DEFAULT_CACHE_SIZE = 8


@dataclass(frozen=True)
class TraceElementLookup:
    """Map a Plotly trace point back to a lattice element."""

    element_type: ElementType
    element_ids: tuple[int, ...]
    points_per_element: int = 1

    def resolve(self, point_index: int) -> tuple[ElementType, int] | None:
        if point_index < 0:
            return None
        element_offset = point_index // self.points_per_element
        if element_offset >= len(self.element_ids):
            return None
        return self.element_type, self.element_ids[element_offset]


@dataclass(frozen=True)
class RenderedSliceStack:
    """A prepared Crosshair Plotly panel for one selected element."""

    title: str
    spec: dict[str, Any]
    z_indices: tuple[int, ...]
    bounds_xyz: tuple[tuple[int, int], tuple[int, int], tuple[int, int]]


class VolumeSource:
    """Read small crops from a 3D NPY or TIFF without loading the full volume."""

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser().resolve()
        if not self.path.is_file():
            raise FileNotFoundError(f"volume not found: {self.path}")
        self._array: np.ndarray | None = None
        self._tiff: tifffile.TiffFile | None = None

        suffix = self.path.suffix.lower()
        if suffix == ".npy":
            self._array = np.load(self.path, mmap_mode="r")
            shape = self._array.shape
        elif suffix in {".tif", ".tiff"}:
            try:
                self._array = tifffile.memmap(self.path)
                shape = self._array.shape
            except (ValueError, OSError):
                self._tiff = tifffile.TiffFile(self.path)
                shape = self._tiff.series[0].shape
        else:
            raise ValueError(f"volume must be .npy, .tif, or .tiff: {self.path}")

        if len(shape) != 3:
            self.close()
            raise ValueError(f"expected a 3D volume, found shape {shape}")
        self.shape = tuple(int(value) for value in shape)

    def read_crop(
        self,
        *,
        z: tuple[int, int],
        y: tuple[int, int],
        x: tuple[int, int],
    ) -> np.ndarray:
        """Return one copied ``(z, y, x)`` crop."""
        z0, z1 = z
        y0, y1 = y
        x0, x1 = x
        if self._array is not None:
            return np.asarray(self._array[z0:z1, y0:y1, x0:x1]).copy()
        assert self._tiff is not None
        pages = [
            np.asarray(self._tiff.pages[index].asarray())[y0:y1, x0:x1]
            for index in range(z0, z1)
        ]
        return np.stack(pages, axis=0)

    def close(self) -> None:
        if self._tiff is not None:
            self._tiff.close()
            self._tiff = None


def _candidate_path(scan_dir: Path, value: str | Path) -> Path:
    path = Path(value).expanduser()
    if path.is_absolute():
        return path.resolve()
    local = (scan_dir / path).resolve()
    return local if local.is_file() else (Path.cwd() / path).resolve()


def resolve_volume_path(
    scan_dir: str | Path,
    *,
    explicit: str | Path | None = None,
    summaries: tuple[dict[str, Any], ...] = (),
) -> Path | None:
    """Resolve a CT volume from CLI input, provenance, local NPY, or report."""
    directory = Path(scan_dir).expanduser().resolve()
    if explicit is not None:
        path = _candidate_path(directory, explicit)
        if not path.is_file():
            raise FileNotFoundError(f"volume not found: {path}")
        return path

    for summary in summaries:
        provenance = summary.get("volume")
        candidate = (
            provenance.get("path") if isinstance(provenance, dict) else provenance
        )
        if candidate:
            path = _candidate_path(directory, candidate)
            if path.is_file():
                return path

    local_npy = directory / "volume.npy"
    if local_npy.is_file():
        return local_npy.resolve()

    for report_name in ("lattice_scan_report.md", "junction_scan_report.md"):
        report = directory / report_name
        if not report.is_file():
            continue
        match = re.search(
            r"^\s*(?:-\s*)?Volume:\s*`?([^`,\r\n]+)`?",
            report.read_text(encoding="utf-8"),
            flags=re.MULTILINE | re.IGNORECASE,
        )
        if match:
            path = _candidate_path(directory, match.group(1).strip())
            if path.is_file():
                return path
    return None


def _clipped_bounds(
    lo_xyz: np.ndarray, hi_xyz: np.ndarray, shape_zyx: tuple[int, int, int]
) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int]]:
    shape_xyz = np.asarray(shape_zyx[::-1], dtype=int)
    lo = np.clip(np.floor(lo_xyz).astype(int), 0, shape_xyz - 1)
    hi = np.clip(np.ceil(hi_xyz).astype(int) + 1, 1, shape_xyz)
    hi = np.maximum(hi, lo + 1)
    return (
        (int(lo[0]), int(hi[0])),
        (int(lo[1]), int(hi[1])),
        (int(lo[2]), int(hi[2])),
    )


def _outline(mask: np.ndarray) -> np.ndarray:
    if not mask.any():
        return mask
    interior = mask.copy()
    interior[1:, :] &= mask[:-1, :]
    interior[:-1, :] &= mask[1:, :]
    interior[:, 1:] &= mask[:, :-1]
    interior[:, :-1] &= mask[:, 1:]
    return mask & ~interior


def _normalise_rgb(crop: np.ndarray) -> np.ndarray:
    finite = crop[np.isfinite(crop)]
    if not finite.size:
        return np.zeros((*crop.shape, 3), dtype=np.uint8)
    low, high = np.percentile(finite, (1.0, 99.0))
    if high <= low:
        low, high = float(finite.min()), float(finite.max())
    if high <= low:
        high = low + 1.0
    gray = np.clip((crop.astype(np.float32) - low) / (high - low), 0.0, 1.0)
    gray = np.round(gray * 255.0).astype(np.uint8)
    return np.repeat(gray[..., None], 3, axis=-1)


def _paint_junction_overlay(
    rgb: np.ndarray,
    *,
    position_xyz: np.ndarray,
    radius: float,
    bounds_xyz: tuple[tuple[int, int], tuple[int, int], tuple[int, int]],
) -> None:
    x0, x1 = bounds_xyz[0]
    y0, y1 = bounds_xyz[1]
    z0, _ = bounds_xyz[2]
    x_grid, y_grid = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))
    distance_xy = np.hypot(x_grid - position_xyz[0], y_grid - position_xyz[1])
    for local_z in range(rgb.shape[0]):
        dz = (z0 + local_z) - position_xyz[2]
        if abs(dz) > radius:
            continue
        cross_radius = np.sqrt(max(radius * radius - dz * dz, 0.0))
        ring = np.abs(distance_xy - cross_radius) <= 0.8
        rgb[local_z][ring] = (0, 210, 255)
        if abs(dz) <= 0.5:
            centre = distance_xy <= 1.25
            rgb[local_z][centre] = (255, 255, 255)


def _paint_strut_overlay(
    rgb: np.ndarray,
    *,
    start_xyz: np.ndarray,
    end_xyz: np.ndarray,
    radius: float,
    cap_voxels: float,
    bounds_xyz: tuple[tuple[int, int], tuple[int, int], tuple[int, int]],
) -> None:
    direction = end_xyz - start_xyz
    length = float(np.linalg.norm(direction))
    if length == 0:
        raise ValueError("strut endpoints are coincident")
    unit = direction / length
    x0, x1 = bounds_xyz[0]
    y0, y1 = bounds_xyz[1]
    z0, _ = bounds_xyz[2]
    x_grid, y_grid = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))

    for local_z in range(rgb.shape[0]):
        z_grid = np.full_like(x_grid, z0 + local_z, dtype=float)
        points = np.stack((x_grid, y_grid, z_grid), axis=-1)
        relative = points - start_xyz
        axial = np.sum(relative * unit, axis=-1)
        perpendicular = relative - axial[..., None] * unit
        distance = np.linalg.norm(perpendicular, axis=-1)
        full = (axial >= 0) & (axial <= length) & (distance <= radius)
        scored = (
            (axial >= cap_voxels)
            & (axial <= length - cap_voxels)
            & (distance <= radius)
        )
        centreline = (axial >= 0) & (axial <= length) & (distance <= 0.8)
        rgb[local_z][_outline(full)] = (0, 210, 255)
        rgb[local_z][_outline(scored)] = (80, 220, 100)
        rgb[local_z][centreline] = (255, 255, 255)


def _png_data_uri(image: np.ndarray) -> str:
    stream = io.BytesIO()
    imsave(stream, image, format="png")
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()


def _stack_spec(
    rgb: np.ndarray,
    *,
    z_indices: tuple[int, ...],
    initial_index: int,
    bounds_xyz: tuple[tuple[int, int], tuple[int, int], tuple[int, int]],
    annotation: str,
) -> dict[str, Any]:
    traces = []
    for index, image in enumerate(rgb):
        traces.append({
            "type": "image",
            "source": _png_data_uri(image),
            "x0": bounds_xyz[0][0],
            "y0": bounds_xyz[1][0],
            "dx": 1,
            "dy": 1,
            "hoverinfo": "skip",
            "visible": index == initial_index,
        })
    steps = []
    for index, z_value in enumerate(z_indices):
        visibility = [position == index for position in range(len(traces))]
        steps.append({
            "label": f"{z_value} / {z_value + 1}",
            "method": "restyle",
            "args": [{"visible": visibility}],
        })
    return {
        "data": traces,
        "layout": {
            "xaxis": {
                "title": {"text": "x (voxels)"},
                "range": [bounds_xyz[0][0] - 0.5, bounds_xyz[0][1] - 0.5],
                "constrain": "domain",
            },
            "yaxis": {
                "title": {"text": "y (voxels)"},
                "range": [bounds_xyz[1][1] - 0.5, bounds_xyz[1][0] - 0.5],
                "scaleanchor": "x",
            },
            "sliders": [{
                "active": initial_index,
                "currentvalue": {"prefix": "z / TIFF page: "},
                "pad": {"t": 35},
                "steps": steps,
            }],
            "annotations": [{
                "text": annotation,
                "xref": "paper",
                "yref": "paper",
                "x": 0,
                "y": 1.08,
                "showarrow": False,
                "xanchor": "left",
            }],
            "margin": {"l": 55, "r": 15, "t": 45, "b": 65},
        },
        "config": {"displayModeBar": False},
    }


class ElementSliceRenderer:
    """Render and cache small axial stacks for one registered lattice."""

    def __init__(
        self,
        volume_path: str | Path,
        positions_xyz: list[list[float]] | np.ndarray,
        edges: list[tuple[int, int]],
        *,
        junction_radius: int,
        strut_radius: int | None = None,
        cap_voxels: float = 0.0,
        padding: int = DEFAULT_PADDING_VOXELS,
        cache_size: int = DEFAULT_CACHE_SIZE,
    ):
        self.volume = VolumeSource(volume_path)
        self.positions = np.asarray(positions_xyz, dtype=float)
        self.edges = tuple((int(first), int(second)) for first, second in edges)
        self.junction_radius = int(junction_radius)
        self.strut_radius = int(
            junction_radius if strut_radius is None else strut_radius
        )
        self.cap_voxels = float(cap_voxels)
        self.padding = int(padding)
        self.cache_size = int(cache_size)
        self._cache: OrderedDict[tuple[ElementType, int], RenderedSliceStack] = (
            OrderedDict()
        )

    def close(self) -> None:
        self.volume.close()

    def render(self, element_type: ElementType, element_id: int) -> RenderedSliceStack:
        key = (element_type, int(element_id))
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            return cached

        if element_type == "junction":
            if not 0 <= element_id < len(self.positions):
                raise ValueError(f"unknown junction id {element_id}")
            position = self.positions[element_id]
            reach = self.junction_radius + self.padding
            bounds = _clipped_bounds(
                position - reach, position + reach, self.volume.shape
            )
            centre_z = position[2]
            title = f"Junction {element_id} axial CT pages"
            annotation = (
                f"Cyan: sampling sphere r={self.junction_radius}; "
                "labels show z / one-based TIFF page"
            )
        elif element_type == "strut":
            if not 0 <= element_id < len(self.edges):
                raise ValueError(f"unknown strut id {element_id}")
            first, second = self.edges[element_id]
            start, end = self.positions[first], self.positions[second]
            reach = self.strut_radius + self.padding
            bounds = _clipped_bounds(
                np.minimum(start, end) - reach,
                np.maximum(start, end) + reach,
                self.volume.shape,
            )
            centre_z = (start[2] + end[2]) / 2.0
            title = f"Strut {element_id} ({first}–{second}) axial CT pages"
            annotation = (
                f"Cyan: full r={self.strut_radius} probe; green: scored span "
                f"after {self.cap_voxels:g}-voxel caps"
            )
        else:
            raise ValueError(f"unknown element type {element_type!r}")

        crop = self.volume.read_crop(
            z=bounds[2], y=bounds[1], x=bounds[0]
        )
        rgb = _normalise_rgb(crop)
        if element_type == "junction":
            _paint_junction_overlay(
                rgb,
                position_xyz=position,
                radius=float(self.junction_radius),
                bounds_xyz=bounds,
            )
        else:
            _paint_strut_overlay(
                rgb,
                start_xyz=start,
                end_xyz=end,
                radius=float(self.strut_radius),
                cap_voxels=self.cap_voxels,
                bounds_xyz=bounds,
            )
        z_indices = tuple(range(bounds[2][0], bounds[2][1]))
        initial = int(np.argmin(np.abs(np.asarray(z_indices) - centre_z)))
        rendered = RenderedSliceStack(
            title=title,
            spec=_stack_spec(
                rgb,
                z_indices=z_indices,
                initial_index=initial,
                bounds_xyz=bounds,
                annotation=annotation,
            ),
            z_indices=z_indices,
            bounds_xyz=bounds,
        )
        self._cache[key] = rendered
        self._cache.move_to_end(key)
        while len(self._cache) > self.cache_size:
            self._cache.popitem(last=False)
        return rendered


def detail_placeholder(
    panel_id: str, *, row: int = 1, col: int = 2
) -> dict[str, Any]:
    """Return the initial side panel shown before an element is selected."""
    return {
        "panel_id": panel_id,
        "title": "Axial CT element viewer",
        "type": "markdown",
        "row": row,
        "col": col,
        "spec": {
            "text": (
                "### Click a strut or junction\n\n"
                "The selected element's cropped axial CT pages will appear here. "
                "Use the slider to scrub through every intersecting TIFF page."
            )
        },
    }


async def listen_for_element_clicks(
    *,
    view_name: str,
    lattice_panel_id: str,
    detail_panel_id: str,
    click_lookup: dict[int, TraceElementLookup],
    renderer: ElementSliceRenderer,
    since_seq: int,
) -> None:
    """Keep a published dashboard responsive to 3D element clicks."""
    from crosshair import client

    sequence = int(since_seq)
    try:
        while True:
            result = await client.call(
                "wait_for_feedback",
                timeout=30.0,
                timeout_s=20.0,
                since_seq=sequence,
            )
            sequence = max(sequence, int(result.get("latest_seq", sequence)))
            clicks = [
                event
                for event in result.get("events", [])
                if event.get("kind") == "click"
                and event.get("panel_id") == lattice_panel_id
                and event.get("view") == view_name
            ]
            if not clicks:
                continue
            event = clicks[-1]
            data = event.get("data", {})
            lookup = click_lookup.get(int(data.get("trace", -1)))
            resolved = (
                lookup.resolve(int(data.get("index", -1))) if lookup else None
            )
            if resolved is None:
                continue
            element_type, element_id = resolved
            await client.call(
                "upsert_panel",
                view=view_name,
                panel_id=detail_panel_id,
                title=f"Loading {element_type} {element_id}…",
                type="markdown",
                row=1,
                col=2,
                spec={"text": "Reading the selected CT pages…"},
            )
            try:
                rendered = await asyncio.to_thread(
                    renderer.render, element_type, element_id
                )
                await client.call(
                    "upsert_panel",
                    view=view_name,
                    panel_id=detail_panel_id,
                    title=rendered.title,
                    type="plotly",
                    row=1,
                    col=2,
                    spec=rendered.spec,
                )
            except Exception as exc:
                await client.call(
                    "upsert_panel",
                    view=view_name,
                    panel_id=detail_panel_id,
                    title=f"Could not render {element_type} {element_id}",
                    type="markdown",
                    row=1,
                    col=2,
                    spec={"text": f"### Slice viewer error\n\n`{exc}`"},
                )
    finally:
        renderer.close()

"""Tests for the on-demand axial CT element viewer."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import tifffile

from project_crosshair.element_slice_viewer import (
    ElementSliceRenderer,
    RenderedSliceStack,
    TraceElementLookup,
    VolumeSource,
    listen_for_element_clicks,
    resolve_volume_path,
)


def test_volume_source_reads_matching_npy_and_tiff_crops(tmp_path: Path) -> None:
    volume = np.arange(6 * 7 * 8, dtype=np.uint16).reshape(6, 7, 8)
    npy_path = tmp_path / 'volume.npy'
    tiff_path = tmp_path / 'volume.tif'
    compressed_tiff_path = tmp_path / 'volume_compressed.tif'
    np.save(npy_path, volume)
    tifffile.imwrite(tiff_path, volume)
    tifffile.imwrite(compressed_tiff_path, volume, compression='deflate')

    expected = volume[1:5, 2:6, 3:7]
    for path in (npy_path, tiff_path, compressed_tiff_path):
        source = VolumeSource(path)
        try:
            assert np.array_equal(
                source.read_crop(z=(1, 5), y=(2, 6), x=(3, 7)), expected
            )
        finally:
            source.close()


def test_resolve_volume_path_uses_explicit_provenance_local_and_report(
    tmp_path: Path,
) -> None:
    explicit = tmp_path / 'explicit.npy'
    provenance = tmp_path / 'provenance.npy'
    local = tmp_path / 'volume.npy'
    report_volume = tmp_path / 'reported.npy'
    for path in (explicit, provenance, local, report_volume):
        np.save(path, np.zeros((2, 2, 2), dtype=np.uint8))

    assert resolve_volume_path(tmp_path, explicit=explicit) == explicit.resolve()
    assert resolve_volume_path(
        tmp_path, summaries=({'volume': {'path': str(provenance)}},)
    ) == provenance.resolve()
    assert resolve_volume_path(tmp_path) == local.resolve()

    local.unlink()
    (tmp_path / 'lattice_scan_report.md').write_text(
        '- Volume: `reported.npy`, converted from a TIFF\n', encoding='utf-8'
    )
    assert resolve_volume_path(tmp_path) == report_volume.resolve()


def test_renderer_builds_cropped_junction_and_full_strut_stacks(
    tmp_path: Path,
) -> None:
    volume = np.arange(8 * 8 * 8, dtype=np.uint16).reshape(8, 8, 8)
    volume_path = tmp_path / 'volume.npy'
    np.save(volume_path, volume)
    renderer = ElementSliceRenderer(
        volume_path,
        [[0, 0, 0], [6, 6, 6]],
        [(0, 1)],
        junction_radius=2,
        strut_radius=1,
        cap_voxels=1,
        padding=1,
    )
    try:
        junction = renderer.render('junction', 0)
        strut = renderer.render('strut', 0)
    finally:
        renderer.close()

    assert junction.bounds_xyz == ((0, 4), (0, 4), (0, 4))
    assert junction.z_indices == (0, 1, 2, 3)
    assert len(junction.spec['data']) == len(junction.z_indices)
    assert sum(trace['visible'] for trace in junction.spec['data']) == 1
    assert junction.spec['data'][0]['source'].startswith('data:image/png;base64,')

    assert strut.bounds_xyz == ((0, 8), (0, 8), (0, 8))
    assert strut.z_indices[0] <= 0 and strut.z_indices[-1] >= 6
    assert 'green: scored span' in strut.spec['layout']['annotations'][0]['text']
    assert len(strut.spec['layout']['sliders'][0]['steps']) == len(strut.z_indices)


def test_trace_lookup_handles_strut_separator_rows() -> None:
    lookup = TraceElementLookup('strut', (4, 9), points_per_element=3)

    assert lookup.resolve(0) == ('strut', 4)
    assert lookup.resolve(2) == ('strut', 4)
    assert lookup.resolve(3) == ('strut', 9)
    assert lookup.resolve(5) == ('strut', 9)
    assert lookup.resolve(6) is None
    assert TraceElementLookup('junction', (7,)).resolve(0) == ('junction', 7)


def test_listener_ignores_other_events_and_updates_detail_panel(monkeypatch) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.waits = 0
            self.upserts: list[dict] = []

        async def call(self, operation: str, **kwargs):
            if operation == 'wait_for_feedback':
                self.waits += 1
                if self.waits > 1:
                    raise StopAsyncIteration
                return {
                    'latest_seq': 4,
                    'events': [
                        {
                            'kind': 'click', 'panel_id': 'other', 'view': 'view',
                            'data': {'trace': 0, 'index': 0},
                        },
                        {
                            'kind': 'click', 'panel_id': 'lattice', 'view': 'view',
                            'data': {'trace': 2, 'index': 4},
                        },
                    ],
                }
            if operation == 'upsert_panel':
                self.upserts.append(kwargs)
                return {'ok': True}
            raise AssertionError(operation)

    class FakeRenderer:
        def __init__(self) -> None:
            self.rendered = None
            self.closed = False

        def render(self, element_type, element_id):
            self.rendered = (element_type, element_id)
            return RenderedSliceStack(
                title='selected strut', spec={'data': []}, z_indices=(1,),
                bounds_xyz=((0, 1), (0, 1), (1, 2)),
            )

        def close(self) -> None:
            self.closed = True

    fake_client = FakeClient()
    renderer = FakeRenderer()
    monkeypatch.setitem(sys.modules, 'crosshair', SimpleNamespace(client=fake_client))

    async def run_listener() -> None:
        try:
            await listen_for_element_clicks(
                view_name='view',
                lattice_panel_id='lattice',
                detail_panel_id='detail',
                click_lookup={
                    2: TraceElementLookup('strut', (10, 11), points_per_element=3)
                },
                renderer=renderer,
                since_seq=0,
            )
        except StopAsyncIteration:
            pass

    asyncio.run(run_listener())

    assert renderer.rendered == ('strut', 11)
    assert renderer.closed
    assert [update['type'] for update in fake_client.upserts] == [
        'markdown', 'plotly'
    ]
    assert fake_client.upserts[-1]['panel_id'] == 'detail'

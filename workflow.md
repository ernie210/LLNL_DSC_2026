# Repository Workflow

This repository implements an agent-assisted workflow for inspecting X-ray CT
volumes of additively manufactured lattice structures. It supports two related
analysis paths:

1. A general CT-processing path that converts, segments, visualizes,
   skeletonizes, and graphs a volume.
2. A registered-design inspection path that compares a CT volume with its
   expected lattice geometry to find missing junctions and struts.

The defect workflow does more than classify dark voxels. It checks whether the
design and scan are aligned, separates systematic missing regions from isolated
defect candidates, produces traceable CSV and JSON artifacts, and publishes the
results in an interactive Crosshair dashboard for human review.

## End-to-End Overview

```text
                         CT volume (.tif/.tiff/.npy)
                                      |
                   +------------------+------------------+
                   |                                     |
          General CT processing                 Registered inspection
                   |                                     |
          Threshold segmentation             Registered lattice JSON
                   |                                     |
             Binary mask                    Validate alignment visually
                   |                                     |
              Skeleton                         Scan all junctions
                   |                                     |
       Sparse graph + degree data       Identify systematic regions and
                                                 isolated candidates
                                                         |
                                                 Scan all struts
                                                         |
                                             CSV + summary JSON files
                                                         |
                                           Agent review and classification
                                                         |
                                           Interactive Crosshair dashboard
```

## 1. Inputs

### CT volume

The image data must be a three-dimensional volume in one of these formats:

- `.tif` or `.tiff`: a volumetric TIFF stack
- `.npy`: a NumPy array containing the volume

NumPy and TIFF volumes are indexed in `(z, y, x)` order.

### Registered lattice JSON

Defect detection also requires a lattice JSON describing:

- `junctions`: lattice-node IDs and positions
- `struts`: pairs of junction IDs connected by each strut

JSON positions are stored as `[x, y, z]`. The detector converts between this
coordinate convention and the volume's `(z, y, x)` indexing.

The JSON must already be registered to the specific CT volume being inspected.
A nominal design JSON or STL does not necessarily occupy the same coordinate
system as the scan. Using an unregistered design can make most of the lattice
appear missing even when the specimen is sound.

The repository includes a registered example under:

```text
data/missing_struts/registered_jsons/
```

## 2. MCP Tool Layer

`src/mcp_server.py` is the main integration point. FastMCP exposes the
repository's Python routines as tools that an agent or MCP client can call:

- `convert_tiff_volume`
- `segment_ct_dataset`
- `visualize_slice`
- `skeletonize`
- `graph_skeleton`
- `scan_lattice_junctions`
- `scan_lattice_struts`
- `visualize_junction_overlay`
- `visualize_lattice_element`

Start the server with:

```powershell
python src/mcp_server.py
```

The MCP functions validate paths and parameters, create output directories, call
the scientific modules, and return concise status or error messages. The
scientific processing remains in separate modules so it can be tested directly.

## 3. General CT-Processing Workflow

This path is useful for exploratory analysis and does not require a registered
lattice design.

### 3.1 Convert TIFF to NumPy

`convert_tiff_volume` calls `src/volume_io.py` to read a 3D TIFF and save the
same values and data type as a `.npy` file.

```text
input.tif -> volume.npy
```

The source TIFF is not modified.

### 3.2 Segment the volume

`segment_ct_dataset` performs a global density-threshold segmentation:

```python
mask = volume >= threshold
```

Voxels at or above the threshold become foreground; the remainder become
background. The result is saved as a binary `uint8` `.npy` array.

The `threshold-optimizer` skill can compare the standard thresholds `0.3`,
`0.5`, and `0.7`, save a mask and slice image for each, and report foreground
voxel counts. It does not claim a universally best threshold without an
application-specific criterion.

### 3.3 Inspect 2D slices

`visualize_slice` extracts a plane along axis 0, 1, or 2 and saves it as a
grayscale image. Slice inspection is used to confirm that segmentation preserves
lattice material without filling background regions.

### 3.4 Skeletonize the mask

`skeletonize` calls `src/skeletonization.py`, converts the mask to Boolean, and
reduces the foreground to a 3D centerline skeleton:

```text
segmented_mask.npy -> skeleton.npy
```

### 3.5 Convert the skeleton to a graph

`graph_skeleton` uses Skan through `src/skeleton_graph.py`. It produces:

- A sparse voxel-neighbor adjacency graph in `.npz` format
- A `.coordinates.npy` sidecar mapping graph rows to voxel coordinates
- A CSV histogram containing graph-node degrees

This representation supports connectivity and branching analysis. It is
separate from the design-registered defect detector described below.

## 4. Registered Lattice Preparation

Before detecting defects, the repository loads and normalizes the design graph.

The lattice JSON may contain multiple entries at exactly the same physical
junction because neighboring unit cells contribute their own copies.
`merge_colocated_junctions` in
`src/overlay_registered_nodes_histogram.py` collapses those coincident entries
and remaps every strut to the merged physical junction IDs.

Only coincident positions are merged. The code rejects groups with meaningful
spatial separation rather than inventing a midpoint between different
junctions.

This normalization provides:

- One position per physical junction
- Correct physical junction degrees
- Strut endpoints expressed with merged junction IDs
- Fewer duplicate CT sampling operations

## 5. Alignment Validation

Alignment is checked before defect counts are trusted.

`visualize_junction_overlay` can render:

- A maximum-intensity projection for coarse alignment
- A single CT slice with registered junction probes drawn to scale

The recommended review uses a maximum-intensity projection plus slice overlays
along all three axes. Registered markers should sit on the CT lattice throughout
the specimen.

The alignment verdict gates the rest of the workflow:

- **PASS:** continue to defect classification.
- **UNCERTAIN:** report the ambiguity and avoid strong defect claims.
- **FAIL:** stop; do not publish a list of stochastic defects from mismatched
  coordinate systems.

## 6. Junction Defect Detection

`scan_lattice_junctions` delegates to `src/junction_scan.py`.

### 6.1 Compute the material threshold

The detector calculates an Otsu threshold from the full CT volume. It does not
derive the threshold only from registered junction neighborhoods.

### 6.2 Sample every junction

For each merged junction, the detector centers a spherical probe with a
configurable radius. It records the brightest CT voxel within that sphere.

Using a neighborhood maximum makes the detector tolerant of modest residual
registration drift. The default starting radius for the reference 9x9x9
specimen is eight voxels.

### 6.3 Classify junctions

A junction is considered dark when:

```text
brightest voxel in probe < full-volume Otsu threshold
```

A dark junction is initially a candidate, not automatically an isolated
manufacturing defect. A junction generally stays bright while any incident
strut contributes material, so this detector identifies severe local absence
rather than every missing strut.

### 6.4 Analyze spatial patterns

The summary includes:

- Dark-junction count and fraction
- Physical junction degree
- Connected components of dark junctions
- Number of dark neighbors
- Dark fractions in spatial bands along x, y, and z
- Per-candidate positions and measured intensities

These features distinguish several explanations:

- Widespread gradients can indicate registration drift.
- A large connected component on one face can indicate machining or an
  unprinted region.
- A small isolated component can be an individual missing-junction candidate.

### 6.5 Junction outputs

For radius `R`, the scan writes:

```text
junction_scan_rR.csv
junction_scan_rR_summary.json
```

The CSV contains every junction, including present ones, so later analysis can
reclassify or spatially group the measurements without rerunning the scan.

Optional outputs include marked TIFF stacks, maximum-intensity projections, and
slice overlays.

## 7. Strut Defect Detection

`scan_lattice_struts` delegates to `src/strut_scan.py`. It is normally run after
alignment and systematic regions have been assessed at junction level.

### 7.1 Build a capped cylindrical probe

For each strut, the detector constructs a cylinder around its registered axis.
Two independent parameters control the measured region:

- `radius`: perpendicular distance from the strut axis; accommodates
  registration drift.
- `cap_voxels`: length excluded from both endpoints; prevents bright junction
  blobs and neighboring struts from contaminating the strut measurement.

The scored span is divided into three abutting segments:

```text
junction -- cap -- [ segment 1 | segment 2 | segment 3 ] -- cap -- junction
```

### 7.2 Score the segments

For every segment, the detector finds the brightest voxel inside the cylindrical
region and compares it with the same full-volume Otsu threshold.

The strut status is:

- `present`: all three segments are bright
- `partial`: some segments are dark and some are bright
- `missing`: all three segments are dark

`partial` is useful for detecting material that exists over only part of the
strut span, as can happen with a break.

### 7.3 Strut outputs

For radius `R` and cap `C`, the scan writes:

```text
strut_scan_rR_cC.csv
strut_scan_rR_cC_summary.json
```

The summary includes present, partial, and missing counts, per-axis spatial
bands, endpoint junction IDs, segment intensities, and candidate locations.

These are raw detector measurements, not final defect classes. Reviewed strut
defects use exactly three classifications:

- `systematic_missing`: a raw missing or partial strut attributed to a reviewed
  systematic missing region
- `missing`: a raw missing strut, with reason `isolated` or
  `missing_junction_corroboration`
- `broken`: a raw partial strut whose element views confirm an in-span
  discontinuity after the cap has been validated

Present, rejected, and unreviewed struts are display/review states and are not
included in defect counts.

### 7.4 Detector limitations

The detector uses the maximum intensity within each segment. Therefore:

- A thin strut may still have a bright voxel in every segment and appear
  present.
- A break located entirely inside an excluded endpoint cap may be missed.
- A poorly chosen radius or cap can create false results.
- A clean scan does not prove that every strut has the correct thickness or
  geometry.

The cap should be the smallest value that reliably clears endpoint-junction
material. The radius should be wide enough to absorb registration drift without
covering unrelated material.

## 8. Candidate Inspection and Review

`visualize_lattice_element` renders one junction or strut as three orthogonal
cropped projections. The probe region is drawn over the CT data at its actual
scale.

This view is used to:

- Verify that a chosen radius covers the expected material
- Verify that a strut cap excludes the endpoint junctions
- Check a candidate against its surrounding CT structure
- Explain why individual segments were marked bright or dark

The `scan-lattice` skill adds scientific reasoning around the raw measurements.
Its workflow is:

1. Validate registration.
2. Select a junction radius using overlays and a bounded parameter sweep.
3. Identify systematic regions from connectivity and spatial statistics.
4. Visually inspect surviving junction candidates.
5. Run the strut scan using the settled geometric parameters.
6. Split strut findings into:
   - Struts associated with a systematic missing region
   - Struts incident to an already reported missing junction
   - Isolated strut-level findings
7. Record reviewed struts in `strut_defect_classification.json`; leave omitted
   non-present measurements in the review queue.
8. Write `lattice_scan_report.md` with parameters, evidence, exclusions,
   reviewed classes, unreviewed measurements, limitations, and an alignment
   verdict.

Systematic findings are reported explicitly. They may be excluded from the
isolated-defect list, but they are not silently discarded.

## 9. Interactive Visualization

`project_crosshair/` publishes completed scan artifacts without rerunning or
changing the detector.

There are three dashboard entry points:

```powershell
python -m project_crosshair.visualize_junction_defects <scan-dir>
python -m project_crosshair.visualize_strut_defects <scan-dir>
python -m project_crosshair.visualize_lattice_defects <scan-dir>
```

The combined lattice dashboard contains:

- The registered 3D lattice wireframe
- Junction finding layers
- Strut finding layers
- Separate junction and strut count charts
- A summary panel
- An on-demand CT detail panel

Use `--snapshot` to save a dashboard PNG and `--interactive` to keep the
click-to-inspect viewer active:

```powershell
python -m project_crosshair.visualize_lattice_defects <scan-dir> `
  --snapshot --interactive
```

When a user clicks a junction or strut, `project_crosshair/element_slice_viewer.py`
maps the Plotly trace point back to the lattice element. It reads a small crop
from the original `.npy` or TIFF volume and displays the relevant axial slice
stack with the detector probe overlaid.

Dashboard preparation writes derived display data under:

```text
<scan-dir>/crosshair/
```

The visualization code preserves the scan CSV, summary JSON, report, and review
manifests. It displays existing classifications rather than inventing new ones.

## 10. Classification Sources

Before human review, dark junctions and non-present struts are displayed in
candidate or review-queue states outside confirmed defect counts.

When available, dashboard publishers can enrich those raw statuses from:

- `junction_defect_classification.json`
- `strut_defect_classification.json`
- `lattice_scan_report.md`

Junction and strut classifications remain separate. The combined dashboard
places them in one spatial view but does not create a new unified classification
manifest. Older systematic/stochastic strut issue files remain readable as a
compatibility fallback, but new reviews use the unified strut manifest.

## 11. Evaluation Workflow

`tests/` verifies the numerical and file-producing behavior with small synthetic
volumes and lattice JSONs:

```powershell
pytest -q
```

Tests cover conversion, segmentation, skeletonization, coordinate merging,
junction detection, strut classification, invalid parameters, artifact
creation, and dashboard construction.

`evals/` evaluates agent reasoning rather than only Python behavior. Its
perturbation script can:

- Rotate a registered lattice to simulate misregistration
- Add a phantom slab of junctions with no corresponding CT material

An agent runs the same scan workflow without being told which perturbation was
applied. A matching LLM-as-judge rubric then evaluates whether the report
recognized the systematic problem before claiming isolated defects.

## 12. Output and Provenance Contract

Source CT volumes and design files should remain unchanged. New work should be
written to a clearly named output directory.

A complete defect-analysis directory commonly contains:

```text
lattice_scan/
|-- junction_scan_rR.csv
|-- junction_scan_rR_summary.json
|-- strut_scan_rR_cC.csv
|-- strut_scan_rR_cC_summary.json
|-- junction_defect_classification.json
|-- strut_defect_classification.json
|-- alignment and candidate overlay images
|-- lattice_scan_report.md
|-- optional classification JSON files
`-- crosshair/
    |-- prepared dashboard data
    `-- dashboard snapshot PNG
```

Summary JSON files record scan provenance, selected parameters, volume
information, counts, spatial statistics, and candidate measurements. Filenames
include detector parameters so controlled sweeps do not overwrite previous
results.

## 13. Recommended Operational Sequence

For a new registered specimen, use this order:

1. Confirm the CT volume and registered JSON belong together.
2. Inspect their shapes, coordinate ranges, and provenance.
3. Render a maximum-intensity junction overlay.
4. Inspect representative slice overlays along all three axes.
5. Stop if alignment fails.
6. Run a bounded junction-radius comparison.
7. Select the smallest radius that handles residual drift without covering
   unrelated material.
8. Identify systematic regions using dark components and spatial bands.
9. Inspect isolated junction candidates individually.
10. Run the strut scan with the settled radius and a justified endpoint cap.
11. Separate systematic, junction-associated, and isolated missing struts.
12. Inspect partial and missing candidates; confirm genuine in-span breaks.
13. Write the unified strut classification manifest and findings report.
14. Publish the junction, strut, or combined Crosshair dashboard.
15. Preserve the CSV and JSON measurements so every conclusion remains
    traceable to the detector outputs.

This sequence is important: visualization is not merely a final presentation
step. It validates registration, supports parameter selection, and provides the
human evidence required to turn numerical candidates into defensible defect
findings.

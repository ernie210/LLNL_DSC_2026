[CmdletBinding()]
param([string]$PythonExecutable = "python")

$ErrorActionPreference = "Stop"
$RepositoryRoot = Split-Path -Parent $PSScriptRoot
$Python = (Get-Command $PythonExecutable -ErrorAction Stop).Source

& $Python -c "import crosshair; print('Crosshair Python package: OK')"
if ($LASTEXITCODE -ne 0) { throw "Crosshair is not importable by $Python" }

& $Python (Join-Path $PSScriptRoot "build_crosshair_3d_data.py")
if ($LASTEXITCODE -ne 0) { throw "Crosshair visualization datasets could not be rebuilt." }

$Expected = @(
    "reports\part2_visual_reasoner\crosshair_data\expected_design.parquet",
    "reports\part2_visual_reasoner\crosshair_data\segmentation_points.parquet",
    "reports\part2_visual_reasoner\crosshair_data\skeleton_points.parquet",
    "reports\part2_visual_reasoner\crosshair_data\reviewed_missing.parquet",
    "reports\part2_visual_reasoner\crosshair_data\reviewed_disconnected.parquet",
    "reports\part2_visual_reasoner\crosshair_data\reviewed_cut_short.parquet",
    "reports\part2_visual_reasoner\crosshair_data\reviewed_intermittent.parquet",
    "reports\part2_visual_reasoner\crosshair_data\reviewed_low_density.parquet",
    "reports\part2_visual_reasoner\crosshair_data\reviewed_thin.parquet"
)
foreach ($RelativePath in $Expected) {
    $Path = Join-Path $RepositoryRoot $RelativePath
    if (-not (Test-Path $Path)) { throw "Missing generated dataset: $Path" }
}

Write-Host "Crosshair package and Visual Reasoner datasets: OK"

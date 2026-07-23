"""Generate separate full-lattice sheets for every enhanced defect class."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


CLASSES = ("missing", "cut_short", "disconnected", "intermittent", "low_density", "thin", "uncertain")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("raw_tif", type=Path)
    parser.add_argument("structural_json", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--panels", type=int, default=12)
    args = parser.parse_args()
    results = json.loads(args.structural_json.read_text(encoding="utf-8"))
    counts = results.get("enhanced_classification_counts", {})
    args.output_dir.mkdir(parents=True, exist_ok=True)
    renderer = Path(__file__).with_name("render_structural_defects.py")
    generated = {}
    for classification in CLASSES:
        if counts.get(classification, 0) == 0:
            continue
        output = args.output_dir / f"{classification}_review.png"
        command = [sys.executable, str(renderer), str(args.raw_tif), str(args.structural_json), str(output), "--panels", str(args.panels), "--classes", classification]
        subprocess.run(command, check=True)
        generated[classification] = str(output)
    (args.output_dir / "index.json").write_text(json.dumps({"generated": generated, "warning": results.get("warning")}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()

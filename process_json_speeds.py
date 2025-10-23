#!/usr/bin/env python3
"""
Process JSON and JSON.GZ files to compute speed deltas and output per-file
summary CSV indicating whether any sample in each file exceeds absolute
thresholds (default: 5 and 20 KPH).

Usage:
  python process_json_speeds.py --input-dir "/path/to/jsons" \
                                --output-csv outliers_by_file.csv \
                                --thresh-low 5 --thresh-high 20

Notes:
- Supports files ending with .json and .json.gz
- Expects data structure containing a list/dict with key 'samples', where each
  sample has:
    sample['eld']['vehicle']['road_speed_smooth_kph']
    sample['ae_frame_data']['processed_speed_kph']
- Skips samples missing required keys without failing the whole file
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple
import csv


@dataclass
class FileStats:\n    file_name: str
    valid_samples: int
    num_ge_low: int
    num_ge_high: int
    max_abs_delta: float

    @property
    def has_ge_low(self) -> bool:
        return self.num_ge_low > 0

    @property
    def has_ge_high(self) -> bool:
        return self.num_ge_high > 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compute speed deltas from JSON/JSON.GZ files.")
    parser.add_argument("--input-dir", required=True, help="Directory containing .json or .json.gz files")
    parser.add_argument("--output-csv", default="outliers_by_file.csv", help="Path to write per-file summary CSV")
    parser.add_argument("--thresh-low", type=float, default=5.0, help="Lower absolute delta threshold (inclusive)")
    parser.add_argument("--thresh-high", type=float, default=20.0, help="Higher absolute delta threshold (inclusive)")
    return parser.parse_args()


def read_json(path: str) -> Any:
    if path.endswith(".gz"):
        with gzip.open(path, mode="rt", encoding="utf-8") as f:
            return json.load(f)
    else:
        with open(path, mode="r", encoding="utf-8") as f:
            return json.load(f)


def extract_samples(doc: Any) -> Optional[Iterable[Dict[str, Any]]]:
    """Return an iterable of samples if present; otherwise None.

    Supports structures:
    - List[Dict{ 'samples': [...] }]
    - Dict{ 'samples': [...] }
    """
    try:
        if isinstance(doc, dict) and isinstance(doc.get("samples"), list):
            return doc["samples"]
        if isinstance(doc, list):
            # Find first element with 'samples'
            for elem in doc:
                if isinstance(elem, dict) and isinstance(elem.get("samples"), list):
                    return elem["samples"]
        return None
    except Exception:
        return None


def get_speeds_from_sample(sample: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    try:
        road_speed = sample["eld"]["vehicle"]["road_speed_smooth_kph"]
        processed_speed = sample["ae_frame_data"]["processed_speed_kph"]
        if road_speed is None or processed_speed is None:
            return None
        # Ensure numeric
        rs = float(road_speed)
        ps = float(processed_speed)
        # Use absolute speeds as in the original code
        return abs(rs), abs(ps)
    except Exception:
        return None


def compute_file_stats(path: str, thresh_low: float, thresh_high: float) -> Optional[FileStats]:
    try:
        doc = read_json(path)
    except Exception as e:
        print(f"Failed to read JSON: {path}: {e}", file=sys.stderr)
        return None

    samples = extract_samples(doc)
    if samples is None:
        print(f"No 'samples' found in: {path}", file=sys.stderr)
        return FileStats(
            file_name=os.path.basename(path),
            valid_samples=0,
            num_ge_low=0,
            num_ge_high=0,
            max_abs_delta=0.0,
        )

    valid_samples = 0
    num_ge_low = 0
    num_ge_high = 0
    max_abs_delta = 0.0

    for sample in samples:
        speeds = get_speeds_from_sample(sample)
        if speeds is None:
            continue
        valid_samples += 1
        road_speed, processed_speed = speeds
        abs_delta = abs(road_speed - processed_speed)
        if abs_delta >= thresh_low:
            num_ge_low += 1
        if abs_delta >= thresh_high:
            num_ge_high += 1
        if abs_delta > max_abs_delta:
            max_abs_delta = abs_delta

    return FileStats(
        file_name=os.path.basename(path),
        valid_samples=valid_samples,
        num_ge_low=num_ge_low,
        num_ge_high=num_ge_high,
        max_abs_delta=max_abs_delta,
    )


def iter_input_files(input_dir: str) -> Iterable[str]:
    for name in sorted(os.listdir(input_dir)):
        path = os.path.join(input_dir, name)
        if not os.path.isfile(path):
            continue
        if name.endswith(".json") or name.endswith(".json.gz"):
            yield path


def write_csv(stats: List[FileStats], output_csv: str) -> None:
    fieldnames = [
        "file_name",
        "valid_samples",
        "num_delta_ge_low",
        "num_delta_ge_high",
        "has_delta_ge_low",
        "has_delta_ge_high",
        "max_abs_delta",
    ]
    with open(output_csv, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for s in stats:
            writer.writerow(
                {
                    "file_name": s.file_name,
                    "valid_samples": s.valid_samples,
                    "num_delta_ge_low": s.num_ge_low,
                    "num_delta_ge_high": s.num_ge_high,
                    "has_delta_ge_low": s.has_ge_low,
                    "has_delta_ge_high": s.has_ge_high,
                    "max_abs_delta": f"{s.max_abs_delta:.6f}",
                }
            )


def main() -> int:
    args = parse_args()

    input_dir = os.path.abspath(args.input_dir)
    if not os.path.isdir(input_dir):
        print(f"Input directory not found: {input_dir}", file=sys.stderr)
        return 2

    files = list(iter_input_files(input_dir))
    if not files:
        print(f"No .json or .json.gz files found in {input_dir}", file=sys.stderr)
        return 1

    print(f"Found {len(files)} files. Processing...")
    stats: List[FileStats] = []
    for idx, path in enumerate(files, start=1):
        s = compute_file_stats(path, args.thresh_low, args.thresh_high)
        if s is not None:
            stats.append(s)
        print(f"Processed {idx}/{len(files)}: {os.path.basename(path)}")

    write_csv(stats, args.output_csv)
    print(f"Wrote per-file summary CSV: {os.path.abspath(args.output_csv)}")
    print(
        "Columns: file_name, valid_samples, num_delta_ge_low, num_delta_ge_high, "
        "has_delta_ge_low, has_delta_ge_high, max_abs_delta"
    )

    # Print a concise list of files that triggered thresholds
    files_ge_low = [s.file_name for s in stats if s.has_ge_low]
    files_ge_high = [s.file_name for s in stats if s.has_ge_high]
    print(f"Files with |delta| >= {args.thresh_low}: {len(files_ge_low)}")
    print(f"Files with |delta| >= {args.thresh_high}: {len(files_ge_high)}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

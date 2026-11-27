#!/usr/bin/env python3
"""
tricam_ingest.py - Multi-Camera Photogrammetry Dataset Ingestion Engine.

Ingests raw .BYR imagery across 3 camera nodes (Nadir, ObliqueRt, ObliqueFwd),
groups frames into synchronized capture triplets by mission, sortie and retained index
(IMAGE_PIPELINE_ARCHITECTURE_PLAN 3), validates synchronization integrity, and renders
complete DNG and JPEG image sets with one crop for the whole run (plan_run).
"""

import os
import sys
import glob
import argparse
import json
import csv
import time
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from lib.byr_reader import BYRFile, BYRHeader, plan_run, sortie_of, RunPlan
from lib.byr_to_dng import convert_byr_to_dng
from lib.dng_to_jpg import convert_dng_to_jpg

CAMERA_ROLES = ["Nadir", "ObliqueRt", "ObliqueFwd"]
TripletKey = Tuple[str, Optional[str], int]          # (full MISSION_UUID, SORTIE_ID, retained index)


class TriCamDataset:
    def __init__(self):
        # Keyed by (mission UUID, sortie, seq) -> {role: BYRFile}: the same index in another sortie is another shot
        self.triplets: Dict[TripletKey, Dict[str, BYRFile]] = defaultdict(dict)
        self.files: List[str] = []
        self.conflicts: Dict[str, str] = {}          # path -> the file already holding its mission, sortie, index, role
        self.plan: RunPlan = RunPlan()
        self.failed: Dict[str, str] = {}

    def scan_path(self, path: str):
        """
        Recursively scans a directory or list of files for .byr containers; refused frames are not grouped.
        """
        if os.path.isfile(path) and path.endswith(".byr"):
            files = [path]
        elif os.path.isdir(path):
            files = sorted(glob.glob(os.path.join(path, "**", "*.byr"), recursive=True))
        else:
            return

        self.files.extend(files)
        self.plan = plan_run(self.files)
        refused = set(self.plan.refused)
        self.triplets.clear()
        self.conflicts.clear()
        for f in self.files:
            if f in refused:
                continue
            byr = BYRFile(f)
            hdr = byr.header
            group = self.triplets[(hdr.task_uuid_hex, sortie_of(f), hdr.seq)]
            if hdr.node_role in group:
                self.conflicts[f] = group[hdr.node_role].file_path
                print(f"Warning: {f} has the mission, sortie, index and role of {group[hdr.node_role].file_path}; "
                      "kept the first", file=sys.stderr)
                continue
            group[hdr.node_role] = byr

    def analyze(self) -> dict:
        total_triplets = 0
        partial_sets = 0
        role_counts = defaultdict(int)

        for key, group in self.triplets.items():
            for role in group.keys():
                role_counts[role] += 1
            if len(group) == 3:
                total_triplets += 1
            else:
                partial_sets += 1

        return {
            "total_sequences": len(self.triplets),
            "datasets": sorted({f"{s}_{u}" for u, s, _ in self.triplets}),
            "complete_triplets": total_triplets,
            "partial_sequences": partial_sets,
            "counts_by_role": dict(role_counts),
            "crop_rows": self.plan.crop_rows,
            "refused": self.plan.refused,
            "conflicts": self.conflicts,
        }

    def export_manifest(self, output_dir: str):
        """
        Generates manifest.json and triplets.csv describing the ingested photo-set.
        """
        os.makedirs(output_dir, exist_ok=True)
        manifest_path = os.path.join(output_dir, "manifest.json")
        csv_path = os.path.join(output_dir, "triplets.csv")

        triplet_rows = []
        for key in sorted(self.triplets.keys(), key=lambda k: (k[0], k[1] or "", k[2])):
            uuid, sortie, seq = key
            group = self.triplets[key]
            row = {
                "task_uuid": uuid,
                "sortie_id": sortie or "",
                "seq": f"{seq:04d}",
                "complete": (len(group) == 3),
                "nadir_file": os.path.basename(group["Nadir"].file_path) if "Nadir" in group else "",
                "oblique_rt_file": os.path.basename(group["ObliqueRt"].file_path) if "ObliqueRt" in group else "",
                "oblique_fwd_file": os.path.basename(group["ObliqueFwd"].file_path) if "ObliqueFwd" in group else "",
            }
            # Navigation from a camera of the group with a valid position (none in a GNSS holdover)
            pos = next((b.header for b in group.values() if b.header.has_position), None)
            row["lat"] = f"{pos.best_latitude:.8f}" if pos else ""
            row["lon"] = f"{pos.best_longitude:.8f}" if pos else ""
            row["alt"] = f"{pos.best_altitude:.2f}" if pos else ""
            row["gps_tow_ms"] = next(iter(group.values())).header.gps_tow_ms
            triplet_rows.append(row)

        with open(csv_path, "w", newline="") as f:
            fieldnames = ["task_uuid", "sortie_id", "seq", "complete", "nadir_file", "oblique_rt_file",
                          "oblique_fwd_file", "lat", "lon", "alt", "gps_tow_ms"]
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(triplet_rows)

        summary = self.analyze()
        summary["failed"] = self.failed
        summary["manifest_csv"] = csv_path
        with open(manifest_path, "w") as f:
            json.dump(summary, f, indent=2)

        print(f"Dataset manifest written: {manifest_path}")
        print(f"Triplet cross-reference written: {csv_path}")

    def render(self, output_dir: str, render_dng: bool = True, render_jpg: bool = True, limit: int = None, quality: int = 95):
        """
        Converts ingested BYR files into organized DNG and JPEG directories.
        """
        dng_dir = os.path.join(output_dir, "dng")
        jpg_dir = os.path.join(output_dir, "jpg")

        if render_dng:
            os.makedirs(dng_dir, exist_ok=True)
        if render_jpg:
            os.makedirs(jpg_dir, exist_ok=True)

        keys = sorted(self.triplets.keys(), key=lambda k: (k[0], k[1] or "", k[2]))
        if limit and limit > 0:
            keys = keys[:limit]

        total_frames = sum(len(self.triplets[k]) for k in keys)
        processed = 0
        self.failed = {}
        c = self.plan.crop_rows

        print(f"Rendering {len(keys)} trigger epochs ({total_frames} total frames), "
              f"crop {c} rows top and bottom for all three cameras...")

        for key in keys:
            group = self.triplets[key]
            for role in sorted(group.keys()):
                byr = group[role]
                base_name = os.path.splitext(os.path.basename(byr.file_path))[0]
                out_dng = os.path.join(dng_dir, f"{base_name}.dng")
                out_jpg = os.path.join(jpg_dir, f"{base_name}.jpg")

                processed += 1
                print(f"  [{processed}/{total_frames}] {role} {key[1]} Seq={key[2]:04d}...")

                try:
                    if render_dng or render_jpg:
                        convert_byr_to_dng(byr, out_dng, compress=False, crop_rows=c)
                    if render_jpg:
                        convert_dng_to_jpg(out_dng, out_jpg, quality=quality)
                except Exception as e:
                    self.failed[byr.file_path] = str(e)
                    print(f"  [FAIL] {base_name}: {e}", file=sys.stderr)

        self.export_manifest(output_dir)


def check_triad_manifest_gate(inputs: List[str], allow_partial: bool = False):
    """
    Checks if a triad_manifest.json exists in any input path or its parent directory.
    If present and triad_complete is False, aborts unless allow_partial is True.
    """
    if allow_partial:
        return
    for inp in inputs:
        candidate_dirs = []
        if os.path.isdir(inp):
            candidate_dirs.append(inp)
            candidate_dirs.append(os.path.dirname(os.path.abspath(inp)))
        elif os.path.isfile(inp):
            p = os.path.dirname(os.path.abspath(inp))
            candidate_dirs.append(p)
            candidate_dirs.append(os.path.dirname(p))

        for cdir in candidate_dirs:
            mpath = os.path.join(cdir, "triad_manifest.json")
            if os.path.isfile(mpath):
                try:
                    with open(mpath, "r") as f:
                        mdata = json.load(f)
                    if not mdata.get("triad_complete", False):
                        task_uuid = mdata.get("task_uuid", "unknown")
                        ingested = list(mdata.get("cards_ingested", {}).keys())
                        missing = mdata.get("missing_roles", [])
                        print("\n==================================================================", file=sys.stderr)
                        print("   ERROR: INCOMPLETE TRIAD DATASET DETECTED!", file=sys.stderr)
                        print("==================================================================", file=sys.stderr)
                        print(f"Sortie UUID    : {task_uuid}", file=sys.stderr)
                        print(f"Cards Ingested : {', '.join(ingested)} ({len(ingested)}/3)", file=sys.stderr)
                        print(f"Missing Roles  : {', '.join(missing)} ({len(missing)}/3 NOT OFFLOADED!)", file=sys.stderr)
                        print("", file=sys.stderr)
                        print("Refusing to run pipeline to prevent processing an incomplete photogrammetry dataset.", file=sys.stderr)
                        print("To override intentionally and process partial datasets, pass: --allow-partial", file=sys.stderr)
                        print("==================================================================\n", file=sys.stderr)
                        sys.exit(1)
                except Exception as e:
                    if isinstance(e, SystemExit):
                        raise
                    pass
                break


def main():
    parser = argparse.ArgumentParser(description="Tri-Cam 3-Camera Dataset Ingestion & Harmonization")
    parser.add_argument("--inputs", "-i", nargs="+", required=True, help="Input directories or SD card mount paths")
    parser.add_argument("--output", "-o", default="dataset_output", help="Unified project output directory")
    parser.add_argument("--limit", "-l", type=int, default=None, help="Maximum number of sequences to process")
    parser.add_argument("--no-dng", action="store_true", help="Skip DNG rendering")
    parser.add_argument("--no-jpg", action="store_true", help="Skip JPEG rendering")
    parser.add_argument("--quality", "-q", type=int, default=95, help="JPEG quality (default: 95)")
    parser.add_argument("--allow-partial", action="store_true", help="Allow processing incomplete triad datasets without all 3 camera roles")

    args = parser.parse_args()
    check_triad_manifest_gate(args.inputs, allow_partial=args.allow_partial)

    print("==================================================================")
    print("   Tri-Cam Multi-Camera Photogrammetry Dataset Ingest            ")
    print("==================================================================")

    dataset = TriCamDataset()
    for inp in args.inputs:
        print(f"Scanning input source: {inp}...")
        dataset.scan_path(inp)

    stats = dataset.analyze()
    print(f"\nIngestion Analysis:")
    print(f"  Datasets              : {', '.join(stats['datasets']) or '-'}")
    print(f"  Unique Trigger Epochs : {stats['total_sequences']}")
    print(f"  Complete (3x) Triplets: {stats['complete_triplets']}")
    print(f"  Partial Sequences     : {stats['partial_sequences']}")
    for role, count in stats["counts_by_role"].items():
        print(f"  -> {role:<12}: {count} frames")
    for is_warning, line in dataset.plan.report():
        print(line, file=sys.stderr if is_warning else sys.stdout)

    dataset.render(
        args.output,
        render_dng=not args.no_dng,
        render_jpg=not args.no_jpg,
        limit=args.limit,
        quality=args.quality,
    )
    sys.exit(1 if dataset.plan.refused or dataset.conflicts or dataset.failed else 0)


if __name__ == "__main__":
    main()

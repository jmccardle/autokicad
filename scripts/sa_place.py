#!/usr/bin/env python3
"""Command-line SA placement optimizer for KiCAD PCBs.

Usage:
    # From live KiCAD instance (IPC):
    python scripts/sa_place.py --ipc --constraints constraints.json --apply

    # From .kicad_pcb file:
    python scripts/sa_place.py board.kicad_pcb --constraints constraints.json

    # Extract problem to JSON (for inspection/testing):
    python scripts/sa_place.py board.kicad_pcb --extract-only -o problem.json

    # Run on an extracted problem JSON:
    python scripts/sa_place.py --problem problem.json --candidates 5

    # Dry run (show scorecard, don't modify anything):
    python scripts/sa_place.py --ipc --constraints constraints.json --dry-run
"""

import argparse
import json
import sys
from pathlib import Path

# Allow running from project root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from autokicad.placer.model import (
    Constraints, GroupConstraint, PlacementProblem,
)
from autokicad.placer.optimizer import optimize, SAConfig


def _load_constraints(path: str | None) -> Constraints:
    if path is None:
        return Constraints()
    cd = json.loads(Path(path).read_text())
    return Constraints(
        locked=cd.get("locked", []),
        edge=cd.get("edge", {}),
        side=cd.get("side", {}),
        rotation=cd.get("rotation", {}),
        groups=[
            GroupConstraint(g["anchor"], g["members"], g["max_distance_mm"])
            for g in cd.get("groups", [])
        ],
        net_weights=cd.get("net_weights", {}),
    )


def main():
    parser = argparse.ArgumentParser(
        description="SA placement optimizer for KiCAD PCBs",
    )
    parser.add_argument(
        "pcb_file", nargs="?",
        help=".kicad_pcb file to optimise (omit for --ipc or --problem mode)",
    )
    parser.add_argument(
        "--ipc", action="store_true",
        help="Extract from running KiCAD via IPC socket",
    )
    parser.add_argument(
        "--problem", metavar="JSON",
        help="Load a previously extracted PlacementProblem JSON",
    )
    parser.add_argument(
        "--constraints", "-c", metavar="JSON",
        help="Path to constraints JSON file",
    )
    parser.add_argument(
        "--candidates", "-n", type=int, default=3,
        help="Number of independent SA runs (best wins, default: 3)",
    )
    parser.add_argument(
        "--seed", "-s", type=int, default=None,
        help="Random seed for reproducibility",
    )
    parser.add_argument(
        "--apply", action="store_true",
        help="Apply result to live KiCAD via IPC",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Run optimisation but don't apply or save",
    )
    parser.add_argument(
        "--extract-only", action="store_true",
        help="Extract problem and exit (use with -o to save JSON)",
    )
    parser.add_argument(
        "-o", "--output", metavar="PATH",
        help="Output path for problem JSON (--extract-only) or result JSON",
    )

    args = parser.parse_args()

    constraints = _load_constraints(args.constraints)

    # ── Obtain PlacementProblem ──

    if args.problem:
        print(f"Loading problem from {args.problem}")
        problem = PlacementProblem.from_json(args.problem)
        # Merge CLI constraints over stored ones
        if args.constraints:
            problem.constraints = constraints
    elif args.ipc:
        from autokicad.placer.extract import extract_from_ipc
        print("Extracting from live KiCAD via IPC...")
        problem = extract_from_ipc(constraints)
    elif args.pcb_file:
        # File-based extraction (needs a running KiCAD to talk to for now)
        # TODO: direct .kicad_pcb parsing without IPC
        print(f"File-based extraction not yet implemented. Use --ipc instead.")
        sys.exit(1)
    else:
        parser.error("Provide a .kicad_pcb file, --ipc, or --problem")

    print(problem.summary())

    # ── Extract only ──

    if args.extract_only:
        out = args.output or "placement_problem.json"
        problem.to_json(out)
        print(f"Problem written to {out}")
        return

    # ── Run SA ──

    config = SAConfig(candidates=args.candidates)
    if args.seed is not None:
        config.seed = args.seed

    print(f"Running SA ({args.candidates} candidate(s))...")
    result = optimize(problem, config)

    # Print scorecard
    sc = result.scorecard()
    print()
    print(f"  Before HPWL:  {sc['before_hpwl_mm']:>10.1f} mm")
    print(f"  After HPWL:   {sc['after_hpwl_mm']:>10.1f} mm")
    print(f"  Improvement:  {sc['improvement_pct']:>10.1f} %")
    print(f"  Overlap free: {'yes' if not sc['overlap_remaining'] else 'NO'}")
    print(f"  Components:   {sc['components_placed']:>10d}")
    print(f"  Iterations:   {sc['iterations']:>10d}")
    print(f"  Time:         {sc['elapsed_seconds']:>10.2f} s")
    print(f"  Seed:         {sc['seed']}")
    print()

    # ── Save result JSON ──

    if args.output:
        from autokicad.placer.apply import write_result_json
        write_result_json(result, args.output)
        print(f"Result written to {args.output}")

    # ── Apply via IPC ──

    if args.apply and not args.dry_run:
        from autokicad.placer.apply import apply_via_ipc
        print("Applying to live KiCAD via IPC...")
        info = apply_via_ipc(result, problem)
        print(f"  Moved: {info['components_moved']}, Flipped: {info['components_flipped']}")
        print("Done. Use Ctrl+Z in KiCAD to undo if needed.")
    elif not args.dry_run and not args.output:
        print("Use --apply to apply via IPC, or -o to save result JSON.")


if __name__ == "__main__":
    main()

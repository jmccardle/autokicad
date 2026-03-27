"""Apply a PlacementResult to a KiCAD board.

Two modes:
  - IPC (live): apply via kipy to the running KiCAD instance (with undo)
  - File: write modified positions back to a .kicad_pcb file on disk
"""

from __future__ import annotations

from .model import PlacementResult, PlacementProblem


def apply_to_board(board, result: PlacementResult, problem: PlacementProblem) -> dict:
    """Apply placements to a live kipy Board object.

    Uses batch commit for undo support.  Handles position, orientation,
    and side (flip) changes.

    Returns a summary dict.
    """
    from kipy.geometry import Vector2, Angle

    footprints = board.get_footprints()

    # Build lookup helpers
    def _field_text(field) -> str:
        if field is None:
            return ""
        t = getattr(field, "text", field)
        if hasattr(t, "value"):
            return str(t.value)
        s = str(t)
        if "value=" in s:
            return s.split("value=")[1].split(",")[0].split(")")[0]
        return s

    def _layer_name(fp) -> str:
        try:
            return board.get_layer_name(fp.layer)
        except Exception:
            return str(fp.layer)

    fp_map = {}
    for fp in footprints:
        ref = _field_text(fp.reference_field)
        fp_map[ref] = fp

    # Build current-state lookup from the problem
    comp_map = {c.reference: c for c in problem.components}

    targets = []
    flips_needed = []
    moved = 0

    for p in result.placements:
        fp = fp_map.get(p.reference)
        if fp is None:
            continue

        # Position and orientation
        fp.position = Vector2.from_xy_mm(p.x, p.y)
        fp.orientation = Angle.from_degrees(p.orientation)
        targets.append(fp)
        moved += 1

        # Side change detection (compare against original problem state)
        orig = comp_map.get(p.reference)
        if orig and orig.side != p.side:
            flips_needed.append((fp, p.side))

    # Commit position/orientation changes
    if targets:
        commit = board.begin_commit()
        board.update_items(*targets)
        board.push_commit(commit, f"SA placement: {moved} components")

    # Flip components that changed sides (separate commits for clean undo)
    flipped = 0
    for fp, target_side in flips_needed:
        current_layer = _layer_name(fp)
        currently_front = "F." in current_layer
        want_front = target_side == "front"
        if currently_front != want_front:
            fp.is_flipped = not getattr(fp, "is_flipped", False)
            commit = board.begin_commit()
            board.update_items(fp)
            board.push_commit(commit, f"Flip {_field_text(fp.reference_field)}")
            flipped += 1

    return {
        "components_moved": moved,
        "components_flipped": flipped,
    }


def apply_via_ipc(result: PlacementResult, problem: PlacementProblem) -> dict:
    """Apply placements to the running KiCAD instance via IPC."""
    from .. import pcb_client
    board = pcb_client.get_board()
    return apply_to_board(board, result, problem)


def write_result_json(result: PlacementResult, path: str):
    """Write the PlacementResult to a JSON file for inspection or later application."""
    import json
    from pathlib import Path
    Path(path).write_text(json.dumps(result.to_dict(), indent=2))

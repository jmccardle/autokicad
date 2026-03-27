"""Extract a PlacementProblem from a live KiCAD board (via kipy IPC)
or from a .kicad_pcb file on disk.

This is the only module in the placer package that imports kipy.
"""

from __future__ import annotations

import math
from collections import defaultdict

from .model import (
    BBox, BoardOutline, Component, Constraints, NetInfo, PadInfo,
    PlacementProblem, Vec2,
)


# ── Unit helpers ──────────────────────────────────────────────────────

def _nm(v: int | float) -> float:
    """Nanometres → millimetres."""
    return v / 1_000_000


def _rotate_point(px: float, py: float, angle_deg: float) -> tuple[float, float]:
    """Rotate (px, py) around the origin by -angle_deg (undo KiCAD rotation)."""
    rad = math.radians(-angle_deg)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    return px * cos_a - py * sin_a, px * sin_a + py * cos_a


# ── Core extraction from a kipy Board object ─────────────────────────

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


def _layer_name_to_side(board, layer_id) -> str:
    """Map a BoardLayer enum value to 'front' or 'back'."""
    try:
        name = board.get_layer_name(layer_id)
    except Exception:
        name = str(layer_id)
    if "B." in name or "Back" in name:
        return "back"
    return "front"


def extract_from_board(board, constraints: Constraints | None = None) -> PlacementProblem:
    """Build a PlacementProblem from a live kipy Board object.

    Parameters
    ----------
    board : kipy.board.Board
        A connected board from ``pcb_client.get_board()``.
    constraints : Constraints, optional
        Pre-built constraints (default: empty).
    """
    from kipy.board_types import BoardSegment, BoardArc, BoardRectangle

    if constraints is None:
        constraints = Constraints()

    # ── Extract board outline from Edge.Cuts ──
    outline = _extract_outline(board)

    # ── Extract components with pad-to-net mapping ──
    footprints = board.get_footprints()
    bboxes = board.get_item_bounding_box(list(footprints), include_text=False)

    components: list[Component] = []
    # net_name → [(ref, pad_number), ...]
    net_pins: dict[str, list[tuple[str, str]]] = defaultdict(list)

    for fp, bbox in zip(footprints, bboxes):
        ref = _field_text(fp.reference_field)
        value = _field_text(fp.value_field)
        fp_id = str(fp.definition.id)
        fp_x = _nm(fp.position.x)
        fp_y = _nm(fp.position.y)
        orient = fp.orientation.degrees if fp.orientation else 0.0
        side = _layer_name_to_side(board, fp.layer)

        # Bounding box — compute at orientation=0 by un-rotating
        if bbox is not None:
            bw = _nm(bbox.size.x)
            bh = _nm(bbox.size.y)
            # If rotated 90/270, the bbox from KiCAD is already rotated,
            # so swap back to get the intrinsic dimensions.
            if orient in (90, 270, -90, -270):
                bw, bh = bh, bw
        else:
            bw, bh = 1.0, 1.0  # fallback for empty footprints

        # Pads — compute offsets relative to fp origin at rotation=0
        pads: list[PadInfo] = []
        for pad in fp.definition.pads:
            net_name = pad.net.name if pad.net else ""
            # Pad position is absolute; subtract fp origin then un-rotate
            dx = _nm(pad.position.x) - fp_x
            dy = _nm(pad.position.y) - fp_y
            ox, oy = _rotate_point(dx, dy, orient)
            pads.append(PadInfo(
                number=pad.number,
                net=net_name,
                offset_x=round(ox, 4),
                offset_y=round(oy, 4),
            ))
            if net_name:
                net_pins[net_name].append((ref, pad.number))

        components.append(Component(
            reference=ref, value=value, footprint=fp_id,
            x=round(fp_x, 3), y=round(fp_y, 3),
            orientation=round(orient, 1),
            side=side,
            bbox_w=round(bw, 3), bbox_h=round(bh, 3),
            pads=pads,
        ))

    # ── Build net list ──
    nets = [
        NetInfo(
            name=name,
            pins=pins,
            weight=constraints.net_weights.get(name, 1.0),
        )
        for name, pins in net_pins.items()
        if len(pins) >= 2  # single-pin nets don't affect placement
    ]

    return PlacementProblem(
        components=components,
        nets=nets,
        outline=outline,
        constraints=constraints,
    )


def _extract_outline(board) -> BoardOutline:
    """Extract board outline polygon from Edge.Cuts layer shapes."""
    from kipy.board_types import BoardSegment, BoardArc, BoardRectangle
    from kipy.proto.board.board_types_pb2 import BoardLayer

    edge_cuts = BoardLayer.Value("BL_Edge_Cuts")
    shapes = board.get_shapes()
    edge_shapes = [s for s in shapes if s.layer == edge_cuts]

    if not edge_shapes:
        # No outline defined — use bounding box of all footprints as fallback
        footprints = board.get_footprints()
        if not footprints:
            return BoardOutline.from_rect(0, 0, 100, 100)
        xs = [_nm(fp.position.x) for fp in footprints]
        ys = [_nm(fp.position.y) for fp in footprints]
        margin = 10.0
        return BoardOutline.from_rect(
            min(xs) - margin, min(ys) - margin,
            max(xs) - min(xs) + 2 * margin,
            max(ys) - min(ys) + 2 * margin,
        )

    # Collect all endpoints from segments (and rectangle corners)
    points: list[Vec2] = []
    for s in edge_shapes:
        if isinstance(s, BoardSegment):
            points.append(Vec2(_nm(s.start.x), _nm(s.start.y)))
            points.append(Vec2(_nm(s.end.x), _nm(s.end.y)))
        elif isinstance(s, BoardRectangle):
            x1, y1 = _nm(s.top_left.x), _nm(s.top_left.y)
            x2, y2 = _nm(s.bottom_right.x), _nm(s.bottom_right.y)
            points.extend([
                Vec2(x1, y1), Vec2(x2, y1), Vec2(x2, y2), Vec2(x1, y2),
            ])
        elif isinstance(s, BoardArc):
            # Approximate arcs by their endpoints
            points.append(Vec2(_nm(s.start.x), _nm(s.start.y)))
            points.append(Vec2(_nm(s.end.x), _nm(s.end.y)))

    if not points:
        return BoardOutline.from_rect(0, 0, 100, 100)

    # Chain segments into an ordered polygon by walking nearest-endpoint
    outline_verts = _chain_segments_to_polygon(edge_shapes)
    if outline_verts:
        return BoardOutline(vertices=outline_verts)

    # Fallback: convex hull of all points (good enough for placement)
    return BoardOutline(vertices=_convex_hull(points))


def _chain_segments_to_polygon(shapes) -> list[Vec2]:
    """Walk Edge.Cuts segments in order, chaining end-to-start to form a closed polygon."""
    from kipy.board_types import BoardSegment

    segments = []
    for s in shapes:
        if isinstance(s, BoardSegment):
            segments.append((
                Vec2(_nm(s.start.x), _nm(s.start.y)),
                Vec2(_nm(s.end.x), _nm(s.end.y)),
            ))
    if len(segments) < 3:
        return []

    EPS = 0.01  # mm tolerance for endpoint matching
    used = [False] * len(segments)
    polygon = [segments[0][0], segments[0][1]]
    used[0] = True

    for _ in range(len(segments) - 1):
        tail = polygon[-1]
        best_idx = -1
        best_flip = False
        best_dist = float("inf")
        for i, (a, b) in enumerate(segments):
            if used[i]:
                continue
            da = (a.x - tail.x) ** 2 + (a.y - tail.y) ** 2
            db = (b.x - tail.x) ** 2 + (b.y - tail.y) ** 2
            if da < best_dist:
                best_dist, best_idx, best_flip = da, i, False
            if db < best_dist:
                best_dist, best_idx, best_flip = db, i, True
        if best_idx < 0 or best_dist > EPS ** 2:
            break
        used[best_idx] = True
        a, b = segments[best_idx]
        if best_flip:
            a, b = b, a
        polygon.append(b)

    # Close: drop last if it matches first
    if len(polygon) >= 3:
        d = (polygon[-1].x - polygon[0].x) ** 2 + (polygon[-1].y - polygon[0].y) ** 2
        if d < EPS ** 2:
            polygon.pop()

    return polygon if len(polygon) >= 3 else []


def _convex_hull(points: list[Vec2]) -> list[Vec2]:
    """Simple Graham scan convex hull."""
    pts = sorted(points, key=lambda p: (p.x, p.y))
    if len(pts) <= 2:
        return pts

    def cross(o: Vec2, a: Vec2, b: Vec2) -> float:
        return (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x)

    lower: list[Vec2] = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)

    upper: list[Vec2] = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)

    return lower[:-1] + upper[:-1]


# ── IPC convenience entry point ───────────────────────────────────────

def extract_from_ipc(constraints: Constraints | None = None) -> PlacementProblem:
    """Extract PlacementProblem from the running KiCAD instance."""
    from .. import pcb_client
    board = pcb_client.get_board()
    return extract_from_board(board, constraints)

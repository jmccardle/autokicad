"""Export KiCAD board state to Specctra DSN format via IPC API.

Reads all board data through kipy (footprints, pads, nets, tracks, vias,
board outline, design rules) and emits a Freerouting-compatible DSN file.

Eliminates the pcbnew.ExportSpecctraDSN() dependency and the AppImage
LD_LIBRARY_PATH dance.

Coordinate convention:
  KiCAD internal = nanometers, Y increases downward
  DSN = micrometers, Y increases upward (negated)
"""

from __future__ import annotations

import logging
import math
from io import StringIO
from pathlib import Path
from typing import Sequence

from kipy.board import Board
from kipy.proto.board import board_types_pb2 as bt

logger = logging.getLogger(__name__)

# ── Coordinate helpers ──────────────────────────────────────────────

NM_PER_UM = 1000  # 1 um = 1000 nm


def _nm_to_um(nm: int | float) -> float:
    """Convert nanometers to micrometers."""
    return nm / NM_PER_UM


def _fmt(v: float) -> str:
    """Format a coordinate value for DSN (6 significant digits, no -0)."""
    if v == 0 or abs(v) < 0.0005:
        return "0"
    return f"{v:.6g}"


def _mapx(nm: int | float) -> str:
    return _fmt(_nm_to_um(nm))


def _mapy(nm: int | float) -> str:
    """Y is negated in DSN (Y-up vs KiCAD Y-down)."""
    return _fmt(-_nm_to_um(nm))


def _quote(s: str) -> str:
    """Quote a DSN token if it contains special characters."""
    if not s or any(c in s for c in ' ()"-+/\\'):
        return f'"{s}"'
    return s


# ── Layer mapping ───────────────────────────────────────────────────

# Map kipy BoardLayer enum values to DSN layer names.
_COPPER_LAYERS_ORDERED = [
    (bt.BL_F_Cu, "F.Cu"),
    (bt.BL_In1_Cu, "In1.Cu"), (bt.BL_In2_Cu, "In2.Cu"),
    (bt.BL_In3_Cu, "In3.Cu"), (bt.BL_In4_Cu, "In4.Cu"),
    (bt.BL_In5_Cu, "In5.Cu"), (bt.BL_In6_Cu, "In6.Cu"),
    (bt.BL_In7_Cu, "In7.Cu"), (bt.BL_In8_Cu, "In8.Cu"),
    (bt.BL_In9_Cu, "In9.Cu"), (bt.BL_In10_Cu, "In10.Cu"),
    (bt.BL_In11_Cu, "In11.Cu"), (bt.BL_In12_Cu, "In12.Cu"),
    (bt.BL_In13_Cu, "In13.Cu"), (bt.BL_In14_Cu, "In14.Cu"),
    (bt.BL_In15_Cu, "In15.Cu"), (bt.BL_In16_Cu, "In16.Cu"),
    (bt.BL_In17_Cu, "In17.Cu"), (bt.BL_In18_Cu, "In18.Cu"),
    (bt.BL_In19_Cu, "In19.Cu"), (bt.BL_In20_Cu, "In20.Cu"),
    (bt.BL_In21_Cu, "In21.Cu"), (bt.BL_In22_Cu, "In22.Cu"),
    (bt.BL_In23_Cu, "In23.Cu"), (bt.BL_In24_Cu, "In24.Cu"),
    (bt.BL_In25_Cu, "In25.Cu"), (bt.BL_In26_Cu, "In26.Cu"),
    (bt.BL_In27_Cu, "In27.Cu"), (bt.BL_In28_Cu, "In28.Cu"),
    (bt.BL_In29_Cu, "In29.Cu"), (bt.BL_In30_Cu, "In30.Cu"),
    (bt.BL_B_Cu, "B.Cu"),
]


def _get_active_copper_layers(board: Board) -> list[tuple[int, str, int]]:
    """Return (enum_val, dsn_name, index) for enabled copper layers."""
    enabled = set(board.get_enabled_layers())
    result = []
    idx = 0
    for enum_val, dsn_name in _COPPER_LAYERS_ORDERED:
        if enum_val in enabled:
            result.append((enum_val, dsn_name, idx))
            idx += 1
    return result


# ── Board outline ───────────────────────────────────────────────────


def _extract_rect_from_pcb(board: Board) -> list:
    """Fallback: parse the PCB file for gr_rect on Edge.Cuts.

    KiCAD's IPC API may not return gr_rect via get_shapes().
    We read the .kicad_pcb file and extract rectangle corners directly.
    Returns list of segment tuples compatible with _chain_segments().
    """
    import re

    try:
        content = board.get_as_string()
    except Exception:
        return []

    # Find gr_rect blocks on Edge.Cuts
    # Pattern: (gr_rect (start X Y) (end X Y) ... (layer "Edge.Cuts") ...)
    rect_pattern = re.compile(
        r'\(gr_rect\s+'
        r'\(start\s+([\d.]+)\s+([\d.]+)\)\s*'
        r'\(end\s+([\d.]+)\s+([\d.]+)\)',
        re.DOTALL,
    )
    for m in rect_pattern.finditer(content):
        # Check this rect is on Edge.Cuts (look ahead in the same block)
        block_start = m.start()
        # Find the matching closing paren (approximate: next 500 chars)
        block = content[block_start:block_start + 500]
        if '"Edge.Cuts"' not in block:
            continue

        x1 = int(float(m.group(1)) * 1_000_000)  # mm to nm
        y1 = int(float(m.group(2)) * 1_000_000)
        x2 = int(float(m.group(3)) * 1_000_000)
        y2 = int(float(m.group(4)) * 1_000_000)

        # Decompose rectangle into 4 line segments
        tl = (x1, y1)
        tr = (x2, y1)
        br = (x2, y2)
        bl = (x1, y2)
        return [
            (tl, tr),
            (tr, br),
            (br, bl),
            (bl, tl),
        ]

    return []


def _extract_outline(board: Board) -> list[tuple[str, str]]:
    """Extract board outline as list of (x_um, y_um) DSN coordinate pairs.

    Reads Edge.Cuts shapes and chains segments into a closed polygon.
    Returns DSN-coordinate strings (Y negated).
    """
    shapes = board.get_shapes()
    edge_cuts = bt.BL_Edge_Cuts

    # Collect line segments on Edge.Cuts
    segments = []
    for s in shapes:
        if s.layer != edge_cuts:
            continue
        # Shapes have start/end for lines, or may be arcs/circles
        if hasattr(s, "start") and hasattr(s, "end"):
            sx, sy = s.start.x, s.start.y
            ex, ey = s.end.x, s.end.y
            segments.append(((sx, sy), (ex, ey)))

    if not segments:
        # Fallback: parse the .kicad_pcb file for gr_rect on Edge.Cuts
        segments = _extract_rect_from_pcb(board)

    if not segments:
        raise ValueError(
            "No Edge.Cuts shapes found. Cannot determine board outline."
        )

    # Chain segments into an ordered polygon
    polygon = _chain_segments(segments)
    # Convert to DSN coordinates and close the polygon
    coords = [(_mapx(x), _mapy(y)) for x, y in polygon]
    if coords[0] != coords[-1]:
        coords.append(coords[0])
    return coords


def _chain_segments(
    segments: list[tuple[tuple[int, int], tuple[int, int]]],
    tolerance: int = 10_000,  # 10um tolerance for endpoint matching
) -> list[tuple[int, int]]:
    """Chain line segments into an ordered polygon."""
    if not segments:
        return []

    remaining = list(segments)
    chain = [remaining[0][0], remaining[0][1]]
    remaining.pop(0)

    def _close_enough(a, b):
        return abs(a[0] - b[0]) < tolerance and abs(a[1] - b[1]) < tolerance

    max_iter = len(remaining) * 2
    for _ in range(max_iter):
        if not remaining:
            break
        found = False
        for i, (s, e) in enumerate(remaining):
            if _close_enough(chain[-1], s):
                chain.append(e)
                remaining.pop(i)
                found = True
                break
            elif _close_enough(chain[-1], e):
                chain.append(s)
                remaining.pop(i)
                found = True
                break
        if not found:
            break

    return chain


# ── Padstack generation ─────────────────────────────────────────────

class _PadstackDef:
    """A unique padstack definition."""

    def __init__(self, name: str, shapes: list[str]):
        self.name = name
        self.shapes = shapes  # List of DSN shape strings per layer

    def format(self) -> str:
        lines = [f"    (padstack {_quote(self.name)}"]
        for shape in self.shapes:
            lines.append(f"      {shape}")
        lines.append("      (attach off)")
        lines.append("    )")
        return "\n".join(lines)


def _layer_bracket_code(
    pad_layers: set[int],
    copper_layers: list[tuple[int, str, int]],
) -> str:
    """Generate the bracket code like [T], [B], [A], [0-1] for a padstack name."""
    layer_indices = set()
    for enum_val, _, idx in copper_layers:
        if enum_val in pad_layers:
            layer_indices.add(idx)

    if not layer_indices:
        return "[T]"  # fallback

    all_indices = set(range(len(copper_layers)))
    if layer_indices == all_indices:
        return "[A]"

    min_idx, max_idx = min(layer_indices), max(layer_indices)
    # Check for front-only or back-only
    if layer_indices == {0}:
        return "[T]"
    if layer_indices == {len(copper_layers) - 1}:
        return "[B]"
    return f"[{min_idx}-{max_idx}]"


def _build_padstack_name(
    pad, padstack_proto, pad_layers: set[int],
    copper_layers: list[tuple[int, str, int]],
) -> str:
    """Build a KiCAD-style padstack name from pad properties."""
    bracket = _layer_bracket_code(pad_layers, copper_layers)

    # Get the first copper layer's shape info
    # kipy uses .copper_layers (PadStackLayer objects with shape/size)
    # not .layers (which is just a list of layer enum ints)
    cl = padstack_proto.copper_layers
    if cl:
        psl = cl[0]
        shape = psl.shape
        w = psl.size.x
        h = psl.size.y
    else:
        shape = bt.PSS_CIRCLE
        w = h = 1000_000  # 1mm fallback

    w_um = abs(_nm_to_um(w))
    h_um = abs(_nm_to_um(h))

    if shape == bt.PSS_CIRCLE:
        return f"Round{bracket}Pad_{_fmt(max(w_um, h_um))}_um"
    elif shape == bt.PSS_RECTANGLE:
        return f"Rect{bracket}Pad_{_fmt(w_um)}x{_fmt(h_um)}_um"
    elif shape == bt.PSS_OVAL:
        return f"Oval{bracket}Pad_{_fmt(w_um)}x{_fmt(h_um)}_um"
    elif shape == bt.PSS_ROUNDRECT:
        rr = psl.corner_rounding_ratio if psl.corner_rounding_ratio else 0.25
        radius = min(w_um, h_um) * rr
        return f"RoundRect{bracket}Pad_{_fmt(w_um)}x{_fmt(h_um)}_{_fmt(radius)}_um"
    elif shape == bt.PSS_TRAPEZOID:
        return f"Trapz{bracket}Pad_{_fmt(w_um)}x{_fmt(h_um)}_um"
    else:
        return f"Custom{bracket}Pad_{_fmt(w_um)}x{_fmt(h_um)}_um"


def _make_padstack_shapes(
    pad, padstack_proto, pad_layers: set[int],
    copper_layers: list[tuple[int, str, int]],
    board: Board,
) -> list[str]:
    """Generate DSN shape strings for each copper layer the pad exists on."""
    shapes = []

    # Use polygon representation for accuracy (handles RoundRect, Custom, etc.)
    # Fall back to simple geometry for circles/rects
    for enum_val, dsn_name, _ in copper_layers:
        if enum_val not in pad_layers:
            continue

        if not padstack_proto.copper_layers:
            continue

        # Find the matching padstack copper layer
        psl = None
        for cl in padstack_proto.copper_layers:
            if cl.layer == enum_val:
                psl = cl
                break
        if psl is None:
            # Use first layer definition (common for all-layer pads)
            psl = padstack_proto.copper_layers[0]

        shape_type = psl.shape
        w = psl.size.x
        h = psl.size.y
        w_um = abs(_nm_to_um(w))
        h_um = abs(_nm_to_um(h))
        ox = _nm_to_um(psl.offset.x) if psl.offset.x else 0
        oy = -_nm_to_um(psl.offset.y) if psl.offset.y else 0  # Y negated

        ln = _quote(dsn_name)

        if shape_type == bt.PSS_CIRCLE:
            d = max(w_um, h_um)
            if ox or oy:
                shapes.append(f"(shape (circle {ln} {_fmt(d)} {_fmt(ox)} {_fmt(oy)}))")
            else:
                shapes.append(f"(shape (circle {ln} {_fmt(d)}))")

        elif shape_type == bt.PSS_RECTANGLE:
            x1 = _fmt(-w_um / 2 + ox)
            y1 = _fmt(-h_um / 2 + oy)
            x2 = _fmt(w_um / 2 + ox)
            y2 = _fmt(h_um / 2 + oy)
            shapes.append(f"(shape (rect {ln} {x1} {y1} {x2} {y2}))")

        elif shape_type == bt.PSS_OVAL:
            # Oval as path (thick line segment)
            if w_um > h_um:
                # Horizontal oval
                aperture = h_um
                half_ext = (w_um - h_um) / 2
                shapes.append(
                    f"(shape (path {ln} {_fmt(aperture)} "
                    f"{_fmt(-half_ext + ox)} {_fmt(oy)} "
                    f"{_fmt(half_ext + ox)} {_fmt(oy)}))"
                )
            else:
                # Vertical oval
                aperture = w_um
                half_ext = (h_um - w_um) / 2
                shapes.append(
                    f"(shape (path {ln} {_fmt(aperture)} "
                    f"{_fmt(ox)} {_fmt(-half_ext + oy)} "
                    f"{_fmt(ox)} {_fmt(half_ext + oy)}))"
                )

        elif shape_type in (bt.PSS_ROUNDRECT, bt.PSS_CHAMFEREDRECT,
                            bt.PSS_TRAPEZOID, bt.PSS_CUSTOM):
            # Use polygon approximation via IPC for complex shapes
            try:
                poly = board.get_pad_shapes_as_polygons(pad, layer=enum_val)
                if poly is not None:
                    shapes.append(_polygon_to_dsn_shape(poly, pad, dsn_name))
                    continue
            except Exception:
                pass
            # Fallback: treat as rectangle
            x1 = _fmt(-w_um / 2 + ox)
            y1 = _fmt(-h_um / 2 + oy)
            x2 = _fmt(w_um / 2 + ox)
            y2 = _fmt(h_um / 2 + oy)
            shapes.append(f"(shape (rect {ln} {x1} {y1} {x2} {y2}))")

        else:
            # Unknown shape — rectangle fallback
            x1 = _fmt(-w_um / 2)
            y1 = _fmt(-h_um / 2)
            x2 = _fmt(w_um / 2)
            y2 = _fmt(h_um / 2)
            shapes.append(f"(shape (rect {ln} {x1} {y1} {x2} {y2}))")

    return shapes


def _polygon_to_dsn_shape(poly, pad, dsn_layer_name: str) -> str:
    """Convert a PolygonWithHoles to a DSN polygon shape string.

    Coordinates are converted to pad-relative (subtract pad position)
    and to DSN coordinate system (Y negated, nm -> um).
    """
    # Get pad position to make coordinates relative
    pad_x = pad.position.x
    pad_y = pad.position.y

    ln = _quote(dsn_layer_name)
    points = []
    for pt in poly.outline:
        rx = _nm_to_um(pt.x - pad_x)
        ry = -_nm_to_um(pt.y - pad_y)  # Y negated
        points.append(f"{_fmt(rx)} {_fmt(ry)}")

    # Close polygon
    if points and points[0] != points[-1]:
        points.append(points[0])

    pts_str = "  ".join(points)
    return f"(shape (polygon {ln} 0  {pts_str}))"


# ── Via padstack ────────────────────────────────────────────────────

def _via_padstack_name(diameter_nm: int, drill_nm: int,
                       copper_layers: list[tuple[int, str, int]]) -> str:
    """Generate via padstack name like Via[0-1]_600:300_um."""
    d_um = _fmt(_nm_to_um(diameter_nm))
    dr_um = _fmt(_nm_to_um(drill_nm))
    top_idx = 0
    bot_idx = len(copper_layers) - 1
    return f"Via[{top_idx}-{bot_idx}]_{d_um}:{dr_um}_um"


def _via_padstack_def(name: str, diameter_nm: int,
                      copper_layers: list[tuple[int, str, int]]) -> _PadstackDef:
    """Create a via padstack definition."""
    d_um = _fmt(_nm_to_um(diameter_nm))
    shapes = []
    for _, dsn_name, _ in copper_layers:
        shapes.append(f"(shape (circle {_quote(dsn_name)} {d_um}))")
    return _PadstackDef(name, shapes)


# ── Main export function ────────────────────────────────────────────

def export_dsn(
    board: Board,
    output_path: str | Path | None = None,
    nets_to_route: set[str] | None = None,
) -> str:
    """Export the current board state to Specctra DSN format.

    Args:
        board: Connected kipy Board instance.
        output_path: Path to write the DSN file. If None, returns string only.
        nets_to_route: If set, only include these nets for routing. Existing
            traces for other nets are preserved in the wiring section.

    Returns:
        The DSN file content as a string.
    """
    out = StringIO()
    copper_layers = _get_active_copper_layers(board)
    layer_enum_to_name = {e: n for e, n, _ in copper_layers}

    # ── Gather board data ──
    footprints = list(board.get_footprints())
    all_nets = list(board.get_nets())
    tracks = list(board.get_tracks())
    vias = list(board.get_vias())
    outline_coords = _extract_outline(board)

    # Get design rules from default net class
    net_names = [n.name for n in all_nets if n.name]
    try:
        nc_info = board.get_netclass_for_nets(net_names[:1]) if net_names else []
    except Exception:
        nc_info = []

    # Default design rules (KiCAD 10 defaults)
    default_clearance_um = 200  # 0.2mm
    default_track_width_um = 250  # 0.25mm
    default_via_diameter_um = 600  # 0.6mm
    default_via_drill_um = 300  # 0.3mm

    # Build net name -> net code mapping
    net_name_to_code = {}
    for n in all_nets:
        if n.name:
            net_name_to_code[n.name] = n.code if hasattr(n, "code") else 0

    # ── Collect padstack definitions ──
    padstacks: dict[str, _PadstackDef] = {}  # name -> def
    # pad_id -> padstack_name for pin references
    pad_to_padstack: dict[str, str] = {}

    # Footprint data: ref -> (image_id, [(pin_num, padstack_name, rel_x_um, rel_y_um)])
    fp_data: dict[str, tuple[str, list[tuple[str, str, str, str]]]] = {}

    for fp in footprints:
        ref = ""
        if hasattr(fp, "reference_field"):
            rf = fp.reference_field
            ref = rf.text.value if hasattr(rf, "text") else str(rf)
        if not ref:
            for t in getattr(fp, "texts", []):
                if hasattr(t, "type") and str(t.type) == "0":
                    ref = t.text.value if hasattr(t, "text") else ""
                    break
        if not ref:
            continue

        fp_pos_x = fp.position.x if hasattr(fp, "position") else 0
        fp_pos_y = fp.position.y if hasattr(fp, "position") else 0
        fp_angle = fp.orientation.degrees if hasattr(fp, "orientation") and fp.orientation else 0.0
        fp_side = "front"
        if hasattr(fp, "layer"):
            if fp.layer == bt.BL_B_Cu:
                fp_side = "back"

        # Get image ID from the footprint definition
        image_id = ""
        if hasattr(fp, "definition"):
            defn = fp.definition
            if hasattr(defn, "id"):
                lid = defn.id
                if hasattr(lid, "name"):
                    image_id = f"{lid.library}:{lid.name}"
                else:
                    image_id = str(lid)
        if not image_id:
            image_id = ref  # fallback

        # Collect pads for this footprint
        pins = []
        angle_rad = math.radians(fp_angle)
        cos_a = math.cos(angle_rad)
        sin_a = math.sin(angle_rad)

        for pad in fp.definition.pads:
            pad_num = pad.number if hasattr(pad, "number") else ""
            if not pad_num:
                continue

            # Determine which copper layers this pad is on
            pad_layers = set()
            padstack_proto = pad.padstack if hasattr(pad, "padstack") else None
            if padstack_proto:
                pad_type = padstack_proto.type
                if pad_type == bt.PT_PTH or pad_type == bt.PT_NPTH:
                    # Through-hole: on all copper layers
                    pad_layers = {e for e, _, _ in copper_layers}
                elif pad_type == bt.PT_SMD:
                    # SMD: determine from padstack copper layers or footprint side
                    if padstack_proto.copper_layers:
                        for cl in padstack_proto.copper_layers:
                            if cl.layer in layer_enum_to_name:
                                pad_layers.add(cl.layer)
                    if not pad_layers:
                        # Default to footprint side
                        if fp_side == "back":
                            pad_layers = {bt.BL_B_Cu}
                        else:
                            pad_layers = {bt.BL_F_Cu}
                else:
                    pad_layers = {bt.BL_F_Cu}
            else:
                pad_layers = {bt.BL_F_Cu}

            # Skip non-copper pads (NPTH with no copper)
            if padstack_proto and padstack_proto.type == bt.PT_NPTH:
                continue

            # Build padstack name and definition
            if padstack_proto:
                ps_name = _build_padstack_name(
                    pad, padstack_proto, pad_layers, copper_layers
                )
                if ps_name not in padstacks:
                    shapes = _make_padstack_shapes(
                        pad, padstack_proto, pad_layers, copper_layers, board
                    )
                    if shapes:
                        padstacks[ps_name] = _PadstackDef(ps_name, shapes)
            else:
                ps_name = "Round[A]Pad_1000_um"  # fallback
                if ps_name not in padstacks:
                    shapes = []
                    for _, dn, _ in copper_layers:
                        shapes.append(f"(shape (circle {_quote(dn)} 1000))")
                    padstacks[ps_name] = _PadstackDef(ps_name, shapes)

            pad_to_padstack[str(pad.id)] = ps_name

            # Compute pad position relative to footprint origin (un-rotated)
            dx = pad.position.x - fp_pos_x
            dy = pad.position.y - fp_pos_y
            # Un-rotate by footprint angle
            rel_x = dx * cos_a + dy * sin_a
            rel_y = -dx * sin_a + dy * cos_a
            # Convert to DSN um (Y negated)
            rel_x_um = _fmt(_nm_to_um(rel_x))
            rel_y_um = _fmt(-_nm_to_um(rel_y))

            pin_entry = (pad_num, ps_name, rel_x_um, rel_y_um)
            if pin_entry not in pins:  # Deduplicate (switches have 2 pads per pin)
                pins.append(pin_entry)

        # Store footprint data for placement and image sections
        value = ""
        if hasattr(fp, "value_field"):
            vf = fp.value_field
            value = vf.text.value if hasattr(vf, "text") else str(vf)
        if not value:
            for t in getattr(fp, "texts", []):
                if hasattr(t, "type") and str(t.type) == "1":
                    value = t.text.value if hasattr(t, "text") else ""
                    break

        fp_data[ref] = {
            "image_id": image_id,
            "x": _mapx(fp_pos_x),
            "y": _mapy(fp_pos_y),
            "side": fp_side,
            "angle": fp_angle,
            "value": value,
            "pins": pins,
        }

    # ── Build via padstack ──
    via_name = _via_padstack_name(
        int(default_via_diameter_um * NM_PER_UM),
        int(default_via_drill_um * NM_PER_UM),
        copper_layers,
    )
    if via_name not in padstacks:
        padstacks[via_name] = _via_padstack_def(
            via_name,
            int(default_via_diameter_um * NM_PER_UM),
            copper_layers,
        )

    # Collect unique via sizes from existing vias
    via_names = {via_name}
    for v in vias:
        d = v.diameter if hasattr(v, "diameter") else 0
        dr = v.drill_diameter if hasattr(v, "drill_diameter") else 0
        if d and dr:
            vn = _via_padstack_name(d, dr, copper_layers)
            if vn not in padstacks:
                padstacks[vn] = _via_padstack_def(vn, d, copper_layers)
            via_names.add(vn)

    # ── Build net-to-pins mapping ──
    net_pins: dict[str, list[str]] = {}  # net_name -> ["R1-1", "C1-2", ...]
    for ref, data in fp_data.items():
        for pad_num, _, _, _ in data["pins"]:
            # Find the net for this pad
            fp_obj = None
            for fp in footprints:
                fp_ref = ""
                if hasattr(fp, "reference_field"):
                    rf = fp.reference_field
                    fp_ref = rf.text.value if hasattr(rf, "text") else str(rf)
                if not fp_ref:
                    for t in getattr(fp, "texts", []):
                        if hasattr(t, "type") and str(t.type) == "0":
                            fp_ref = t.text.value if hasattr(t, "text") else ""
                            break
                if fp_ref == ref:
                    fp_obj = fp
                    break
            if fp_obj:
                for pad in fp_obj.definition.pads:
                    pn = pad.number if hasattr(pad, "number") else ""
                    if pn == pad_num:
                        net_name = pad.net.name if pad.net else ""
                        if net_name:
                            net_pins.setdefault(net_name, []).append(f"{ref}-{pad_num}")
                        break

    # ── Emit DSN ──
    try:
        doc_path = board.document.board_filename
    except Exception:
        doc_path = "board.dsn"
    out.write(f"(pcb {_quote(str(doc_path))}\n")

    # Parser
    out.write("  (parser\n")
    out.write('    (string_quote ")\n')
    out.write("    (space_in_quoted_tokens on)\n")
    out.write('    (host_cad "KiCad\'s Pcbnew")\n')
    out.write('    (host_version "10.0.0-autokicad")\n')
    out.write("  )\n")

    # Resolution and units
    out.write("  (resolution um 10)\n")
    out.write("  (unit um)\n")

    # Structure
    out.write("  (structure\n")
    for _, dsn_name, idx in copper_layers:
        out.write(f"    (layer {_quote(dsn_name)}\n")
        out.write("      (type signal)\n")
        out.write("      (property\n")
        out.write(f"        (index {idx})\n")
        out.write("      )\n")
        out.write("    )\n")

    # Boundary
    out.write("    (boundary\n")
    out.write("      (path pcb 0  ")
    out.write("  ".join(f"{x} {y}" for x, y in outline_coords))
    out.write(")\n")
    out.write("    )\n")

    # Via references
    for vn in sorted(via_names):
        out.write(f"    (via {_quote(vn)})\n")

    # Global rules
    out.write("    (rule\n")
    out.write(f"      (width {default_track_width_um})\n")
    out.write(f"      (clearance {default_clearance_um})\n")
    out.write(f"      (clearance {default_clearance_um} (type default_smd))\n")
    out.write(f"      (clearance {default_clearance_um // 4} (type smd_smd))\n")
    out.write("    )\n")
    out.write("  )\n")  # end structure

    # Placement
    out.write("  (placement\n")
    # Group by image_id
    image_groups: dict[str, list[str]] = {}
    for ref, data in fp_data.items():
        image_groups.setdefault(data["image_id"], []).append(ref)

    for image_id, refs in image_groups.items():
        out.write(f"    (component {_quote(image_id)}\n")
        for ref in refs:
            d = fp_data[ref]
            angle = d["angle"]
            # For back-side components, KiCAD exports 180 - angle
            if d["side"] == "back":
                angle = 180.0 - angle
            angle_str = _fmt(angle % 360)
            value_str = f' (PN {_quote(d["value"])})' if d["value"] else ""
            out.write(
                f"      (place {_quote(ref)} {d['x']} {d['y']} "
                f"{d['side']} {angle_str}{value_str})\n"
            )
        out.write("    )\n")
    out.write("  )\n")  # end placement

    # Library
    out.write("  (library\n")

    # Images (footprint definitions)
    emitted_images = set()
    for image_id, refs in image_groups.items():
        if image_id in emitted_images:
            continue
        emitted_images.add(image_id)

        # Use first ref's pin data for the image definition
        ref = refs[0]
        data = fp_data[ref]

        out.write(f"    (image {_quote(image_id)}\n")
        for pin_num, ps_name, rx, ry in data["pins"]:
            out.write(f"      (pin {_quote(ps_name)} {_quote(pin_num)} {rx} {ry})\n")
        out.write("    )\n")

    # Padstacks
    for ps_def in padstacks.values():
        out.write(ps_def.format() + "\n")

    out.write("  )\n")  # end library

    # Network
    out.write("  (network\n")
    for net_name, pins in sorted(net_pins.items()):
        if not pins:
            continue
        if nets_to_route and net_name not in nets_to_route:
            continue
        pin_str = " ".join(_quote(p) for p in sorted(set(pins)))
        out.write(f"    (net {_quote(net_name)}\n")
        out.write(f"      (pins {pin_str})\n")
        out.write("    )\n")

    # Net class
    routable_nets = []
    for net_name in sorted(net_pins.keys()):
        if nets_to_route and net_name not in nets_to_route:
            continue
        if net_pins[net_name]:
            routable_nets.append(net_name)

    if routable_nets:
        net_list_str = " ".join(_quote(n) for n in routable_nets)
        out.write(f"    (class kicad_default {net_list_str}\n")
        out.write(f"      (circuit\n")
        out.write(f"        (use_via {_quote(via_name)})\n")
        out.write(f"      )\n")
        out.write(f"      (rule\n")
        out.write(f"        (width {default_track_width_um})\n")
        out.write(f"        (clearance {default_clearance_um})\n")
        out.write(f"      )\n")
        out.write(f"    )\n")
    out.write("  )\n")  # end network

    # Wiring (existing traces — preserved as type fix for partial re-route)
    out.write("  (wiring\n")
    if nets_to_route:
        # Only emit wiring for nets NOT being re-routed (preserve them)
        route_tracks = [t for t in tracks if t.net and t.net.name not in nets_to_route]
        route_vias = [v for v in vias if v.net and v.net.name not in nets_to_route]
    else:
        # Full route — no existing wiring to preserve
        route_tracks = []
        route_vias = []

    for t in route_tracks:
        layer_name = layer_enum_to_name.get(t.layer, "F.Cu")
        w = _fmt(_nm_to_um(t.width))
        sx, sy = _mapx(t.start.x), _mapy(t.start.y)
        ex, ey = _mapx(t.end.x), _mapy(t.end.y)
        net_name = t.net.name if t.net else ""
        out.write(
            f"    (wire (path {_quote(layer_name)} {w}  {sx} {sy}  {ex} {ey})"
            f"(net {_quote(net_name)})(type fix))\n"
        )

    for v in route_vias:
        vd = v.diameter if hasattr(v, "diameter") else 0
        vdr = v.drill_diameter if hasattr(v, "drill_diameter") else 0
        vn = _via_padstack_name(vd, vdr, copper_layers) if vd and vdr else via_name
        x, y = _mapx(v.position.x), _mapy(v.position.y)
        net_name = v.net.name if v.net else ""
        out.write(
            f"    (via {_quote(vn)}  {x} {y} "
            f"(net {_quote(net_name)})(type fix))\n"
        )

    out.write("  )\n")  # end wiring

    out.write(")\n")  # end pcb

    result = out.getvalue()

    if output_path:
        Path(output_path).write_text(result)
        logger.info(f"DSN exported to {output_path}")

    return result

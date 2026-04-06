"""Import Specctra Session (.ses) routed traces into KiCAD via IPC API.

Parses the SES file produced by Freerouting, extracts wire segments and
vias, and applies them to the live board using kipy create_track/create_via
within a single undo-able commit.

Eliminates the pcbnew.ImportSpecctraSES() dependency.

Coordinate convention:
  SES = micrometers, Y increases upward
  KiCAD = nanometers, Y increases downward (Y negated back)
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from kipy.board import Board
from kipy.board_types import Track, Via, Net
from kipy.geometry import Vector2

logger = logging.getLogger(__name__)

NM_PER_UM = 1000


def _um_to_nm(um: float) -> int:
    return int(um * NM_PER_UM)


# ── S-expression parser ─────────────────────────────────────────────

def _tokenize(text: str) -> list[str]:
    """Tokenize an S-expression string, handling quoted strings."""
    tokens = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c in " \t\n\r":
            i += 1
        elif c == "(":
            tokens.append("(")
            i += 1
        elif c == ")":
            tokens.append(")")
            i += 1
        elif c == '"':
            # Quoted string
            j = i + 1
            while j < n and text[j] != '"':
                j += 1
            tokens.append(text[i + 1 : j])
            i = j + 1
        else:
            # Unquoted token
            j = i
            while j < n and text[j] not in " \t\n\r()\"":
                j += 1
            tokens.append(text[i:j])
            i = j
    return tokens


def _parse_sexpr(tokens: list[str], pos: int = 0) -> tuple:
    """Parse tokens into nested tuples. Returns (result, next_pos)."""
    if tokens[pos] == "(":
        items = []
        pos += 1
        while pos < len(tokens) and tokens[pos] != ")":
            item, pos = _parse_sexpr(tokens, pos)
            items.append(item)
        return tuple(items), pos + 1  # skip ")"
    else:
        return tokens[pos], pos + 1


def parse_ses(text: str) -> tuple:
    """Parse a .ses file into a nested tuple structure."""
    tokens = _tokenize(text)
    result, _ = _parse_sexpr(tokens, 0)
    return result


# ── SES data extraction ─────────────────────────────────────────────

@dataclass
class SesWire:
    """A routed wire segment from the SES file."""
    layer: str
    width_um: float
    points: list[tuple[float, float]]  # [(x_um, y_um), ...] in SES coords
    net: str = ""


@dataclass
class SesVia:
    """A via placement from the SES file."""
    padstack: str
    x_um: float
    y_um: float  # SES coordinates
    net: str = ""


@dataclass
class SesResult:
    """Parsed SES routing result."""
    wires: list[SesWire] = field(default_factory=list)
    vias: list[SesVia] = field(default_factory=list)
    resolution_unit: str = "um"
    resolution_value: int = 10


def _find_node(tree: tuple, name: str) -> tuple | None:
    """Find a child node by name in an S-expression tree."""
    if not isinstance(tree, tuple):
        return None
    for item in tree:
        if isinstance(item, tuple) and len(item) > 0 and item[0] == name:
            return item
    return None


def _find_all_nodes(tree: tuple, name: str) -> list[tuple]:
    """Find all child nodes by name."""
    result = []
    if not isinstance(tree, tuple):
        return result
    for item in tree:
        if isinstance(item, tuple) and len(item) > 0 and item[0] == name:
            result.append(item)
    return result


def extract_ses_routes(tree: tuple) -> SesResult:
    """Extract wires and vias from a parsed SES tree.

    SES structure:
      (session <name>
        (routes
          (resolution um 10)
          (parser ...)
          (library_out ...)
          (network_out
            (net <name>
              (wire
                (path <layer> <width> <x1> <y1> <x2> <y2> ...)
                ...
              )
              (via <padstack> <x> <y> ...)
              ...
            )
            ...
          )
        )
      )
    """
    result = SesResult()

    # Find routes section
    routes = _find_node(tree, "routes")
    if not routes:
        logger.warning("No (routes) section found in SES file")
        return result

    # Resolution
    resolution = _find_node(routes, "resolution")
    if resolution and len(resolution) >= 3:
        result.resolution_unit = str(resolution[1])
        try:
            result.resolution_value = int(resolution[2])
        except (ValueError, IndexError):
            pass

    # Network output
    network_out = _find_node(routes, "network_out")
    if not network_out:
        logger.warning("No (network_out) section found in SES routes")
        return result

    # Process each net
    for net_node in _find_all_nodes(network_out, "net"):
        net_name = str(net_node[1]) if len(net_node) > 1 else ""

        # Process wires
        for wire_node in _find_all_nodes(net_node, "wire"):
            # Look for path or polyline_path
            path_node = _find_node(wire_node, "path")
            if path_node is None:
                path_node = _find_node(wire_node, "polyline_path")
            if path_node is None:
                continue

            if len(path_node) < 4:
                continue

            layer = str(path_node[1])
            try:
                width = float(path_node[2])
            except (ValueError, IndexError):
                continue

            # Parse coordinate pairs
            points = []
            coords = path_node[3:]
            for i in range(0, len(coords) - 1, 2):
                try:
                    x = float(coords[i])
                    y = float(coords[i + 1])
                    points.append((x, y))
                except (ValueError, IndexError):
                    break

            if len(points) >= 2:
                result.wires.append(SesWire(
                    layer=layer, width_um=width, points=points, net=net_name
                ))

        # Process vias
        for via_node in _find_all_nodes(net_node, "via"):
            if len(via_node) < 4:
                continue
            padstack = str(via_node[1])
            try:
                x = float(via_node[2])
                y = float(via_node[3])
            except (ValueError, IndexError):
                continue
            result.vias.append(SesVia(
                padstack=padstack, x_um=x, y_um=y, net=net_name
            ))

    return result


# ── Layer name mapping ──────────────────────────────────────────────

def _dsn_layer_to_kicad(dsn_name: str, board: Board) -> int:
    """Convert a DSN layer name to a KiCAD BoardLayer enum value."""
    from kipy.proto.board.board_types_pb2 import BoardLayer

    # Build mapping from friendly names
    mapping = {}
    for v in BoardLayer.DESCRIPTOR.values:
        if v.name.startswith("BL_"):
            friendly = v.name[3:].replace("_", ".")
            mapping[friendly] = v.number

    if dsn_name in mapping:
        return mapping[dsn_name]
    # Try case-insensitive
    for key, val in mapping.items():
        if key.lower() == dsn_name.lower():
            return val

    raise ValueError(f"Unknown DSN layer name: {dsn_name}")


# ── Via size extraction ─────────────────────────────────────────────

_VIA_RE = re.compile(r"Via\[[\d]+-[\d]+\]_(\d+\.?\d*):(\d+\.?\d*)_um")


def _parse_via_padstack(padstack_name: str) -> tuple[float, float]:
    """Extract (diameter_um, drill_um) from a via padstack name.

    Returns defaults if the name doesn't match the expected pattern.
    """
    m = _VIA_RE.search(padstack_name)
    if m:
        return float(m.group(1)), float(m.group(2))
    return 600.0, 300.0  # defaults


# ── Main import function ────────────────────────────────────────────

def import_ses(
    board: Board,
    ses_path: str | Path,
) -> dict:
    """Import routed traces from a Specctra Session file into the board.

    Creates tracks and vias via kipy IPC within a single commit
    (undo-able with Ctrl+Z in KiCAD).

    Args:
        board: Connected kipy Board instance.
        ses_path: Path to the .ses file from Freerouting.

    Returns:
        Summary dict with track_count, via_count, net_count.
    """
    ses_text = Path(ses_path).read_text()
    tree = parse_ses(ses_text)
    routes = extract_ses_routes(tree)

    if not routes.wires and not routes.vias:
        return {"track_count": 0, "via_count": 0, "net_count": 0, "status": "empty"}

    # Build net name -> Net object mapping
    all_nets = list(board.get_nets())
    net_map = {n.name: n for n in all_nets if n.name}

    # Collect items to create
    track_items = []
    via_items = []
    nets_routed = set()

    for wire in routes.wires:
        net_obj = net_map.get(wire.net)
        if not net_obj:
            logger.warning(f"Net '{wire.net}' not found on board, skipping wire")
            continue

        try:
            layer_id = _dsn_layer_to_kicad(wire.layer, board)
        except ValueError:
            logger.warning(f"Unknown layer '{wire.layer}', skipping wire")
            continue

        res = routes.resolution_value  # typically 10 → coords in 0.1um
        width_nm = _um_to_nm(wire.width_um / res)
        nets_routed.add(wire.net)

        # Create track segments between consecutive points
        for i in range(len(wire.points) - 1):
            x1, y1 = wire.points[i]
            x2, y2 = wire.points[i + 1]

            track = Track()
            # SES coords are in (1/res) um; convert to mm: x / res / 1000
            # SES Y is inverted relative to KiCAD
            track.start = Vector2.from_xy_mm(x1 / res / 1000, -y1 / res / 1000)
            track.end = Vector2.from_xy_mm(x2 / res / 1000, -y2 / res / 1000)
            track.width = width_nm
            track.layer = layer_id
            track.net = net_obj
            track_items.append(track)

    for via in routes.vias:
        net_obj = net_map.get(via.net)
        if not net_obj:
            logger.warning(f"Net '{via.net}' not found on board, skipping via")
            continue

        diameter_um, drill_um = _parse_via_padstack(via.padstack)
        nets_routed.add(via.net)
        res = routes.resolution_value

        v = Via()
        # SES coords are in (1/res) um; convert to mm
        v.position = Vector2.from_xy_mm(via.x_um / res / 1000, -via.y_um / res / 1000)
        v.net = net_obj
        v.diameter = _um_to_nm(diameter_um / res)
        v.drill_diameter = _um_to_nm(drill_um / res)
        via_items.append(v)

    # Apply to board in a single commit
    if track_items or via_items:
        commit = board.begin_commit()
        if track_items:
            board.create_items(track_items)
        if via_items:
            board.create_items(via_items)
        board.push_commit(
            commit,
            f"Import SES: {len(track_items)} tracks, {len(via_items)} vias, "
            f"{len(nets_routed)} nets"
        )

    summary = {
        "track_count": len(track_items),
        "via_count": len(via_items),
        "net_count": len(nets_routed),
        "nets_routed": sorted(nets_routed),
        "status": "ok",
    }
    logger.info(
        f"SES import: {summary['track_count']} tracks, "
        f"{summary['via_count']} vias, {summary['net_count']} nets"
    )
    return summary

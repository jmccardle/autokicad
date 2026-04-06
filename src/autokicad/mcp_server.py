"""MCP server for KiCAD co-piloting.

Exposes tools over stdio for PCB manipulation (live via IPC API)
and schematic editing (file-based via kicad-sch-api).
"""

import fnmatch
import glob
import json
import logging
import math
import subprocess
import tempfile
from pathlib import Path

from mcp.server.fastmcp import FastMCP, Image

from . import pcb_client, sch_client, kicad_cli
from .manual import lookup as manual_lookup

logger = logging.getLogger(__name__)


def _patch_symbol_cache_for_kicad10():
    """Patch kicad-sch-api symbol cache to handle KiCAD 10's kicad_symdir format.

    KiCAD 10 stores symbols as individual .kicad_sym files inside
    LibraryName.kicad_symdir/ directories, but kicad-sch-api indexes by
    filename stem (e.g., "DW01A") instead of the parent directory name
    (e.g., "Battery_Management").  This patch intercepts symbol lookups so
    that standard lib_ids like "Battery_Management:DW01A" resolve correctly.

    Also patches symbol inheritance resolution: when a symbol "extends"
    another (e.g., Pico_W extends Pico), the parent is in a sibling file
    inside the same kicad_symdir, not inside the child's file.
    """
    from kicad_sch_api.library.cache import get_symbol_cache

    # Locate the KiCAD 10 AppImage symbol directory
    candidates = glob.glob("/tmp/.mount_kicad*/share/kicad/symbols")
    if not candidates:
        logger.debug("No KiCAD 10 AppImage symbol directory found; skipping patch")
        return

    sym_dir = Path(candidates[0])

    # Build index: library_name -> kicad_symdir Path
    symdir_index: dict[str, Path] = {}
    for d in sym_dir.iterdir():
        if d.is_dir() and d.suffix == ".kicad_symdir":
            symdir_index[d.stem] = d

    if not symdir_index:
        return

    logger.info(
        "Patched symbol cache for KiCAD 10 kicad_symdir format "
        f"({len(symdir_index)} libraries in {sym_dir})"
    )

    cache = get_symbol_cache()
    original_load = cache._load_symbol
    original_resolve_extends = cache._resolve_extends_relationship

    def _patched_resolve_extends(child_symbol_data, parent_name, library_path, library_name):
        """Resolve extends by looking in sibling files within kicad_symdir."""
        # Try original first (works when parent is in same file — old format)
        result = original_resolve_extends(
            child_symbol_data, parent_name, library_path, library_name
        )
        if result is not None:
            return result

        # Look for parent in the same kicad_symdir directory
        parent_dir = library_path.parent
        if parent_dir.suffix == ".kicad_symdir":
            parent_file = parent_dir / f"{parent_name}.kicad_sym"
            if parent_file.exists():
                return original_resolve_extends(
                    child_symbol_data, parent_name, parent_file, library_name
                )
        return None

    def _patched_load_symbol(lib_id: str):
        result = original_load(lib_id)
        if result is not None:
            return result

        # Fallback: resolve via kicad_symdir directory structure
        if ":" not in lib_id:
            return None
        library_name, symbol_name = lib_id.split(":", 1)
        symdir = symdir_index.get(library_name)
        if symdir is None:
            return None
        sym_file = symdir / f"{symbol_name}.kicad_sym"
        if not sym_file.exists():
            return None
        return cache._load_symbol_from_library(sym_file, lib_id)

    cache._load_symbol = _patched_load_symbol
    cache._resolve_extends_relationship = _patched_resolve_extends


_patch_symbol_cache_for_kicad10()


# ── Text justify patch ──
# kicad-sch-api's Text dataclass lacks justify fields, but the KiCAD
# S-expression format supports (justify left top) inside (effects ...).
# We store overrides keyed by text UUID and inject them during serialization.

_text_justify: dict[str, dict[str, str]] = {}   # uuid → {justify_h, justify_v}


def _patch_text_serializer():
    """Patch kicad-sch-api's text serializer to emit justify directives."""
    import sexpdata
    from kicad_sch_api.parsers.elements.text_parser import TextParser

    original = TextParser._text_to_sexp

    def _patched_text_to_sexp(self, text_data):
        sexp = original(self, text_data)
        override = _text_justify.get(text_data.get("uuid", ""))
        if override:
            justify = [sexpdata.Symbol("justify")]
            if override.get("justify_h"):
                justify.append(sexpdata.Symbol(override["justify_h"]))
            if override.get("justify_v"):
                justify.append(sexpdata.Symbol(override["justify_v"]))
            # Append to the (effects ...) list
            for item in sexp:
                if (isinstance(item, list) and item
                        and item[0] == sexpdata.Symbol("effects")):
                    item.append(justify)
                    break
        return sexp

    TextParser._text_to_sexp = _patched_text_to_sexp


_patch_text_serializer()

mcp = FastMCP(
    "KiCAD Copilot",
    instructions=(
        "You are a KiCAD co-pilot. Use these tools to inspect and modify "
        "PCB layouts and schematics.\n\n"
        "PCB tools talk to a running KiCAD 10 instance in real-time via the "
        "IPC API — changes appear immediately in the GUI.\n\n"
        "Schematic tools are file-based — after mutations, call save_schematic() "
        "and remind the user to reload in eeschema.\n\n"
        "Call manual() to look up KiCAD conventions, layer names, and API details."
    ),
)


# ── Helpers ──

def _find_kicad_lib_base() -> Path | None:
    """Find KiCAD 10 AppImage library base directory."""
    candidates = glob.glob("/tmp/.mount_kicad*/share/kicad")
    return Path(candidates[0]) if candidates else None


def _find_footprint_base() -> Path:
    """Find KiCAD footprint library directory, or raise."""
    base = _find_kicad_lib_base()
    if base is None:
        raise RuntimeError(
            "KiCAD 10 AppImage not mounted — no /tmp/.mount_kicad* found."
        )
    fp_dir = base / "footprints"
    if not fp_dir.is_dir():
        raise RuntimeError(f"Footprint directory not found: {fp_dir}")
    return fp_dir


def _find_symbol_base() -> Path:
    """Find KiCAD symbol library directory, or raise."""
    base = _find_kicad_lib_base()
    if base is None:
        raise RuntimeError(
            "KiCAD 10 AppImage not mounted — no /tmp/.mount_kicad* found."
        )
    sym_dir = base / "symbols"
    if not sym_dir.is_dir():
        raise RuntimeError(f"Symbol directory not found: {sym_dir}")
    return sym_dir


def _nm_to_mm(nm: int | float) -> float:
    return nm / 1_000_000


def _mm_to_nm(mm: float) -> int:
    return int(mm * 1_000_000)


def _field_text(field) -> str:
    """Extract plain text from a kipy BoardText field."""
    if field is None:
        return ""
    t = getattr(field, "text", field)
    # BoardText.text may be a proto wrapper with a .value attribute
    if hasattr(t, "value"):
        return str(t.value)
    s = str(t)
    if "value=" in s:
        return s.split("value=")[1].split(",")[0].split(")")[0]
    return s


def _layer_name(board, layer_id) -> str:
    try:
        return board.get_layer_name(layer_id)
    except Exception:
        return str(layer_id)


def _layer_id(name: str) -> int:
    """Convert a layer name like 'F.Cu' to its BoardLayer enum value."""
    from kipy.proto.board.board_types_pb2 import BoardLayer
    # Build name -> enum mapping from protobuf descriptor
    mapping = {}
    for v in BoardLayer.DESCRIPTOR.values:
        if v.name.startswith("BL_"):
            friendly = v.name[3:].replace("_", ".")
            mapping[friendly] = v.number
    if name in mapping:
        return mapping[name]
    # Try case-insensitive
    for key, val in mapping.items():
        if key.lower() == name.lower():
            return val
    raise ValueError(
        f"Unknown layer '{name}'. Use manual('pcb_layers') for valid names."
    )


# ── Reference ──

@mcp.tool()
def manual(topic: str | None = None) -> str:
    """Look up KiCAD API reference and conventions.

    Call with no arguments to see available topics.

    Args:
        topic: Reference topic (e.g., "pcb_layers", "footprints", "wiring").
    """
    return manual_lookup(topic)


# ── PCB Inspection ──

@mcp.tool()
def get_board_state(detail: str = "brief") -> dict:
    """Get an overview of the current PCB in the running KiCAD editor.

    Args:
        detail: "brief" — summary counts and footprint list.
                "full" — includes all tracks, vias, zones with coordinates.
    """
    board = pcb_client.get_board()

    footprints = board.get_footprints()
    nets = board.get_nets()
    tracks = board.get_tracks()
    vias = board.get_vias()
    zones = board.get_zones()
    enabled = board.get_enabled_layers()
    copper = [l for l in enabled if _layer_name(board, l).endswith(".Cu")]

    result = {
        "footprint_count": len(footprints),
        "net_count": len(nets),
        "track_count": len(tracks),
        "via_count": len(vias),
        "zone_count": len(zones),
        "copper_layers": [_layer_name(board, l) for l in copper],
        "footprints": [
            {
                "reference": _field_text(fp.reference_field),
                "value": _field_text(fp.value_field),
                "layer": _layer_name(board, fp.layer),
                "position_mm": [
                    round(_nm_to_mm(fp.position.x), 3),
                    round(_nm_to_mm(fp.position.y), 3),
                ],
                "orientation_deg": round(fp.orientation.degrees, 1)
                    if fp.orientation else 0.0,
            }
            for fp in footprints
        ],
        "nets": [n.name for n in nets if n.name],
    }

    if detail == "full":
        result["tracks"] = [
            {
                "start_mm": [round(_nm_to_mm(t.start.x), 3), round(_nm_to_mm(t.start.y), 3)],
                "end_mm": [round(_nm_to_mm(t.end.x), 3), round(_nm_to_mm(t.end.y), 3)],
                "width_mm": round(_nm_to_mm(t.width), 3),
                "layer": _layer_name(board, t.layer),
                "net": t.net.name if t.net else "",
            }
            for t in tracks
        ]
        result["vias"] = [
            {
                "position_mm": [round(_nm_to_mm(v.position.x), 3), round(_nm_to_mm(v.position.y), 3)],
                "net": v.net.name if v.net else "",
            }
            for v in vias
        ]
        result["zones"] = [
            {
                "net": z.net.name if z.net else "",
                "layers": [_layer_name(board, l) for l in z.layers] if hasattr(z, "layers") else [],
            }
            for z in zones
        ]

    return result


@mcp.tool()
def get_footprints() -> list[dict]:
    """List all footprints on the current PCB with their properties."""
    board = pcb_client.get_board()
    return [
        {
            "reference": _field_text(fp.reference_field),
            "value": _field_text(fp.value_field),
            "layer": _layer_name(board, fp.layer),
            "position_mm": [
                round(_nm_to_mm(fp.position.x), 3),
                round(_nm_to_mm(fp.position.y), 3),
            ],
            "orientation_deg": round(fp.orientation.degrees, 1)
                if fp.orientation else 0.0,
            "locked": fp.locked,
        }
        for fp in board.get_footprints()
    ]


@mcp.tool()
def get_nets() -> list[dict]:
    """List all nets on the current PCB."""
    board = pcb_client.get_board()
    return [
        {"name": n.name}
        for n in board.get_nets()
        if n.name
    ]


@mcp.tool()
def get_tracks() -> list[dict]:
    """List all tracks on the current PCB."""
    board = pcb_client.get_board()
    return [
        {
            "start_mm": [round(_nm_to_mm(t.start.x), 3), round(_nm_to_mm(t.start.y), 3)],
            "end_mm": [round(_nm_to_mm(t.end.x), 3), round(_nm_to_mm(t.end.y), 3)],
            "width_mm": round(_nm_to_mm(t.width), 3),
            "layer": _layer_name(board, t.layer),
            "net": t.net.name if t.net else "",
        }
        for t in board.get_tracks()
    ]


@mcp.tool()
def get_selection() -> list[dict]:
    """Get the currently selected items in the PCB editor.

    Useful to inspect what the user has clicked on.
    """
    board = pcb_client.get_board()
    items = board.get_selection()
    result = []
    for item in items:
        info = {"type": type(item).__name__, "id": str(item.id)}
        if hasattr(item, "reference_field"):
            info["reference"] = _field_text(item.reference_field)
        if hasattr(item, "net") and item.net:
            info["net"] = item.net.name
        if hasattr(item, "position"):
            info["position_mm"] = [
                round(_nm_to_mm(item.position.x), 3),
                round(_nm_to_mm(item.position.y), 3),
            ]
        result.append(info)
    return result


@mcp.tool()
def render_pcb(
    layers: str = "F.Cu,F.SilkS,Edge.Cuts",
    output_path: str | None = None,
) -> list:
    """Render the live PCB state as a plotter-style image.

    Captures the current board directly from the running KiCAD editor
    (does NOT read from disk — no save required). Returns a PNG image.

    Common layer combinations:
      "F.Cu,F.SilkS,Edge.Cuts"     — front copper with silkscreen (default)
      "B.Cu,B.SilkS,Edge.Cuts"     — back copper with silkscreen
      "F.Cu,B.Cu,Edge.Cuts"        — both copper layers
      "F.Cu,Edge.Cuts"             — front copper only (clean routing view)
      "F.Cu,B.Cu,F.SilkS,Edge.Cuts" — full view

    Args:
        layers: Comma-separated layer names to include.
        output_path: Optional path to save the PNG. If omitted, uses a temp file.
    """
    board = pcb_client.get_board()

    # Dump live board state to temp file
    board_str = board.get_as_string()
    tmp_pcb = tempfile.mktemp(suffix=".kicad_pcb")
    Path(tmp_pcb).write_text(board_str)

    # Export SVG via kicad-cli
    tmp_svg = tempfile.mktemp(suffix=".svg")
    try:
        subprocess.run(
            [
                kicad_cli.KICAD_CLI, "pcb", "export", "svg",
                "-l", layers,
                "--page-size-mode", "2",
                "--exclude-drawing-sheet",
                "-o", tmp_svg,
                tmp_pcb,
            ],
            capture_output=True, text=True, check=True, timeout=30,
        )
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"SVG export failed: {e.stderr}") from None
    finally:
        Path(tmp_pcb).unlink(missing_ok=True)

    # Rasterize SVG to PNG at high resolution
    if output_path is None:
        output_path = tempfile.mktemp(suffix=".png")
    try:
        subprocess.run(
            [
                "convert", "-density", "600",
                tmp_svg, "-resize", "3200x",
                output_path,
            ],
            capture_output=True, text=True, check=True, timeout=30,
        )
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"PNG conversion failed: {e.stderr}") from None
    finally:
        Path(tmp_svg).unlink(missing_ok=True)

    # Return image
    raw = Path(output_path).read_bytes()
    return [Image(data=raw, format="png")]


# ── PCB Mutation ──

@mcp.tool()
def move_footprint(reference: str, x_mm: float, y_mm: float, orientation_deg: float | None = None) -> dict:
    """Move a footprint to a new position.

    Args:
        reference: Component reference designator (e.g., "U1", "R3").
        x_mm: New X position in mm.
        y_mm: New Y position in mm.
        orientation_deg: Optional new rotation in degrees.
    """
    board = pcb_client.get_board()
    footprints = board.get_footprints()

    target = None
    for fp in footprints:
        if _field_text(fp.reference_field) == reference:
            target = fp
            break

    if target is None:
        available = [_field_text(fp.reference_field) for fp in footprints]
        raise ValueError(
            f"Footprint '{reference}' not found. "
            f"Available: {sorted(set(available))}"
        )

    from kipy.geometry import Vector2, Angle
    target.position = Vector2.from_xy_mm(x_mm, y_mm)
    if orientation_deg is not None:
        target.orientation = Angle.from_degrees(orientation_deg)

    commit = board.begin_commit()
    board.update_items(target)
    board.push_commit(commit, f"Move {reference} to ({x_mm}, {y_mm})")

    return {
        "reference": reference,
        "new_position_mm": [x_mm, y_mm],
        "orientation_deg": orientation_deg or (
            round(target.orientation.degrees, 1) if target.orientation else 0.0
        ),
    }


@mcp.tool()
def batch_move_footprints(moves: str) -> list[dict]:
    """Move multiple footprints in one call.

    Much faster than calling move_footprint repeatedly — all moves are
    applied in a single commit.

    Args:
        moves: JSON array of moves. Each element is an object with:
               reference (str), x_mm (float), y_mm (float),
               orientation_deg (float, optional).
               Example: [{"reference": "R1", "x_mm": 100, "y_mm": 50},
                         {"reference": "C1", "x_mm": 105, "y_mm": 50, "orientation_deg": 90}]
    """
    board = pcb_client.get_board()
    from kipy.geometry import Vector2, Angle

    move_list = json.loads(moves) if isinstance(moves, str) else moves

    # Build reference lookup
    footprints = board.get_footprints()
    fp_map = {}
    for fp in footprints:
        ref = _field_text(fp.reference_field)
        fp_map[ref] = fp

    results = []
    targets = []
    missing = []

    for m in move_list:
        ref = m["reference"]
        fp = fp_map.get(ref)
        if fp is None:
            missing.append(ref)
            continue

        fp.position = Vector2.from_xy_mm(m["x_mm"], m["y_mm"])
        if "orientation_deg" in m and m["orientation_deg"] is not None:
            fp.orientation = Angle.from_degrees(m["orientation_deg"])

        targets.append(fp)
        results.append({
            "reference": ref,
            "position_mm": [m["x_mm"], m["y_mm"]],
            "orientation_deg": m.get("orientation_deg"),
        })

    if missing:
        raise ValueError(
            f"Footprints not found: {missing}. "
            f"Available: {sorted(fp_map.keys())}"
        )

    try:
        commit = board.begin_commit()
    except Exception:
        # Stale commit from a previous failed call — reconnect and retry
        pcb_client.reset()
        board = pcb_client.get_board()
        # Re-lookup footprints on the fresh board
        footprints = board.get_footprints()
        fp_map2 = {_field_text(fp.reference_field): fp for fp in footprints}
        targets = []
        for m in move_list:
            ref = m["reference"]
            fp = fp_map2.get(ref)
            if fp is None:
                continue
            fp.position = Vector2.from_xy_mm(m["x_mm"], m["y_mm"])
            if "orientation_deg" in m and m["orientation_deg"] is not None:
                fp.orientation = Angle.from_degrees(m["orientation_deg"])
            targets.append(fp)
        commit = board.begin_commit()

    for t in targets:
        board.update_items(t)
    board.push_commit(commit, f"Batch move {len(targets)} footprints")

    return results


@mcp.tool()
def flip_footprint(reference: str) -> dict:
    """Flip a footprint to the other side of the board (F.Cu ↔ B.Cu).

    Args:
        reference: Component reference designator (e.g., "U1", "J1").
    """
    board = pcb_client.get_board()
    footprints = board.get_footprints()

    target = None
    for fp in footprints:
        if _field_text(fp.reference_field) == reference:
            target = fp
            break

    if target is None:
        available = [_field_text(fp.reference_field) for fp in footprints]
        raise ValueError(
            f"Footprint '{reference}' not found. "
            f"Available: {sorted(set(available))}"
        )

    old_layer = _layer_name(board, target.layer)
    fcu = _layer_id("F.Cu")
    bcu = _layer_id("B.Cu")

    if target.layer == fcu:
        target.layer = bcu
    elif target.layer == bcu:
        target.layer = fcu
    else:
        raise ValueError(
            f"Footprint '{reference}' is on {old_layer}, "
            "not F.Cu or B.Cu — cannot flip."
        )

    target.is_flipped = not getattr(target, "is_flipped", False)

    commit = board.begin_commit()
    board.update_items(target)
    board.push_commit(commit, f"Flip {reference} to {'B.Cu' if old_layer == 'F.Cu' else 'F.Cu'}")

    new_layer = _layer_name(board, target.layer)
    return {"reference": reference, "old_layer": old_layer, "new_layer": new_layer}


@mcp.tool()
def create_track(
    start_x_mm: float, start_y_mm: float,
    end_x_mm: float, end_y_mm: float,
    net: str,
    layer: str = "F.Cu",
    width_mm: float = 0.25,
) -> dict:
    """Create a track (copper trace) on the PCB.

    Args:
        start_x_mm: Start X position in mm.
        start_y_mm: Start Y position in mm.
        end_x_mm: End X position in mm.
        end_y_mm: End Y position in mm.
        net: Net name (must match an existing net exactly).
        layer: Copper layer name (default "F.Cu").
        width_mm: Track width in mm (default 0.25).
    """
    board = pcb_client.get_board()

    from kipy.board_types import Track, Net
    from kipy.geometry import Vector2

    track = Track()
    track.start = Vector2.from_xy_mm(start_x_mm, start_y_mm)
    track.end = Vector2.from_xy_mm(end_x_mm, end_y_mm)
    track.width = _mm_to_nm(width_mm)
    track.layer = _layer_id(layer)

    # Find the net
    nets = board.get_nets()
    matched = [n for n in nets if n.name == net]
    if not matched:
        available = sorted(n.name for n in nets if n.name)
        raise ValueError(f"Net '{net}' not found. Available: {available}")
    track.net = matched[0]

    commit = board.begin_commit()
    created = board.create_items(track)
    board.push_commit(commit, f"Track on {layer}: {net}")

    return {
        "start_mm": [start_x_mm, start_y_mm],
        "end_mm": [end_x_mm, end_y_mm],
        "width_mm": width_mm,
        "layer": layer,
        "net": net,
    }


@mcp.tool()
def create_via(
    x_mm: float, y_mm: float,
    net: str,
    drill_mm: float = 0.3,
    size_mm: float = 0.6,
) -> dict:
    """Create a via (layer transition) on the PCB.

    Args:
        x_mm: X position in mm.
        y_mm: Y position in mm.
        net: Net name (must match an existing net exactly).
        drill_mm: Drill diameter in mm (default 0.3).
        size_mm: Via outer diameter in mm (default 0.6).
    """
    board = pcb_client.get_board()

    from kipy.board_types import Via, Net, PadStack, PadStackLayer
    from kipy.geometry import Vector2

    via = Via()
    via.position = Vector2.from_xy_mm(x_mm, y_mm)

    nets = board.get_nets()
    matched = [n for n in nets if n.name == net]
    if not matched:
        available = sorted(n.name for n in nets if n.name)
        raise ValueError(f"Net '{net}' not found. Available: {available}")
    via.net = matched[0]

    # Set drill and size via padstack
    via.diameter = _mm_to_nm(size_mm)
    via.drill_diameter = _mm_to_nm(drill_mm)

    commit = board.begin_commit()
    board.create_items(via)
    board.push_commit(commit, f"Via at ({x_mm}, {y_mm}): {net}")

    return {"position_mm": [x_mm, y_mm], "net": net, "drill_mm": drill_mm, "size_mm": size_mm}


@mcp.tool()
def refill_zones() -> str:
    """Refill all copper zones on the PCB.

    Call this after creating or modifying zones, or after moving
    footprints that intersect zone areas.
    """
    board = pcb_client.get_board()
    board.refill_zones()
    return "Zones refilled."


@mcp.tool()
def save_board() -> str:
    """Save the current PCB to disk."""
    board = pcb_client.get_board()
    board.save()
    return "Board saved."


@mcp.tool()
def revert_board() -> str:
    """Revert the PCB to the last saved state on disk.

    This reloads the board from the .kicad_pcb file, discarding all
    unsaved changes.  Useful after routing experiments, failed placement
    attempts, or to pick up changes made by external tools.

    The revert happens in the GUI immediately — no manual reload needed.
    """
    board = pcb_client.get_board()
    board.revert()
    return "Board reverted to last saved state."


@mcp.tool()
def save_checkpoint(label: str = "") -> str:
    """Save a checkpoint copy of the current PCB.

    Creates a timestamped copy in a .checkpoints/ directory alongside the
    project.  The original file is not affected.  Use revert_board() after
    restoring a checkpoint file to reload it.

    Args:
        label: Optional short label for the checkpoint (e.g. "pre-routing").
    """
    import time

    board = pcb_client.get_board()
    # Get the active document path
    doc_path = Path(board.document.path)
    project_dir = doc_path.parent
    ckpt_dir = project_dir / ".checkpoints"
    ckpt_dir.mkdir(exist_ok=True)

    ts = time.strftime("%Y%m%d_%H%M%S")
    stem = doc_path.stem
    suffix = f"_{label}" if label else ""
    ckpt_name = f"{stem}_{ts}{suffix}.kicad_pcb"
    ckpt_path = ckpt_dir / ckpt_name

    board.save_as(str(ckpt_path), overwrite=True, include_project=False)
    return f"Checkpoint saved: {ckpt_path}"


@mcp.tool()
def delete_all_tracks() -> str:
    """Delete all tracks and vias from the PCB, preserving footprint placement.

    This wipes all routing so you can re-run the autorouter or start fresh.
    Zones are NOT deleted (ground pours remain).  Call refill_zones() after
    re-routing to update copper pours.
    """
    board = pcb_client.get_board()
    tracks = list(board.get_tracks())
    vias = list(board.get_vias())
    items = tracks + vias
    if not items:
        return "No tracks or vias to delete."
    commit = board.begin_commit()
    board.remove_items(items)
    board.push_commit(commit, f"Delete all tracks ({len(tracks)} tracks, {len(vias)} vias)")
    return f"Deleted {len(tracks)} tracks and {len(vias)} vias."


@mcp.tool()
def delete_tracks_by_net(net_names: str) -> str:
    """Delete tracks and vias belonging to specific nets.

    Useful for selective re-routing: erase traces for problem nets,
    then re-route just those while preserving everything else.

    Args:
        net_names: JSON list of net names, e.g. '["VCC", "GND", "SDA"]'.
    """
    nets_to_delete = json.loads(net_names)
    if not isinstance(nets_to_delete, list):
        raise ValueError("net_names must be a JSON list of strings")
    net_set = set(nets_to_delete)

    board = pcb_client.get_board()
    tracks = [t for t in board.get_tracks() if t.net and t.net.name in net_set]
    vias = [v for v in board.get_vias() if v.net and v.net.name in net_set]
    items = tracks + vias
    if not items:
        return f"No tracks/vias found for nets: {nets_to_delete}"
    commit = board.begin_commit()
    board.remove_items(items)
    board.push_commit(
        commit,
        f"Delete tracks for {len(net_set)} nets ({len(tracks)} tracks, {len(vias)} vias)",
    )
    return (
        f"Deleted {len(tracks)} tracks and {len(vias)} vias "
        f"for nets: {sorted(net_set)}"
    )


@mcp.tool()
def get_vias() -> list[dict]:
    """List all vias on the current PCB."""
    board = pcb_client.get_board()
    return [
        {
            "position_mm": [
                round(_nm_to_mm(v.position.x), 3),
                round(_nm_to_mm(v.position.y), 3),
            ],
            "diameter_mm": round(_nm_to_mm(v.diameter), 3),
            "drill_mm": round(_nm_to_mm(v.drill_diameter), 3),
            "net": v.net.name if v.net else "",
        }
        for v in board.get_vias()
    ]


# ── GUI Actions ──


def _run_kicad_action(action: str) -> str:
    """Run a KiCAD GUI action via the patched run_action."""
    kicad = pcb_client.get_kicad()
    result = kicad.run_action(action)
    status = str(result)
    if "RAS_OK" in status:
        return "ok"
    elif "RAS_INVALID" in status:
        raise ValueError(
            f"Unknown action '{action}'. See manual('kicad_actions') for valid names."
        )
    elif "RAS_FRAME_NOT_OPEN" in status:
        raise RuntimeError("The required KiCAD frame is not open.")
    return status


def _trigger_modal_action(action: str, dialog_name: str, buttons: list[str]) -> str:
    """Trigger a KiCAD action that opens a modal dialog, then dismiss it.

    Sends the action in a background thread (since IPC blocks during modals),
    waits for the dialog to appear via xdotool, then presses the specified
    key sequence to interact with and close the dialog.

    Args:
        action: KiCAD action name.
        dialog_name: Window title to search for with xdotool.
        buttons: List of xdotool key names to press in sequence
            (e.g. ["Return", "Escape"]).

    Returns:
        Summary string.
    """
    import threading
    import time

    kicad = pcb_client.get_kicad()
    action_error = [None]

    def _send():
        try:
            kicad.run_action(action)
        except Exception as e:
            action_error[0] = e

    # Fire action in background (blocks until dialog closes)
    t = threading.Thread(target=_send, daemon=True)
    t.start()

    # Wait for dialog to appear (poll up to 10s)
    dialog_wid = None
    for _ in range(40):
        time.sleep(0.25)
        result = subprocess.run(
            ["xdotool", "search", "--name", dialog_name],
            capture_output=True, text=True,
        )
        wids = result.stdout.strip().split()
        if wids and wids[0].isdigit():
            dialog_wid = wids[-1]  # take last (topmost)
            break

    if not dialog_wid:
        # Dialog didn't appear — action may have completed silently
        t.join(timeout=5)
        return "Action sent (no dialog detected)"

    # Press button sequence
    for key in buttons:
        time.sleep(0.3)
        subprocess.run(
            ["xdotool", "windowfocus", dialog_wid],
            capture_output=True,
        )
        time.sleep(0.2)
        subprocess.run(
            ["xdotool", "key", key],
            capture_output=True,
        )

    # Wait for dialog to close
    for _ in range(20):
        time.sleep(0.25)
        result = subprocess.run(
            ["xdotool", "search", "--name", dialog_name],
            capture_output=True, text=True,
        )
        if not result.stdout.strip():
            break

    # Wait for action thread to finish and reconnect
    t.join(timeout=10)
    pcb_client.reset()

    return "ok"


@mcp.tool()
def update_pcb_from_schematic() -> str:
    """Update the PCB from the schematic (equivalent to F8 in KiCAD).

    Triggers the "Update PCB from Schematic" dialog, automatically clicks
    "Update PCB" and then closes the dialog.  New components from the
    schematic are imported, deleted components are flagged, and net
    assignments are updated.

    After this, the board will have all components from the schematic.
    Off-board components can be placed with optimize_placement() or
    batch_move_footprints().
    """
    return _trigger_modal_action(
        action="common.Control.updatePcbFromSchematic",
        dialog_name="Update PCB from Schematic",
        buttons=["Return", "Escape"],
    )


@mcp.tool()
def run_kicad_action(action: str) -> str:
    """Run a KiCAD GUI action by name.

    For available action names, see manual('kicad_actions').

    Only use this for actions that complete silently (no dialog).
    For modal actions like updatePcbFromSchematic, use the dedicated
    MCP tool instead.

    Args:
        action: Action name, e.g. 'pcbnew.ZoneFiller.zoneFillAll'.
    """
    return _run_kicad_action(action)


# ── Routing ──

FREEROUTING_BIN = Path.home() / "Downloads/freerouting-2.0.1-linux-x64/bin/freerouting"


@mcp.tool()
def export_dsn(
    output_path: str | None = None,
    nets_to_route: str = "",
) -> str:
    """Export the current PCB to Specctra DSN format for Freerouting.

    Reads all board data via IPC (no pcbnew/AppImage dependency).

    Args:
        output_path: Where to write the .dsn file. If omitted, writes next
            to the board file with .dsn extension.
        nets_to_route: Optional JSON list of net names to route.  If set,
            only those nets are included for routing; existing traces for
            other nets are locked in the wiring section (partial re-route).
    """
    from .routing.dsn_export import export_dsn as _export

    board = pcb_client.get_board()
    if not output_path:
        doc = Path(board.document.board_filename)
        output_path = str(doc.with_suffix(".dsn"))

    net_set = None
    if nets_to_route:
        net_set = set(json.loads(nets_to_route))

    _export(board, output_path=output_path, nets_to_route=net_set)
    return f"DSN exported to {output_path}"


@mcp.tool()
def import_ses(ses_path: str) -> dict:
    """Import routed traces from a Specctra Session (.ses) file.

    Parses the SES file from Freerouting and applies tracks/vias to the
    live board via IPC in a single undo-able commit.

    Call refill_zones() after import to update copper pours.

    Args:
        ses_path: Path to the .ses file from Freerouting.
    """
    from .routing.ses_import import import_ses as _import

    board = pcb_client.get_board()
    return _import(board, ses_path)


@mcp.tool()
def autoroute(
    max_passes: int = 20,
    nets_to_route: str = "",
) -> dict:
    """Run the full autorouting pipeline: DSN export, Freerouting, SES import.

    This is the one-step autorouting tool:
    1. Export board to DSN format (via IPC, no AppImage needed)
    2. Run Freerouting CLI to compute routes
    3. Import routed traces back via IPC
    4. Refill copper zones

    The entire operation is undo-able in KiCAD (Ctrl+Z).

    Args:
        max_passes: Maximum Freerouting routing passes (default 20).
        nets_to_route: Optional JSON list of net names for partial re-route.
            If set, only those nets are routed; existing traces for other
            nets are preserved.
    """
    from .routing.dsn_export import export_dsn as _export_dsn
    from .routing.ses_import import import_ses as _import_ses

    if not FREEROUTING_BIN.exists():
        raise FileNotFoundError(
            f"Freerouting not found at {FREEROUTING_BIN}. "
            "Install Freerouting and update FREEROUTING_BIN path."
        )

    board = pcb_client.get_board()

    net_set = None
    if nets_to_route:
        net_set = set(json.loads(nets_to_route))

    # Step 1: Export DSN
    dsn_path = tempfile.mktemp(suffix=".dsn")
    _export_dsn(board, output_path=dsn_path, nets_to_route=net_set)

    # Step 2: Run Freerouting
    ses_path = tempfile.mktemp(suffix=".ses")
    try:
        result = subprocess.run(
            [str(FREEROUTING_BIN), "-de", dsn_path, "-do", ses_path,
             "-mp", str(max_passes)],
            capture_output=True, text=True, timeout=300,
        )
        if result.returncode != 0:
            return {
                "status": "freerouting_error",
                "returncode": result.returncode,
                "stderr": result.stderr[-500:] if result.stderr else "",
            }
        if not Path(ses_path).exists():
            return {
                "status": "no_output",
                "message": "Freerouting completed but produced no .ses file",
                "stderr": result.stderr[-500:] if result.stderr else "",
            }
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "message": f"Freerouting timed out after 300s"}

    # Step 3: Import SES
    summary = _import_ses(board, ses_path)

    # Step 4: Refill zones
    try:
        board.refill_zones()
        summary["zones_refilled"] = True
    except Exception as e:
        summary["zones_refilled"] = False
        summary["zone_error"] = str(e)

    # Cleanup temp files
    Path(dsn_path).unlink(missing_ok=True)
    Path(ses_path).unlink(missing_ok=True)

    return summary


# ── Module Graph ──

# Module-level singleton for the current module graph
_module_graph: "None | ModuleGraph" = None  # noqa: F821 (forward ref)


def _get_graph():
    from .placer.module_graph import ModuleGraph
    global _module_graph
    if _module_graph is None:
        _module_graph = ModuleGraph()
    return _module_graph


@mcp.tool()
def define_module(
    name: str,
    components: str,
    ports: str = "[]",
    description: str = "",
    board_edge: str = "",
    board_side: str = "",
    default_proximity_mm: float = 10.0,
) -> dict:
    """Define a functional module in the design's module graph.

    A module groups related components (an IC and its passives) that should
    be placed together on the PCB.  Call this once per functional block.

    After defining all modules, call connect_modules to link their ports,
    then derive_placement_constraints to feed the SA optimizer.

    See manual('module_graph') for the full workflow.

    Args:
        name: Human-readable module name (e.g., "Display Interface").
        components: JSON array of components in this module::

            [
              {"ref": "U2", "symbol": "Driver:ILI9341", "role": "anchor",
               "value": "", "purpose": "TFT display controller"},
              {"ref": "C5", "symbol": "Device:C", "role": "bypass",
               "value": "100nF", "near": "U2", "max_distance_mm": 3,
               "purpose": "decoupling for U2 VCC"},
              {"ref": "R1", "symbol": "Device:R", "role": "passive",
               "value": "10k", "purpose": "backlight current limit"}
            ]

            Roles: anchor, active, passive, bypass, connector, mechanical.
            "near" + "max_distance_mm" create proximity constraints for bypass caps.

        ports: JSON array of module ports (connections to other modules)::

            [
              {"name": "SDA", "net": "I2C0_SDA", "direction": "bidir"},
              {"name": "VCC", "net": "3V3", "direction": "power"}
            ]

            Directions: in, out, bidir, power.

        description: What this module does.
        board_edge: Board edge constraint (north/south/east/west or empty).
        board_side: Board side constraint (front/back or empty).
        default_proximity_mm: Default max distance for grouped components.
    """
    from .placer.module_graph import (
        Module, ModuleComponent, Port, ModulePlacement,
    )

    graph = _get_graph()

    # Check for duplicate name
    if graph.get_module(name) is not None:
        raise ValueError(
            f"Module '{name}' already exists. Use remove_module first."
        )

    # Check for duplicate refs
    existing_refs = graph.all_refs()
    comp_list = json.loads(components) if isinstance(components, str) else components
    port_list = json.loads(ports) if isinstance(ports, str) else ports

    new_refs = [c["ref"] for c in comp_list]
    dupes = existing_refs & set(new_refs)
    if dupes:
        raise ValueError(
            f"Reference designators already in another module: {sorted(dupes)}"
        )

    module_comps = [
        ModuleComponent(
            ref=c["ref"],
            symbol=c.get("symbol", ""),
            value=c.get("value", ""),
            footprint=c.get("footprint", ""),
            role=c.get("role", "passive"),
            near=c.get("near", ""),
            max_distance_mm=c.get("max_distance_mm", 0),
            purpose=c.get("purpose", ""),
        )
        for c in comp_list
    ]
    module_ports = [
        Port(
            name=p["name"],
            net=p.get("net", ""),
            direction=p.get("direction", "bidir"),
            pin_ref=p.get("pin_ref", ""),
            pin_num=p.get("pin_num", ""),
        )
        for p in port_list
    ]
    placement = ModulePlacement(
        board_edge=board_edge,
        board_side=board_side,
        default_proximity_mm=default_proximity_mm,
    )

    mod = Module(
        name=name,
        description=description,
        components=module_comps,
        ports=module_ports,
        placement=placement,
    )
    graph.modules.append(mod)

    anchor = mod.anchor
    return {
        "module": name,
        "components": len(module_comps),
        "ports": len(module_ports),
        "anchor": anchor.ref if anchor else None,
        "total_modules": len(graph.modules),
    }


@mcp.tool()
def connect_modules(
    connections: str,
) -> dict:
    """Connect ports between modules in the module graph.

    Call after defining modules with define_module.  Each connection links
    a port on one module to a port on another, establishing a shared net.

    Args:
        connections: JSON array of connections::

            [
              {"from": "MCU.SPI_TX", "to": "Display.MOSI", "net": "SPI0_TX"},
              {"from": "MCU.SDA",    "to": "IO Expander.SDA", "net": "I2C0_SDA"}
            ]

            "from" and "to" are "ModuleName.PortName" strings.
    """
    from .placer.module_graph import Connection

    graph = _get_graph()
    conn_list = json.loads(connections) if isinstance(connections, str) else connections

    added = []
    for cd in conn_list:
        from_parts = cd["from"].split(".", 1)
        to_parts = cd["to"].split(".", 1)
        if len(from_parts) != 2 or len(to_parts) != 2:
            raise ValueError(
                f"Connection format must be 'ModuleName.PortName', "
                f"got: {cd['from']} → {cd['to']}"
            )

        from_mod = graph.get_module(from_parts[0])
        to_mod = graph.get_module(to_parts[0])
        if from_mod is None:
            raise ValueError(f"Module '{from_parts[0]}' not found. "
                             f"Available: {graph.module_names()}")
        if to_mod is None:
            raise ValueError(f"Module '{to_parts[0]}' not found. "
                             f"Available: {graph.module_names()}")

        conn = Connection(
            from_module=from_parts[0],
            from_port=from_parts[1],
            to_module=to_parts[0],
            to_port=to_parts[1],
            net=cd.get("net", ""),
        )
        graph.connections.append(conn)
        added.append(f"{conn.from_module}.{conn.from_port} → "
                     f"{conn.to_module}.{conn.to_port} [{conn.net}]")

    return {
        "added": len(added),
        "connections": added,
        "total_connections": len(graph.connections),
    }


@mcp.tool()
def get_module_graph() -> dict:
    """Return the current module graph summary.

    Shows all modules, their components and ports, and all connections.
    Use this to review the design before generating schematics or placement.
    """
    graph = _get_graph()
    return {
        "summary": graph.summary(),
        "modules": graph.module_list(),
        "connections": [
            {"from": f"{c.from_module}.{c.from_port}",
             "to": f"{c.to_module}.{c.to_port}",
             "net": c.net}
            for c in graph.connections
        ],
    }


@mcp.tool()
def remove_module(name: str) -> str:
    """Remove a module and its connections from the module graph.

    Args:
        name: Name of the module to remove.
    """
    graph = _get_graph()
    mod = graph.get_module(name)
    if mod is None:
        raise ValueError(
            f"Module '{name}' not found. Available: {graph.module_names()}"
        )
    graph.modules.remove(mod)
    graph.connections = [
        c for c in graph.connections
        if c.from_module != name and c.to_module != name
    ]
    return f"Removed module '{name}' and its connections."


@mcp.tool()
def save_module_graph(path: str) -> str:
    """Save the module graph to a JSON file.

    Args:
        path: File path to save to (e.g., "brain_board.modules.json").
    """
    graph = _get_graph()
    graph.to_json(path)
    return f"Module graph saved to {path} ({len(graph.modules)} modules)."


@mcp.tool()
def load_module_graph(path: str) -> dict:
    """Load a module graph from a JSON file.

    Replaces the current in-memory graph.

    Args:
        path: Path to a .modules.json file.
    """
    from .placer.module_graph import ModuleGraph
    global _module_graph
    _module_graph = ModuleGraph.from_json(path)
    return {
        "loaded": path,
        "summary": _module_graph.summary(),
    }


@mcp.tool()
def set_board_size(width_mm: float, height_mm: float) -> str:
    """Set the board dimensions for the module graph.

    Args:
        width_mm: Board width in mm.
        height_mm: Board height in mm.
    """
    graph = _get_graph()
    graph.board_width_mm = width_mm
    graph.board_height_mm = height_mm
    return f"Board size set to {width_mm} x {height_mm} mm."


@mcp.tool()
def derive_placement_constraints() -> dict:
    """Derive SA placement constraints from the current module graph.

    Translates module-level design intent (roles, proximity, edge constraints)
    into the flat constraint format used by optimize_placement.

    Returns the constraints JSON and a summary.  Pass this directly to
    optimize_placement(constraints_json=...).
    """
    graph = _get_graph()
    constraints = graph.derive_constraints()

    # Build the constraints dict that optimize_placement expects
    cd = {
        "locked": constraints.locked,
        "edge": constraints.edge,
        "side": constraints.side,
        "rotation": constraints.rotation,
        "groups": [
            {"anchor": g.anchor, "members": g.members,
             "max_distance_mm": g.max_distance_mm}
            for g in constraints.groups
        ],
        "net_weights": constraints.net_weights,
    }

    return {
        "constraints_json": json.dumps(cd),
        "summary": {
            "locked": len(constraints.locked),
            "edge_constrained": len(constraints.edge),
            "side_constrained": len(constraints.side),
            "rotation_constrained": len(constraints.rotation),
            "groups": len(constraints.groups),
            "net_weights": len(constraints.net_weights),
        },
        "details": {
            "locked": constraints.locked,
            "edge": constraints.edge,
            "groups": [
                f"{g.anchor} + {g.members} within {g.max_distance_mm}mm"
                for g in constraints.groups
            ],
        },
    }


# ── Placement Optimisation ──

@mcp.tool()
def optimize_placement(
    constraints_json: str = "{}",
    mode: str = "auto",
    candidates: int = 3,
    seed: int | None = None,
    apply_result: bool = True,
) -> dict:
    """Run component placement on the current PCB.

    Two modes:
      - "hierarchical" — 3-phase placement using module graph structure.
        Phase 1: place module bboxes, Phase 2: arrange within each module,
        Phase 3: global refinement.  Requires a module graph (define_module).
      - "flat" — single-pass SA on all components (no module awareness).
      - "auto" (default) — hierarchical if a module graph exists, else flat.

    Reads the board state, runs the optimizer, applies via IPC (with undo).

    Args:
        constraints_json: JSON placement constraints (from derive_placement_constraints
            or manual).  Ignored in hierarchical mode (derived from module graph).
        mode: "auto", "hierarchical", or "flat".
        candidates: Independent SA runs per phase (best wins). Default 3.
        seed: Random seed for reproducibility.
        apply_result: Apply to live board (True) or dry run (False).
    """
    from .placer.extract import extract_from_ipc
    from .placer.optimizer import optimize, SAConfig
    from .placer.hierarchical import optimize_hierarchical, HierarchicalConfig
    from .placer.apply import apply_via_ipc
    from .placer.model import Constraints, GroupConstraint, ComponentPlacement

    graph = _get_graph()
    has_modules = len(graph.modules) > 0

    use_hierarchical = (
        mode == "hierarchical"
        or (mode == "auto" and has_modules)
    )

    if use_hierarchical and not has_modules:
        raise ValueError(
            "Hierarchical mode requires a module graph. "
            "Use define_module() first, or mode='flat'."
        )

    if use_hierarchical:
        # Extract problem with module-graph constraints
        constraints = graph.derive_constraints()
        problem = extract_from_ipc(constraints)

        hcfg = HierarchicalConfig(
            phase1_candidates=candidates,
            seed=seed,
        )
        result = optimize_hierarchical(problem, graph, hcfg)

        # Apply to board
        apply_info = {}
        if apply_result:
            # Build a PlacementResult-compatible object for apply
            from .placer.model import PlacementResult
            flat_result = PlacementResult(
                placements=result.placements,
                before_hpwl=result.before_hpwl,
                after_hpwl=result.after_hpwl,
                before_overlap=0, after_overlap=0,
                iterations=0, elapsed_seconds=result.total_time,
                seed=result.seed,
            )
            apply_info = apply_via_ipc(flat_result, problem)

        scorecard = result.scorecard()
        scorecard.update(apply_info)
        scorecard["mode"] = "hierarchical"
        scorecard["problem_summary"] = problem.summary()
        scorecard["applied"] = apply_result
        return scorecard

    else:
        # Flat SA mode
        cd = json.loads(constraints_json) if isinstance(constraints_json, str) else constraints_json
        constraints = Constraints(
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

        problem = extract_from_ipc(constraints)
        config = SAConfig(candidates=candidates)
        if seed is not None:
            config.seed = seed
        result = optimize(problem, config)

        apply_info = {}
        if apply_result:
            apply_info = apply_via_ipc(result, problem)

        scorecard = result.scorecard()
        scorecard.update(apply_info)
        scorecard["mode"] = "flat"
        scorecard["problem_summary"] = problem.summary()
        scorecard["applied"] = apply_result
        return scorecard


# ── Schematic Inspection ──

@mcp.tool()
def load_schematic(path: str) -> dict:
    """Load a .kicad_sch file for inspection and editing.

    Sets it as the current schematic for subsequent operations.

    Args:
        path: Absolute path to the .kicad_sch file.
    """
    sch = sch_client.load_schematic(path)
    components = list(sch.components)
    wires = list(sch.wires)
    labels = list(sch.labels)
    return {
        "path": path,
        "component_count": len(components),
        "wire_count": len(wires),
        "label_count": len(labels),
        "components": [
            {
                "reference": c.reference,
                "lib_id": c.lib_id,
                "value": c.value,
            }
            for c in components
        ],
    }


@mcp.tool()
def get_schematic_state() -> dict:
    """Get the current schematic's components, wires, and labels.

    The schematic must have been loaded with load_schematic() first.
    """
    sch = sch_client.get_current()
    components = list(sch.components)
    wires = list(sch.wires)
    labels = list(sch.labels)

    return {
        "path": sch_client.get_current_path(),
        "component_count": len(components),
        "wire_count": len(wires),
        "label_count": len(labels),
        "components": [
            {
                "reference": c.reference,
                "lib_id": c.lib_id,
                "value": c.value,
            }
            for c in components
        ],
        "labels": [
            {"text": l.text if hasattr(l, "text") else str(l)}
            for l in labels
        ],
    }


@mcp.tool()
def list_component_pins(reference: str) -> list[dict]:
    """List all pins of a schematic component with their positions.

    Args:
        reference: Component reference designator (e.g., "R1", "U1").
    """
    sch = sch_client.get_current()
    pins = sch.list_component_pins(reference)
    return [
        {"pin_number": str(pin[0]), "position_mm": [pin[1].x, pin[1].y]}
        for pin in pins
    ]


# ── Schematic Mutation ──

@mcp.tool()
def add_component(
    lib_id: str,
    reference: str,
    value: str = "",
    x_mm: float = 100.0,
    y_mm: float = 100.0,
    rotation: float = 0.0,
) -> dict:
    """Add a component to the current schematic.

    Args:
        lib_id: Symbol library ID (e.g., "Device:R", "power:GND").
        reference: Reference designator (e.g., "R1", "C1").
        value: Component value (e.g., "10k", "100nF").
        x_mm: X position in mm.
        y_mm: Y position in mm.
        rotation: Rotation in degrees (0, 90, 180, 270).
    """
    sch = sch_client.get_current()
    comp = sch.components.add(lib_id, reference=reference, value=value,
                               position=(x_mm, y_mm), rotation=rotation)
    pins = sch.list_component_pins(reference)
    return {
        "reference": reference,
        "lib_id": lib_id,
        "value": value,
        "position_mm": [x_mm, y_mm],
        "pins": [{"number": str(p[0]), "position_mm": [p[1].x, p[1].y]} for p in pins],
    }


@mcp.tool()
def add_wire_between_pins(ref1: str, pin1: str, ref2: str, pin2: str) -> dict:
    """Wire two component pins together in the schematic.

    Args:
        ref1: First component reference (e.g., "R1").
        pin1: First pin number (e.g., "1").
        ref2: Second component reference (e.g., "C1").
        pin2: Second pin number (e.g., "1").
    """
    sch = sch_client.get_current()
    sch.add_wire_between_pins(ref1, pin1, ref2, pin2)
    return {"wired": f"{ref1}:{pin1} -> {ref2}:{pin2}"}


@mcp.tool()
def add_wire(start_x_mm: float, start_y_mm: float, end_x_mm: float, end_y_mm: float) -> dict:
    """Add a wire segment to the schematic at explicit coordinates.

    Args:
        start_x_mm: Start X in mm.
        start_y_mm: Start Y in mm.
        end_x_mm: End X in mm.
        end_y_mm: End Y in mm.
    """
    sch = sch_client.get_current()
    sch.add_wire(start=(start_x_mm, start_y_mm), end=(end_x_mm, end_y_mm))
    return {"start_mm": [start_x_mm, start_y_mm], "end_mm": [end_x_mm, end_y_mm]}


@mcp.tool()
def add_label(text: str, x_mm: float, y_mm: float) -> dict:
    """Add a net label to the schematic.

    Place at a wire endpoint to name that net.

    Args:
        text: Label text (becomes the net name).
        x_mm: X position in mm.
        y_mm: Y position in mm.
    """
    sch = sch_client.get_current()
    sch.add_label(text, position=(x_mm, y_mm))
    return {"text": text, "position_mm": [x_mm, y_mm]}


@mcp.tool()
def assign_footprint(reference: str, footprint_lib_id: str) -> dict:
    """Assign a footprint to a schematic component.

    Args:
        reference: Component reference designator (e.g., "R1", "U1").
        footprint_lib_id: Footprint library ID
                          (e.g., "Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder").
    """
    sch = sch_client.get_current()
    comp = sch.components.get(reference)
    if comp is None:
        available = [c.reference for c in sch.components]
        raise ValueError(
            f"Component '{reference}' not found. Available: {sorted(available)}"
        )
    previous = comp.footprint
    comp.footprint = footprint_lib_id
    return {
        "reference": reference,
        "footprint": footprint_lib_id,
        "previous_footprint": previous,
    }


@mcp.tool()
def batch_assign_footprints(assignments: str) -> list[dict]:
    """Assign footprints to multiple schematic components in one call.

    Args:
        assignments: JSON object mapping reference to footprint lib ID.
                     Example: {"R1": "Resistor_SMD:R_0805_2012Metric",
                               "C1": "Capacitor_SMD:C_0805_2012Metric"}
    """
    sch = sch_client.get_current()
    mapping = json.loads(assignments) if isinstance(assignments, str) else assignments

    # Validate all references exist
    missing = []
    for ref in mapping:
        if sch.components.get(ref) is None:
            missing.append(ref)
    if missing:
        available = [c.reference for c in sch.components]
        raise ValueError(
            f"Components not found: {missing}. Available: {sorted(available)}"
        )

    results = []
    for ref, fp in mapping.items():
        comp = sch.components.get(ref)
        previous = comp.footprint
        comp.footprint = fp
        results.append({
            "reference": ref,
            "footprint": fp,
            "previous_footprint": previous,
        })

    return results


@mcp.tool()
def save_schematic(path: str | None = None) -> str:
    """Save the current schematic to disk.

    After saving, remind the user to reload in eeschema
    (File > Revert or reopen the file).

    Args:
        path: Optional new path. If omitted, saves to the original path.
    """
    saved_path = sch_client.save(path)
    return (
        f"Schematic saved to {saved_path}. "
        "Reminder: reload in eeschema to see changes (File > Revert)."
    )


# ── Layout helpers ──

def _exit_direction_from_pin_rotation(pin_rotation):
    """Convert KiCAD pin rotation (degrees) to wire exit direction.

    In KiCAD, pin rotation indicates which direction the pin line extends
    from the connection point INTO the symbol body:
        0°   → pin enters body rightward  → wire exits LEFT  (-1, 0)
        90°  → pin enters body upward     → wire exits DOWN  ( 0, 1)
        180° → pin enters body leftward   → wire exits RIGHT ( 1, 0)
        270° → pin enters body downward   → wire exits UP    ( 0,-1)
    """
    r = round(pin_rotation) % 360
    if r == 0:    return (-1, 0)
    if r == 90:   return (0, 1)
    if r == 180:  return (1, 0)
    if r == 270:  return (0, -1)
    # Non-cardinal angle: snap to nearest
    rad = math.radians(r)
    return (-round(math.cos(rad)), round(math.sin(rad)))


def _pin_exit_direction(pin_x, pin_y, center_x, center_y):
    """Fallback: guess exit direction from pin position relative to center.

    Only used when pin rotation data is unavailable.  Fails on tall
    components where all pins are on left/right — top/bottom pins get
    misclassified as vertical exits.
    """
    dx = pin_x - center_x
    dy = pin_y - center_y
    if abs(dx) < 0.1 and abs(dy) < 0.1:
        return (0, 1)          # dead-center pin (e.g., exposed pad) → down
    if abs(dx) >= abs(dy):
        return (1, 0) if dx > 0 else (-1, 0)
    return (0, 1) if dy > 0 else (0, -1)


def _label_rotation_for_exit(exit_dir):
    """KiCAD label rotation so the flag faces the wire and text reads away.

    Label rotation 0 → connection on left, text extends right.
    """
    ex, ey = exit_dir
    if ex < 0:  return 180   # wire left  → label extends left
    if ex > 0:  return 0     # wire right → label extends right
    if ey < 0:  return 90    # wire up    → label extends up
    return 270               # wire down  → label extends down


_LABEL_CHAR_WIDTH = 1.1   # mm per character at 1.27 mm font
_LABEL_HEIGHT     = 2.0   # approximate label height in mm


def _get_pin_info_map(sch, reference):
    """Get pin rotation data for a component.

    Returns dict mapping pin_number → (Point, rotation_degrees), or empty
    dict if rotation data is unavailable.
    """
    from kicad_sch_api.core.pin_utils import get_component_pin_info

    component = sch._wire_manager._components.get(reference)
    if component is None:
        return {}

    result = {}
    # Collect all pin numbers from list_component_pins
    for pin_num, _ in sch.list_component_pins(reference):
        info = get_component_pin_info(component, str(pin_num))
        if info is not None:
            result[str(pin_num)] = info
    return result


def _compute_block_layout(sch, reference, center_x, center_y,
                           pin_nets, margin):
    """Compute wire stubs, labels, and bounding box for a placed component."""
    pins = sch.list_component_pins(reference)
    pin_info = _get_pin_info_map(sch, reference)

    items = []
    # Start bbox from pin positions (approximates symbol body)
    xs = [p.x for _, p in pins]
    ys = [p.y for _, p in pins]
    bbox = {
        "x_min": min(xs) if xs else center_x,
        "y_min": min(ys) if ys else center_y,
        "x_max": max(xs) if xs else center_x,
        "y_max": max(ys) if ys else center_y,
    }

    for pin_num, pin_pt in pins:
        net = pin_nets.get(str(pin_num))
        if not net:
            continue

        # Use pin rotation data if available, fall back to geometric heuristic
        info = pin_info.get(str(pin_num))
        if info is not None:
            _, pin_rotation = info
            ex, ey = _exit_direction_from_pin_rotation(pin_rotation)
        else:
            ex, ey = _pin_exit_direction(pin_pt.x, pin_pt.y, center_x, center_y)

        wire_end = (pin_pt.x + ex * margin, pin_pt.y + ey * margin)
        label_rot = _label_rotation_for_exit((ex, ey))

        # Estimate label text extent for bounding box
        text_len = len(net) * _LABEL_CHAR_WIDTH
        if ex != 0:                                # horizontal
            lbl_end_x = wire_end[0] + ex * text_len
            lbl_end_y = wire_end[1]
        else:                                      # vertical
            lbl_end_x = wire_end[0]
            lbl_end_y = wire_end[1] + ey * text_len

        for px, py in [(pin_pt.x, pin_pt.y), wire_end, (lbl_end_x, lbl_end_y)]:
            bbox["x_min"] = min(bbox["x_min"], px)
            bbox["y_min"] = min(bbox["y_min"], py)
            bbox["x_max"] = max(bbox["x_max"], px)
            bbox["y_max"] = max(bbox["y_max"], py)

        items.append({
            "pin": str(pin_num),
            "net": net,
            "pin_pos": (pin_pt.x, pin_pt.y),
            "wire_end": wire_end,
            "label_rot": label_rot,
        })

    # Round bbox outward to grid
    bbox["x_min"] = math.floor(bbox["x_min"] / 1.27) * 1.27
    bbox["y_min"] = math.floor(bbox["y_min"] / 1.27) * 1.27
    bbox["x_max"] = math.ceil(bbox["x_max"] / 1.27) * 1.27
    bbox["y_max"] = math.ceil(bbox["y_max"] / 1.27) * 1.27

    return items, bbox


@mcp.tool()
def place_symbol_block(
    lib_id: str,
    reference: str,
    value: str = "",
    x_mm: float = 100.0,
    y_mm: float = 100.0,
    pin_nets: str = "{}",
    label_margin_mm: float = 7.0,
    rotation: float = 0,
) -> dict:
    """Place a component with readable net labels on wire stubs.

    Each connected pin gets a short wire extending away from the symbol
    body, with a net label at the end.  Returns the bounding box so the
    caller can place the next block without overlap.

    Args:
        lib_id: Symbol library ID (e.g., "Device:R").
        reference: Reference designator (e.g., "U1").
        value: Component value.
        x_mm: X centre position in mm.
        y_mm: Y centre position in mm.
        pin_nets: JSON object mapping pin numbers to net names.
                  Pins not listed are left unconnected.
                  Example: {"1": "VCC", "2": "GND", "6": "I2C0_SDA"}
        label_margin_mm: Wire stub length (mm) between pin and label.
        rotation: Component rotation in degrees (0, 90, 180, 270).
    """
    sch = sch_client.get_current()

    nets = json.loads(pin_nets) if isinstance(pin_nets, str) else pin_nets

    # Place the component
    sch.components.add(lib_id, reference=reference, value=value,
                       position=(x_mm, y_mm), rotation=rotation)

    # Compute layout
    items, bbox = _compute_block_layout(
        sch, reference, x_mm, y_mm, nets, label_margin_mm)

    # Draw wire stubs and labels
    for it in items:
        sch.add_wire(start=it["pin_pos"], end=it["wire_end"])
        sch.add_label(it["net"], position=it["wire_end"],
                      rotation=it["label_rot"])

    return {
        "reference": reference,
        "lib_id": lib_id,
        "position_mm": [x_mm, y_mm],
        "connected_pins": len(items),
        "bounding_box": bbox,
    }


@mcp.tool()
def add_schematic_box(
    title: str,
    x_mm: float,
    y_mm: float,
    width_mm: float,
    height_mm: float,
    color: str = "grey",
) -> dict:
    """Draw a dashed rectangle with a title for subsystem grouping.

    Args:
        title: Section title (e.g., "Power Management").
        x_mm: Top-left X in mm.
        y_mm: Top-left Y in mm.
        width_mm: Box width in mm.
        height_mm: Box height in mm.
        color: Stroke color name (grey, red, blue, green, purple, orange).
    """
    sch = sch_client.get_current()

    palette = {
        "grey":   (128, 128, 128, 0.8),
        "red":    (200,  50,  50, 0.8),
        "blue":   ( 50,  50, 200, 0.8),
        "green":  ( 50, 150,  50, 0.8),
        "purple": (140,  50, 180, 0.8),
        "orange": (220, 130,  20, 0.8),
    }
    rgba = palette.get(color, palette["grey"])

    sch.add_rectangle(
        start=(x_mm, y_mm),
        end=(x_mm + width_mm, y_mm + height_mm),
        stroke_width=0.254,
        stroke_type="dash",
        stroke_color=rgba,
        fill_type="none",
    )
    text_uuid = sch.add_text(
        title,
        position=(x_mm + 1.5, y_mm + 1.5),
        size=2.0,
        bold=True,
        color=rgba,
    )
    _text_justify[text_uuid] = {"justify_h": "left", "justify_v": "top"}
    return {
        "title": title,
        "box_mm": [x_mm, y_mm, x_mm + width_mm, y_mm + height_mm],
    }


@mcp.tool()
def add_note(
    text: str,
    x_mm: float,
    y_mm: float,
    size: float = 1.27,
) -> dict:
    """Add a text annotation to the schematic (not a net label).

    Use for layout guidance, design notes, or placement instructions
    that should be visible on the schematic but have no electrical effect.

    Args:
        text: Note content (e.g., "C1: place within 5mm of U2 pin 24").
        x_mm: X position in mm.
        y_mm: Y position in mm.
        size: Font size in mm (default 1.27).
    """
    sch = sch_client.get_current()
    text_uuid = sch.add_text(text, position=(x_mm, y_mm), size=size,
                              italic=True, color=(100, 100, 100, 1.0))
    _text_justify[text_uuid] = {"justify_h": "left", "justify_v": "top"}
    return {"text": text, "position_mm": [x_mm, y_mm]}


# ── Library Search ──

@mcp.tool()
def search_footprints(pattern: str, library: str | None = None) -> list[str]:
    """Search KiCAD footprint libraries by glob pattern.

    Returns matching footprint lib_ids (e.g., "Capacitor_SMD:C_0805_2012Metric").

    Args:
        pattern: Glob pattern to match footprint names
                 (e.g., "C_0805*HandSolder", "*USB_C*", "SOT-23*").
        library: Optional library name to restrict search
                 (e.g., "Resistor_SMD", "Package_TO_SOT_SMD").
    """
    fp_dir = _find_footprint_base()
    results = []

    dirs = [fp_dir / f"{library}.pretty"] if library else sorted(fp_dir.iterdir())

    for lib_dir in dirs:
        if not lib_dir.is_dir() or not lib_dir.suffix == ".pretty":
            continue
        lib_name = lib_dir.stem
        for mod_file in sorted(lib_dir.iterdir()):
            if mod_file.suffix != ".kicad_mod":
                continue
            if fnmatch.fnmatch(mod_file.stem, pattern):
                results.append(f"{lib_name}:{mod_file.stem}")
                if len(results) >= 100:
                    results.append("... (truncated at 100 results, narrow your pattern)")
                    return results

    return results


@mcp.tool()
def search_symbols(pattern: str, library: str | None = None) -> list[str]:
    """Search KiCAD symbol libraries by glob pattern.

    Returns matching symbol lib_ids (e.g., "Device:R", "Battery_Management:DW01A").

    Args:
        pattern: Glob pattern to match symbol names
                 (e.g., "TP405*", "*Pico*", "DW01*").
        library: Optional library name to restrict search
                 (e.g., "Device", "Battery_Management").
    """
    sym_dir = _find_symbol_base()
    results = []

    dirs = [sym_dir / f"{library}.kicad_symdir"] if library else sorted(sym_dir.iterdir())

    for lib_dir in dirs:
        if not lib_dir.is_dir() or lib_dir.suffix != ".kicad_symdir":
            continue
        lib_name = lib_dir.stem
        for sym_file in sorted(lib_dir.iterdir()):
            if sym_file.suffix != ".kicad_sym":
                continue
            if fnmatch.fnmatch(sym_file.stem, pattern):
                results.append(f"{lib_name}:{sym_file.stem}")
                if len(results) >= 100:
                    results.append("... (truncated at 100 results, narrow your pattern)")
                    return results

    return results


@mcp.tool()
def get_footprint_info(footprint_lib_id: str) -> dict:
    """Get pad positions, names, and bounding box for a footprint.

    Useful for understanding connector orientation before placement,
    and verifying pad names match schematic pin numbers.

    Args:
        footprint_lib_id: Footprint library ID
                          (e.g., "Connector_USB:USB_A_Molex_105057_Vertical").
    """
    import sexpdata

    if ":" not in footprint_lib_id:
        raise ValueError(
            "Expected 'Library:Footprint' format "
            f"(e.g., 'Resistor_SMD:R_0805_2012Metric'), got '{footprint_lib_id}'"
        )
    lib_name, fp_name = footprint_lib_id.split(":", 1)
    fp_dir = _find_footprint_base()
    fp_file = fp_dir / f"{lib_name}.pretty" / f"{fp_name}.kicad_mod"

    if not fp_file.exists():
        raise ValueError(
            f"Footprint file not found: {fp_file}. "
            f"Use search_footprints('{fp_name[:8]}*') to find alternatives."
        )

    raw = fp_file.read_text()
    data = sexpdata.loads(raw)

    pads = []
    x_min = y_min = float("inf")
    x_max = y_max = float("-inf")

    for item in data:
        if not isinstance(item, list) or not item:
            continue
        if item[0] != sexpdata.Symbol("pad"):
            continue

        pad_name = str(item[1]) if not isinstance(item[1], str) else item[1]
        pad_type = str(item[2]) if len(item) > 2 else ""
        pad_shape = str(item[3]) if len(item) > 3 else ""

        px, py, pa = 0.0, 0.0, 0.0
        sw, sh = 0.0, 0.0
        layers = []

        for sub in item[4:]:
            if not isinstance(sub, list) or not sub:
                continue
            key = sub[0]
            if key == sexpdata.Symbol("at"):
                px = float(sub[1])
                py = float(sub[2])
                if len(sub) > 3:
                    pa = float(sub[3])
            elif key == sexpdata.Symbol("size"):
                sw = float(sub[1])
                sh = float(sub[2])
            elif key == sexpdata.Symbol("layers"):
                layers = [str(s) for s in sub[1:]]

        # Update bounding box
        x_min = min(x_min, px - sw / 2)
        y_min = min(y_min, py - sh / 2)
        x_max = max(x_max, px + sw / 2)
        y_max = max(y_max, py + sh / 2)

        pads.append({
            "name": pad_name,
            "type": pad_type,
            "shape": pad_shape,
            "position_mm": [round(px, 3), round(py, 3)],
            "angle": pa,
            "size_mm": [round(sw, 3), round(sh, 3)],
            "layers": layers,
        })

    bbox = None
    if pads:
        bbox = {
            "x_min": round(x_min, 3), "y_min": round(y_min, 3),
            "x_max": round(x_max, 3), "y_max": round(y_max, 3),
            "width": round(x_max - x_min, 3),
            "height": round(y_max - y_min, 3),
        }

    return {
        "footprint_lib_id": footprint_lib_id,
        "pad_count": len(pads),
        "pads": pads,
        "bounding_box_mm": bbox,
    }


# ── Export & Validation ──

@mcp.tool()
def run_drc(pcb_path: str) -> str:
    """Run Design Rules Check on a PCB file.

    Args:
        pcb_path: Path to the .kicad_pcb file.
    """
    return kicad_cli.run_drc(pcb_path)


@mcp.tool()
def run_erc(sch_path: str) -> str:
    """Run Electrical Rules Check on a schematic file.

    Args:
        sch_path: Path to the .kicad_sch file.
    """
    return kicad_cli.run_erc(sch_path)


@mcp.tool()
def export_svg(file_path: str, output_path: str, layers: str | None = None) -> str:
    """Export a PCB or schematic to SVG for visualization.

    Detects file type from extension (.kicad_pcb or .kicad_sch).

    Args:
        file_path: Path to the .kicad_pcb or .kicad_sch file.
        output_path: Where to write the SVG.
        layers: For PCB only — comma-separated layer names
                (default "F.Cu,B.Cu,Edge.Cuts").
    """
    if file_path.endswith(".kicad_pcb"):
        return kicad_cli.export_pcb_svg(file_path, output_path, layers or "F.Cu,B.Cu,Edge.Cuts")
    elif file_path.endswith(".kicad_sch"):
        return kicad_cli.export_sch_svg(file_path, output_path)
    else:
        raise ValueError("File must be .kicad_pcb or .kicad_sch")


# ── Entry point ──

def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

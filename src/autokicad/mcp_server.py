"""MCP server for KiCAD co-piloting.

Exposes tools over stdio for PCB manipulation (live via IPC API)
and schematic editing (file-based via kicad-sch-api).
"""

import logging
import subprocess
import tempfile
from pathlib import Path

from mcp.server.fastmcp import FastMCP, Image

from . import pcb_client, sch_client, kicad_cli
from .manual import lookup as manual_lookup

logger = logging.getLogger(__name__)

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
                               at=(x_mm, y_mm), rotation=rotation)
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
    sch.add_label(text, at=(x_mm, y_mm))
    return {"text": text, "position_mm": [x_mm, y_mm]}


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

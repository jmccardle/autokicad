"""Static reference content for the manual() tool."""

TOPICS = {
    "index": (
        "Available topics: units, pcb_layers, footprints, tracks, vias, zones, "
        "nets, components, wiring, labels, drc, erc, export, "
        "footprint_libraries, symbol_libraries, coordinate_system"
    ),

    "units": (
        "All positions in MCP tools are in MILLIMETERS.\n"
        "KiCAD internally uses nanometers (1mm = 1,000,000nm).\n"
        "The kipy library provides from_mm() and to_mm() for conversion.\n"
        "Angles are in degrees (0-360)."
    ),

    "coordinate_system": (
        "PCB: Origin is configurable (usually center or top-left of board).\n"
        "  X increases rightward, Y increases downward.\n"
        "  Use get_board_state() to see footprint positions and orient yourself.\n\n"
        "Schematic: Origin is top-left of sheet.\n"
        "  X increases rightward, Y increases downward.\n"
        "  Standard grid is 1.27mm. Components snap to grid."
    ),

    "pcb_layers": (
        "Common layers:\n"
        "  F.Cu, B.Cu — Front/back copper (signal + power traces)\n"
        "  F.SilkS, B.SilkS — Silkscreen text/graphics\n"
        "  F.Mask, B.Mask — Solder mask\n"
        "  F.Paste, B.Paste — Solder paste\n"
        "  F.Fab, B.Fab — Fabrication drawings\n"
        "  F.Courtyard, B.Courtyard — Component clearance zones\n"
        "  Edge.Cuts — Board outline\n"
        "  In1.Cu, In2.Cu, ... — Inner copper layers (if multi-layer)\n\n"
        "Use board layer string names in all tool calls."
    ),

    "footprints": (
        "Footprints are physical component representations on the PCB.\n"
        "Key properties:\n"
        "  reference — Designator (R1, C1, U1, J1, etc.)\n"
        "  value — Component value or part name\n"
        "  position — (x, y) in mm\n"
        "  orientation — Rotation in degrees\n"
        "  layer — F.Cu (front) or B.Cu (back)\n\n"
        "Use get_footprints() to list all footprints.\n"
        "Use move_footprint(reference, position) to reposition."
    ),

    "tracks": (
        "Tracks are copper traces connecting pads.\n"
        "Properties: start, end, width (mm), layer, net.\n"
        "Common widths: 0.25mm (signal), 0.5mm (power), 1.0mm+ (high current).\n\n"
        "Use create_track(start, end, layer, net, width) to add traces.\n"
        "The net parameter must match an existing net name exactly."
    ),

    "vias": (
        "Vias connect traces between layers.\n"
        "Properties: position, net, drill diameter, outer diameter.\n"
        "Standard via: 0.3mm drill, 0.6mm diameter.\n\n"
        "Use create_via(position, net) to add vias."
    ),

    "zones": (
        "Zones are copper fill areas (ground planes, power planes).\n"
        "Defined by net assignment, layer, and outline polygon.\n"
        "After creating or modifying zones, call refill_zones().\n\n"
        "Use create_zone(net, layer, outline) and refill_zones()."
    ),

    "nets": (
        "Nets are electrical connections between pads.\n"
        "Named by their schematic label (e.g., GND, +3V3, SDA).\n"
        "Or auto-generated (e.g., Net-(U1-Pad5)).\n"
        "Use get_nets() to list all nets.\n"
        "Net names must match exactly when creating tracks/vias/zones."
    ),

    "components": (
        "Schematic components use Library:Symbol format.\n"
        "Common symbols:\n"
        "  Device:R — Resistor\n"
        "  Device:C — Capacitor\n"
        "  Device:LED — LED\n"
        "  power:GND — Ground symbol\n"
        "  power:+3V3 — 3.3V power symbol\n"
        "  power:+5V — 5V power symbol\n"
        "  Connector_Generic:Conn_01x04 — 4-pin connector\n\n"
        "Use add_component(lib_id, reference, value, position) to place.\n"
        "Position is in mm from top-left of schematic sheet."
    ),

    "wiring": (
        "Schematic wiring connects component pins.\n"
        "Two approaches:\n"
        "  add_wire_between_pins(ref1, pin1, ref2, pin2) — auto-routes\n"
        "  add_wire(start, end) — manual wire placement\n\n"
        "Use list_component_pins(reference) to find pin numbers and positions.\n"
        "Pins are numbered as strings (e.g., '1', '2')."
    ),

    "labels": (
        "Labels name nets in schematics.\n"
        "  add_label(text, position) — local label (same sheet)\n"
        "  add_global_label(text, position) — global label (cross-sheet)\n\n"
        "Labels at the same position as a wire endpoint connect to that wire.\n"
        "Multiple labels with the same text form the same net."
    ),

    "footprint_libraries": (
        "Footprint libraries are directories of .kicad_mod files.\n"
        "System libraries: /usr/share/kicad/footprints/\n"
        "Format: LibraryName.pretty/FootprintName.kicad_mod\n"
        "Common libraries: Resistor_SMD, Capacitor_SMD, Package_SO, "
        "Connector_PinHeader_2.54mm, Package_QFP"
    ),

    "symbol_libraries": (
        "Symbol libraries are .kicad_sym files.\n"
        "System libraries: /usr/share/kicad/symbols/\n"
        "Reference format: Library:Symbol (e.g., Device:R)\n"
        "Common libraries: Device, power, Connector_Generic, MCU_Microchip, "
        "Regulator_Linear, Amplifier_Operational"
    ),

    "drc": (
        "Design Rules Check validates PCB against manufacturing constraints.\n"
        "Common violations: clearance, minimum track width, unconnected pads,\n"
        "drill size, silk-over-pad, courtyard overlap.\n"
        "Use run_drc(pcb_path) to check. Returns JSON report."
    ),

    "erc": (
        "Electrical Rules Check validates schematic connectivity.\n"
        "Common violations: unconnected pins, conflicting pin types,\n"
        "missing power flags, duplicate references.\n"
        "Use run_erc(sch_path) to check. Returns JSON report."
    ),

    "export": (
        "Export formats available via kicad-cli:\n"
        "  PCB: SVG, PDF, Gerber, drill files, STEP (3D), DXF, IPC-2581\n"
        "  Schematic: SVG, PDF, BOM, netlist\n"
        "Use export_svg() for visualization.\n"
        "Use run_drc()/run_erc() for validation."
    ),
}


def lookup(topic: str | None = None) -> str:
    """Look up a manual topic. Returns the content or the index."""
    if topic is None or topic == "":
        return TOPICS["index"]
    key = topic.lower().strip()
    if key in TOPICS:
        return TOPICS[key]
    return f"Unknown topic '{topic}'. {TOPICS['index']}"

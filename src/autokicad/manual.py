"""Static reference content for the manual() tool."""

TOPICS = {
    "index": (
        "Available topics: units, pcb_layers, footprints, tracks, vias, zones, "
        "nets, components, wiring, labels, schematic_layout, drc, erc, export, "
        "footprint_libraries, symbol_libraries, coordinate_system, "
        "workflow, batch_operations, library_search, "
        "module_graph, module_workflow, placement, "
        "routing, board_management, kicad_actions"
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

    "schematic_layout": (
        "Preferred workflow for building schematics from specs:\n\n"
        "1. place_symbol_block(lib_id, ref, value, x, y, pin_nets, margin)\n"
        "   - Places component + wire stubs + net labels in one call\n"
        "   - pin_nets is a JSON object: {\"1\": \"VCC\", \"2\": \"GND\", ...}\n"
        "   - Returns bounding_box for collision-free placement of next block\n"
        "   - Wire stubs auto-orient: left/right pins get horizontal stubs,\n"
        "     top/bottom pins get vertical stubs\n"
        "   - label_margin_mm (default 7) controls stub length\n\n"
        "2. add_schematic_box(title, x, y, w, h, color)\n"
        "   - Dashed rectangle + title for subsystem grouping\n"
        "   - Use bounding_box from place_symbol_block with padding\n"
        "   - Colors: grey, red, blue, green, purple, orange\n\n"
        "3. add_note(text, x, y)\n"
        "   - Grey italic text annotation (no electrical effect)\n"
        "   - Use for PCB placement guidance: 'C1: near U2 pin 24'\n\n"
        "Typical sequence:\n"
        "  load_schematic → place_symbol_block (repeated) →\n"
        "  add_schematic_box (per subsystem) → add_note → save_schematic"
    ),

    "workflow": (
        "End-to-end PCB design workflow:\n\n"
        "0. MODULE GRAPH (recommended, see manual('module_workflow'))\n"
        "   define_module (×N) → connect_modules → save_module_graph\n"
        "   This captures design intent that drives both schematic and placement.\n\n"
        "1. SCHEMATIC\n"
        "   load_schematic → place_symbol_block (per component, per module) →\n"
        "   add_schematic_box (per module) → add_note → save_schematic\n\n"
        "2. FOOTPRINT ASSIGNMENT\n"
        "   search_footprints('*pattern*') to find footprint names.\n"
        "   batch_assign_footprints({'R1': 'Lib:FP', ...}) for bulk assignment.\n"
        "   get_footprint_info('Lib:FP') to check pad layout/orientation.\n"
        "   save_schematic() when done.\n\n"
        "3. PCB IMPORT\n"
        "   User runs 'Update PCB from Schematic' in KiCAD PCB editor.\n"
        "   (Not yet automatable via MCP.)\n\n"
        "4. PCB LAYOUT\n"
        "   derive_placement_constraints() → optimize_placement(constraints_json).\n"
        "   Or batch_move_footprints([...]) for manual coarse placement.\n"
        "   render_pcb() to visualize.\n\n"
        "5. ROUTING (see manual('routing'))\n"
        "   autoroute() — full pipeline: DSN export → Freerouting → SES import.\n"
        "   Or create_track / create_via for manual routing.\n"
        "   Or export_dsn + manual Freerouting + import_ses for control.\n\n"
        "6. VALIDATION\n"
        "   run_drc() / run_erc() → fix violations → re-check.\n"
        "   export_svg() for visual review.\n\n"
        "ITERATING (see manual('board_management'))\n"
        "   save_checkpoint() before risky operations.\n"
        "   delete_all_tracks() to wipe routing and re-route.\n"
        "   delete_tracks_by_net(['VCC']) for selective re-routing.\n"
        "   revert_board() to reload from last save."
    ),

    "batch_operations": (
        "Batch tools for efficient bulk operations:\n\n"
        "batch_move_footprints(moves_json)\n"
        "  Move multiple footprints in one commit.\n"
        "  moves_json: [{\"reference\": \"R1\", \"x_mm\": 100, \"y_mm\": 50,\n"
        "                \"orientation_deg\": 90}, ...]\n\n"
        "batch_assign_footprints(assignments_json)\n"
        "  Assign footprints to multiple schematic components.\n"
        "  assignments_json: {\"R1\": \"Resistor_SMD:R_0805...\", ...}\n\n"
        "Use batch tools instead of repeated single calls — they are\n"
        "significantly faster and produce cleaner undo history."
    ),

    "library_search": (
        "Tools for finding symbols and footprints:\n\n"
        "search_footprints(pattern, library?)\n"
        "  Glob search across footprint libraries.\n"
        "  Examples: '*0805*HandSolder', 'USB_C*', 'SOT-23*'\n"
        "  Optional library filter: 'Resistor_SMD', 'Connector_USB'\n\n"
        "search_symbols(pattern, library?)\n"
        "  Glob search across symbol libraries.\n"
        "  Examples: 'TP405*', '*Pico*', 'DW01*'\n\n"
        "get_footprint_info(lib_id)\n"
        "  Returns pad positions, names, sizes, and bounding box.\n"
        "  Use to check connector orientation before placement,\n"
        "  or verify pad names match schematic pin numbers."
    ),

    "export": (
        "Export formats available via kicad-cli:\n"
        "  PCB: SVG, PDF, Gerber, drill files, STEP (3D), DXF, IPC-2581\n"
        "  Schematic: SVG, PDF, BOM, netlist\n"
        "Use export_svg() for visualization.\n"
        "Use run_drc()/run_erc() for validation."
    ),

    "module_graph": (
        "The MODULE GRAPH is the design-intent layer that sits above both\n"
        "schematics and PCB layout.  It describes a circuit as functional\n"
        "modules (groups of components) connected through named ports.\n\n"
        "WHY: The schematic's netlist tells you which pins connect.  The\n"
        "module graph tells you WHY they connect — which components form a\n"
        "functional group, what role each passive serves, and which bypass\n"
        "cap belongs near which IC.  This intent drives placement quality.\n\n"
        "STRUCTURE:\n"
        "  ModuleGraph\n"
        "    modules: [Module]        — functional blocks\n"
        "    connections: [Connection] — inter-module net links\n"
        "    board_width/height_mm    — board dimensions\n\n"
        "  Module\n"
        "    name         — human-readable (e.g. 'Display Interface')\n"
        "    components   — [ModuleComponent] with ref, symbol, role, etc.\n"
        "    ports        — [Port] named connection points to other modules\n"
        "    placement    — spatial hints (board_edge, board_side, proximity)\n\n"
        "COMPONENT ROLES:\n"
        "  anchor     — main IC or connector, placement centre of the module\n"
        "  active     — secondary IC (ESD protection, level shifter)\n"
        "  passive    — resistor, cap, inductor (general purpose)\n"
        "  bypass     — decoupling cap — use 'near' + 'max_distance_mm'\n"
        "  connector  — board-edge connector (gets edge constraint)\n"
        "  mechanical — mounting hole, standoff (locked in place)\n\n"
        "PORT DIRECTIONS: in, out, bidir, power\n\n"
        "PROXIMITY CONSTRAINTS:\n"
        "  Any component with role='bypass' and a 'near' field gets a\n"
        "  proximity constraint in the SA optimizer.  Example:\n"
        "    {ref: 'C1', role: 'bypass', near: 'U1', max_distance_mm: 3}\n"
        "  This ensures C1 is placed within 3mm of U1.\n\n"
        "The module graph is persisted as a .modules.json file alongside\n"
        "the KiCAD project.  It can be authored from a spec (forward path)\n"
        "or extracted from an existing schematic (reverse path)."
    ),

    "module_workflow": (
        "Module-graph-driven design workflow:\n\n"
        "1. DEFINE MODULES\n"
        "   Read the spec.  For each functional block, call define_module()\n"
        "   with the IC (role=anchor), its passives (role=passive/bypass),\n"
        "   and named ports for inter-module connections.\n\n"
        "   Example — a battery monitor:\n"
        "     define_module('Battery Monitor', components=[\n"
        "       {ref:'R3', symbol:'Device:R', value:'100k', role:'passive',\n"
        "        purpose:'upper divider'},\n"
        "       {ref:'R4', symbol:'Device:R', value:'100k', role:'passive',\n"
        "        purpose:'lower divider'},\n"
        "       {ref:'C7', symbol:'Device:C', value:'100nF', role:'bypass',\n"
        "        near:'R3', max_distance_mm:5, purpose:'ADC filter'}],\n"
        "       ports=[{name:'VSYS', net:'VSYS', direction:'power'},\n"
        "              {name:'SENSE', net:'VBAT_SENSE', direction:'out'}])\n\n"
        "2. CONNECT MODULES\n"
        "   Call connect_modules() with port-to-port links.\n"
        "   Shared nets are matched by port name across modules.\n\n"
        "3. SET BOARD SIZE\n"
        "   set_board_size(width_mm, height_mm)\n\n"
        "4. REVIEW\n"
        "   get_module_graph() to inspect the design.\n"
        "   save_module_graph('project.modules.json') to persist.\n\n"
        "5. GENERATE SCHEMATIC\n"
        "   For each module: load_schematic → place_symbol_block per\n"
        "   component → add_schematic_box around the module → add_note\n"
        "   with placement guidance → save_schematic.\n\n"
        "6. DERIVE CONSTRAINTS AND PLACE\n"
        "   derive_placement_constraints() → returns constraints_json.\n"
        "   optimize_placement(constraints_json=...) → SA arranges components\n"
        "   respecting module grouping, bypass proximity, and edge constraints.\n\n"
        "7. ITERATE\n"
        "   render_pcb() to visualise.  Adjust constraints.  Re-run SA.\n"
        "   Human fine-tunes in KiCAD GUI.  Use Ctrl+Z to undo SA results."
    ),

    "routing": (
        "AUTOROUTING PIPELINE\n\n"
        "The preferred routing workflow uses Freerouting via a fully automated\n"
        "pipeline that requires no AppImage pcbnew or manual file management.\n\n"
        "ONE-STEP: autoroute(max_passes=20, nets_to_route?)\n"
        "  1. Exports board to Specctra DSN via IPC (reads live board state)\n"
        "  2. Runs Freerouting CLI (headless, ~30s for typical boards)\n"
        "  3. Imports routed traces from .ses file via IPC (single commit)\n"
        "  4. Refills copper zones\n"
        "  Result: board has routed traces, visible immediately in KiCAD.\n"
        "  Entire operation is undo-able with Ctrl+Z.\n\n"
        "PARTIAL RE-ROUTE:\n"
        "  delete_tracks_by_net('[\"VCC\",\"SDA\"]') — erase problem nets\n"
        "  autoroute(nets_to_route='[\"VCC\",\"SDA\"]') — re-route just those\n"
        "  Existing traces for other nets are preserved (locked in DSN).\n\n"
        "MANUAL CONTROL:\n"
        "  export_dsn(output_path, nets_to_route?) — just export DSN\n"
        "  import_ses(ses_path) — just import SES results\n"
        "  create_track / create_via — surgical manual routing\n\n"
        "NOTES:\n"
        "  - Freerouting respects copper zones (ground pours)\n"
        "  - Expect a few unrouted nets on dense 2-layer boards\n"
        "  - After routing, always run_drc() to check for violations\n"
        "  - Use render_pcb() to visually inspect the result"
    ),

    "board_management": (
        "BOARD STATE MANAGEMENT\n\n"
        "Tools for managing board state during iterative design:\n\n"
        "CHECKPOINTS:\n"
        "  save_checkpoint(label?) — save timestamped copy to .checkpoints/\n"
        "  save_board() — save to current file\n"
        "  revert_board() — reload from last saved file (instant in GUI)\n\n"
        "TRACK MANAGEMENT:\n"
        "  delete_all_tracks() — wipe all routing, keep placement + zones\n"
        "  delete_tracks_by_net('[\"net1\",\"net2\"]') — selective wipe\n"
        "  get_tracks() — list all tracks with net/layer/width\n"
        "  get_vias() — list all vias with net/position/size\n\n"
        "TYPICAL ITERATION PATTERN:\n"
        "  save_checkpoint('pre-routing') — safety net\n"
        "  autoroute() — run the autorouter\n"
        "  run_drc() — check for issues\n"
        "  render_pcb() — visual review\n"
        "  # Found an issue? Fix and re-route:\n"
        "  delete_all_tracks() — wipe routing\n"
        "  # fix schematic/footprint/placement...\n"
        "  autoroute() — re-route from scratch\n\n"
        "RECOVERY:\n"
        "  revert_board() reloads from the last save_board() call.\n"
        "  To restore a checkpoint, copy it over the main .kicad_pcb\n"
        "  file and call revert_board()."
    ),

    "kicad_actions": (
        "KICAD GUI ACTIONS (via run_kicad_action tool)\n\n"
        "Name format: 'app.ToolClass.actionName'\n\n"
        "SILENT ACTIONS (no dialog, instant return):\n"
        "  pcbnew.ZoneFiller.zoneFillAll       Fill all copper zones (B)\n"
        "  pcbnew.ZoneFiller.zoneUnfillAll     Unfill all zones (Ctrl+B)\n"
        "  common.Control.save                 Save board (Ctrl+S)\n"
        "  common.Interactive.undo             Undo (Ctrl+Z)\n"
        "  common.Interactive.redo             Redo (Ctrl+Y)\n"
        "  common.Control.zoomFitScreen        Zoom to fit\n"
        "  common.Control.zoomRedraw           Force redraw\n"
        "  pcbnew.Control.showRatsnest         Toggle ratsnest display\n"
        "  pcbnew.Control.flipBoard            Toggle front/back view\n"
        "  pcbnew.GlobalEdit.updateFootprints  Update FPs from library\n"
        "  pcbnew.Autoplacer.autoplaceOffboard Autoplace off-board FPs\n"
        "  pcbnew.Generator.regenerateAll      Regenerate all generators\n"
        "  pcbnew.Control.repairBoard          Repair board\n"
        "  pcbnew.EditorControl.lock           Lock selected items\n"
        "  pcbnew.EditorControl.unlock         Unlock selected items\n"
        "  common.Control.updateSchematicFromPCB  Push changes to schematic\n\n"
        "MODAL ACTIONS (open a dialog, block IPC until dismissed):\n"
        "  common.Control.updatePcbFromSchematic  Update PCB from schematic (F8)\n"
        "  pcbnew.EditorControl.exportSpecctraDSN Export Specctra DSN\n"
        "  pcbnew.EditorControl.importSpecctraSession  Import Specctra SES\n"
        "  pcbnew.DRCTool.runDRC               Run DRC\n"
        "  pcbnew.GlobalEdit.cleanupTracksAndVias  Cleanup dialog\n\n"
        "NOTE: Modal actions require GUI interaction (click button/close\n"
        "dialog) before IPC resumes. Use xdotool for automation."
    ),

    "placement": (
        "SA PLACEMENT OPTIMIZER\n\n"
        "optimize_placement() uses simulated annealing to arrange components\n"
        "on the PCB, minimising total estimated wire length (HPWL) subject to\n"
        "constraints.  Based on TimberWolf (1985) and SA-PCB (OpenROAD).\n\n"
        "INPUTS:\n"
        "  constraints_json — from derive_placement_constraints() or manual:\n"
        "    locked:    components that cannot move (mounting holes)\n"
        "    edge:      components aligned to board edge (connectors)\n"
        "    side:      front/back board side constraint\n"
        "    rotation:  allowed angles per component ([0], [0,180], etc.)\n"
        "    groups:    proximity groups (anchor + members + max distance)\n"
        "    net_weights: HPWL multiplier for critical nets\n\n"
        "  candidates — number of independent SA runs (best wins, default 3)\n"
        "  seed       — random seed for reproducibility\n\n"
        "OUTPUTS:\n"
        "  Scorecard: before/after HPWL, improvement %, overlap status.\n"
        "  No raw geometry — positions are applied directly via IPC.\n"
        "  User sees the result in KiCAD immediately.  Ctrl+Z to undo.\n\n"
        "PIPELINE WITH MODULE GRAPH:\n"
        "  define_module (×N) → connect_modules → derive_placement_constraints\n"
        "  → optimize_placement(constraints_json=...)\n\n"
        "PIPELINE WITHOUT MODULE GRAPH:\n"
        "  Write constraints_json manually → optimize_placement(constraints_json)"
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

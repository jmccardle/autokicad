# AutoKiCAD Copilot

Interactive co-pilot for KiCAD PCB and schematic design with Claude.

## Architecture

```
Claude Code --stdio--> MCP Server (venv Python 3.11)
                         |--kipy (NNG socket)--> KiCAD 10 PCB Editor (live)
                         |--kicad-sch-api------> .kicad_sch files (file-based)
                         |--subprocess---------> kicad-cli (exports, DRC, ERC)
```

## Two Interaction Modes

**PCB (live, 2-way)**: `kipy` connects to running KiCAD via IPC API at
`/tmp/kicad/api.sock`. Changes appear immediately in the GUI.

**Schematic (file-based)**: `kicad-sch-api` reads/writes `.kicad_sch` files.
After mutations, `save_schematic()` is required, then the user must reload
in eeschema (File > Revert).

## Setup

- KiCAD 10.0.0 AppImage: `~/.appimage/kicad-10.0.0-x86_64.AppImage`
- Enable API server in KiCAD: Preferences > Plugins > Enable API server
- Open PCB editor for PCB tools to work
- `kicad-cli` wrapper: `./kicad-cli`
- MCP config: `.mcp.json` (auto-discovered by Claude Code)

## MCP Tools (52)

**PCB Inspection**: `get_board_state`, `get_footprints`, `get_nets`, `get_tracks`, `get_vias`, `get_selection`, `render_pcb`
**PCB Mutation**: `move_footprint`, `batch_move_footprints`, `flip_footprint`, `create_track`, `create_via`, `refill_zones`, `save_board`
**Board Management**: `revert_board`, `save_checkpoint`, `delete_all_tracks`, `delete_tracks_by_net`
**GUI Actions**: `update_pcb_from_schematic`, `run_kicad_action`
**Routing**: `export_dsn`, `import_ses`, `autoroute`
**Module Graph**: `define_module`, `connect_modules`, `get_module_graph`, `remove_module`, `save_module_graph`, `load_module_graph`, `set_board_size`, `derive_placement_constraints`
**PCB Placement**: `optimize_placement`
**Schematic Inspection**: `load_schematic`, `get_schematic_state`, `list_component_pins`
**Schematic Mutation**: `add_component`, `add_wire_between_pins`, `add_wire`, `add_label`, `assign_footprint`, `batch_assign_footprints`, `save_schematic`
**Schematic Layout**: `place_symbol_block`, `add_schematic_box`, `add_note`
**Library Search**: `search_footprints`, `search_symbols`, `get_footprint_info`
**Export/Validation**: `run_drc`, `run_erc`, `export_svg`
**Reference**: `manual`

## End-to-End Workflow

0. **Module Graph**: `define_module` (per functional block) →
   `connect_modules` → `save_module_graph`
   Captures design intent (component roles, bypass proximity, edge constraints).
1. **Schematic**: `load_schematic` → `place_symbol_block` (per component)
   → `add_schematic_box` (per module) → `add_note` → `save_schematic`
2. **Footprints**: `search_footprints` to find names →
   `batch_assign_footprints` → `save_schematic`
3. **PCB Import**: `update_pcb_from_schematic` (triggers F8 dialog,
   auto-clicks "Update PCB" and closes via xdotool)
4. **Layout**: `derive_placement_constraints` → `optimize_placement` for
   SA-based coarse placement → manual fine-tune → `render_pcb` to review
5. **Routing**: `autoroute` (one-step: DSN export → Freerouting → SES import
   → zone refill) or `create_track`/`create_via` for manual routing
6. **Validation**: `run_drc`/`run_erc` → fix → re-check
7. **Iterate**: `save_checkpoint` → fix issues → `delete_all_tracks` →
   re-route → `revert_board` if needed

## Autorouting Pipeline

`autoroute(max_passes, nets_to_route?)` runs the full pipeline:
1. Export board to Specctra DSN via IPC (no AppImage/pcbnew needed)
2. Run Freerouting CLI headless
3. Import routed traces from .ses via IPC (single undo-able commit)
4. Refill copper zones

**Partial re-route**: `delete_tracks_by_net('["VCC"]')` then
`autoroute(nets_to_route='["VCC"]')` — re-routes only specified nets,
existing traces for other nets are locked in the DSN file.

**Manual control**: `export_dsn` and `import_ses` are available separately.

Freerouting binary: `~/Downloads/freerouting-2.0.1-linux-x64/bin/freerouting`

## Board Management

- `save_checkpoint(label)` — timestamped copy to `.checkpoints/` dir
- `revert_board()` — reload from last saved file (instant in GUI)
- `delete_all_tracks()` — wipe routing, keep placement + zones
- `delete_tracks_by_net(nets)` — selective trace removal

## Schematic Layout Style

`place_symbol_block` places each component with wire stubs and net labels
auto-arranged by pin exit direction (uses actual KiCAD pin rotation data).
Returns bounding box for collision-free placement of subsequent blocks.

`pin_nets` is a JSON object mapping pin numbers to net names.  Pins sharing
the same net name across different blocks are automatically connected.

## Batch Operations

Prefer batch tools over repeated single calls:
- `batch_move_footprints` — single commit for all moves, much faster
- `batch_assign_footprints` — assign all footprints in one call

## Library Search

- `search_footprints("*0805*HandSolder")` → find footprint lib_ids
- `search_symbols("TP405*")` → find symbol lib_ids
- `get_footprint_info("Lib:FP")` → pad positions, bounding box, pad names

## Module Graph

The module graph is the design-intent layer above schematics and placement.
It describes a circuit as functional modules (IC + passives) connected through
named ports.  See `manual('module_graph')` and `manual('module_workflow')`.

**Component roles**: anchor (main IC), active (secondary IC), passive,
bypass (decoupling cap with `near` + `max_distance_mm`), connector, mechanical.

**Constraint derivation**: `derive_placement_constraints()` translates module
structure into SA constraints — locked mechanicals, edge-aligned connectors,
rotation restrictions, proximity groups for bypass caps.

**Persistence**: `.modules.json` files alongside the KiCAD project.

## SA Placement Optimizer

`optimize_placement` runs simulated annealing to arrange components on the
board, minimising total estimated wire length (HPWL) subject to constraints.

The LLM provides a constraint JSON (locked, edge, side, rotation, groups,
net_weights) — all geometry is extracted internally from the live board.
The tool returns a scorecard (before/after HPWL, improvement %, overlap status)
with no raw geometry exposed to the LLM.

Results are applied live via IPC (with undo support) or written to disk.

CLI alternative: `python scripts/sa_place.py --ipc --constraints c.json --apply`

Architecture: `src/autokicad/placer/` — model.py (data), extract.py (kipy→JSON),
optimizer.py (SA engine, no kipy dependency), apply.py (JSON→kipy).

## KiCAD 10 kicad_symdir Compatibility

The MCP server patches kicad-sch-api at startup to handle KiCAD 10's
`.kicad_symdir` directory format (one file per symbol).  Standard
`Library:Symbol` lib_ids work transparently, including symbol inheritance
(e.g., `RaspberryPi_Pico_W` extends `RaspberryPi_Pico`).

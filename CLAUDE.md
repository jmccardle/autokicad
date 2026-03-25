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

## MCP Tools (22)

**PCB Inspection**: `get_board_state`, `get_footprints`, `get_nets`, `get_tracks`, `get_selection`, `render_pcb`
**PCB Mutation**: `move_footprint`, `create_track`, `create_via`, `refill_zones`, `save_board`
**Schematic Inspection**: `load_schematic`, `get_schematic_state`, `list_component_pins`
**Schematic Mutation**: `add_component`, `add_wire_between_pins`, `add_wire`, `add_label`, `save_schematic`
**Export/Validation**: `run_drc`, `run_erc`, `export_svg`
**Reference**: `manual`

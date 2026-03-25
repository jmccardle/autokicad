# autokicad — Notes

## Environment

- **KiCAD 8.0.7** currently installed via Debian backports (apt) — **upgrading to 9+**
- **Python 3.11.2** (system)
- venv at `./venv` with pcbnew SWIG bindings symlinked in
- Symbol libraries: `/usr/share/kicad/symbols/` (223 libs)
- Footprint libraries: `/usr/share/kicad/footprints/` (146 libs)
- KiCAD config: `~/.config/kicad/8.0/`
- KiCAD data: `~/.local/share/kicad/8.0/`
- Plugin dirs (all empty): `~/.local/share/kicad/8.0/plugins/`, `~/.local/share/kicad/8.0/scripting/plugins/`
- Existing projects to test with: `~/Design/simplebot/` (48 schematic components), diffdrive board (44 footprints, 502 tracks, 58 nets)

## Upgrade Path

| Method | Version | Notes |
|--------|---------|-------|
| **bookworm-backports** | 9.0.7 | `apt install -t bookworm-backports kicad` — easiest, system-integrated |
| **AppImage** | 10.0.0 | Available now from kicad.org — bleeding edge, released 2026-03-20 |
| **Flatpak** | 9.0.8 | Sandbox may complicate IPC socket access — avoid for dev work |

**Decision: upgrade via backports to 9.0.7.** Native .deb, system-integrated, IPC API available.

## Installed Libraries (venv)

### pcbnew (SWIG bindings, v8.0.7) — WORKS

Symlinked from `/usr/lib/python3/dist-packages/{pcbnew.py,_pcbnew.so}`.

Headless (no GUI needed). Full PCB manipulation:
- `CreateEmptyBoard()`, `LoadBoard(path)`, `SaveBoard(path, board)`
- `FOOTPRINT`, `PAD`, `PCB_TRACK`, `PCB_VIA`, `ZONE`, `PCB_TEXT`, `PCB_SHAPE`
- `FootprintLoad(lib_path, name)` — loads from `.pretty` dirs on disk
- `board.GetFootprints()`, `board.GetTracks()`, `board.Zones()`, `board.GetNetsByName()`
- `ActionPlugin` base class for KiCAD GUI plugins (needs running KiCAD)
- Coordinate system: nanometers internally, `FromMM()`/`ToMM()` for conversion

**Limitations:**
- Deprecated (removal planned for KiCAD 11)
- PCB editor only — no schematic bindings
- API surface is C++-shaped (SWIG-generated), not Pythonic
- No event/change observer mechanism for headless use
- `GetBoard()` / `Refresh()` only work inside running KiCAD scripting console

### kicad-sch-api (v0.5.6) — WORKS

Full schematic creation and manipulation, offline (no KiCAD needed):
- `create_schematic()`, `load_schematic(path)`, `sch.save_as(path)`
- `sch.components.add('Device:R', reference='R1', value='10k', at=(x, y))`
- `sch.add_wire_between_pins('R1', '1', 'C1', '1')`
- `sch.list_component_pins(ref)` — returns pin numbers and positions
- `sch.add_wire()`, `sch.add_label()`, `sch.add_global_label()`
- `sch.add_sheet()`, `sch.add_sheet_pin()` — hierarchical design
- `sch.validate()`, `sch.run_erc()`, `sch.export_bom()`, `sch.export_netlist()`
- `sch.set_title_block()`, `sch.set_paper_size()`
- Round-trip verified: create → save → load → inspect

Generates KiCAD 9.0-format S-expression files (version 20250114). KiCAD 8 opens these fine.

**Limitations:**
- Symbol library search (`search_symbols()`) returns empty — needs config for library paths
- No live connection to running KiCAD — file-based only
- Component positions use grid units that don't always match the `at=` parameter

### kicad-skip (v0.2.5) — WORKS (for schematics)

S-expression parser for `.kicad_sch` and `.kicad_pcb` files:
- `Schematic(path)` — reads schematic, provides `.symbol`, `.label`, `.wire`, etc.
- `PCB(path)` — reads PCB files
- Lower-level than kicad-sch-api — works with S-expression tree directly
- Tab completion friendly, regex search, element cloning/movement
- `Symbol(path)` for symbol libraries did NOT work (AttributeError on `.kicad_sym` files)

### mcp[cli] (v1.26.0) — INSTALLED

MCP SDK for building the server. Same as autofreecad uses.

### kicad-cli (system, v8.0.7) — WORKS

Headless CLI:
- `kicad-cli pcb export {drill,dxf,gerber,gerbers,glb,ipc2581,pdf,pos,step,svg,vrml}`
- `kicad-cli sch export {bom,dxf,hpgl,netlist,pdf,ps,python-bom,svg}`
- `kicad-cli pcb drc` — Design Rules Check
- `kicad-cli sch erc` — Electrical Rules Check
- `kicad-cli fp export` — Footprint export (SVG)

## To Install After Upgrade

### kicad-python (official IPC API bindings, v0.6.0)

Requires KiCAD 9.0+. Pure network client — installs in our venv, connects to running
KiCAD via Unix domain socket at `/tmp/kicad/api.sock` (NNG + protobuf). Does NOT need
to share KiCAD's Python. Dependencies: `protobuf`, `pynng`.

```python
from kipy import KiCad
kicad = KiCad()          # connects to running instance via default socket
board = kicad.get_board() # live board state
```

Capabilities:
- Live connection to running KiCAD PCB editor
- Real-time PCB manipulation with immediate UI updates
- Transaction control, selection management
- Footprint placement, track routing, zone management
- **PCB-only** — no schematic operations (see below)

Environment variables (set automatically for plugins launched by KiCAD):
- `KICAD_API_SOCKET` — socket path
- `KICAD_API_TOKEN` — auth token

Enable in KiCAD: Preferences > Plugins > Enable API server.

## Schematic API Status (verified 2026-03-24)

**There is no live schematic API in any KiCAD version, including 10.0.0.**

- Eeschema has **no Python scripting console** (only pcbnew does)
- The IPC API has **no interactive schematic operations** — only batch export jobs (KiCAD 10)
- Protobuf stubs for schematic types exist in the source but are essentially empty
- kicad-python has **zero schematic classes**
- Jon Evans (API author): won't release schematic API until eeschema internals stabilize
  (they're "less stable" with "important changes happening with regards to sheet storage")
- Postponed past KiCAD 10, no timeline given

Sources: KiCAD dev mailing list (May 2025), forum moderator confirmation, GitLab issue #2077.

**Implication**: Schematic interaction is file-based only. kicad-sch-api is the best tool
for this. Claude edits `.kicad_sch`, user reloads in eeschema.

## Architecture: autokicad (KiCAD 9+)

| Aspect | autofreecad | autokicad |
|--------|-------------|-----------|
| PCB communication | Custom TCP addon ↔ MCP server | **kicad-python via IPC API** (NNG socket) — no custom bridge needed |
| Live PCB sync | Addon runs inside FreeCAD | kicad-python talks to running KiCAD natively |
| Schematic | N/A | **kicad-sch-api** (offline file manipulation) + user reload |
| Change detection | DocumentObserver → `get_changes()` | **TBD** — IPC API may have notifications; else poll board state |
| Screenshots | FreeCADGui.saveImage() | kicad-cli pcb/sch export svg/pdf |
| Escape hatch | `execute_code()` in FreeCAD namespace | kicad-python raw API calls, or kicad-cli |
| Export/validation | N/A | kicad-cli (DRC, ERC, Gerber, BOM, PDF, STEP, etc.) |

### Two interaction modes

**PCB (live, 2-way)**:
- kicad-python connects to running KiCAD PCB editor via IPC API
- MCP tools map to kicad-python operations (place footprint, route trace, etc.)
- Board state readable at any time — Claude can inspect what user has done
- Changes appear immediately in the GUI
- Closest to autofreecad model

**Schematic (file-based, 1.5-way)**:
- kicad-sch-api reads/writes `.kicad_sch` files directly
- Claude's edits require user to reload in eeschema (Ctrl+Shift+R or File > Revert)
- User's edits require user to save before Claude can see them
- kicad-cli sch export for PDF/SVG preview, ERC validation
- Not truly live, but functional — schematic design is inherently more deliberate anyway

## Existing MCP Servers (prior art)

Five known implementations, all with different tradeoffs:
- **mixelpixx/KiCAD-MCP-Server** — 122 tools, hybrid SWIG+IPC+kicad-skip. Most comprehensive.
- **Seeed-Studio/kicad-mcp-server** — 39 tools, kicad-cli based. Headless/CI focused.
- **lamaalrajih/kicad-mcp** — Analysis/visualization. Most GitHub stars.
- **circuit-synth/mcp-kicad-sch-api** — 9 schematic tools via kicad-sch-api.
- **muammar-yacoob/kicad-mcp** — TypeScript, workflow-oriented, mock implementation.

None of them achieve the autofreecad-style live 2-way interaction. They're all either read-only analysis tools or offline file manipulators.

## Status (2026-03-24)

- KiCAD 10.0.0 AppImage installed at `~/.appimage/kicad-10.0.0-x86_64.AppImage`
- kicad-python v0.6.0 installed, IPC connection verified (live board read works)
- MCP server built: 21 tools across PCB inspection/mutation, schematic inspection/mutation, export/validation
- Tested: get_board_state, get_footprints, get_nets, load_schematic, list_component_pins all working
- `.mcp.json` configured for Claude Code autodiscovery

## Next Steps

1. Test PCB mutation tools live (move_footprint, create_track, create_via)
2. Investigate change detection (can we poll board state to detect user edits?)
3. Add more footprint library tools (search, place from library)
4. Consider auto-screenshot via kicad-cli SVG export after mutations
5. Test schematic mutation round-trip (add component, wire, save, verify in eeschema)

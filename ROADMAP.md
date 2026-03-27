# AutoKiCAD Roadmap

## Goal

Full autonomous pipeline from design intent to validated PCB — with the
ability to jump back to any phase, revise, and re-advance.  The MCP system
should be able to step through every phase without manual GUI interaction,
diagnose issues via DRC + image exports, and make targeted corrections.

```
Module Graph → Schematic → Footprints → PCB Import → Coarse Placement →
  Autorouting → Zone Fill → DRC + Visual Review → Fix →
    ↑                                                  │
    └──────── selective revert to any phase ←───────────┘
```

---

## Phase 1: Wire up existing kipy capabilities

These are already available in the kipy IPC API but not exposed as MCP tools.
Pure wiring work — no new algorithms, no external dependencies.

### 1.1 Board revert

`board.revert()` reloads the board from the last saved file.  Combined with
save checkpoints, this gives us arbitrary rollback.

**MCP tool:** `revert_board()`
**kipy:** `Board.revert()` — sends `RevertDocument` proto command.

### 1.2 Save checkpoints

`board.save_as(path)` writes the board to a new file without changing the
active document.  Use timestamped filenames for checkpoint history.

**MCP tool:** `save_checkpoint(label?)` — saves to
`<project_dir>/.checkpoints/<timestamp>_<label>.kicad_pcb`.
Returns the checkpoint path for later restore.

### 1.3 Delete all tracks and vias

Wipe routing while preserving placement.  Essential for re-running
autorouter after fixing a schematic/footprint issue.

**MCP tool:** `delete_all_tracks()`
**kipy:** `board.remove_items(board.get_tracks() + board.get_vias())`

### 1.4 Delete tracks by net

Selective re-routing: erase traces for specific nets, re-route just those.

**MCP tool:** `delete_tracks_by_net(net_names)`
**kipy:** `GetItemsByNet` proto command filters tracks/vias by net code.
Then `board.remove_items(filtered)`.

### 1.5 Get vias

We expose `get_tracks` but not vias separately.

**MCP tool:** `get_vias()`
**kipy:** `board.get_vias()` — already available.

### 1.6 Run GUI actions

`kicad.run_action(action_name)` triggers arbitrary KiCAD tool actions.
Need to enumerate available actions in a live KiCAD instance to find:
- "Update PCB from Schematic" (netlist update)
- DSN export (unlikely, but worth checking)
- Any other automatable steps

**Research task:** Connect to live KiCAD, enumerate action names, document
which ones are useful.  `run_action` is marked unstable — action names may
change between KiCAD versions.

**MCP tool:** `run_kicad_action(action)` — thin wrapper, for power users.

---

## Phase 2: DSN export (eliminate AppImage pcbnew dependency)

Currently DSN export requires `pcbnew.ExportSpecctraDSN()` which only works
through the AppImage's bundled Python — fragile `LD_LIBRARY_PATH` dance,
breaks when mount point changes, can't run concurrently with KiCAD GUI.

### 2.1 Write our own DSN exporter from IPC data

All the data Freerouting needs is available through kipy:

| DSN section | kipy source |
|---|---|
| Board outline (`boundary`) | `board.get_shapes()` on Edge.Cuts layer |
| Components + padstacks | `board.get_footprints()` + `board.get_pads()` |
| Pad shapes | `board.get_pad_shapes_as_polygons()` |
| Net definitions | `board.get_nets()` |
| Net classes (clearances) | `board.get_netclass_for_nets()` |
| Layer stackup | `board.get_stackup()` |
| Existing tracks/vias | `board.get_tracks()` + `board.get_vias()` |

**Output:** Specctra DSN text file compatible with Freerouting.

**Implementation:** `src/autokicad/routing/dsn_export.py`
- Pure Python, no pcbnew dependency
- Read all board data via kipy IPC
- Emit DSN S-expression format
- Handle padstack definitions (SMD pads, through-hole, thermal pads)
- Include design rules (clearance, trace width, via size) from net classes
- Preserve existing routed traces as "wiring" section (partial re-route)

**DSN format reference:** Specctra Design Language specification.
Key sections: `parser`, `resolution`, `unit`, `structure` (layers, boundary,
rules), `placement` (components), `library` (padstacks), `network` (nets,
classes), `wiring` (existing traces).

**MCP tool:** `export_dsn(output_path?, nets_to_route?)` — export full board
or specific nets for partial re-routing.

### 2.2 Write our own SES importer via IPC

SES (Specctra Session) files contain routed wires and vias as coordinate
lists.  Instead of `pcbnew.ImportSpecctraSES()`, parse the text and apply
via `create_track`/`create_via`.

**Implementation:** `src/autokicad/routing/ses_import.py`
- Parse SES S-expression (session → routes → network_out → net → wire/via)
- Convert wire polylines to track segments
- Convert via locations to via placements
- Apply to board via kipy IPC within a single commit (undo support)

**MCP tool:** `import_ses(ses_path)` — parse and apply routed traces.

### 2.3 Unified autoroute tool

Combine DSN export, Freerouting subprocess, and SES import into one tool.

**MCP tool:** `autoroute(max_passes=20, nets?)`
1. `export_dsn()` → temp .dsn file
2. Run `freerouting -de input.dsn -do output.ses -mp {max_passes}`
3. `import_ses()` → apply traces via IPC
4. `board.refill_zones()` — re-pour ground planes
5. Return routing summary (routed/unrouted nets, pass count)

**Partial re-route:** `autoroute(nets=["VCC", "SDA"])` — only export/route
specified nets, preserving existing routing for everything else.

---

## Phase 3: "Update PCB from Schematic" automation — DONE

**Status:** Implemented via `update_pcb_from_schematic` MCP tool.

### What we found

1. **kipy `run_action()` bug**: The method never set `cmd.action` on the proto
   message — every call sent an empty string.  Monkey-patched in `pcb_client.py`.

2. **Action name format**: `"app.ToolClass.actionName"` — e.g.
   `"common.Control.updatePcbFromSchematic"`, `"pcbnew.ZoneFiller.zoneFillAll"`.
   Discovered from KiCAD 10 source (`pcbnew/tools/pcb_actions.cpp`).

3. **kicad-cli**: No netlist update subcommand.  Only drc, export, import
   (non-KiCAD formats), render, upgrade.

### How it works

`common.Control.updatePcbFromSchematic` fires the F8 dialog.  It's modal —
blocks the IPC socket until dismissed.  Solution:

1. Send action in a background thread (IPC blocks)
2. Poll with `xdotool search --name "Update PCB from Schematic"`
3. `xdotool key Return` — clicks "Update PCB" (default button)
4. `xdotool key Escape` — closes the results dialog
5. Reconnect IPC via `pcb_client.reset()`

Tested live: dialog appears, parts import correctly, dialog closes, IPC
recovers.  Fully autonomous from the MCP caller's perspective.

### Other useful actions discovered (silent, no dialog)

All tested RAS_OK against live KiCAD 10:

| Action | Description |
|---|---|
| `pcbnew.ZoneFiller.zoneFillAll` | Fill all zones (B) |
| `pcbnew.ZoneFiller.zoneUnfillAll` | Unfill all zones |
| `common.Control.save` | Save (Ctrl+S) |
| `common.Interactive.undo` | Undo (Ctrl+Z) |
| `common.Interactive.redo` | Redo (Ctrl+Y) |
| `common.Control.zoomFitScreen` | Zoom to fit |
| `common.Control.zoomRedraw` | Force redraw |
| `pcbnew.Control.showRatsnest` | Toggle ratsnest |
| `pcbnew.Control.flipBoard` | Toggle front/back view |
| `pcbnew.GlobalEdit.updateFootprints` | Update FPs from library |
| `pcbnew.Autoplacer.autoplaceOffboard` | Autoplace off-board FPs |
| `pcbnew.Generator.regenerateAll` | Regenerate generators |
| `pcbnew.Control.repairBoard` | Repair board |
| `pcbnew.EditorControl.lock` | Lock selected |
| `pcbnew.EditorControl.unlock` | Unlock selected |
| `common.Control.updateSchematicFromPCB` | Push changes to schematic |

---

## Phase 4: Diagnostic visualization

The MCP system needs to *see* what it's doing.  Current `render_pcb` gives
a full-board screenshot; we need targeted views for diagnosing specific
issues.

### 4.1 Region-focused SVG export

Crop export to a bounding box around specific components or board regions.
Useful for reviewing dense areas, connector pin assignments, or specific
module placement.

**MCP tool:** `export_svg(region?, components?, layers?)`
- `region`: bbox in mm `[x1, y1, x2, y2]`
- `components`: list of refs → auto-compute bbox with margin
- `layers`: subset of layers to render

### 4.2 Net-highlighted export

Emphasize specific nets in the export — thicker traces, contrasting colors,
or isolated layer view.  Critical for diagnosing routing issues.

**Implementation options:**
- `kicad-cli` layer filtering (render only specific copper + overlay)
- Post-process SVG to highlight net elements (add CSS classes by net name)
- Use `board.set_editor_appearance_settings()` to temporarily change display
  settings, render, then restore

### 4.3 Ratsnest rendering

After coarse placement, before routing, the ratsnest (unrouted connections)
is the key diagnostic view.  Options:
- Use `render_pcb` with ratsnest visible (toggle via
  `set_editor_appearance_settings`)
- Generate our own ratsnest SVG from net/pad data (we already compute HPWL
  in the SA placer — rendering the actual rat lines is trivial)

### 4.4 DRC result visualization

`run_drc` returns violation text.  Overlay violation markers on an SVG
export for spatial context — "where are the clearance violations?"

---

## Phase 5: Pipeline orchestration

With phases 1-4 implemented, build the meta-tool that manages the full
pipeline state and enables revert-to-any-phase.

### 5.1 Pipeline state tracking

Track which phase each component/net has reached:

```
Phase 0: Module graph defined
Phase 1: Schematic placed
Phase 2: Footprint assigned
Phase 3: Imported to PCB
Phase 4: Coarse placement done
Phase 5: Routed
Phase 6: DRC clean
```

Persist as `.pipeline_state.json` alongside the project.

### 5.2 Selective revert

**MCP tool:** `revert_to_phase(phase, scope?)`
- `revert_to_phase("routing")` — delete all tracks/vias, keep placement
- `revert_to_phase("placement")` — delete tracks, re-run SA placement
- `revert_to_phase("footprints", components=["R1","R2"])` — unassign
  footprints for specific components, re-search and re-assign
- `revert_to_phase("schematic", modules=["power"])` — re-generate
  schematic for one module

Each revert saves a checkpoint first, so it's always recoverable.

### 5.3 Re-advance

After a revert, re-run all subsequent phases automatically:
- Fix a footprint → re-assign → re-import to PCB → re-place → re-route → re-DRC
- Fix a net in the schematic → re-import → keep placement → delete affected
  net traces → re-route just those nets → re-DRC

The module graph makes this tractable: changes to one module only require
re-routing nets that touch that module, not the entire board.

---

## Phase 6: tscircuit integration (conditional)

Evaluate after phases 1-5 are solid.  Only integrate components that fill
gaps our pipeline can't address natively.

### 6.1 Capacity autorouter (BLOCKED)

tscircuit's `@tscircuit/capacity-autorouter` takes `SimpleRouteJson` and
returns routed traces.  MIT licensed, ~500ms, multi-layer.

**Blocker:** No copper zone awareness.  Cannot route around ground pour,
which is the default design pattern for our boards (bilateral ground pour).
Freerouting handles this; the capacity autorouter does not.

**Revisit when:** tscircuit adds zone/keepout support, or for boards
without ground pour (single-sided, no-fill designs).

### 6.2 DSN converter

tscircuit's `dsn-converter` package converts Circuit JSON ↔ DSN/SES.
Not useful for our workflow — we work with KiCAD board state, not Circuit
JSON.  Our own DSN exporter (Phase 2) is the right path.

### 6.3 SPICE simulation

`circuit-json-to-spice` + `ngspice` or `spicey` (pure JS).
Currently limited to R, C, BJT — not useful for our MCU-based designs.

**Revisit when:** Component support covers voltage regulators, op-amps,
and other analog building blocks we actually use.

### 6.4 Freerouting CLI wrapper

tscircuit's `freerouting` npm package wraps Freerouting via Docker + REST
API.  Our direct subprocess call (`freerouting -de ... -do ...`) is simpler
and has fewer dependencies.  No benefit to switching.

---

## Implementation priority

```
Phase 1 (quick wins)        ██░░░░░░░░  ~2 sessions
Phase 2 (DSN/SES)           ████░░░░░░  ~3-4 sessions
Phase 3 (PCB import)        ██░░░░░░░░  ~1-2 sessions (if run_action works)
                             ████████░░  ~5+ sessions (if direct netlist apply)
Phase 4 (visualization)     ███░░░░░░░  ~2-3 sessions
Phase 5 (orchestration)     ████░░░░░░  ~3-4 sessions
Phase 6 (tscircuit)         ░░░░░░░░░░  on hold
```

Phase 1 unblocks iterative workflow immediately.
Phase 2 is the critical path — eliminates AppImage dependency, enables
autonomous routing.
Phase 3 closes the last manual gap.
Phases 4-5 make the autonomous loop actually useful.

---

## kipy IPC API reference (discovered capabilities)

Documented here for implementation reference — these are available in kipy
v0.5+ against KiCAD 10's IPC API.

### Board methods (high-level Python)

| Method | Description |
|---|---|
| `board.revert()` | Reload from last saved file |
| `board.save()` | Save to current file |
| `board.save_as(path, overwrite, include_project)` | Save copy to new path |
| `board.remove_items(items)` | Delete items by BoardItem list |
| `board.remove_items_by_id(ids)` | Delete items by KIID |
| `board.get_tracks()` | All tracks |
| `board.get_vias()` | All vias |
| `board.get_zones()` | All zones |
| `board.get_pads()` | All pads |
| `board.get_shapes()` | All graphic shapes (inc. Edge.Cuts outline) |
| `board.get_footprints()` | All footprints with positions |
| `board.get_nets()` | All nets |
| `board.get_items(types)` | Items filtered by KiCadObjectType |
| `board.get_as_string()` | Full board as S-expression string |
| `board.get_selection_as_string()` | Selected items as S-expression |
| `board.get_netclass_for_nets(nets)` | Net class assignments |
| `board.get_stackup()` | Layer stackup |
| `board.get_pad_shapes_as_polygons()` | Pad outlines as polygon vertices |
| `board.refill_zones()` | Re-pour all copper zones |
| `board.get_origin()` / `set_origin()` | Board origin |
| `board.get_active_layer()` / `set_active_layer()` | Layer switching |
| `board.get_editor_appearance_settings()` | Display settings |
| `board.set_editor_appearance_settings()` | Modify display (ratsnest, etc.) |
| `board.create_items(items)` | Create items from proto |
| `board.update_items(items)` | Modify existing items |
| `board.interactive_move(items)` | Start interactive move in GUI |
| `board.hit_test(point)` | Find item at coordinate |

### Proto-level commands (not yet wrapped in high-level API)

| Command | Description |
|---|---|
| `GetItemsByNet(net_codes, types)` | Filter items by net — tracks/vias for specific nets |
| `ParseAndCreateItemsFromString(contents)` | Create items from S-expression text |
| `SaveDocumentToString()` | Serialize board to S-expression string |
| `RunAction(action)` | Trigger KiCAD tool action by name (unstable API) |
| `RefreshEditor()` | Force GUI redraw |
| `InteractiveMoveItems(item_ids)` | Start interactive move |
| `GetItemsByNetClass(net_class, types)` | Filter items by net class |

### KiCadObjectType enum (for filtering)

```
KOT_PCB_TRACE, KOT_PCB_VIA, KOT_PCB_PAD, KOT_PCB_FOOTPRINT,
KOT_PCB_ZONE, KOT_PCB_SHAPE, KOT_PCB_TEXT, KOT_PCB_DIMENSION,
KOT_PCB_GROUP, KOT_PCB_FIELD, KOT_PCB_ARC
```

### Schematic object types (for future schematic IPC work)

```
KOT_SCH_SYMBOL, KOT_SCH_PIN, KOT_SCH_LINE, KOT_SCH_LABEL,
KOT_SCH_GLOBAL_LABEL, KOT_SCH_HIER_LABEL, KOT_SCH_JUNCTION,
KOT_SCH_FIELD, KOT_SCH_SHEET, KOT_SCH_SHEET_PIN, KOT_SCH_SHAPE,
KOT_SCH_TEXT, KOT_SCH_TEXTBOX, KOT_SCH_NO_CONNECT,
KOT_SCH_DIRECTIVE_LABEL, KOT_SCH_BUS_WIRE_ENTRY, KOT_SCH_BUS_BUS_ENTRY
```

Note: Schematic commands proto exists (`schematic_commands_pb2`) but is
currently empty — KiCAD 10's IPC API only covers the PCB editor.  Schematic
IPC may come in future KiCAD versions.

---

## Open questions

1. **What KiCAD actions are available via `run_action`?**  Need to enumerate
   with a live instance.  Particularly: netlist update, DSN export, zone
   operations.

2. **Does `kicad-cli` support netlist update?**  Check `kicad-cli pcb --help`
   for any "update from schematic" or "import netlist" subcommand.

3. **Partial DSN export fidelity:** Can Freerouting handle a DSN file with
   only some nets listed for routing while preserving existing traces?  The
   Specctra spec supports a `wiring` section for pre-routed traces — need
   to confirm Freerouting respects it.

4. **SES import precision:** Do Freerouting's output coordinates match
   KiCAD's grid exactly, or will there be floating-point drift?  Our
   `create_track` calls use mm — verify coordinate alignment.

5. **Concurrent IPC + file access:** If we `save_as` to a checkpoint while
   KiCAD has the board open, are there file locking issues?  The `save_as`
   proto docs suggest it saves a copy without affecting the active document,
   but needs verification.

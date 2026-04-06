# Autokicad - Inventory Report (2026-04-05)

## Summary

AutoKiCAD is a Model Context Protocol (MCP) co-pilot server that gives Claude Code direct, live control over KiCAD 10 PCB and schematic design. It exposes 52 MCP tools covering the entire PCB design workflow: schematic creation and editing, footprint search and assignment, live PCB manipulation via IPC (kipy), simulated-annealing component placement, Freerouting-based autorouting, DRC/ERC validation, and SVG/checkpoint export. A "Module Graph" abstraction sits above the raw schematic to capture design intent (functional blocks, bypass cap proximity rules, edge constraints), which the SA optimizer then translates into placement constraints automatically. A recent experimental branch explores using the same infrastructure to generate KiCAD keyboard layout proposals and investigate circuit-JSON/SPICE conversion.

## Technologies & Libraries

- **Python 3.11** with setuptools
- **MCP (mcp[cli] >=1.26.0)** — stdio MCP server protocol
- **kicad-python (kipy, >=0.6.0)** — IPC API client for live KiCAD PCB editor (NNG socket)
- **kicad-sch-api (>=0.5.6)** — file-based schematic read/write (.kicad_sch)
- **numpy (>=1.24)** — used in SA placement optimizer
- **Freerouting CLI** — external autorouter (headless, via subprocess)
- **kicad-cli** — KiCAD command-line tool (exports, DRC, ERC)
- **xdotool** — X11 automation for triggering KiCAD GUI dialogs
- **KiCAD 10.0.0 AppImage** — target application
- Bundled subprojects: `tscircuit`, `tscircuit-autorouter`, `circuit-json`, `circuit-json-to-spice` (untracked)

## Timeline of Work

- **Started**: March 24, 2026 (initial commit: live PCB + file-based schematic co-pilot)
- **Core tool development**: March 24–27, 2026 — routing pipeline, SA placement, hierarchical placer, board management tools, GUI action automation
- **Most recent work**: April 4, 2026 — QWERTY keyboard layout proposals (a distinct use case explored using the PCB tooling)
- **9 total commits** over approximately 11 days of active work

## Current State

- **Functional**: The MCP server is runnable and the core tool suite (52 tools) is implemented. The SA placement optimizer, autorouting pipeline (DSN export → Freerouting → SES import), and schematic tools are all described as working.
- **Uncommitted changes**: Yes — `src/autokicad/mcp_server.py`, `src/autokicad/pcb_client.py`, `src/autokicad/routing/dsn_export.py`, and `src/autokicad/routing/ses_import.py` are modified. Several large untracked directories exist: `circuit-json/`, `circuit-json-to-spice/`, `notes/`, `scripts/`, `skill/`, `tscircuit/`, `tscircuit-autorouter/`.
- **Active branch**: `master`
- **Last worked on**: Keyboard layout generation (a pivot/experiment), with ongoing routing DSN/SES work uncommitted.

## Successes

- Full end-to-end PCB design pipeline implemented as MCP tools — from design-intent module graph through schematic, footprint assignment, placement, routing, and DRC validation.
- Simulated annealing placement optimizer with constraint derivation from module graph (no raw geometry exposed to the LLM — clean abstraction).
- Autorouting pipeline integrated with Freerouting CLI; partial re-route by net is supported.
- KiCAD 10 `.kicad_symdir` format patched transparently at startup.
- Batch operations for footprint assignment and component movement minimize round-trips.
- `place_symbol_block` auto-arranges wire stubs by pin exit direction using real KiCAD pin rotation data.

## Open Items / Failures

- Routing DSN export and SES import have uncommitted modifications — the autorouting pipeline may have known issues currently being fixed.
- The large set of untracked directories (tscircuit, circuit-json, etc.) suggests active exploration of integrating with the tscircuit ecosystem and SPICE simulation, but none of this is committed.
- ROADMAP.md describes many more planned phases (Specctra DSN native export, annotation, multi-sheet schematics, test-point generation, BOM, Gerber export, 3D preview) that are not yet implemented.
- The keyboard layout work (latest commit) is a significant context switch from PCB co-piloting and is unintegrated into the core project.
- No README.md in the root — the CLAUDE.md serves as the primary documentation.
- No tests committed.

## Long-term Vision

The goal is a fully autonomous PCB design pipeline where Claude can take a natural-language design brief, build a schematic, assign footprints, place components optimally, route all nets, validate with DRC/ERC, and iterate on failures — all without manual GUI interaction. The module graph abstraction is key: it allows the LLM to reason about functional intent (power domains, bypass cap placement, connector edge alignment) rather than raw coordinates. Long-term, this would enable rapid PCB prototyping driven entirely by conversation with Claude.

## Portfolio Fit

AutoKiCAD is a technically ambitious project demonstrating EDA (Electronic Design Automation) domain knowledge combined with LLM tooling expertise. It requires understanding KiCAD internals, IPC protocols, graph-based design representations, and optimization algorithms (simulated annealing). The clean LLM-facing abstraction (module graph → constraints → SA optimizer) shows strong API design thinking. Skills demonstrated: Python MCP server development, EDA tooling, algorithm implementation (SA), domain modeling, and creative application of LLM tool use to a specialized engineering workflow.

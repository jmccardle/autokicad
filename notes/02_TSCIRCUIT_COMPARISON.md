# AutoKiCAD MCP vs tscircuit: Deep Comparison Report

## Executive Summary

**AutoKiCAD** is a live MCP bridge — Claude talks directly to a running KiCAD 10
instance via IPC (PCB) and file manipulation (schematic). The human sees changes
in real-time in KiCAD's GUI and retains full manual control.

**tscircuit** is a code-first EDA — circuits are React/TSX source code compiled
to an intermediate format (`circuit-json`), with integrated autorouting,
simulation, and export to KiCad/Gerber/SPICE. The human works in a text editor
and a web-based preview, not in KiCad directly.

They solve the same problem (AI-assisted PCB design) from opposite directions.
They are **complementary, not competitive** — tscircuit can fill gaps in our
pipeline, and our MCP can fill gaps in theirs.

---

## Architecture Comparison

```
AUTOKICAD                              TSCIRCUIT
─────────                              ─────────
Claude ──MCP──> Python server           Claude ──Skill──> tsci CLI
                  │                                        │
                  ├─ kipy ──> KiCAD 10 (live PCB)          ├─ @tscircuit/core (React fiber)
                  ├─ kicad-sch-api ──> .kicad_sch           │     ↓
                  └─ kicad-cli ──> exports/DRC/ERC          ├─ circuit-json (intermediate)
                                                           │     ↓
Human sees: KiCAD GUI (immediate)       Human sees:        ├─ autorouter
                                        tsci dev (web)     ├─ circuit-to-svg
                                        or snapshots       ├─ circuit-json-to-kicad
                                                           ├─ circuit-json-to-gerber
                                                           └─ circuit-json-to-spice
```

| Dimension | AutoKiCAD MCP | tscircuit |
|-----------|--------------|-----------|
| **Paradigm** | GUI-first, AI-augmented | Code-first, preview-verified |
| **Source of truth** | KiCAD native files | TypeScript/JSX source |
| **PCB editing** | Live IPC to running KiCAD | Compile TSX → circuit-json → export |
| **Schematic editing** | File-based (.kicad_sch) | TSX → circuit-json → .kicad_sch |
| **Human interaction** | KiCAD GUI (full EDA) | Text editor + web preview |
| **AI interface** | 33 MCP tools (structured) | CLI commands + file I/O |
| **Routing** | Manual / Freerouting (external) | Built-in capacity-mesh autorouter |
| **Simulation** | None | SPICE (ngspice + pure-JS) |
| **DRC** | KiCAD's native DRC via kicad-cli | Basic `tsci check` (limited) |
| **Visualization for AI** | `render_pcb` (screenshot) | `tsci snapshot` (SVG renders) |
| **3D** | KiCAD's 3D viewer | Built-in glTF/WebGL |

---

## Capability Gap Analysis

### What tscircuit has that we lack

#### 1. Integrated Autorouter (HIGH VALUE)
Our current routing story is weak: manual `create_track`/`create_via` calls or
the Freerouting DSN export/import dance. tscircuit's `@tscircuit/capacity-autorouter`
is a 14-stage pipeline that runs in <500ms:

- Capacity mesh decomposition → MST net ordering → A* pathfinding → high-density
  trace solver → trace simplification
- Multi-layer support (2/4/6/8 layers) with automatic via placement
- 50-200 parallel attempts with shuffle seeds, best-first allocation
- Input: `SimpleRouteJson` (obstacles + connections + bounds)
- Output: `SimplifiedPcbTraces` (wire segments + vias)

**Integration opportunity**: Convert our KiCAD board state → SimpleRouteJson →
run autorouter → convert traces back to KiCAD `create_track`/`create_via` calls.
This would give us a **JS-native autorouter we can call programmatically** without
the Freerouting subprocess + DSN file dance.

#### 2. Circuit Simulation (MEDIUM VALUE)
We have zero simulation capability. tscircuit offers:

- `circuit-json-to-spice`: Generates ngspice-compatible netlists
- `@tscircuit/ngspice-spice-engine`: Full ngspice wrapper
- `spicey`: Pure JS SPICE (no native deps, runs in browser/Node)
- Supports: DC sweep, transient analysis, AC analysis
- Currently limited components: R, C, BJT (early stage)

**Integration opportunity**: Export netlist from KiCAD → circuit-json → SPICE →
run simulation → report results to Claude. Would enable "what happens if I
change R1 to 10k?" type queries.

#### 3. Programmatic Circuit Definition (MEDIUM VALUE)
tscircuit's TSX syntax is genuinely powerful for AI-generated designs:

```tsx
<board width={50} height={30}>
  <chip name="U1" footprint="soic8" />
  <resistor name="R1" resistance="10k" footprint="0805" />
  <trace from=".U1 > .pin1" to=".R1 > .pin1" />
</board>
```

This is **more natural for an LLM** than our sequence of MCP tool calls. The
entire circuit is a single coherent document rather than 50+ individual API calls.

#### 4. Rich Intermediate Format (MEDIUM VALUE)
`circuit-json` (146 element types) is a well-typed universal representation:
- Source components (design intent)
- PCB elements (physical layout)
- Schematic elements (visual diagram)
- CAD components (3D models)
- Simulation elements (SPICE config)

Everything cross-referenced by ID. Full Zod validation. This is significantly
richer than passing data through KiCAD's file formats.

#### 5. SVG/3D Visualization Pipeline (LOW-MEDIUM VALUE)
- `circuit-to-svg`: Renders schematics and PCBs as SVG
- `circuit-json-to-gltf`: 3D board visualization
- Web-based interactive viewers (schematic, PCB, 3D)

Our `render_pcb` gives Claude a screenshot; tscircuit's SVG pipeline could
provide **structured visual output** that's easier to reason about.

#### 6. Component Search (LOW VALUE)
- `tsci search --jlcpcb`: Search JLCPCB/LCSC parts database
- `tsci search --kicad`: Search KiCAD library
- Integrated `jlcsearch` with constraint matching

We already have `search_symbols` and `search_footprints` against local KiCAD
libs, so this is incremental.

---

### What we have that tscircuit lacks

#### 1. Live GUI Feedback (HIGH VALUE)
Our changes appear **instantly** in KiCAD's GUI. The human can zoom, pan, inspect
layer stackups, measure distances, run interactive DRC — all the things a
professional EDA does. tscircuit's web preview is limited by comparison.

#### 2. Full KiCAD DRC/ERC (HIGH VALUE)
We run KiCAD's production-grade DRC via `kicad-cli`. tscircuit's `tsci check`
is basic — no copper clearance, no zone fill, no impedance checks.
`circuit-json-to-kicad` doesn't even generate copper pour zones.

#### 3. Real-time Bi-directional Editing (HIGH VALUE)
The human can manually adjust placement, add zones, tweak traces in KiCAD while
Claude works alongside. tscircuit is code-only — any manual adjustment must be
expressed in TSX.

#### 4. Production-Ready Output (MEDIUM VALUE)
KiCAD's native Gerber/drill export is battle-tested for fabrication.
`circuit-json-to-gerber` exists but has fewer releases and less industry
validation. `circuit-json-to-kicad` doesn't support copper zones, differential
pairs, or board outline via Edge.Cuts.

#### 5. Mature Symbol/Footprint Libraries (MEDIUM VALUE)
We use KiCAD 10's full library (thousands of symbols/footprints with 3D models).
tscircuit has its own footprinter DSL and registry, which is growing but smaller.

---

## The Interesting Integration Points

### A. Use tscircuit's autorouter with our KiCAD pipeline

**The pitch**: After placement in KiCAD, extract board state → convert to
SimpleRouteJson → run capacity-mesh autorouter → inject traces back via
`create_track`/`create_via`.

**What's needed**:
1. `get_board_state` / `get_footprints` / `get_nets` → SimpleRouteJson converter
2. Run `@tscircuit/capacity-autorouter` (pure JS, no subprocess)
3. SimplifiedPcbTraces → `create_track` / `create_via` MCP calls

**Advantages over Freerouting pipeline**:
- No DSN export/import (removes format translation errors)
- Runs in-process (<500ms vs subprocess overhead)
- MIT licensed (Freerouting is GPL)
- Better AI integration (can tune parameters, retry with different seeds)

**Limitations**:
- No copper zones (autorouter doesn't consider ground planes)
- Less mature than Freerouting for complex boards
- Would need SimpleRouteJson ↔ KiCAD board state translation layer

### B. Use tscircuit for initial schematic generation, then import to KiCAD

**The pitch**: Instead of our `place_symbol_block` + `add_wire_between_pins`
sequence (dozens of MCP calls), have Claude write a single TSX file, compile it,
export to KiCAD format, then open in KiCAD for refinement.

**What's needed**:
1. Claude writes `.circuit.tsx` file
2. `tsci build` → circuit.json
3. `circuit-json-to-kicad` → .kicad_sch + .kicad_pcb
4. Open in KiCAD → continue with live MCP tools

**Advantages**:
- Much faster initial design (one file vs 50+ tool calls)
- Better for AI (coherent document vs sequential API)
- Built-in autorouting on first pass
- Type-checked circuit definition

**Limitations**:
- `circuit-json-to-kicad` targets KiCAD 9 format (may need patches for 10)
- No copper zones, differential pairs, or advanced constraints in export
- Loss of fidelity in round-trip (tscircuit → KiCAD → back is lossy)
- Requires Node.js/Bun toolchain alongside our Python venv

### C. Use tscircuit's SPICE pipeline for design validation

**The pitch**: Extract netlist from KiCAD schematic → circuit-json →
`circuit-json-to-spice` → run simulation → report to Claude.

**What's needed**:
1. KiCAD schematic → circuit-json converter (or use `kicad-to-circuit-json`)
2. `circuit-json-to-spice` → SPICE netlist
3. Run ngspice or spicey
4. Parse results, present to Claude

**Current limitation**: `circuit-json-to-spice` only supports R, C, BJT.
Not useful for our Pico W designs yet, but valuable for analog subsections
(power regulators, filters, amplifiers).

### D. Use tscircuit's visualization for agent feedback

**The pitch**: Generate SVG renders of the board state that Claude can analyze
more effectively than bitmap screenshots.

**What's needed**:
1. Board state → circuit-json
2. `circuit-to-svg` → SVG output
3. Feed SVG to Claude (or render to PNG)

**Advantage**: SVG contains structured data (component names, net labels) that
a bitmap doesn't. Claude can potentially reason about topology from SVG better
than from a screenshot.

---

## tscircuit's AI Story vs Ours

### Their approach: Claude Code Skill
- Claude writes/edits TSX circuit files directly
- Runs `tsci build` / `tsci snapshot` / `tsci check` via Bash
- Sees rendered snapshots (SVG images) for visual feedback
- Iterative: write code → build → check → fix → repeat
- **No structured tool interface** — just file I/O and CLI

### Our approach: MCP Server
- Claude calls 33 typed tools with structured parameters
- Live feedback in KiCAD GUI (human sees immediately)
- `render_pcb` for AI visual feedback
- Batch operations for efficiency
- **Structured, validated API** — type-safe parameters and returns

### Comparison

| Aspect | Their Skill | Our MCP |
|--------|------------|---------|
| Speed of initial design | Fast (one file) | Slow (many tool calls) |
| Precision of edits | Rewrite whole sections | Surgical single-component moves |
| Error feedback | Build errors + snapshots | Real-time KiCAD DRC |
| Human collaboration | Weak (code-only) | Strong (live GUI) |
| Iteration speed | Moderate (build cycle) | Fast (instant IPC) |
| Complexity ceiling | Limited by export fidelity | Full KiCAD capability |

---

## Recommended Strategy

### Short-term (immediate value):

1. **Integrate the autorouter** — Write a `SimpleRouteJson` adapter for our
   board state. This is the single highest-value integration. It replaces our
   awkward Freerouting pipeline with an in-process, fast, MIT-licensed router.

### Medium-term (next project):

2. **TSX-first schematic generation** — For new designs, have Claude write a
   tscircuit TSX file, compile to circuit-json, export to KiCAD, then switch
   to live MCP for refinement. Best of both worlds: fast initial generation +
   full KiCAD for polish.

3. **SVG visualization pipeline** — Replace or supplement `render_pcb` with
   `circuit-to-svg` for richer AI feedback during layout iteration.

### Long-term (watch and evaluate):

4. **SPICE simulation** — Monitor `circuit-json-to-spice` component support.
   When it covers our component types, integrate for design validation.

5. **Hybrid workflow** — Explore using tscircuit's `circuit-json` as our
   internal format, with KiCAD as the "rendering backend" via live IPC. This
   would give us the structured data model of tscircuit with the production
   tooling of KiCAD.

---

## Risk Assessment

| Risk | Severity | Mitigation |
|------|----------|------------|
| tscircuit is young (v0.0.x everywhere) | Medium | Pin versions, vendor critical code |
| `circuit-json-to-kicad` doesn't support zones | High | Use for initial gen only, finish in KiCAD |
| Autorouter less proven than Freerouting | Medium | Keep Freerouting as fallback |
| 280 repos = fragmented maintenance | Low | Only depend on core packages |
| KiCAD 10 format compatibility | Medium | Test exports in our KiCAD 10 AppImage |
| Node.js/Bun dependency alongside Python | Low | Subprocess calls, no tight coupling |

---

## Key Repos to Watch

| Repo | Why |
|------|-----|
| `tscircuit/tscircuit-autorouter` | Primary integration target |
| `tscircuit/circuit-json-to-kicad` | KiCAD export fidelity |
| `tscircuit/circuit-json` | Format stability |
| `tscircuit/circuit-json-to-spice` | Simulation maturity |
| `tscircuit/skill` | Their AI workflow evolution |
| `tscircuit/dsn-converter` | Alternative to our DSN pipeline |

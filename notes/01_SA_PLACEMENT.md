# Simulated Annealing Component Placement — Research Notes

Research conducted 2026-03-26 for the AutoKiCAD coarse placement optimizer.

## Problem Statement

Given a PCB with imported but unarranged footprints, find component positions,
orientations, and board sides that minimize total estimated wire length and
maximize routability — subject to user-defined constraints (locked positions,
edge alignment, rotation restrictions, grouping, etc.).

This is NP-complete (reduction from graph partitioning). Simulated annealing
is the proven approach for 20-100 component boards with complex constraints.

---

## Seminal Papers

### Foundational SA

**Kirkpatrick, Gelatt & Vecchi (1983)**
"Optimization by Simulated Annealing," *Science* 220(4598):671-680.
The original SA paper. Drew the analogy between combinatorial optimization and
statistical mechanics. Applied Metropolis acceptance criterion to circuit
placement and TSP.

**Ben-Ameur (2004)**
"Computing the Initial Temperature of Simulated Annealing,"
*Computational Optimization and Applications* 29:369-385.
Method for setting initial temperature to achieve a target acceptance ratio
(typically 80-96%). Iteratively solves for T_0 using cost deltas from random
moves. Used by SA-PCB.

### PCB/VLSI Placement

**Sechen & Sangiovanni-Vincentelli (1985, 1986)** — TimberWolf
"The TimberWolf Placement and Routing Package," *IEEE JSSC* and DAC.
The seminal SA-based standard cell placer. Established:
- HPWL cost function
- Move set: displace + swap (optimal ratio 3:1 to 8:1), mirror on ~10% of denials
- 3-phase geometric cooling: alpha = 0.8 (hot) / 0.95 (medium) / 0.8 (cold)
- Temperature-dependent range limiter (displacement window shrinks with T)
- Two-stage overlap handling (allow then eliminate)
- Inner loop: fixed moves per cell per temperature step

Later refined to 5-phase cooling (SA-PCB implementation):
- T > 50e-3: alpha = 0.985
- T > 10e-3: alpha = 0.9992 (main work phase)
- T > 50e-4: alpha = 0.9955
- T > 10e-4: alpha = 0.9965
- T < 10e-4: alpha = 0.885 (rapid finish)

**Betz & Rose (1997)** — VPR (Versatile Place and Route)
FPGA SA placer. Key contributions to schedule design:
- Initial T = k * stddev(cost) after N random swaps (k=20 for ~96% acceptance)
- Moves per temperature: 10 * N^(4/3)
- Stopping: T < 0.005 * Cost / N_nets
- Adaptive range limiter (rlim): starts at chip dimension, decays with T
- 10% of moves ignore range limit for global escape

**Caldwell, Kahng & Markov (2000)** — Capo
Recursive bisection (partition-based) placer. Showed partitioning alone produces
routable placements. Alternative to pure SA for large designs.

**Chen & Chang (2005, 2006)**
Modern floorplanning using B*-tree representation with fast SA. Three-stage SA
where B*-tree inherently prevents overlap.

### Modern PCB-Specific

**DAC 2024 — "Modern Automatic PCB Placement with Complex Constraints"**
Three techniques: (1) SA-based pad alignment to reduce wire crossings and
enforce spacing, (2) force-directed global placement guided by power circuit
flow anchor points, (3) window-based legalization for overlap removal.
Result: 13.5% routability improvement, 26% runtime reduction vs ePlace-MS.
https://dl.acm.org/doi/10.1145/3649329.3663495

**Zhang et al. (ISPD 2025, Best Paper)** — Cypress
"VLSI-Inspired PCB Placement with GPU Acceleration." Built on DREAMPlace.
Introduces "net crossing" as a PCB-specific routability metric. Uses macro halo
for overlap prevention. 1-19.7x shorter routed tracks, up to 492x speedup.
Open source: https://github.com/NVlabs/Cypress

**DAC 2025 — "Clearance-Constrained PCB Global Placement"**
Two-sided, pad-type-aware density model. Handles irregular outlines via
edge-intersected bin coverage. Hanan-grid legalization.

**HiePlace (IEEE TCAD 2025)**
Hierarchical PCB placement. Clusters components, places at multiple levels.
Addresses component alignment and group proximity.

### Constraint-Specific

**Analog Placement with Symmetry-Island Formulation (IEEE TCAD)**
Groups symmetric module pairs into connected placement units. Guarantees close
proximity and reduces search space. Relevant to differential pair placement.
https://ieeexplore.ieee.org/document/4957593/

**TCG-S: Symmetry Constraints with Transitive Closure Graphs (ASP-DAC 2005)**
Topological representation where symmetric-feasible sequence pairs account for
arbitrary symmetry groups. SA moves preserve symmetry.

**B*-tree with Boundary Constraints (IEE Proceedings)**
Modules required on specific boundaries get penalty terms; constraint
satisfaction checked each iteration and fixed in linear time.
https://digital-library.theiet.org/doi/10.1049/ip-cds:20020433

---

## Open Source Implementations

### Directly Relevant

**SA-PCB** (The-OpenROAD-Project, C++, BSD-3)
https://github.com/The-OpenROAD-Project/SA-PCB
The most directly relevant existing implementation:
- HPWL + squared overlap area cost with min-max normalization
- Three move types: swap, shift (Gaussian with per-component sigma), rotate
- TimberWolf 5-phase geometric cooling + Modified Lam adaptive alternative
- Ben-Ameur initial temperature (84% acceptance target)
- Boost.Geometry for polygon intersection
- Bookshelf input format; Python wrapper via SWIG
- Last updated 2019. Not maintained.
Best used as: **algorithmic reference** for cost function, cooling schedule,
and normalization strategy. Not directly usable (C++, wrong format).

**Cypress** (NVlabs, C++/Python/CUDA)
https://github.com/NVlabs/Cypress
GPU-accelerated analytical PCB placer. ISPD 2025 Best Paper. Built on
DREAMPlace. Introduces net-crossing metric, macro halo, YAML PCB intermediate
representation with KiCAD translation tools.
Best used as: **reference for net-crossing cost metric**. Overkill for
20-100 component boards (targets large VLSI-scale PCBs).

**RL_PCB** (Python)
https://github.com/LukeVassallo/RL_PCB
RL-based PCB placement with SA baseline evaluation pipeline.
Best used as: **comparison baseline** for SA vs RL approaches.

**FD-Autoplacer** (KiCAD plugin, Python)
https://github.com/JarrettR/FD-Autoplacer
Force-directed placement using spring/charge model. Experimental. No boundary
handling, power nets cause problems, many edge cases.
Best used as: **cautionary example** of force-directed limitations.

**PCBFlow/PCBPlace.py** (Python)
https://github.com/cpldcpu/PCBFlow/blob/main/30_PLACE/PCBPlace.py
SA placer, self-described "very hacky early state." No overlap prevention.
Best used as: **loop structure reference** only.

### General SA

**simanneal** (Python, BSD)
https://github.com/perrygeo/simanneal
Clean ~200-line SA framework. Subclass Annealer, override move() and energy().
Supports incremental cost (move() returns delta). Has auto(minutes=X) for
parameter tuning.
Best used as: **pattern reference** (energy-delta incremental cost). Not as
a dependency — too simple for our needs (no multi-phase cooling, no adaptive
step size).

---

## Libraries Evaluated and Rejected

| Library | Why rejected |
|---------|-------------|
| **simanneal** (v0.5.0, 2019) | Unmaintained 7 years. Linear cooling only — no multi-phase TimberWolf schedule, no adaptive step size, no per-component displacement sigma. The core is ~200 lines; easier to inline the pattern than take a dead dependency. |
| **scipy.optimize.dual_annealing** | Designed for continuous optimization over bounded real variables. Fixed Cauchy-Lorentz visiting distribution — cannot customize move/neighbor function. No discrete/combinatorial support. Cannot express overlap constraints, rotation, or swap moves. Fundamentally wrong abstraction. |
| **optuna** (SA sampler via OptunaHub) | The SA sampler is a user-contributed example, not a core feature. Only supports suggest_float(). Designed for hyperparameter tuning. Adds massive per-trial overhead (database logging, pruning framework) that is pointless for a tight SA inner loop. Wrong paradigm. |
| **josiann** (v1.1.3) | SA for *noisy* cost functions. The noise-handling machinery is irrelevant — PCB placement cost is deterministic. Unnecessary complexity. |
| **pycsa** | Coupled SA (multiple parallel processes with shared acceptance). 9 stars, dead since ~2017. Interesting algorithm but abandoned project. |
| **pygmo** (ESA) | Full metaheuristic framework including SA. Heavy C++ backend dependency. Designed for space mission trajectory optimization. Overkill for our problem. |
| **DREAMPlace** | GPU-accelerated analytical placer. Requires CUDA. The FFT-based density modeling setup overhead exceeds the entire SA runtime for 20-100 components. Designed for VLSI scale (100K+ cells). |
| **OpenROAD (full)** | Entire RTL-to-GDS flow. SA-PCB is the relevant subset, and even that requires C++ build + Bookshelf format translation. |

---

## Performance Benchmarks (Python 3.11, hybrid approach)

Measured on realistic PCB parameters (50 components, 100 nets):

| Approach | 100K iterations | Per iteration |
|----------|----------------|---------------|
| Trivial SA loop (no real cost) | 0.14s | 1.4 us |
| Full NumPy cost every iteration | 73s | 733 us |
| Incremental NumPy cost | 9.6s | 96 us |
| Hybrid: Python HPWL + NumPy overlap | 3.4s | 34 us |
| Pure Python everything | 5.2s | 52 us |

Key finding: NumPy has ~5x overhead on tiny operations (HPWL for a 4-pin net:
5.5 us in NumPy vs 1.1 us in pure Python). Optimal approach is **hybrid**:
pure Python for per-net HPWL (small arrays), NumPy for one-vs-all AABB overlap
(one vectorized broadcast).

### Projected runtimes (hybrid, recommended parameters)

| Components | Moves | Wall clock |
|-----------|-------|------------|
| 20 | ~50K | ~1.5s |
| 50 | ~100K | ~3-4s |
| 100 | ~200K | ~8-10s |

NumPy AABB one-vs-all overlap: 21-30 us for N=20-200. No spatial index needed
at this scale.

---

## Recommended Algorithm Parameters

From SA-PCB and TimberWolf, validated for 20-100 component PCBs:

| Parameter | Value | Source |
|-----------|-------|--------|
| Cost function | HPWL + squared overlap, weighted | SA-PCB |
| Normalization | Min-max from random placement samples | SA-PCB, Ben-Ameur |
| Initial temperature | Ben-Ameur: sample random moves, target 84% acceptance | SA-PCB |
| Cooling schedule | 5-phase geometric (TimberWolf) | Sechen 1985, SA-PCB |
| Moves per temperature | 20*N (N = movable components) | SA-PCB |
| Move mix | 60% translate, 25% swap, 10% rotate, 5% flip | TimberWolf ratio |
| Displacement | Gaussian, per-component sigma, decays with T | SA-PCB |
| Overlap penalty | Squared intersection area | SA-PCB |
| Lambda schedule | Start ~1.0, decay 0.98x per outer iteration | SA-PCB |
| Stop criterion | T < 1e-8 or acceptance < 1% | VPR, SA-PCB |

---

## Constraint Modeling Summary

| Constraint | Model | Type |
|-----------|-------|------|
| Locked position | Exclude from move selection | Hard |
| Edge-aligned | Fix one coordinate to edge; vary other only | Hard |
| Corner-pinned | Pre-placed, excluded entirely | Hard |
| Side-locked | Reject invalid flip moves | Hard |
| Rotation-restricted | Per-component allowed angle set | Hard |
| Grouping/proximity | Distance penalty: max(0, dist - d_max)^2 | Soft |
| Region/zone | Point-in-polygon rejection | Hard |
| Board outline | Bounding-box-in-polygon rejection | Hard |
| Thermal separation | Min-distance penalty | Soft |
| Net weights | 2-5x multiplier on HPWL for critical nets | Soft |

Hard constraints prune the search space (reject invalid moves).
Soft constraints add penalty terms (guide optimization).

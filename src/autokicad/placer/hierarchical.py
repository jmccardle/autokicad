"""Hierarchical placement optimizer.

Three-phase approach:
  Phase 1 — Place module bounding boxes as rigid bodies (K modules → instant)
  Phase 2 — Arrange components within each module's allocated bbox
  Phase 3 — Global refinement with group constraints

Depends on ModuleGraph for module structure and the flat SA optimizer
for the actual annealing at each phase.
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field

from .model import (
    BBox, BoardOutline, Component, ComponentPlacement, Constraints,
    GroupConstraint, NetInfo, PadInfo, PlacementProblem, PlacementResult, Vec2,
)
from .module_graph import ModuleGraph, Module
from .optimizer import SAConfig, optimize


# ── Phase 1: Coarse module placement ─────────────────────────────────

@dataclass
class _ModuleBox:
    """A module treated as a single placeable object."""
    name: str
    refs: list[str]         # component refs in this module
    anchor_ref: str         # the anchor component ref
    w: float                # estimated bounding box width
    h: float                # estimated bounding box height


def _estimate_module_bbox(
    mod: Module,
    comp_map: dict[str, Component],
    margin: float = 2.0,
) -> tuple[float, float]:
    """Estimate the bounding box a module's components will occupy.

    Sums component areas with a packing efficiency factor, then produces
    a roughly square bbox.  Margin adds clearance on each side.
    """
    total_area = 0.0
    max_w = 0.0
    max_h = 0.0
    for mc in mod.components:
        c = comp_map.get(mc.ref)
        if c is None:
            continue
        cw, ch = c.bbox_w, c.bbox_h
        total_area += cw * ch
        max_w = max(max_w, cw)
        max_h = max(max_h, ch)

    if total_area == 0:
        return max_w + 2 * margin, max_h + 2 * margin

    # The anchor dominates; passives pack around it.
    # Use 60% packing efficiency (passives fill gaps around the anchor).
    packed_area = total_area / 0.6
    # Aspect ratio: anchor-driven (use anchor dims as guide)
    anchor = mod.anchor
    ac = comp_map.get(anchor.ref) if anchor else None
    if ac and ac.bbox_w > 0 and ac.bbox_h > 0:
        aspect = ac.bbox_w / ac.bbox_h
    else:
        aspect = 1.0

    h = math.sqrt(packed_area / max(aspect, 0.1))
    w = packed_area / max(h, 0.1)

    # Ensure the bbox is at least as big as the largest component
    w = max(w, max_w) + 2 * margin
    h = max(h, max_h) + 2 * margin
    return round(w, 1), round(h, 1)


def _build_coarse_problem(
    graph: ModuleGraph,
    problem: PlacementProblem,
) -> tuple[PlacementProblem, list[_ModuleBox]]:
    """Build a placement problem where each module is one super-component."""
    comp_map = {c.reference: c for c in problem.components}
    constraints = graph.derive_constraints()

    boxes: list[_ModuleBox] = []
    coarse_comps: list[Component] = []

    for mod in graph.modules:
        refs = [mc.ref for mc in mod.components if mc.ref in comp_map]
        if not refs:
            continue

        anchor = mod.anchor
        anchor_ref = anchor.ref if anchor else refs[0]
        w, h = _estimate_module_bbox(mod, comp_map)

        box = _ModuleBox(
            name=mod.name,
            refs=refs,
            anchor_ref=anchor_ref,
            w=w, h=h,
        )
        boxes.append(box)

        # Use the anchor's current position as starting point
        ac = comp_map.get(anchor_ref)
        cx = ac.x if ac else 45.0
        cy = ac.y if ac else 35.0

        # Create a super-component representing this module
        # Pads: one per inter-module port, at the bbox centre
        pads: list[PadInfo] = []
        for pi, port in enumerate(mod.ports):
            pads.append(PadInfo(
                number=str(pi),
                net=port.net,
                offset_x=0.0,
                offset_y=0.0,
            ))

        coarse_comps.append(Component(
            reference=f"_MOD_{mod.name}",
            value=mod.name,
            footprint="",
            x=cx, y=cy,
            orientation=0.0,
            side="front",
            bbox_w=w, bbox_h=h,
            pads=pads,
        ))

    # Build inter-module nets for the coarse problem
    # A net connects two modules if both have a port on that net
    net_modules: dict[str, list[tuple[str, int]]] = {}  # net → [(mod_ref, pad_idx)]
    for ci, mod in enumerate(graph.modules):
        mod_ref = f"_MOD_{mod.name}"
        for pi, port in enumerate(mod.ports):
            if port.net:
                net_modules.setdefault(port.net, []).append((mod_ref, pi))

    coarse_nets: list[NetInfo] = []
    seen_nets: set[str] = set()
    for net_name, pins in net_modules.items():
        if len(pins) < 2 or net_name in seen_nets:
            continue
        seen_nets.add(net_name)
        # Only create net between distinct modules
        unique_mods = list({ref for ref, _ in pins})
        if len(unique_mods) < 2:
            continue
        net_pins = [(ref, str(pi)) for ref, pi in pins]
        coarse_nets.append(NetInfo(name=net_name, pins=net_pins))

    # Coarse constraints: edge, rotation, locked — all mapped to _MOD_ refs
    coarse_locked = []
    coarse_edge: dict[str, str] = {}
    coarse_rotation: dict[str, list[int]] = {}

    for mod in graph.modules:
        mod_ref = f"_MOD_{mod.name}"
        # If all components in the module are mechanical/locked
        all_locked = all(mc.role == "mechanical" for mc in mod.components)
        if all_locked:
            coarse_locked.append(mod_ref)

        if mod.placement.board_edge:
            coarse_edge[mod_ref] = mod.placement.board_edge
            # Connectors on edges: restrict rotation
            anchor = mod.anchor
            if anchor and anchor.role == "connector":
                if mod.placement.board_edge in ("north", "south"):
                    coarse_rotation[mod_ref] = [0, 180]
                else:
                    coarse_rotation[mod_ref] = [90, 270]

    coarse_constraints = Constraints(
        locked=coarse_locked,
        edge=coarse_edge,
        rotation=coarse_rotation,
    )

    outline = problem.outline
    if graph.board_width_mm and graph.board_height_mm:
        outline = BoardOutline.from_rect(
            0, 0, graph.board_width_mm, graph.board_height_mm
        )

    coarse_problem = PlacementProblem(
        components=coarse_comps,
        nets=coarse_nets,
        outline=outline,
        constraints=coarse_constraints,
    )
    return coarse_problem, boxes


# ── Phase 2: Intra-module placement ──────────────────────────────────

def _build_local_problem(
    mod: Module,
    problem: PlacementProblem,
    module_center_x: float,
    module_center_y: float,
    module_w: float,
    module_h: float,
    rng: random.Random,
) -> PlacementProblem | None:
    """Build a sub-problem for one module's internal component arrangement."""
    comp_map = {c.reference: c for c in problem.components}
    local_comps: list[Component] = []

    # Spread components within the module bbox instead of stacking at centre.
    # Anchor goes at centre; passives are distributed around it.
    anchor = mod.anchor
    anchor_ref = anchor.ref if anchor else None
    n_others = sum(1 for mc in mod.components
                   if mc.ref != anchor_ref and mc.ref in comp_map)
    other_idx = 0

    for mc in mod.components:
        c = comp_map.get(mc.ref)
        if c is None:
            continue

        if mc.ref == anchor_ref:
            # Anchor at module centre
            cx, cy = module_center_x, module_center_y
        else:
            # Distribute others in a ring around the anchor
            if n_others > 0:
                angle = 2 * math.pi * other_idx / n_others
                r = min(module_w, module_h) * 0.3
                cx = module_center_x + r * math.cos(angle)
                cy = module_center_y + r * math.sin(angle)
                # Add jitter to break symmetry
                cx += rng.uniform(-1, 1)
                cy += rng.uniform(-1, 1)
                other_idx += 1
            else:
                cx, cy = module_center_x, module_center_y

        local_comps.append(Component(
            reference=c.reference,
            value=c.value,
            footprint=c.footprint,
            x=cx,
            y=cy,
            orientation=c.orientation,
            side=c.side,
            bbox_w=c.bbox_w,
            bbox_h=c.bbox_h,
            pads=list(c.pads),
        ))

    if len(local_comps) <= 1:
        # Single component — just place at module centre
        if local_comps:
            local_comps[0].x = module_center_x
            local_comps[0].y = module_center_y
        return None

    # Build intra-module nets (nets where both pins are in this module)
    local_refs = {c.reference for c in local_comps}
    local_nets: list[NetInfo] = []
    for net in problem.nets:
        local_pins = [(r, p) for r, p in net.pins if r in local_refs]
        if len(local_pins) >= 2:
            local_nets.append(NetInfo(
                name=net.name, pins=local_pins, weight=net.weight,
            ))

    # The module bbox is the outline for the local problem
    local_outline = BoardOutline.from_rect(
        module_center_x - module_w / 2,
        module_center_y - module_h / 2,
        module_w,
        module_h,
    )

    # Local constraints: anchor stays at centre, bypass caps near their target
    anchor = mod.anchor
    local_locked = []
    local_groups: list[GroupConstraint] = []

    if anchor and anchor.ref in local_refs:
        # Don't lock the anchor — let it move within the bbox.
        # But create proximity constraints for bypass caps.
        pass

    for mc in mod.components:
        if mc.near and mc.max_distance_mm > 0 and mc.near in local_refs:
            local_groups.append(GroupConstraint(
                anchor=mc.near,
                members=[mc.ref],
                max_distance_mm=mc.max_distance_mm,
            ))

    local_constraints = Constraints(
        locked=local_locked,
        groups=local_groups,
    )

    return PlacementProblem(
        components=local_comps,
        nets=local_nets,
        outline=local_outline,
        constraints=local_constraints,
    )


# ── Phase 3: Global refinement ───────────────────────────────────────

def _build_refined_problem(
    problem: PlacementProblem,
    placements: dict[str, ComponentPlacement],
    graph: ModuleGraph,
    module_positions: dict[str, tuple[float, float]],
    module_dims: dict[str, tuple[float, float]],
) -> PlacementProblem:
    """Build a global refinement problem.

    Uses phase 1+2 positions as starting state.  Constraints are RELAXED
    compared to the raw module-graph constraints: module groups use the
    module bbox radius (not the tight default_proximity_mm) so that phase 2's
    intra-module spread is preserved.  Bypass-cap proximity constraints
    are kept.
    """
    import copy
    refined = copy.deepcopy(problem)

    # Apply phase 1+2 positions as starting state
    for c in refined.components:
        p = placements.get(c.reference)
        if p:
            c.x = p.x
            c.y = p.y
            c.orientation = p.orientation
            c.side = p.side

    # Build relaxed constraints that preserve intra-module spread
    base = graph.derive_constraints()
    relaxed_groups: list[GroupConstraint] = []

    for mod in graph.modules:
        anchor = mod.anchor
        if anchor is None or len(mod.components) <= 1:
            continue

        dims = module_dims.get(mod.name)
        if dims:
            # Group radius = half the module bbox diagonal — keeps components
            # within the module's allocated area but doesn't crush them
            mw, mh = dims
            module_radius = math.hypot(mw, mh) / 2
        else:
            module_radius = mod.placement.default_proximity_mm

        members = [mc.ref for mc in mod.components if mc.ref != anchor.ref]
        if members:
            relaxed_groups.append(GroupConstraint(
                anchor=anchor.ref,
                members=members,
                max_distance_mm=module_radius,
            ))

        # Keep tight bypass-cap proximity constraints
        for mc in mod.components:
            if mc.near and mc.max_distance_mm > 0:
                relaxed_groups.append(GroupConstraint(
                    anchor=mc.near,
                    members=[mc.ref],
                    max_distance_mm=mc.max_distance_mm,
                ))

    refined.constraints = Constraints(
        locked=base.locked,
        edge=base.edge,
        side=base.side,
        rotation=base.rotation,
        groups=relaxed_groups,
        net_weights=base.net_weights,
    )
    return refined


# ── Public API ────────────────────────────────────────────────────────

@dataclass
class HierarchicalConfig:
    """Configuration for the three-phase hierarchical optimizer."""
    # Phase 1: coarse module placement (few objects → converges fast)
    phase1_candidates: int = 3
    phase1_max_iters: int = 1500

    # Phase 2: intra-module refinement (2-8 components each)
    phase2_max_iters: int = 1500

    # Phase 3: rigid-body module refinement
    phase3_enabled: bool = True
    phase3_candidates: int = 1
    phase3_max_iters: int = 1000

    seed: int | None = None


@dataclass
class HierarchicalResult:
    """Result of the hierarchical optimizer + legalization."""
    placements: list[ComponentPlacement]
    before_hpwl: float
    after_hpwl: float
    overlap_remaining: bool
    phase1_time: float
    phase2_time: float
    phase3_time: float
    legalize_time: float
    total_time: float
    seed: int
    phase1_modules: int
    phase2_components: int
    legalize_info: dict = field(default_factory=dict)

    def scorecard(self) -> dict:
        sc = {
            "before_hpwl_mm": round(self.before_hpwl, 1),
            "after_hpwl_mm": round(self.after_hpwl, 1),
            "improvement_pct": round(
                (1 - self.after_hpwl / max(self.before_hpwl, 1e-6)) * 100, 1
            ),
            "overlap_remaining": self.overlap_remaining,
            "components_placed": len(self.placements),
            "phase1_modules": self.phase1_modules,
            "phase1_time": round(self.phase1_time, 2),
            "phase2_components": self.phase2_components,
            "phase2_time": round(self.phase2_time, 2),
            "phase3_time": round(self.phase3_time, 2),
            "legalize_time": round(self.legalize_time, 4),
            "total_time": round(self.total_time, 2),
            "seed": self.seed,
        }
        if self.legalize_info:
            sc["legalization"] = self.legalize_info
        return sc


def optimize_hierarchical(
    problem: PlacementProblem,
    graph: ModuleGraph,
    config: HierarchicalConfig | None = None,
) -> HierarchicalResult:
    """Three-phase hierarchical placement optimizer.

    Phase 1: SA on module bounding boxes (fast — few objects)
    Phase 2: SA within each module's allocated area (fast — few components each)
    Phase 3: Global SA refinement with group constraints (optional polish)
    """
    if config is None:
        config = HierarchicalConfig()

    base_seed = config.seed if config.seed is not None else random.randint(0, 2**31)
    rng = random.Random(base_seed)
    comp_map = {c.reference: c for c in problem.components}
    t_total_start = time.monotonic()

    before_hpwl = _estimate_hpwl(problem)

    # ── Phase 1: Coarse module placement ──
    t1 = time.monotonic()
    coarse_problem, boxes = _build_coarse_problem(graph, problem)

    # Scale iterations to number of movable modules (few objects → few iters)
    n_coarse = sum(1 for c in coarse_problem.components
                   if c.reference not in coarse_problem.constraints.locked)
    phase1_iters = min(config.phase1_max_iters, max(500, 200 * n_coarse))

    coarse_cfg = SAConfig(
        candidates=config.phase1_candidates,
        seed=base_seed,
        max_outer_iters=phase1_iters,
    )
    coarse_result = optimize(coarse_problem, coarse_cfg)

    # Map coarse results back to module centres
    module_positions: dict[str, tuple[float, float]] = {}
    module_dims: dict[str, tuple[float, float]] = {}
    for p in coarse_result.placements:
        mod_name = p.reference.replace("_MOD_", "", 1)
        module_positions[mod_name] = (p.x, p.y)

    for box in boxes:
        module_dims[box.name] = (box.w, box.h)

    # Position modules that were locked (no coarse placement result)
    for mod in graph.modules:
        if mod.name not in module_positions:
            anchor = mod.anchor
            if anchor:
                c = comp_map.get(anchor.ref)
                if c:
                    module_positions[mod.name] = (c.x, c.y)

    phase1_time = time.monotonic() - t1

    # ── Phase 2: Intra-module placement ──
    t2 = time.monotonic()
    all_placements: dict[str, ComponentPlacement] = {}
    phase2_comps = 0

    for mod in graph.modules:
        pos = module_positions.get(mod.name)
        dims = module_dims.get(mod.name)
        if pos is None:
            continue

        cx, cy = pos
        mw, mh = dims if dims else (20.0, 20.0)

        if len(mod.components) <= 1:
            for mc in mod.components:
                c = comp_map.get(mc.ref)
                if c:
                    all_placements[mc.ref] = ComponentPlacement(
                        reference=mc.ref, x=round(cx, 3), y=round(cy, 3),
                        orientation=c.orientation, side=c.side,
                    )
                    phase2_comps += 1
            continue

        local_problem = _build_local_problem(
            mod, problem, cx, cy, mw, mh, rng,
        )
        if local_problem is None:
            continue

        # Scale iterations to module size
        n_local = len(local_problem.components)
        phase2_iters = min(config.phase2_max_iters, max(300, 150 * n_local))

        local_cfg = SAConfig(
            candidates=1,
            seed=base_seed + hash(mod.name) & 0x7FFFFFFF,
            max_outer_iters=phase2_iters,
        )
        local_result = optimize(local_problem, local_cfg)

        for p in local_result.placements:
            all_placements[p.reference] = p
            phase2_comps += 1

    # Components not in any module keep their original positions
    for c in problem.components:
        if c.reference not in all_placements:
            locked = c.reference in problem.constraints.locked
            if not locked:
                all_placements[c.reference] = ComponentPlacement(
                    reference=c.reference,
                    x=c.x, y=c.y,
                    orientation=c.orientation, side=c.side,
                )

    phase2_time = time.monotonic() - t2

    # ── Phase 3: Global refinement ──
    t3 = time.monotonic()
    phase3_time = 0.0

    if config.phase3_enabled and len(boxes) > 1:
        # Phase 3: re-run coarse placement with updated module bboxes,
        # then shift each module's components by the delta.
        # This preserves intra-module arrangement from phase 2.

        # Re-compute coarse problem (same structure, updated starting positions)
        coarse2, _ = _build_coarse_problem(graph, problem)
        # Update coarse starting positions from phase 1 results
        for c in coarse2.components:
            mod_name = c.reference.replace("_MOD_", "", 1)
            pos = module_positions.get(mod_name)
            if pos:
                c.x, c.y = pos

        n_coarse2 = sum(1 for c in coarse2.components
                        if c.reference not in coarse2.constraints.locked)
        phase3_iters = min(config.phase3_max_iters, max(300, 150 * n_coarse2))

        refined_cfg = SAConfig(
            candidates=config.phase3_candidates,
            seed=base_seed + 9999,
            max_outer_iters=phase3_iters,
            lambda_start=0.99,
            lambda_decay=0.995,
        )
        refined_result = optimize(coarse2, refined_cfg)

        # Apply module-level shifts: move each module's components
        # by the delta between old and new module centre
        for p in refined_result.placements:
            mod_name = p.reference.replace("_MOD_", "", 1)
            old_pos = module_positions.get(mod_name)
            if old_pos is None:
                continue
            dx = p.x - old_pos[0]
            dy = p.y - old_pos[1]
            if abs(dx) < 0.01 and abs(dy) < 0.01:
                continue
            # Shift all components in this module
            mod = graph.get_module(mod_name)
            if mod is None:
                continue
            for mc in mod.components:
                cp = all_placements.get(mc.ref)
                if cp:
                    all_placements[mc.ref] = ComponentPlacement(
                        reference=cp.reference,
                        x=round(cp.x + dx, 3),
                        y=round(cp.y + dy, 3),
                        orientation=cp.orientation,
                        side=cp.side,
                    )
            module_positions[mod_name] = (p.x, p.y)

        phase3_time = time.monotonic() - t3

    # ── Phase 4: Legalization ──
    t4 = time.monotonic()
    from .legalize import legalize

    legal_placements = list(all_placements.values())
    legal_constraints = graph.derive_constraints()
    legal_result = legalize(
        legal_placements,
        problem.components,
        legal_constraints,
        problem.outline,
    )
    legalize_time = time.monotonic() - t4

    total_time = time.monotonic() - t_total_start
    after_hpwl = _estimate_hpwl_from_placements(problem, legal_result.placements)

    return HierarchicalResult(
        placements=legal_result.placements,
        before_hpwl=before_hpwl,
        after_hpwl=after_hpwl,
        overlap_remaining=legal_result.overlaps_remaining > 0,
        phase1_time=phase1_time,
        phase2_time=phase2_time,
        phase3_time=phase3_time,
        legalize_time=legalize_time,
        total_time=total_time,
        seed=base_seed,
        phase1_modules=len(boxes),
        phase2_components=phase2_comps,
        legalize_info=legal_result.scorecard(),
    )


# ── Utility functions ─────────────────────────────────────────────────

def _estimate_hpwl(problem: PlacementProblem) -> float:
    """Estimate total HPWL from a PlacementProblem's current component positions."""
    comp_map = {c.reference: c for c in problem.components}
    total = 0.0
    for net in problem.nets:
        xs, ys = [], []
        for ref, pad_num in net.pins:
            c = comp_map.get(ref)
            if c:
                xs.append(c.x)
                ys.append(c.y)
        if len(xs) >= 2:
            total += net.weight * ((max(xs) - min(xs)) + (max(ys) - min(ys)))
    return total


def _estimate_hpwl_from_placements(
    problem: PlacementProblem,
    placements: list[ComponentPlacement],
) -> float:
    """Estimate HPWL using placement positions."""
    pos_map = {p.reference: (p.x, p.y) for p in placements}
    # Fall back to original positions for unplaced components
    comp_map = {c.reference: c for c in problem.components}
    total = 0.0
    for net in problem.nets:
        xs, ys = [], []
        for ref, _ in net.pins:
            if ref in pos_map:
                xs.append(pos_map[ref][0])
                ys.append(pos_map[ref][1])
            elif ref in comp_map:
                xs.append(comp_map[ref].x)
                ys.append(comp_map[ref].y)
        if len(xs) >= 2:
            total += net.weight * ((max(xs) - min(xs)) + (max(ys) - min(ys)))
    return total


def _check_overlap(
    problem: PlacementProblem,
    placements: list[ComponentPlacement],
) -> bool:
    """Check if any placed components overlap."""
    comp_map = {c.reference: c for c in problem.components}
    rects: list[tuple[float, float, float, float]] = []

    for p in placements:
        c = comp_map.get(p.reference)
        if c is None:
            continue
        # Effective dims
        if p.orientation in (90, 270):
            w, h = c.bbox_h, c.bbox_w
        else:
            w, h = c.bbox_w, c.bbox_h
        rects.append((p.x - w/2, p.y - h/2, p.x + w/2, p.y + h/2))

    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            x1a, y1a, x2a, y2a = rects[i]
            x1b, y1b, x2b, y2b = rects[j]
            ox = max(0, min(x2a, x2b) - max(x1a, x1b))
            oy = max(0, min(y2a, y2b) - max(y1a, y1b))
            if ox * oy > 0.01:  # > 0.01 mm² overlap
                return True
    return False

"""Deterministic post-SA legalization.

Resolves geometric conflicts that SA is bad at: overlaps, edge snapping,
boundary enforcement.  Runs in sub-millisecond time (no randomness, no
iteration schedule — pure geometry).

Pipeline:
  1. edge_snap       — translate edge-constrained components to board edge
  2. resolve_overlaps — iterative Manhattan push (minimum displacement axis)
  3. enforce_proximity — pull group stragglers back toward anchor
  4. resolve_overlaps — cleanup pass
  5. clamp_boundary   — push out-of-bounds components back in
  6. resolve_overlaps — final pass

Priority (who moves when two overlap):
  locked > edge-anchored > anchor > everything else
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Literal

from .model import (
    BBox, BoardOutline, Component, ComponentPlacement, Constraints,
    GroupConstraint,
)


# ── Mutable placement state for legalization ─────────────────────────

@dataclass
class _Rect:
    """A positioned, axis-aligned rectangle with movement priority."""
    ref: str
    x: float               # centre x
    y: float               # centre y
    w: float               # effective width (post-rotation)
    h: float               # effective height
    orientation: float
    side: str
    priority: int           # higher = harder to move (0=free, 1=anchor, 2=edge, 3=locked)

    @property
    def x1(self) -> float: return self.x - self.w / 2

    @property
    def y1(self) -> float: return self.y - self.h / 2

    @property
    def x2(self) -> float: return self.x + self.w / 2

    @property
    def y2(self) -> float: return self.y + self.h / 2


def _overlap_area(a: _Rect, b: _Rect) -> float:
    ox = max(0.0, min(a.x2, b.x2) - max(a.x1, b.x1))
    oy = max(0.0, min(a.y2, b.y2) - max(a.y1, b.y1))
    return ox * oy


def _overlap_xy(a: _Rect, b: _Rect) -> tuple[float, float]:
    """Overlap extent in x and y.  Both >= 0 means actual overlap."""
    ox = min(a.x2, b.x2) - max(a.x1, b.x1)
    oy = min(a.y2, b.y2) - max(a.y1, b.y1)
    return max(0.0, ox), max(0.0, oy)


# ── Result ────────────────────────────────────────────────────────────

@dataclass
class LegalizeResult:
    placements: list[ComponentPlacement]
    overlaps_resolved: int
    overlaps_remaining: int
    edge_snapped: int
    boundary_clamped: int
    proximity_pulled: int
    violations: list[str]       # unresolvable constraint violations

    def scorecard(self) -> dict:
        return {
            "overlaps_resolved": self.overlaps_resolved,
            "overlaps_remaining": self.overlaps_remaining,
            "edge_snapped": self.edge_snapped,
            "boundary_clamped": self.boundary_clamped,
            "proximity_pulled": self.proximity_pulled,
            "violations": self.violations,
            "clean": self.overlaps_remaining == 0 and len(self.violations) == 0,
        }


# ── Step 1: Edge snap ────────────────────────────────────────────────

def _edge_snap(
    rects: dict[str, _Rect],
    edge_constraints: dict[str, str],
    board: BBox,
) -> int:
    """Translate edge-constrained components to the board edge.  Returns count."""
    snapped = 0
    for ref, edge in edge_constraints.items():
        r = rects.get(ref)
        if r is None:
            continue
        if edge == "north":
            r.y = board.y + r.h / 2
        elif edge == "south":
            r.y = board.y2 - r.h / 2
        elif edge == "west":
            r.x = board.x + r.w / 2
        elif edge == "east":
            r.x = board.x2 - r.w / 2
        r.priority = max(r.priority, 2)  # mark as edge-anchored
        snapped += 1
    return snapped


# ── Step 2: Overlap resolution ───────────────────────────────────────

def _resolve_overlaps(
    rects: dict[str, _Rect],
    clearance: float = 0.5,
    max_iters: int = 50,
) -> int:
    """Iterative Manhattan push.  Returns total overlaps resolved."""
    refs = list(rects.keys())
    n = len(refs)
    total_resolved = 0

    for iteration in range(max_iters):
        resolved_this_pass = 0

        for i in range(n):
            for j in range(i + 1, n):
                a = rects[refs[i]]
                b = rects[refs[j]]
                ox, oy = _overlap_xy(a, b)
                if ox <= 0 or oy <= 0:
                    continue  # no overlap

                resolved_this_pass += 1

                # Manhattan: push along the axis with smaller overlap
                if ox < oy:
                    push = ox + clearance
                    if a.x <= b.x:
                        _displace_pair(a, b, -push / 2, 0, push / 2, 0)
                    else:
                        _displace_pair(a, b, push / 2, 0, -push / 2, 0)
                else:
                    push = oy + clearance
                    if a.y <= b.y:
                        _displace_pair(a, b, 0, -push / 2, 0, push / 2)
                    else:
                        _displace_pair(a, b, 0, push / 2, 0, -push / 2)

        total_resolved += resolved_this_pass
        if resolved_this_pass == 0:
            break

    return total_resolved


def _displace_pair(
    a: _Rect, b: _Rect,
    ax: float, ay: float,
    bx: float, by: float,
):
    """Move a and b by their respective displacements, respecting priority.

    Higher priority = harder to move.  If one is locked (priority 3),
    the other absorbs the full displacement.
    """
    if a.priority >= 3 and b.priority >= 3:
        return  # both locked — can't resolve
    if a.priority >= 3:
        # a can't move — b gets full push
        b.x += ax + bx
        b.y += ay + by
    elif b.priority >= 3:
        # b can't move — a gets full push
        a.x += ax + bx
        a.y += ay + by
    elif a.priority > b.priority:
        # a is higher priority — moves less
        ratio = 0.25  # a moves 25%, b moves 75%
        a.x += (ax + bx) * ratio
        a.y += (ay + by) * ratio
        b.x += (ax + bx) * (1 - ratio)
        b.y += (ay + by) * (1 - ratio)
    elif b.priority > a.priority:
        ratio = 0.75
        a.x += (ax + bx) * ratio
        a.y += (ay + by) * ratio
        b.x += (ax + bx) * (1 - ratio)
        b.y += (ay + by) * (1 - ratio)
    else:
        # Equal priority — split evenly
        a.x += ax
        a.y += ay
        b.x += bx
        b.y += by


# ── Step 3: Proximity enforcement ────────────────────────────────────

def _enforce_proximity(
    rects: dict[str, _Rect],
    groups: list[GroupConstraint],
) -> int:
    """Pull group members back toward anchor if they've drifted too far.
    Returns count of components pulled."""
    pulled = 0
    for group in groups:
        anchor = rects.get(group.anchor)
        if anchor is None:
            continue
        for member_ref in group.members:
            member = rects.get(member_ref)
            if member is None:
                continue
            dx = member.x - anchor.x
            dy = member.y - anchor.y
            dist = math.hypot(dx, dy)
            if dist <= group.max_distance_mm:
                continue
            # Pull member toward anchor to satisfy constraint
            # Move along the vector to the edge of the allowed radius
            if dist > 0:
                scale = group.max_distance_mm / dist
                member.x = anchor.x + dx * scale
                member.y = anchor.y + dy * scale
                pulled += 1
    return pulled


# ── Step 4: Boundary clamp ───────────────────────────────────────────

def _clamp_boundary(rects: dict[str, _Rect], board: BBox) -> int:
    """Clamp components to stay within the board outline.  Returns count."""
    clamped = 0
    for r in rects.values():
        if r.priority >= 3:
            continue  # locked components stay where they are
        new_x = max(board.x + r.w / 2, min(board.x2 - r.w / 2, r.x))
        new_y = max(board.y + r.h / 2, min(board.y2 - r.h / 2, r.y))
        if abs(new_x - r.x) > 0.01 or abs(new_y - r.y) > 0.01:
            r.x = new_x
            r.y = new_y
            clamped += 1
    return clamped


# ── Count remaining overlaps ─────────────────────────────────────────

def _count_overlaps(rects: dict[str, _Rect], threshold: float = 0.1) -> int:
    refs = list(rects.keys())
    n = len(refs)
    count = 0
    for i in range(n):
        for j in range(i + 1, n):
            if _overlap_area(rects[refs[i]], rects[refs[j]]) > threshold:
                count += 1
    return count


# ── Check for unresolvable violations ─────────────────────────────────

def _check_violations(
    rects: dict[str, _Rect],
    constraints: Constraints,
    board: BBox,
) -> list[str]:
    violations = []

    # Edge constraints
    for ref, edge in constraints.edge.items():
        r = rects.get(ref)
        if r is None:
            continue
        if edge == "north" and abs(r.y1 - board.y) > 1.0:
            violations.append(f"{ref}: not on north edge (y1={r.y1:.1f}, want {board.y:.1f})")
        elif edge == "south" and abs(r.y2 - board.y2) > 1.0:
            violations.append(f"{ref}: not on south edge (y2={r.y2:.1f}, want {board.y2:.1f})")
        elif edge == "west" and abs(r.x1 - board.x) > 1.0:
            violations.append(f"{ref}: not on west edge (x1={r.x1:.1f}, want {board.x:.1f})")
        elif edge == "east" and abs(r.x2 - board.x2) > 1.0:
            violations.append(f"{ref}: not on east edge (x2={r.x2:.1f}, want {board.x2:.1f})")

    # Proximity violations
    for group in constraints.groups:
        anchor = rects.get(group.anchor)
        if anchor is None:
            continue
        for member_ref in group.members:
            member = rects.get(member_ref)
            if member is None:
                continue
            dist = math.hypot(member.x - anchor.x, member.y - anchor.y)
            if dist > group.max_distance_mm + 1.0:  # 1mm tolerance
                violations.append(
                    f"{member_ref}: {dist:.1f}mm from {group.anchor} "
                    f"(max {group.max_distance_mm:.1f}mm)"
                )

    return violations


# ── Public API ────────────────────────────────────────────────────────

def legalize(
    placements: list[ComponentPlacement],
    components: list[Component],
    constraints: Constraints,
    outline: BoardOutline,
    clearance: float = 0.5,
) -> LegalizeResult:
    """Deterministic post-SA legalization.

    Resolves overlaps, snaps edge constraints, enforces boundaries and
    proximity.  Runs in sub-millisecond time.

    Args:
        placements: SA output positions.
        components: Full component list (for bounding box dimensions).
        constraints: Placement constraints.
        outline: Board outline.
        clearance: Minimum gap between components in mm (default 0.5).
    """
    comp_map = {c.reference: c for c in components}
    board = outline.bbox
    locked_set = set(constraints.locked)
    edge_set = set(constraints.edge.keys())

    # Build mutable rect state from placements
    rects: dict[str, _Rect] = {}
    for p in placements:
        c = comp_map.get(p.reference)
        if c is None:
            continue
        if p.orientation in (90, 270):
            w, h = c.bbox_h, c.bbox_w
        else:
            w, h = c.bbox_w, c.bbox_h

        # Assign priority
        if p.reference in locked_set:
            priority = 3
        elif p.reference in edge_set:
            priority = 2
        elif c.reference == _find_anchor_for(p.reference, constraints):
            priority = 1
        else:
            priority = 0

        rects[p.reference] = _Rect(
            ref=p.reference, x=p.x, y=p.y, w=w, h=h,
            orientation=p.orientation, side=p.side,
            priority=priority,
        )

    # Also add locked components that may not be in placements
    # (they're immovable obstacles for overlap resolution)
    for c in components:
        if c.reference in locked_set and c.reference not in rects:
            if c.orientation in (90, 270):
                w, h = c.bbox_h, c.bbox_w
            else:
                w, h = c.bbox_w, c.bbox_h
            rects[c.reference] = _Rect(
                ref=c.reference, x=c.x, y=c.y, w=w, h=h,
                orientation=c.orientation, side=c.side,
                priority=3,
            )

    # ── Run legalization pipeline ──

    # 1. Edge snap (highest priority — connectors go to their edges)
    edge_snapped = _edge_snap(rects, constraints.edge, board)

    # 2-3-4: Overlap/proximity/boundary cycle (repeat to converge)
    total_resolved = 0
    proximity_pulled = 0
    boundary_clamped = 0

    for cycle in range(3):
        r = _resolve_overlaps(rects, clearance, max_iters=100)
        total_resolved += r

        p = _enforce_proximity(rects, constraints.groups)
        proximity_pulled += p

        b = _clamp_boundary(rects, board)
        boundary_clamped += b

        # If nothing changed, we've converged
        if r == 0 and p == 0 and b == 0:
            break

    # Final overlap cleanup
    total_resolved += _resolve_overlaps(rects, clearance, max_iters=100)
    remaining = _count_overlaps(rects)
    violations = _check_violations(rects, constraints, board)

    # Build output placements
    result_placements = []
    for p in placements:
        r = rects.get(p.reference)
        if r is None:
            result_placements.append(p)
            continue
        result_placements.append(ComponentPlacement(
            reference=r.ref,
            x=round(r.x, 3),
            y=round(r.y, 3),
            orientation=r.orientation,
            side=r.side,
        ))

    return LegalizeResult(
        placements=result_placements,
        overlaps_resolved=total_resolved,
        overlaps_remaining=remaining,
        edge_snapped=edge_snapped,
        boundary_clamped=boundary_clamped,
        proximity_pulled=proximity_pulled,
        violations=violations,
    )


def _find_anchor_for(ref: str, constraints: Constraints) -> str | None:
    """Check if ref is the anchor of any group constraint."""
    for g in constraints.groups:
        if g.anchor == ref:
            return ref
    return None

"""Data model for the placement optimizer.

All geometry is in millimetres.  No kipy or KiCAD dependency — this module
defines the pure-data interchange format between extraction, optimisation,
application, and serialisation (JSON).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


# ── Geometry helpers ──────────────────────────────────────────────────

@dataclass
class Vec2:
    x: float
    y: float

    def to_list(self) -> list[float]:
        return [self.x, self.y]


@dataclass
class BBox:
    """Axis-aligned bounding box (top-left origin, KiCAD convention)."""
    x: float
    y: float
    w: float
    h: float

    @property
    def x2(self) -> float:
        return self.x + self.w

    @property
    def y2(self) -> float:
        return self.y + self.h

    @property
    def center(self) -> Vec2:
        return Vec2(self.x + self.w / 2, self.y + self.h / 2)


# ── Component model ──────────────────────────────────────────────────

@dataclass
class PadInfo:
    """A single pad on a footprint, with its net and local offset."""
    number: str
    net: str                # net name ("" for unconnected)
    offset_x: float         # mm, relative to footprint origin at rotation=0
    offset_y: float         # mm, relative to footprint origin at rotation=0


@dataclass
class Component:
    """One footprint on the board."""
    reference: str          # e.g. "U1", "C3"
    value: str
    footprint: str          # lib_id e.g. "Package_QFP:LQFP-48_7x7mm_P0.5mm"
    x: float                # current position mm
    y: float
    orientation: float      # degrees (0, 90, 180, 270)
    side: Literal["front", "back"]
    bbox_w: float           # bounding box width mm (at orientation=0)
    bbox_h: float           # bounding box height mm (at orientation=0)
    pads: list[PadInfo] = field(default_factory=list)

    @property
    def effective_w(self) -> float:
        """Width after rotation (90/270 swap w/h)."""
        if self.orientation in (90, 270):
            return self.bbox_h
        return self.bbox_w

    @property
    def effective_h(self) -> float:
        """Height after rotation (90/270 swap w/h)."""
        if self.orientation in (90, 270):
            return self.bbox_w
        return self.bbox_h


# ── Net model ─────────────────────────────────────────────────────────

@dataclass
class NetInfo:
    """A net with all its pin locations (reference + pad number)."""
    name: str
    pins: list[tuple[str, str]]     # [(component_ref, pad_number), ...]
    weight: float = 1.0             # HPWL multiplier (default 1.0)


# ── Board outline ─────────────────────────────────────────────────────

@dataclass
class BoardOutline:
    """Board boundary — polygon vertices or simple rectangle."""
    vertices: list[Vec2]            # closed polygon (first != last)

    @property
    def bbox(self) -> BBox:
        xs = [v.x for v in self.vertices]
        ys = [v.y for v in self.vertices]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        return BBox(min_x, min_y, max_x - min_x, max_y - min_y)

    @classmethod
    def from_rect(cls, x: float, y: float, w: float, h: float) -> BoardOutline:
        return cls(vertices=[
            Vec2(x, y), Vec2(x + w, y),
            Vec2(x + w, y + h), Vec2(x, y + h),
        ])


# ── Constraints ───────────────────────────────────────────────────────

@dataclass
class GroupConstraint:
    """Keep members within max_distance_mm of the anchor component."""
    anchor: str                     # reference designator
    members: list[str]              # reference designators
    max_distance_mm: float


@dataclass
class Constraints:
    """All placement constraints, specified by the user or LLM."""

    locked: list[str] = field(default_factory=list)
    """Components that cannot move at all."""

    edge: dict[str, Literal["north", "south", "east", "west"]] = field(
        default_factory=dict
    )
    """Components whose edge must align with a board edge."""

    side: dict[str, Literal["front", "back"]] = field(default_factory=dict)
    """Components locked to a specific board side."""

    rotation: dict[str, list[int]] = field(default_factory=dict)
    """Per-component allowed rotation angles (e.g. {"J1": [0], "J3": [0, 180]})."""

    groups: list[GroupConstraint] = field(default_factory=list)
    """Proximity groups (keep bypass caps near their IC, etc.)."""

    net_weights: dict[str, float] = field(default_factory=dict)
    """Per-net HPWL weight multiplier (e.g. {"USB_D+": 3.0})."""


# ── Top-level problem / result ────────────────────────────────────────

@dataclass
class PlacementProblem:
    """Everything the SA optimizer needs — no kipy objects."""
    components: list[Component]
    nets: list[NetInfo]
    outline: BoardOutline
    constraints: Constraints = field(default_factory=Constraints)

    # ── JSON round-trip ───────────────────────────────────────────────

    def to_dict(self) -> dict:
        return {
            "components": [
                {
                    "reference": c.reference,
                    "value": c.value,
                    "footprint": c.footprint,
                    "x": c.x, "y": c.y,
                    "orientation": c.orientation,
                    "side": c.side,
                    "bbox_w": c.bbox_w, "bbox_h": c.bbox_h,
                    "pads": [
                        {"number": p.number, "net": p.net,
                         "offset_x": p.offset_x, "offset_y": p.offset_y}
                        for p in c.pads
                    ],
                }
                for c in self.components
            ],
            "nets": [
                {"name": n.name, "pins": n.pins, "weight": n.weight}
                for n in self.nets
            ],
            "outline": {
                "vertices": [v.to_list() for v in self.outline.vertices]
            },
            "constraints": {
                "locked": self.constraints.locked,
                "edge": self.constraints.edge,
                "side": self.constraints.side,
                "rotation": self.constraints.rotation,
                "groups": [
                    {"anchor": g.anchor, "members": g.members,
                     "max_distance_mm": g.max_distance_mm}
                    for g in self.constraints.groups
                ],
                "net_weights": self.constraints.net_weights,
            },
        }

    def to_json(self, path: str | Path | None = None, indent: int = 2) -> str:
        text = json.dumps(self.to_dict(), indent=indent)
        if path is not None:
            Path(path).write_text(text)
        return text

    @classmethod
    def from_dict(cls, d: dict) -> PlacementProblem:
        components = [
            Component(
                reference=c["reference"],
                value=c["value"],
                footprint=c["footprint"],
                x=c["x"], y=c["y"],
                orientation=c["orientation"],
                side=c["side"],
                bbox_w=c["bbox_w"], bbox_h=c["bbox_h"],
                pads=[
                    PadInfo(p["number"], p["net"],
                            p["offset_x"], p["offset_y"])
                    for p in c.get("pads", [])
                ],
            )
            for c in d["components"]
        ]
        nets = [
            NetInfo(
                name=n["name"],
                pins=[tuple(p) for p in n["pins"]],
                weight=n.get("weight", 1.0),
            )
            for n in d["nets"]
        ]
        outline = BoardOutline(
            vertices=[Vec2(v[0], v[1]) for v in d["outline"]["vertices"]]
        )
        cd = d.get("constraints", {})
        constraints = Constraints(
            locked=cd.get("locked", []),
            edge=cd.get("edge", {}),
            side=cd.get("side", {}),
            rotation=cd.get("rotation", {}),
            groups=[
                GroupConstraint(g["anchor"], g["members"], g["max_distance_mm"])
                for g in cd.get("groups", [])
            ],
            net_weights=cd.get("net_weights", {}),
        )
        return cls(components=components, nets=nets,
                   outline=outline, constraints=constraints)

    @classmethod
    def from_json(cls, path: str | Path) -> PlacementProblem:
        return cls.from_dict(json.loads(Path(path).read_text()))

    def summary(self) -> str:
        """Human-readable summary for LLM or CLI output."""
        movable = [c for c in self.components
                   if c.reference not in self.constraints.locked]
        locked = [c for c in self.components
                  if c.reference in self.constraints.locked]
        return (
            f"Placement problem: {len(self.components)} components "
            f"({len(movable)} movable, {len(locked)} locked), "
            f"{len(self.nets)} nets, "
            f"board {self.outline.bbox.w:.1f} x {self.outline.bbox.h:.1f} mm"
        )


@dataclass
class ComponentPlacement:
    """Proposed position for one component."""
    reference: str
    x: float
    y: float
    orientation: float
    side: Literal["front", "back"]


@dataclass
class PlacementResult:
    """Output of the SA optimizer."""
    placements: list[ComponentPlacement]
    before_hpwl: float
    after_hpwl: float
    before_overlap: float
    after_overlap: float
    iterations: int
    elapsed_seconds: float
    seed: int

    @property
    def improvement_pct(self) -> float:
        if self.before_hpwl == 0:
            return 0.0
        return (1 - self.after_hpwl / self.before_hpwl) * 100

    def scorecard(self) -> dict:
        """Summary dict suitable for returning to LLM via MCP."""
        flipped = sum(1 for p in self.placements
                      if p.side != p.side)  # calculated during apply
        return {
            "before_hpwl_mm": round(self.before_hpwl, 1),
            "after_hpwl_mm": round(self.after_hpwl, 1),
            "improvement_pct": round(self.improvement_pct, 1),
            "overlap_remaining": self.after_overlap > 0.01,
            "components_placed": len(self.placements),
            "iterations": self.iterations,
            "elapsed_seconds": round(self.elapsed_seconds, 2),
            "seed": self.seed,
        }

    def to_dict(self) -> dict:
        return {
            "placements": [
                {"reference": p.reference, "x": p.x, "y": p.y,
                 "orientation": p.orientation, "side": p.side}
                for p in self.placements
            ],
            **self.scorecard(),
        }

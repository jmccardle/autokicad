"""ModuleGraph — design-intent layer above schematics and placement.

A ModuleGraph describes a circuit as functional modules (groups of components)
connected through named ports.  It captures the engineering knowledge that the
netlist cannot: why components belong together, what role each passive serves,
and how modules relate spatially.

The graph can be:
  - Authored by the LLM from a specification (forward path)
  - Extracted from an existing schematic (reverse path)
  - Serialised as JSON and version-controlled alongside the project

From a ModuleGraph, the system derives:
  - Schematic generation commands (place_symbol_block per module)
  - Placement constraints (groups, anchors, proximity for the SA optimizer)
  - Block diagrams for visualization
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from .model import Constraints, GroupConstraint


# ── Component roles ───────────────────────────────────────────────────

ComponentRole = Literal[
    "anchor",       # main IC or connector — placement centre of the module
    "active",       # secondary IC (e.g. ESD protection, level shifter)
    "passive",      # general passive (pull-up, series termination, etc.)
    "bypass",       # decoupling/bypass cap — always near its anchor
    "connector",    # board-edge connector
    "mechanical",   # mounting hole, standoff, fiducial
]

PortDirection = Literal["in", "out", "bidir", "power"]


# ── Data model ────────────────────────────────────────────────────────

@dataclass
class ModuleComponent:
    """A component within a module, with design-intent metadata."""
    ref: str                    # reference designator (e.g. "U1", "C3")
    symbol: str                 # KiCAD symbol lib_id (e.g. "Device:C")
    value: str = ""             # component value (e.g. "100nF", "10k")
    footprint: str = ""         # footprint lib_id (if known)
    role: ComponentRole = "passive"
    near: str = ""              # ref of component this must be close to (bypass caps)
    max_distance_mm: float = 0  # proximity constraint (0 = use module default)
    purpose: str = ""           # human-readable purpose for documentation


@dataclass
class Port:
    """A named connection point on a module boundary."""
    name: str                   # port name (e.g. "D+", "SDA", "VIN")
    net: str                    # net name in the schematic
    direction: PortDirection = "bidir"
    pin_ref: str = ""           # component ref whose pin this port maps to
    pin_num: str = ""           # pin number on that component


@dataclass
class ModulePlacement:
    """Spatial hints for module placement on the board."""
    board_edge: Literal["north", "south", "east", "west", ""] = ""
    board_side: Literal["front", "back", ""] = ""
    region: str = ""            # named region (e.g. "power_zone", "analog_zone")
    keep_together: bool = True  # SA should treat as a group
    default_proximity_mm: float = 10.0  # default max distance for bypass caps


@dataclass
class Module:
    """A functional module: a group of components with a shared purpose."""
    name: str                   # human-readable name (e.g. "Display Interface")
    description: str = ""       # what this module does
    components: list[ModuleComponent] = field(default_factory=list)
    ports: list[Port] = field(default_factory=list)
    placement: ModulePlacement = field(default_factory=ModulePlacement)

    @property
    def anchor(self) -> ModuleComponent | None:
        """The main IC or connector in this module."""
        for c in self.components:
            if c.role in ("anchor", "connector"):
                return c
        return self.components[0] if self.components else None

    @property
    def refs(self) -> list[str]:
        """All reference designators in this module."""
        return [c.ref for c in self.components]

    def get_component(self, ref: str) -> ModuleComponent | None:
        for c in self.components:
            if c.ref == ref:
                return c
        return None


@dataclass
class Connection:
    """A net-level connection between two module ports."""
    from_module: str
    from_port: str
    to_module: str
    to_port: str
    net: str                    # resolved net name


@dataclass
class ModuleGraph:
    """The complete design-intent graph for a project."""
    name: str = ""
    description: str = ""
    modules: list[Module] = field(default_factory=list)
    connections: list[Connection] = field(default_factory=list)
    board_width_mm: float = 0
    board_height_mm: float = 0

    # ── Lookup helpers ────────────────────────────────────────────────

    def get_module(self, name: str) -> Module | None:
        for m in self.modules:
            if m.name == name:
                return m
        return None

    def module_names(self) -> list[str]:
        return [m.name for m in self.modules]

    def all_refs(self) -> set[str]:
        refs: set[str] = set()
        for m in self.modules:
            refs.update(m.refs)
        return refs

    def find_module_for_ref(self, ref: str) -> Module | None:
        for m in self.modules:
            if ref in m.refs:
                return m
        return None

    # ── Constraint derivation ─────────────────────────────────────────

    def derive_constraints(self) -> Constraints:
        """Derive SA placement constraints from the module graph.

        Maps module-level design intent into the flat constraint format
        that the SA optimizer consumes.
        """
        locked: list[str] = []
        edge: dict[str, str] = {}
        side: dict[str, str] = {}
        rotation: dict[str, list[int]] = {}
        groups: list[GroupConstraint] = []
        net_weights: dict[str, float] = {}

        for mod in self.modules:
            anchor = mod.anchor
            if anchor is None:
                continue

            # Mechanical components are locked in place
            for comp in mod.components:
                if comp.role == "mechanical":
                    locked.append(comp.ref)

            # Board edge constraints → applied to the anchor
            if mod.placement.board_edge:
                edge[anchor.ref] = mod.placement.board_edge
                # Connectors on edges should only rotate parallel to the edge
                if anchor.role == "connector":
                    if mod.placement.board_edge in ("north", "south"):
                        rotation[anchor.ref] = [0, 180]
                    else:
                        rotation[anchor.ref] = [90, 270]

            # Board side constraints
            if mod.placement.board_side:
                for comp in mod.components:
                    side[comp.ref] = mod.placement.board_side

            # Group constraints: keep module together
            if mod.placement.keep_together and len(mod.components) > 1:
                members = [c.ref for c in mod.components if c.ref != anchor.ref]
                if members:
                    groups.append(GroupConstraint(
                        anchor=anchor.ref,
                        members=members,
                        max_distance_mm=mod.placement.default_proximity_mm,
                    ))

            # Per-component proximity overrides (bypass caps)
            for comp in mod.components:
                if comp.near and comp.max_distance_mm > 0:
                    groups.append(GroupConstraint(
                        anchor=comp.near,
                        members=[comp.ref],
                        max_distance_mm=comp.max_distance_mm,
                    ))

        return Constraints(
            locked=locked,
            edge=edge,
            side=side,
            rotation=rotation,
            groups=groups,
            net_weights=net_weights,
        )

    # ── Summary ───────────────────────────────────────────────────────

    def summary(self) -> str:
        total_comps = sum(len(m.components) for m in self.modules)
        total_ports = sum(len(m.ports) for m in self.modules)
        lines = [
            f"ModuleGraph: {self.name or '(unnamed)'}",
            f"  {len(self.modules)} modules, {total_comps} components, "
            f"{total_ports} ports, {len(self.connections)} connections",
        ]
        if self.board_width_mm and self.board_height_mm:
            lines.append(
                f"  Board: {self.board_width_mm} x {self.board_height_mm} mm"
            )
        for m in self.modules:
            anchor = m.anchor
            anchor_str = f" (anchor: {anchor.ref})" if anchor else ""
            lines.append(
                f"  [{m.name}]{anchor_str}: "
                f"{len(m.components)} components, {len(m.ports)} ports"
            )
        return "\n".join(lines)

    def module_list(self) -> list[dict]:
        """Compact module list for LLM consumption."""
        result = []
        for m in self.modules:
            anchor = m.anchor
            result.append({
                "name": m.name,
                "anchor": anchor.ref if anchor else None,
                "components": len(m.components),
                "ports": [p.name for p in m.ports],
                "placement": {
                    k: v for k, v in {
                        "edge": m.placement.board_edge,
                        "side": m.placement.board_side,
                        "region": m.placement.region,
                    }.items() if v
                } or None,
            })
        return result

    # ── JSON serialisation ────────────────────────────────────────────

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "board_width_mm": self.board_width_mm,
            "board_height_mm": self.board_height_mm,
            "modules": [
                {
                    "name": m.name,
                    "description": m.description,
                    "components": [
                        {
                            k: v for k, v in {
                                "ref": c.ref,
                                "symbol": c.symbol,
                                "value": c.value,
                                "footprint": c.footprint,
                                "role": c.role,
                                "near": c.near,
                                "max_distance_mm": c.max_distance_mm,
                                "purpose": c.purpose,
                            }.items() if v  # omit empty strings and zeros
                        }
                        for c in m.components
                    ],
                    "ports": [
                        {
                            "name": p.name,
                            "net": p.net,
                            "direction": p.direction,
                            **({"pin_ref": p.pin_ref} if p.pin_ref else {}),
                            **({"pin_num": p.pin_num} if p.pin_num else {}),
                        }
                        for p in m.ports
                    ],
                    "placement": {
                        k: v for k, v in {
                            "board_edge": m.placement.board_edge,
                            "board_side": m.placement.board_side,
                            "region": m.placement.region,
                            "keep_together": m.placement.keep_together,
                            "default_proximity_mm": m.placement.default_proximity_mm,
                        }.items()
                        if v != "" and v is not True  # omit defaults
                    } or None,
                }
                for m in self.modules
            ],
            "connections": [
                {
                    "from": f"{c.from_module}.{c.from_port}",
                    "to": f"{c.to_module}.{c.to_port}",
                    "net": c.net,
                }
                for c in self.connections
            ],
        }

    def to_json(self, path: str | Path | None = None, indent: int = 2) -> str:
        text = json.dumps(self.to_dict(), indent=indent)
        if path is not None:
            Path(path).write_text(text)
        return text

    @classmethod
    def from_dict(cls, d: dict) -> ModuleGraph:
        modules = []
        for md in d.get("modules", []):
            components = [
                ModuleComponent(
                    ref=c["ref"],
                    symbol=c.get("symbol", ""),
                    value=c.get("value", ""),
                    footprint=c.get("footprint", ""),
                    role=c.get("role", "passive"),
                    near=c.get("near", ""),
                    max_distance_mm=c.get("max_distance_mm", 0),
                    purpose=c.get("purpose", ""),
                )
                for c in md.get("components", [])
            ]
            ports = [
                Port(
                    name=p["name"],
                    net=p.get("net", ""),
                    direction=p.get("direction", "bidir"),
                    pin_ref=p.get("pin_ref", ""),
                    pin_num=p.get("pin_num", ""),
                )
                for p in md.get("ports", [])
            ]
            pl = md.get("placement") or {}
            placement = ModulePlacement(
                board_edge=pl.get("board_edge", ""),
                board_side=pl.get("board_side", ""),
                region=pl.get("region", ""),
                keep_together=pl.get("keep_together", True),
                default_proximity_mm=pl.get("default_proximity_mm", 10.0),
            )
            modules.append(Module(
                name=md["name"],
                description=md.get("description", ""),
                components=components,
                ports=ports,
                placement=placement,
            ))

        connections = []
        for cd in d.get("connections", []):
            from_parts = cd["from"].split(".", 1)
            to_parts = cd["to"].split(".", 1)
            connections.append(Connection(
                from_module=from_parts[0],
                from_port=from_parts[1] if len(from_parts) > 1 else "",
                to_module=to_parts[0],
                to_port=to_parts[1] if len(to_parts) > 1 else "",
                net=cd.get("net", ""),
            ))

        return cls(
            name=d.get("name", ""),
            description=d.get("description", ""),
            modules=modules,
            connections=connections,
            board_width_mm=d.get("board_width_mm", 0),
            board_height_mm=d.get("board_height_mm", 0),
        )

    @classmethod
    def from_json(cls, path: str | Path) -> ModuleGraph:
        return cls.from_dict(json.loads(Path(path).read_text()))

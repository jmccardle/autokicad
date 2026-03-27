"""Simulated-annealing coarse component placement optimizer for KiCAD PCBs."""

from .model import PlacementProblem, PlacementResult, Constraints
from .module_graph import ModuleGraph, Module, ModuleComponent, Port, Connection
from .optimizer import optimize
from .hierarchical import optimize_hierarchical, HierarchicalConfig, HierarchicalResult
from .legalize import legalize, LegalizeResult

__all__ = [
    "PlacementProblem", "PlacementResult", "Constraints", "optimize",
    "ModuleGraph", "Module", "ModuleComponent", "Port", "Connection",
    "optimize_hierarchical", "HierarchicalConfig", "HierarchicalResult",
]

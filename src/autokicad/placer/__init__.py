"""Simulated-annealing coarse component placement optimizer for KiCAD PCBs."""

from .model import PlacementProblem, PlacementResult, Constraints
from .module_graph import ModuleGraph, Module, ModuleComponent, Port, Connection
from .optimizer import optimize

__all__ = [
    "PlacementProblem", "PlacementResult", "Constraints", "optimize",
    "ModuleGraph", "Module", "ModuleComponent", "Port", "Connection",
]

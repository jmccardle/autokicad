"""File-based schematic client using kicad-sch-api."""

from kicad_sch_api import load_schematic as _load, create_schematic as _create, Schematic

_current: Schematic | None = None
_current_path: str | None = None


def load_schematic(path: str) -> Schematic:
    """Load a .kicad_sch file and set it as the current schematic."""
    global _current, _current_path
    _current = _load(path)
    _current_path = path
    return _current


def create_schematic() -> Schematic:
    """Create a new empty schematic and set it as current."""
    global _current, _current_path
    _current = _create()
    _current_path = None
    return _current


def get_current() -> Schematic:
    """Return the current schematic, raising if none is loaded."""
    if _current is None:
        raise RuntimeError(
            "No schematic loaded. Use load_schematic(path) first."
        )
    return _current


def get_current_path() -> str | None:
    """Return the file path of the current schematic."""
    return _current_path


def save(path: str | None = None) -> str:
    """Save the current schematic. Returns the path saved to."""
    sch = get_current()
    global _current_path
    save_path = path or _current_path
    if save_path is None:
        raise RuntimeError(
            "No path specified and schematic was not loaded from a file. "
            "Provide an explicit path."
        )
    sch.save_as(save_path)
    _current_path = save_path
    return save_path

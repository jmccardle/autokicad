"""Connection manager for KiCAD PCB editor via IPC API (kipy).

Includes a monkey-patch for kipy's run_action() which has a bug: it never
sets cmd.action on the proto message, so the action parameter is ignored.
KiCAD's IPC API is on GitLab (not GitHub) with no public issue tracker,
so we patch it here.
"""

from kipy import KiCad
from kipy.board import Board
from kipy.errors import ApiError
from kipy.proto.common.commands import editor_commands_pb2 as _commands

_kicad: KiCad | None = None

SOCKET_PATH = "ipc:///tmp/kicad/api.sock"
TIMEOUT_MS = 10_000


def _patched_run_action(self, action: str):
    """Fixed run_action that actually sets the action field on the proto."""
    cmd = _commands.RunAction()
    cmd.action = action
    return self._client.send(cmd, _commands.RunActionResponse)


# Apply the monkey-patch
KiCad.run_action = _patched_run_action


def get_kicad() -> KiCad:
    """Return a connected KiCad instance, creating one lazily."""
    global _kicad
    if _kicad is None:
        try:
            _kicad = KiCad(socket_path=SOCKET_PATH, timeout_ms=TIMEOUT_MS)
            _kicad.ping()
        except Exception as e:
            _kicad = None
            raise ConnectionError(
                "Cannot connect to KiCAD API socket at /tmp/kicad/api.sock. "
                "Is KiCAD 10 running with the API server enabled? "
                "(Preferences > Plugins > Enable API server). "
                f"Error: {e}"
            ) from None
    return _kicad


def reset():
    """Force a fresh KiCad connection (clears stuck commits etc.)."""
    global _kicad
    _kicad = None


def get_board() -> Board:
    """Return the currently open board in the PCB editor."""
    kicad = get_kicad()
    try:
        return kicad.get_board()
    except ApiError as e:
        if "no handler" in str(e).lower():
            raise ConnectionError(
                "KiCAD is running but the PCB editor is not open. "
                "Open a .kicad_pcb file in the PCB editor first."
            ) from None
        raise


def reset():
    """Reset the connection (e.g. after KiCAD restart)."""
    global _kicad
    _kicad = None

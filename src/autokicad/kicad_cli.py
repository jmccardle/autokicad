"""Subprocess wrapper for kicad-cli (KiCAD 10 AppImage)."""

import json
import os
import subprocess
from pathlib import Path

KICAD_CLI = os.environ.get(
    "AUTOKICAD_CLI",
    str(Path(__file__).resolve().parents[2] / "kicad-cli"),
)


def _run(args: list[str], check: bool = True) -> subprocess.CompletedProcess:
    """Run kicad-cli with the given arguments."""
    cmd = [KICAD_CLI] + args
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if check and result.returncode != 0:
        raise RuntimeError(
            f"kicad-cli failed (exit {result.returncode}):\n"
            f"  command: {' '.join(cmd)}\n"
            f"  stderr: {result.stderr.strip()}"
        )
    return result


def run_drc(pcb_path: str, output_path: str | None = None) -> str:
    """Run Design Rules Check. Returns the report content."""
    if output_path is None:
        output_path = str(Path(pcb_path).with_suffix(".drc.json"))
    _run(["pcb", "drc", "--format", "json", "-o", output_path, pcb_path])
    return Path(output_path).read_text()


def run_erc(sch_path: str, output_path: str | None = None) -> str:
    """Run Electrical Rules Check. Returns the report content."""
    if output_path is None:
        output_path = str(Path(sch_path).with_suffix(".erc.json"))
    _run(["sch", "erc", "--format", "json", "-o", output_path, sch_path])
    return Path(output_path).read_text()


def export_pcb_svg(pcb_path: str, output_path: str, layers: str = "F.Cu,B.Cu,Edge.Cuts") -> str:
    """Export PCB layers to SVG. Returns output path."""
    _run(["pcb", "export", "svg", "-l", layers, "-o", output_path, pcb_path])
    return output_path


def export_sch_svg(sch_path: str, output_path: str) -> str:
    """Export schematic to SVG. Returns output path."""
    _run(["sch", "export", "svg", "-o", output_path, sch_path])
    return output_path


def export_sch_pdf(sch_path: str, output_path: str) -> str:
    """Export schematic to PDF. Returns output path."""
    _run(["sch", "export", "pdf", "-o", output_path, sch_path])
    return output_path


def export_bom(sch_path: str, output_path: str) -> str:
    """Export Bill of Materials. Returns output path."""
    _run(["sch", "export", "bom", "-o", output_path, sch_path])
    return output_path

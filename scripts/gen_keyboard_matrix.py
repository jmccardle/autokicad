#!/usr/bin/env python3
"""Generate a 56-key keyboard matrix schematic for ageless_kb_qwerty.

Creates an 8x7 switch+diode matrix with:
- Switch+diode pairs connected via connect_pins_with_wire()
- Net labels at pin positions for row/column connectivity
- Connector J1 with all pin labels
- Resistor R1 for KB_ID

Usage:
    source venv/bin/activate
    python scripts/gen_keyboard_matrix.py [output_path]
"""

from __future__ import annotations

import sys
from pathlib import Path

from kicad_sch_api import create_schematic

# ── Matrix dimensions ──────────────────────────────────────────
ROWS = 8
COLS = 7

# ── Layout parameters (mm, grid-aligned: multiples of 1.27) ───
G = 1.27
ROW_PITCH = 20 * G   # 25.4mm between rows
COL_PITCH = 16 * G   # 20.32mm between columns

MATRIX_X = 48 * G    # 60.96mm
MATRIX_Y = 32 * G    # 40.64mm

SW_DY = 6 * G        # 7.62mm — switch center below row origin
DIODE_DY = 14 * G    # 17.78mm — diode center below row origin

SW_ROT = 270.0
D_ROT = 270.0

# ── Key names (8 rows x 7 cols) ───────────────────────────────
KEY_NAMES = [
    ["ESC", "1",   "2",   "3",  "4",    "5",  "6"   ],  # R0
    ["7",   "8",   "9",   "0",  "-",    "=",  "BKSP"],  # R1
    ["TAB", "Q",   "W",   "E",  "R",    "T",  "Y"   ],  # R2
    ["U",   "I",   "O",   "P",  "'",    "ENT","DEL" ],  # R3
    ["CTL", "A",   "S",   "D",  "F",    "G",  "H"   ],  # R4
    ["J",   "K",   "L",   ";",  "SHF",  ".",  ","   ],  # R5
    ["SHF", "Z",   "X",   "C",  "V",    "B",  "N"   ],  # R6
    ["M",   "FN",  "SPC", "RT", "LEFT", "DN", "UP"  ],  # R7
]

# ── Connector J1 pinout (1x26) ────────────────────────────────
CONN_PINS = {
    "1":  "MTX_ROW0",  "2":  "MTX_ROW1",
    "3":  "MTX_ROW2",  "4":  "MTX_ROW3",
    "5":  "MTX_ROW4",  "6":  "MTX_ROW5",
    "7":  "MTX_ROW6",  "8":  "MTX_ROW7",
    "9":  "MTX_COL0",  "10": "MTX_COL1",
    "11": "MTX_COL2",  "12": "MTX_COL3",
    "13": "MTX_COL4",  "14": "MTX_COL5",
    "15": "MTX_COL6",
    "16": "3V3",
    "17": "GND",
    "18": "KB_ID",
    "19": "AUX_GPIO0", "20": "AUX_GPIO1",
    "21": "AUX_GPIO2", "22": "AUX_ADC",
    "23": "RSVD_0",    "24": "RSVD_1",
    "25": "RSVD_2",    "26": "GND",
}

# Default output path
DEFAULT_OUTPUT = (
    Path(__file__).resolve().parent.parent.parent
    / "agelesslinux" / "ageless_mcu" / "ageless_kb_qwerty"
    / "ageless_kb_qwerty.kicad_sch"
)


def _pin_map(sch, ref: str) -> dict:
    """Return {pin_number: Point} for a placed component."""
    return {pn: pos for pn, pos in sch.list_component_pins(ref)}


def generate(output_path: Path) -> None:
    sch = create_schematic()
    sch.set_paper_size("A3")

    # ── Place switch + diode at each matrix cell ──────────────
    for r in range(ROWS):
        row_y = MATRIX_Y + r * ROW_PITCH

        for c in range(COLS):
            idx = r * COLS + c + 1
            cell_x = MATRIX_X + c * COL_PITCH

            ref_sw = f"SW{idx}"
            ref_d = f"D{idx}"
            key = KEY_NAMES[r][c]

            # Place switch and diode vertically
            sch.components.add(
                "Switch:SW_Push", ref_sw, key,
                position=(cell_x, row_y + SW_DY), rotation=SW_ROT,
            )
            sch.components.add(
                "Device:D_Small", ref_d, "1N4148",
                position=(cell_x, row_y + DIODE_DY), rotation=D_ROT,
            )

            # Wire: switch pin 1 → diode pin 2 (reliable pin-to-pin)
            sch.connect_pins_with_wire(ref_sw, "1", ref_d, "2")

            # Get actual pin positions
            sw_pins = _pin_map(sch, ref_sw)
            d_pins = _pin_map(sch, ref_d)

            # Label on switch pin 2 → row net
            sp2 = sw_pins["2"]
            sch.add_label(f"MTX_ROW{r}", position=(sp2.x, sp2.y))

            # Label on diode pin 1 (cathode) → column net
            dp1 = d_pins["1"]
            sch.add_label(f"MTX_COL{c}", position=(dp1.x, dp1.y))

    # ── Connector J1 (right of matrix) ────────────────────────
    conn_x = MATRIX_X + COLS * COL_PITCH + 40 * G
    conn_y = MATRIX_Y + 16 * G

    sch.components.add(
        "Connector_Generic:Conn_01x26", "J1", "KB_CONN_1x26",
        position=(conn_x, conn_y),
    )

    j1_pins = _pin_map(sch, "J1")

    for pin_num, net_name in CONN_PINS.items():
        pp = j1_pins[pin_num]
        sch.add_label(net_name, position=(pp.x, pp.y), rotation=180)

    # ── Resistor R1: KB_ID → GND ─────────────────────────────
    kb_id_pp = j1_pins["18"]
    r1_x = kb_id_pp.x - 20 * G
    r1_y = kb_id_pp.y

    sch.components.add("Device:R", "R1", "0R", position=(r1_x, r1_y))

    r1_pins = _pin_map(sch, "R1")

    # Pin 1 → KB_ID label
    rp1 = r1_pins["1"]
    sch.add_label("KB_ID", position=(rp1.x, rp1.y), rotation=180)

    # Pin 2 → GND label
    rp2 = r1_pins["2"]
    sch.add_label("GND", position=(rp2.x, rp2.y))

    # ── Save ──────────────────────────────────────────────────
    sch.save_as(str(output_path))

    n_comps = len(list(sch.components.all()))
    n_wires = sum(1 for _ in sch.wires)
    n_labels = sum(1 for _ in sch.labels)
    print(f"Saved: {output_path}")
    print(f"  {n_comps} components, {n_wires} wires, {n_labels} labels")


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT
    if not out.parent.exists():
        print(f"Error: directory {out.parent} does not exist", file=sys.stderr)
        sys.exit(1)
    generate(out)

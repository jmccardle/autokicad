#!/usr/bin/env python3
"""Compute QWERTY v2 keyboard PCB placement and print JSON for batch_move_footprints.

Layout B variant: 12 columns, 5 rows, 56 keys.
Row 0: Esc 1 2 3 4 5 6 7 8 9 0 ⌫           (12)
Row 1: Tab Q W E R T Y U I O P Del          (12)
Row 2: Ctl A S D F G H J K L ; '            (12)
Row 3: SHF Z X C V B N M , . ↑ ↵            (12)
Row 4: Fn  - = SP [empty x4] [ ← ↓ →       (8)

Switch: SW_PUSH_6mm rotated 90° (4.5mm horizontal span)
Diode:  D_DO-35 at +7.0mm X, +1.5mm Y, 270° orientation
Cell pitch: 10.16mm (4 protoboard holes)
"""

import json

# ── Grid parameters ────────────────────────────────────────────
CELL = 10.16       # mm per key (4 protoboard holes)
BOARD_X = 100.0    # PCB origin X
BOARD_Y = 100.0    # PCB origin Y
MARGIN_X = 2.54    # left margin

# QWERTY stagger offsets (mm) per physical row
ROW_OFFSET = {
    0: 0.0,         # number row
    1: 2.54,         # QWERTY row (+1 hole)
    2: 5.08,         # home row (+2 holes)
    3: 7.62,         # Z row (+3 holes)
    4: 2.54,         # bottom row (+1 hole)
}

# Footprint orientations
SW_ORIENT = 90.0
DIODE_DX = 7.0      # diode X offset from switch origin
DIODE_DY = 1.5      # diode Y offset from switch origin
DIODE_ORIENT = 270.0

# ── Physical layout → SW reference mapping ─────────────────────
# Each entry: (physical_row, physical_col, SW_number)
# Derived from the schematic's KEY_NAMES and the user's physical layout.
#
# Schematic matrix (for reference):
# R0: SW1=ESC  SW2=1   SW3=2   SW4=3   SW5=4   SW6=5   SW7=6
# R1: SW8=7    SW9=8   SW10=9  SW11=0  SW12=-  SW13==  SW14=BKSP
# R2: SW15=TAB SW16=Q  SW17=W  SW18=E  SW19=R  SW20=T  SW21=Y
# R3: SW22=U   SW23=I  SW24=O  SW25=P  SW26='  SW27=ENT SW28=DEL
# R4: SW29=CTL SW30=A  SW31=S  SW32=D  SW33=F  SW34=G  SW35=H
# R5: SW36=J   SW37=K  SW38=L  SW39=;  SW40=SHF SW41=. SW42=,
# R6: SW43=SHF SW44=Z  SW45=X  SW46=C  SW47=V  SW48=B  SW49=N
# R7: SW50=M   SW51=FN SW52=SPC SW53=RT SW54=LEFT SW55=DN SW56=UP

LAYOUT = [
    # Physical Row 0: Esc 1 2 3 4 5 6 7 8 9 0 ⌫
    (0, 0, 1),   # ESC
    (0, 1, 2),   # 1
    (0, 2, 3),   # 2
    (0, 3, 4),   # 3
    (0, 4, 5),   # 4
    (0, 5, 6),   # 5
    (0, 6, 7),   # 6
    (0, 7, 8),   # 7
    (0, 8, 9),   # 8
    (0, 9, 10),  # 9
    (0, 10, 11), # 0
    (0, 11, 14), # BKSP

    # Physical Row 1: Tab Q W E R T Y U I O P Del
    (1, 0, 15),  # TAB
    (1, 1, 16),  # Q
    (1, 2, 17),  # W
    (1, 3, 18),  # E
    (1, 4, 19),  # R
    (1, 5, 20),  # T
    (1, 6, 21),  # Y
    (1, 7, 22),  # U
    (1, 8, 23),  # I
    (1, 9, 24),  # O
    (1, 10, 25), # P
    (1, 11, 28), # DEL

    # Physical Row 2: Ctl A S D F G H J K L ; '
    (2, 0, 29),  # CTL
    (2, 1, 30),  # A
    (2, 2, 31),  # S
    (2, 3, 32),  # D
    (2, 4, 33),  # F
    (2, 5, 34),  # G
    (2, 6, 35),  # H
    (2, 7, 36),  # J
    (2, 8, 37),  # K
    (2, 9, 38),  # L
    (2, 10, 39), # ;
    (2, 11, 26), # '

    # Physical Row 3: SHF Z X C V B N M , . ↑ ↵
    (3, 0, 43),  # SHF (left shift)
    (3, 1, 44),  # Z
    (3, 2, 45),  # X
    (3, 3, 46),  # C
    (3, 4, 47),  # V
    (3, 5, 48),  # B
    (3, 6, 49),  # N
    (3, 7, 50),  # M
    (3, 8, 42),  # ,
    (3, 9, 41),  # .
    (3, 10, 56), # UP
    (3, 11, 27), # ENT

    # Physical Row 4: Fn - = SP [empty x4] [ ← ↓ →
    (4, 0, 51),  # FN
    (4, 1, 12),  # -
    (4, 2, 13),  # =
    (4, 3, 52),  # SPC
    # cols 4-7: empty (future space switches)
    (4, 8, 40),  # [ (using second SHF switch — firmware remaps)
    (4, 9, 54),  # LEFT
    (4, 10, 55), # DN
    (4, 11, 53), # RT (→)
]

# ── Connector and resistor ─────────────────────────────────────
PHYS_ROWS = 5
PHYS_COLS = 12


def main():
    moves = []

    for phys_row, phys_col, sw_num in LAYOUT:
        sw_x = BOARD_X + MARGIN_X + phys_col * CELL + ROW_OFFSET[phys_row]
        sw_y = BOARD_Y + phys_row * CELL

        # Switch
        moves.append({
            "reference": f"SW{sw_num}",
            "x_mm": round(sw_x, 3),
            "y_mm": round(sw_y, 3),
            "orientation_deg": SW_ORIENT,
        })

        # Paired diode
        moves.append({
            "reference": f"D{sw_num}",
            "x_mm": round(sw_x + DIODE_DX, 3),
            "y_mm": round(sw_y + DIODE_DY, 3),
            "orientation_deg": DIODE_ORIENT,
        })

    # Connector J1: centered below the key area
    board_width = PHYS_COLS * CELL + 2 * MARGIN_X + max(ROW_OFFSET.values())
    j1_x = round(BOARD_X + (board_width - 63.5) / 2, 3)
    j1_y = round(BOARD_Y + PHYS_ROWS * CELL + 5.0, 3)
    moves.append({
        "reference": "J1",
        "x_mm": j1_x,
        "y_mm": j1_y,
        "orientation_deg": 90.0,
    })

    # Resistor R1: to the right of the connector
    moves.append({
        "reference": "R1",
        "x_mm": round(j1_x + 66.0, 3),
        "y_mm": j1_y,
        "orientation_deg": 0.0,
    })

    print(json.dumps(moves, indent=2))


if __name__ == "__main__":
    main()

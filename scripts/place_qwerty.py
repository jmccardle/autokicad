#!/usr/bin/env python3
"""Compute QWERTY keyboard PCB placement and print JSON for batch_move_footprints.

Switch footprint: SW_PUSH_6mm
  Default pads: (0,0) (6.5,0) (0,4.5) (6.5,4.5) — 6.5mm H × 4.5mm V
  At 90° rotation: pads span 4.5mm H × 6.5mm V — better fit in square cells

Diode footprint: D_DO-35_SOD27_P7.62mm_Horizontal
  Pads at (0,0) and (7.62,0). At 270° rotation: runs vertically downward.
"""

import json

# Grid parameters
CELL = 10.16  # mm, 4 protoboard holes
COLS = 7
ROWS = 6
BOARD_WIDTH = 79.248
MARGIN = (BOARD_WIDTH - COLS * CELL) / 2  # 4.064mm
BOARD_X = 100.0
BOARD_Y = 100.0

# Row stagger offsets (mm)
ROW_OFFSET = {
    0: 0.0,
    1: 2.54,
    2: 5.08,
    3: 2.54,
    4: 0.0,
    5: 2.54,
}

# Switch rotation: 90° makes the 6.5mm span vertical, 4.5mm span horizontal
SW_ORIENT = 90.0

# After 90° rotation, the switch pads span ~4.5mm horizontally.
# Place diode to the right with enough clearance.
# Switch right pad edge at ~4.5 + 1.0 = 5.5mm from origin.
# Diode pad left edge needs to clear that.
DIODE_DX = 7.0   # diode origin X offset from switch origin
DIODE_DY = 1.5   # diode origin Y offset
DIODE_ORIENT = 270.0

moves = []

for sw_num in range(1, 43):
    # SW1-SW7 = row 0, SW8-SW14 = row 1, etc.
    idx = sw_num - 1
    row = idx // COLS
    col = idx % COLS

    sw_x = BOARD_X + MARGIN + col * CELL + ROW_OFFSET[row]
    sw_y = BOARD_Y + row * CELL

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

# Connector J1: 1x26 pin header, rotated 90°, centered on board width
j1_x = round(BOARD_X + (BOARD_WIDTH - 63.5) / 2, 3)  # 107.874
j1_y = round(BOARD_Y + ROWS * CELL + 5.0, 3)          # 165.96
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

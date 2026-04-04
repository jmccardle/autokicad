# Ageless Linux QWERTY Keyboard v2 -- Layout Proposals

## Constraints Summary

| Parameter          | Value                                              |
|--------------------|----------------------------------------------------|
| Electrical matrix  | 8 rows x 7 columns = 56 positions (PCF8575)       |
| Key pitch          | 10.16mm (4 protoboard holes per key, THT switches) |
| Diodes             | 1N4148 per key, horizontal THT (cathode -> row)    |
| Connector          | 1x26 pin header (8 rows + 7 cols + power/aux)      |
| QWERTY stagger     | +0, +2.54, +5.08, +7.62, +2.54mm per row          |
| Brain board width  | ~80mm                                              |
| V1 board           | 7 cols, 42 keys, 6x7 matrix                       |

### Key Inventory (56 keys)

| Category   | Count | Keys                                       |
|------------|-------|--------------------------------------------|
| Alpha      | 26    | A-Z                                        |
| Digits     | 10    | 0-9                                        |
| Navigation | 4     | Left, Down, Up, Right                      |
| Editing    | 3     | Backspace, Delete, Tab                     |
| Action     | 3     | Space, Enter, Escape                       |
| Modifiers  | 4     | Shift (x2), Ctrl, Fn                       |
| Symbols    | 6     | , . ; ' - =                               |
| **Total**  | **56**|                                            |

### Matrix Budget vs Space Bar Size

Space bar width is the central tradeoff. Each parallel space switch
consumes one electrical matrix position:

| Space switches | Space width | Matrix positions used | Keys dropped     |
|----------------|-------------|-----------------------|------------------|
| 1              | 10.16mm     | 56 (exact fit)        | None             |
| 2              | 20.32mm     | 57 -> drop 1 key      | Delete           |
| 3              | 30.48mm     | 58 -> drop 2 keys     | Delete + 2nd Shift |

Dropped keys move to the Fn layer (Fn+Backspace -> Delete, single Shift
is sufficient with firmware Caps Lock on Fn+Shift).

---

## Shared Fn Layer

All proposals use the same Fn layer design. The key insight: **Shift
handles standard shifted symbols natively via HID keycodes** (!@#$%^&*
etc.), so the Fn layer is reserved for keycodes that have no physical key.

### Fn + Key -> Missing Keycodes

| Fn + Key | HID Keycode Sent | Output    | + Shift gives |
|----------|------------------|-----------|---------------|
| Esc      | KC_GRAVE         | \`        | ~             |
| ,        | KC_LBRACKET      | [         | {             |
| .        | KC_RBRACKET      | ]         | }             |
| ;        | KC_SLASH         | /         | ?             |
| '        | KC_BACKSLASH     | \\        | \|            |

**Rationale**: , and . are "opening/closing" like [ and ]. On a full
keyboard, ; sits near / in right-hand territory. ' sits near \\ in the
far-right area. Esc -> \` follows the standard 60% keyboard convention.

### Fn + Key -> Function Keys & Navigation

| Fn + Key | Output    |
|----------|-----------|
| 1-9, 0   | F1-F10   |
| -        | F11       |
| =        | F12       |
| Up       | Page Up   |
| Down     | Page Down |
| Left     | Home      |
| Right    | End       |
| BS       | Delete    |
| Tab      | Insert    |

For proposals without dedicated arrow keys, Fn+H/J/K/L provides
vim-style navigation (Left/Down/Up/Right).

---

## Proposal A: "Compact 56"

**All 56 keys, single-switch space, narrowest board.**

| Property       | Value                                   |
|----------------|-----------------------------------------|
| Target user    | Child learning to type                  |
| Grid           | 10 columns x 6 rows                    |
| Space switches | 1 (10.16mm)                             |
| Keys dropped   | None -- all 56 keys have physical switches |
| Board width    | ~113mm (10 x 10.16 + 7.62 stagger + margins) |
| Board height   | ~69mm (6 x 10.16 + margins)            |

### Physical Layout

```
 +0.0mm  [ 1 ][ 2 ][ 3 ][ 4 ][ 5 ][ 6 ][ 7 ][ 8 ][ 9 ][ 0 ]
 +2.5mm   [ Q ][ W ][ E ][ R ][ T ][ Y ][ U ][ I ][ O ][ P ]
 +5.1mm    [ A ][ S ][ D ][ F ][ G ][ H ][ J ][ K ][ L ][ ; ]
 +7.6mm     [SHL][ Z ][ X ][ C ][ V ][ B ][ N ][ M ][ , ][ . ]
 +2.5mm   [CTL][ESC][TAB][ ' ][SPC][ - ][ = ][BSP][ ^ ][ FN]
 +5.1mm    [SHR][DEL]                   [ENT][ < ][ v ][ > ]
```

Key: `^` = Up, `v` = Down, `<` = Left, `>` = Right

**Arrow cluster**: Up (R4,C8) sits directly above Down (R5,C8) with the
natural 2.54mm stagger offset. Left/Down/Right (R5,C7-C9) form the base
of a proper inverted-T.

**Row 5** has 6 keys with a physical gap between Del (C1) and Enter (C6).
The gap is 5 empty switch positions -- dead space on the PCB but keeps
the arrows right-aligned and the modifiers left-aligned.

### Electrical Matrix Mapping

Row-major for the left 7 columns, overflow into rows 5-7:

| Key | Phys (R,C) | Elec (R,C) |   | Key | Phys (R,C) | Elec (R,C) |
|-----|------------|------------|---|-----|------------|------------|
| 1   | 0,0        | 0,0        |   | 7   | 0,6        | 0,6        |
| 2   | 0,1        | 0,1        |   | 8   | 0,7        | 5,0        |
| 3   | 0,2        | 0,2        |   | 9   | 0,8        | 5,1        |
| 4   | 0,3        | 0,3        |   | 0   | 0,9        | 5,2        |
| 5   | 0,4        | 0,4        |   | Q   | 1,0        | 1,0        |
| 6   | 0,5        | 0,5        |   | ...through...       | |
| P   | 1,9        | 5,5        |   | ;   | 2,9        | 6,4        |
| SHL | 3,0        | 3,0        |   | .   | 3,9        | 7,0        |
| CTL | 4,0        | 4,0        |   | FN  | 4,9        | 7,3        |
| SHR | 5,0        | 7,4        |   | >   | 5,5        | 7,6        |

*(Full 56-entry table omitted; follows the same left-7/overflow pattern.)*

### Pros and Cons

| Pros                                        | Cons                                        |
|---------------------------------------------|---------------------------------------------|
| All 56 keys present, nothing hidden on Fn   | Space bar is a single 10.16mm switch        |
| Narrowest board (~113mm)                    | Bottom row is cramped with 10 keys          |
| Two Shifts for a learner                    | Apostrophe and symbols in unusual positions  |
| Proper inverted-T arrow cluster             | 6 rows makes the board taller than others   |
| Electrical matrix maps 1:1 to physical rows | Row 5 has large gap (5 empty positions)     |

---

## Proposal B: "Classic 55" (RECOMMENDED)

**Traditional key positions, dual-switch space, inverted-T arrows.**

| Property       | Value                                   |
|----------------|-----------------------------------------|
| Target user    | General purpose (child or adult)        |
| Grid           | 11 columns x 5 rows + 3-key arrow row  |
| Space switches | 2 (20.32mm)                             |
| Keys dropped   | Delete (-> Fn+Backspace)                |
| Board width    | ~123mm (11 x 10.16 + 7.62 + margins)   |
| Board height   | ~69mm (6 rows including arrow cluster)  |

### Physical Layout

```
 +0.0mm  [ESC][ 1 ][ 2 ][ 3 ][ 4 ][ 5 ][ 6 ][ 7 ][ 8 ][ 9 ][ 0 ]
 +2.5mm   [TAB][ Q ][ W ][ E ][ R ][ T ][ Y ][ U ][ I ][ O ][ P ]
 +5.1mm    [CTL][ A ][ S ][ D ][ F ][ G ][ H ][ J ][ K ][ L ][ ; ]
 +7.6mm     [SHL][ Z ][ X ][ C ][ V ][ B ][ N ][ M ][ , ][ . ][SHR]
 +2.5mm   [ FN][ ' ][ - ][ = ][SP1][SP2][BSP][ENT]          [ ^ ]
 +5.1mm                                               [ < ][ v ][ > ]
```

**Esc** at top-left, **Tab** left of Q, **Ctrl** left of A, **Shift**
flanking the Z row -- all in traditional positions. **Backspace** and
**Enter** are on the bottom-right of the thumb row, immediately reachable.

**Arrow cluster**: Up (R4,C10) over Down (R5,C10), with Left (R5,C9) and
Right (R5,C11) flanking. Proper inverted-T at the board's right edge.

### Electrical Matrix Mapping

Strategy: physical rows 0-4 columns 0-6 map directly to electrical rows
0-4. The 21 overflow keys (physical columns 7-10 across all rows, plus
the 3 arrow keys) fill electrical rows 5-7.

**Complete mapping (56 positions):**

| Key  | Phys (R,C) | Elec (R,C) |   | Key  | Phys (R,C) | Elec (R,C) |
|------|------------|------------|---|------|------------|------------|
| ESC  | 0,0        | 0,0        |   | 7    | 0,7        | 5,0        |
| 1    | 0,1        | 0,1        |   | 8    | 0,8        | 5,1        |
| 2    | 0,2        | 0,2        |   | 9    | 0,9        | 5,2        |
| 3    | 0,3        | 0,3        |   | 0    | 0,10       | 5,3        |
| 4    | 0,4        | 0,4        |   | U    | 1,7        | 5,4        |
| 5    | 0,5        | 0,5        |   | I    | 1,8        | 5,5        |
| 6    | 0,6        | 0,6        |   | O    | 1,9        | 5,6        |
| TAB  | 1,0        | 1,0        |   | P    | 1,10       | 6,0        |
| Q    | 1,1        | 1,1        |   | J    | 2,7        | 6,1        |
| W    | 1,2        | 1,2        |   | K    | 2,8        | 6,2        |
| E    | 1,3        | 1,3        |   | L    | 2,9        | 6,3        |
| R    | 1,4        | 1,4        |   | ;    | 2,10       | 6,4        |
| T    | 1,5        | 1,5        |   | M    | 3,7        | 6,5        |
| Y    | 1,6        | 1,6        |   | ,    | 3,8        | 6,6        |
| CTL  | 2,0        | 2,0        |   | .    | 3,9        | 7,0        |
| A    | 2,1        | 2,1        |   | SHR  | 3,10       | 7,1        |
| S    | 2,2        | 2,2        |   | ENT  | 4,7        | 7,2        |
| D    | 2,3        | 2,3        |   | Up   | 4,10       | 7,3        |
| F    | 2,4        | 2,4        |   | Left | 5,9        | 7,4        |
| G    | 2,5        | 2,5        |   | Down | 5,10       | 7,5        |
| H    | 2,6        | 2,6        |   | Right| 5,11       | 7,6        |
| SHL  | 3,0        | 3,0        |   |      |            |            |
| Z    | 3,1        | 3,1        |   |      |            |            |
| X    | 3,2        | 3,2        |   |      |            |            |
| C    | 3,3        | 3,3        |   |      |            |            |
| V    | 3,4        | 3,4        |   |      |            |            |
| B    | 3,5        | 3,5        |   |      |            |            |
| N    | 3,6        | 3,6        |   |      |            |            |
| FN   | 4,0        | 4,0        |   |      |            |            |
| '    | 4,1        | 4,1        |   |      |            |            |
| -    | 4,2        | 4,2        |   |      |            |            |
| =    | 4,3        | 4,3        |   |      |            |            |
| SP1  | 4,4        | 4,4        |   |      |            |            |
| SP2  | 4,5        | 4,5        |   |      |            |            |
| BSP  | 4,6        | 4,6        |   |      |            |            |

### Electrical Matrix Grid View

```
         Col 0  Col 1  Col 2  Col 3  Col 4  Col 5  Col 6
Row 0  [  ESC] [  1  ] [  2  ] [  3  ] [  4  ] [  5  ] [  6  ]
Row 1  [  TAB] [  Q  ] [  W  ] [  E  ] [  R  ] [  T  ] [  Y  ]
Row 2  [  CTL] [  A  ] [  S  ] [  D  ] [  F  ] [  G  ] [  H  ]
Row 3  [  SHL] [  Z  ] [  X  ] [  C  ] [  V  ] [  B  ] [  N  ]
Row 4  [  FN ] [  '  ] [  -  ] [  =  ] [ SP1 ] [ SP2 ] [ BSP ]
Row 5  [  7  ] [  8  ] [  9  ] [  0  ] [  U  ] [  I  ] [  O  ]
Row 6  [  P  ] [  J  ] [  K  ] [  L  ] [  ;  ] [  M  ] [  ,  ]
Row 7  [  .  ] [ SHR ] [ ENT ] [  Up ] [ Left] [ Down] [Right]
```

**Routing notes**: Electrical rows 0-4 correspond to the left 7 physical
columns -- row lines run straight horizontally. Electrical rows 5-7 serve
the right side of the board (physical cols 7-11). Column lines 0-6 run
vertically through all 6 physical rows. The overflow region (right 4-5
physical columns) requires row lines from rows 5-7 to jog right, but
all connections stay on the right half of the board.

### Pros and Cons

| Pros                                           | Cons                                        |
|------------------------------------------------|---------------------------------------------|
| Traditional Esc/Tab/Ctrl/Shift positions       | No dedicated Delete (Fn+BS)                 |
| 20mm space bar -- decent for thumbs            | ~123mm wide (50% wider than brain board)    |
| Proper inverted-T arrow cluster                | 21 overflow keys need creative routing      |
| Both Shifts present                            | Symbols (', -, =) in bottom row, not top    |
| Only 1 key dropped (Delete, rarely used)       |                                             |
| Good for learners AND adult typists            |                                             |

---

## Proposal C: "Wide Traditional"

**Most like a real keyboard. Triple-switch space, 12-wide.**

| Property       | Value                                    |
|----------------|------------------------------------------|
| Target user    | Adult touch-typist                       |
| Grid           | 12 columns x 4 rows + bottom + arrows   |
| Space switches | 3 (30.48mm)                              |
| Keys dropped   | Delete (-> Fn+BS), 2nd Shift             |
| Board width    | ~134mm (12 x 10.16 + 7.62 + margins)    |
| Board height   | ~69mm (6 rows including arrow cluster)   |

### Physical Layout

```
 +0.0mm  [ESC][ 1 ][ 2 ][ 3 ][ 4 ][ 5 ][ 6 ][ 7 ][ 8 ][ 9 ][ 0 ][BSP]
 +2.5mm   [TAB][ Q ][ W ][ E ][ R ][ T ][ Y ][ U ][ I ][ O ][ P ][ ' ]
 +5.1mm    [CTL][ A ][ S ][ D ][ F ][ G ][ H ][ J ][ K ][ L ][ ; ][ENT]
 +7.6mm     [SHL][ Z ][ X ][ C ][ V ][ B ][ N ][ M ][ , ][ . ][ - ][ = ]
 +2.5mm   [ FN]               [SP1][SP2][SP3]                    [ ^ ]
 +5.1mm                                                    [ < ][ v ][ > ]
```

**Backspace** at top-right (traditional position). **Enter** right of
home row (traditional). **Apostrophe** right of P (close to standard \[
position on a full keyboard -- mnemonic for Fn+' -> \\).

**Arrow cluster**: Same inverted-T as Proposal B, at the far right edge.
Row 4 is sparse (FN, 3 spaces, Up = 5 keys across 12 columns) but all
keys are where a typist expects them.

### Electrical Matrix Mapping

Same row-major strategy. Rows 0-3 cols 0-6 = 28 positions (left 7 of
each 12-wide row). Row 4 uses cols 0-6 for its 5 keys (FN + 3 space +
blank + blank + Up mapped to cols 0,4,5,6 plus overflow). Rows 5-7
absorb the 28 overflow keys.

| Key  | Phys (R,C) | Elec (R,C) |   | Key  | Phys (R,C) | Elec (R,C) |
|------|------------|------------|---|------|------------|------------|
| ESC  | 0,0        | 0,0        |   | 8    | 0,8        | 5,1        |
| 1    | 0,1        | 0,1        |   | 9    | 0,9        | 5,2        |
| 2    | 0,2        | 0,2        |   | 0    | 0,10       | 5,3        |
| 3    | 0,3        | 0,3        |   | BSP  | 0,11       | 5,4        |
| 4    | 0,4        | 0,4        |   | I    | 1,8        | 5,5        |
| 5    | 0,5        | 0,5        |   | O    | 1,9        | 5,6        |
| 6    | 0,6        | 0,6        |   | P    | 1,10       | 6,0        |
| 7    | 0,7        | 5,0        |   | '    | 1,11       | 6,1        |
| TAB  | 1,0        | 1,0        |   | K    | 2,8        | 6,2        |
| Q    | 1,1        | 1,1        |   | L    | 2,9        | 6,3        |
| W    | 1,2        | 1,2        |   | ;    | 2,10       | 6,4        |
| E    | 1,3        | 1,3        |   | ENT  | 2,11       | 6,5        |
| R    | 1,4        | 1,4        |   | ,    | 3,8        | 6,6        |
| T    | 1,5        | 1,5        |   | .    | 3,9        | 7,0        |
| Y    | 1,6        | 1,6        |   | -    | 3,10       | 7,1        |
| U    | 1,7        | 1,7        |   | =    | 3,11       | 7,2        |
| CTL  | 2,0        | 2,0        |   | Up   | 4,11       | 7,3        |
| A    | 2,1        | 2,1        |   | Left | 5,9        | 7,4        |
| S    | 2,2        | 2,2        |   | Down | 5,10       | 7,5        |
| D    | 2,3        | 2,3        |   | Right| 5,11       | 7,6        |
| F    | 2,4        | 2,4        |   |      |            |            |
| G    | 2,5        | 2,5        |   |      |            |            |
| H    | 2,6        | 2,6        |   |      |            |            |
| J    | 2,7        | 2,7        |   |      |            |            |
| SHL  | 3,0        | 3,0        |   |      |            |            |
| Z    | 3,1        | 3,1        |   |      |            |            |
| X    | 3,2        | 3,2        |   |      |            |            |
| C    | 3,3        | 3,3        |   |      |            |            |
| V    | 3,4        | 3,4        |   |      |            |            |
| B    | 3,5        | 3,5        |   |      |            |            |
| N    | 3,6        | 3,6        |   |      |            |            |
| M    | 3,7        | 3,7        |   |      |            |            |
| FN   | 4,0        | 4,0        |   |      |            |            |
| SP1  | 4,4        | 4,4        |   |      |            |            |
| SP2  | 4,5        | 4,5        |   |      |            |            |
| SP3  | 4,6        | 4,6        |   |      |            |            |

Note: Electrical rows 0-4 map the first 7-8 physical columns. Rows 5-7
handle the right-side overflow. Row 4 has sparse usage (FN at col 0,
space at cols 4-6, rest overflow) since the physical bottom row has only
5 keys spread across 12 columns.

### Pros and Cons

| Pros                                         | Cons                                         |
|----------------------------------------------|----------------------------------------------|
| Most familiar layout for touch-typists       | Widest board (~134mm, 67% wider than brain)  |
| 30mm space bar -- good thumb target          | Only 1 Shift key (left only)                 |
| BS top-right, Enter right of home (standard) | Bottom 2 rows are very sparse                |
| Real inverted-T arrows                       | No Delete key (Fn+BS)                        |
| All symbols in expected positions            | 28 overflow keys = most complex routing      |

---

## Proposal D: "Power Compact"

**No dedicated arrows. Extra symbols on primary layer. Vim-style nav.**

| Property       | Value                                    |
|----------------|------------------------------------------|
| Target user    | Power user / programmer                  |
| Grid           | 11 columns x 5 rows                     |
| Space switches | 3 (30.48mm)                              |
| Keys dropped   | Arrows (-> Fn+HJKL), Delete (-> Fn+BS), 2nd Shift |
| Keys added     | \` (backtick) and / (forward slash)      |
| Board width    | ~123mm (11 x 10.16 + 7.62 + margins)    |
| Board height   | ~58mm (5 rows + margins, shortest)       |

### Physical Layout

```
 +0.0mm  [ESC][ 1 ][ 2 ][ 3 ][ 4 ][ 5 ][ 6 ][ 7 ][ 8 ][ 9 ][ 0 ]
 +2.5mm   [TAB][ Q ][ W ][ E ][ R ][ T ][ Y ][ U ][ I ][ O ][ P ]
 +5.1mm    [CTL][ A ][ S ][ D ][ F ][ G ][ H ][ J ][ K ][ L ][ ; ]
 +7.6mm     [SHL][ Z ][ X ][ C ][ V ][ B ][ N ][ M ][ , ][ . ][ / ]
 +2.5mm   [ FN][ ` ][ ' ][ - ][SP1][SP2][SP3][ = ][BSP][ENT]
```

Row counts: 11 + 11 + 11 + 11 + 10 = **54 matrix positions**.
52 unique logical keys + 2 extra space switches = 54.
2 matrix positions unused (budget of 56).

**/ (forward slash)** gets a dedicated key at the right end of the Z row,
exactly where it sits on a standard US keyboard. **\` (backtick)** gets a
physical key on the bottom row, critical for shell commands, markdown,
and programming. These two additions eliminate the most commonly-needed
Fn combos.

**Arrow navigation** is via Fn+H/J/K/L (vim-style):
- Fn+H = Left, Fn+J = Down, Fn+K = Up, Fn+L = Right
- Fn+A/S/D/F could alternatively provide WASD arrows

### Electrical Matrix Mapping

Only 54 of 56 positions used. Physical cols 0-6 map to electrical rows
0-4 cols 0-6 (35 positions). The 19 overflow keys fill rows 5-7 with
2 positions left empty.

| Key  | Phys (R,C) | Elec (R,C) |   | Key  | Phys (R,C) | Elec (R,C) |
|------|------------|------------|---|------|------------|------------|
| ESC  | 0,0        | 0,0        |   | 8    | 0,8        | 5,1        |
| 1    | 0,1        | 0,1        |   | 9    | 0,9        | 5,2        |
| 2    | 0,2        | 0,2        |   | 0    | 0,10       | 5,3        |
| 3    | 0,3        | 0,3        |   | I    | 1,8        | 5,4        |
| 4    | 0,4        | 0,4        |   | O    | 1,9        | 5,5        |
| 5    | 0,5        | 0,5        |   | P    | 1,10       | 5,6        |
| 6    | 0,6        | 0,6        |   | K    | 2,8        | 6,0        |
| 7    | 0,7        | 5,0        |   | L    | 2,9        | 6,1        |
| TAB  | 1,0        | 1,0        |   | ;    | 2,10       | 6,2        |
| Q    | 1,1        | 1,1        |   | ,    | 3,8        | 6,3        |
| W    | 1,2        | 1,2        |   | .    | 3,9        | 6,4        |
| E    | 1,3        | 1,3        |   | /    | 3,10       | 6,5        |
| R    | 1,4        | 1,4        |   | =    | 4,7        | 6,6        |
| T    | 1,5        | 1,5        |   | BSP  | 4,8        | 7,0        |
| Y    | 1,6        | 1,6        |   | ENT  | 4,9        | 7,1        |
| U    | 1,7        | 1,7        |   |      |            |            |
| CTL  | 2,0        | 2,0        |   | *(7,2 through 7,6 = empty)* | |
| A    | 2,1        | 2,1        |   |      |            |            |
| S    | 2,2        | 2,2        |   |      |            |            |
| D    | 2,3        | 2,3        |   |      |            |            |
| F    | 2,4        | 2,4        |   |      |            |            |
| G    | 2,5        | 2,5        |   |      |            |            |
| H    | 2,6        | 2,6        |   |      |            |            |
| J    | 2,7        | 2,7        |   |      |            |            |
| SHL  | 3,0        | 3,0        |   |      |            |            |
| Z    | 3,1        | 3,1        |   |      |            |            |
| X    | 3,2        | 3,2        |   |      |            |            |
| C    | 3,3        | 3,3        |   |      |            |            |
| V    | 3,4        | 3,4        |   |      |            |            |
| B    | 3,5        | 3,5        |   |      |            |            |
| N    | 3,6        | 3,6        |   |      |            |            |
| M    | 3,7        | 3,7        |   |      |            |            |
| FN   | 4,0        | 4,0        |   |      |            |            |
| \`   | 4,1        | 4,1        |   |      |            |            |
| '    | 4,2        | 4,2        |   |      |            |            |
| -    | 4,3        | 4,3        |   |      |            |            |
| SP1  | 4,4        | 4,4        |   |      |            |            |
| SP2  | 4,5        | 4,5        |   |      |            |            |
| SP3  | 4,6        | 4,6        |   |      |            |            |

Note: With only 19 overflow keys, electrical rows 5-6 are mostly full
and row 7 has 5 empty positions. These unused positions simplify routing
and leave room if a future revision adds keys (e.g., Super/Win).

### Modified Fn Layer

Since / and \` have physical keys, the Fn layer is lighter:

| Fn + Key | Output    | Note                            |
|----------|-----------|----------------------------------|
| Esc      | (no change) | \` already has a physical key  |
| ,        | [         |                                  |
| .        | ]         |                                  |
| ;        | (available) | / already has a physical key  |
| '        | \\        |                                  |
| H        | Left      | Vim-style navigation             |
| J        | Down      |                                  |
| K        | Up        |                                  |
| L        | Right     |                                  |
| BS       | Delete    |                                  |

Fn+; is freed up. Options: map to ? (Shift+/ on a standard keyboard),
or use for a macro/shortcut.

### Pros and Cons

| Pros                                           | Cons                                        |
|------------------------------------------------|---------------------------------------------|
| Shortest board (5 rows, ~58mm)                 | No dedicated arrow keys                     |
| \` and / on primary layer (great for coding)   | Requires learning Fn+HJKL immediately       |
| 30mm space bar                                 | Only 1 Shift key                            |
| Simplest routing (fewest overflow keys)        | No Delete key                               |
| 2 spare matrix positions for future use        | Bad for beginners / hunt-and-peck typists   |
| Clean, minimal aesthetic                       |                                             |

---

## Comparison

| Feature               | A: Compact 56  | B: Classic 55   | C: Wide Trad   | D: Power       |
|-----------------------|----------------|-----------------|-----------------|----------------|
| Columns               | 10             | 11              | 12              | 11             |
| Physical rows         | 6              | 5 + arrows      | 4 + bottom + arrows | 5          |
| Board width           | ~113mm         | ~123mm          | ~134mm          | ~123mm         |
| Board height          | ~69mm          | ~69mm           | ~69mm           | ~58mm          |
| Space switches        | 1 (10mm)       | 2 (20mm)        | 3 (30mm)        | 3 (30mm)       |
| Dedicated arrows      | Yes (inv-T)    | Yes (inv-T)     | Yes (inv-T)     | No (Fn+HJKL)  |
| Dedicated Delete      | Yes            | No              | No              | No             |
| Shift keys            | 2              | 2               | 1               | 1              |
| Dedicated \` key      | No             | No              | No              | Yes            |
| Dedicated / key       | No             | No              | No              | Yes            |
| Matrix positions used | 56/56          | 56/56           | 56/56           | 54/56          |
| Keys dropped          | 0              | 1               | 2               | 5 (+ 2 added)  |
| Target user           | Learner        | General         | Touch-typist    | Power user     |
| Routing complexity    | Moderate       | Moderate        | High            | Low            |

---

## Recommendation: Proposal B ("Classic 55")

### Rationale

Proposal B provides the best balance across all design questions:

1. **Space bar (2 switches, 20mm)**: A single 10mm space (Proposal A) is
   awkward to hit reliably. 30mm (Proposals C, D) is nice but costs 2
   keys. 20mm is a practical minimum that both thumbs can find.

2. **Backspace in thumb row**: Placing BS at (R4,C6) puts it directly
   under the right index finger when hands drop from home row. This is
   faster than reaching to the top-right corner (Proposal C), especially
   for a child. The top-right position only wins for muscle-memory adults.

3. **Inverted-T arrows**: Dedicated arrow keys matter for beginners,
   navigation-heavy tasks (text editing, file browsers), and games.
   Fn+HJKL (Proposal D) is efficient but has a learning cliff.

4. **Both Shifts**: Having left AND right Shift allows proper touch-typing
   technique (left Shift for right-hand letters, right Shift for left-hand
   letters). Proposals C and D sacrifice this.

5. **Board width (~123mm)**: Wider than the brain board (~80mm), but a
   QWERTY layout cannot meaningfully fit in 80mm. The 10 letters Q-P
   alone need 101.6mm. At 123mm, the keyboard is comfortably wider without
   being unwieldy. It aligns with the constraint note that boards can go
   up to ~152mm.

6. **Only Delete is dropped**: Delete is the least-used editing key.
   Fn+Backspace is a natural, discoverable combo. All other keys have
   physical switches.

7. **Target user flexibility**: The traditional Esc/Tab/Ctrl/Shift
   positions work for both a child learning to type (keys are where
   educational materials show them) and an adult touch-typist (muscle
   memory transfers directly).

### Where the other proposals fit

- **Proposal A** is better if matching the brain board width is a hard
  requirement and the single-switch space is tolerable.
- **Proposal C** is better if the primary user is an adult touch-typist
  who prioritizes traditional BS/Enter positions over board compactness.
- **Proposal D** is better if the keyboard will primarily serve
  developers and the shorter board height is valued.

---

## Appendix: Design Question Resolutions

| # | Question                         | Resolution for Proposal B                     |
|---|----------------------------------|------------------------------------------------|
| 1 | Space switches: 2 vs 3?         | **2** -- fits 56-matrix budget with only 1 key dropped |
| 2 | Backspace: top-right vs thumb?   | **Thumb row** -- faster reach, better for kids |
| 3 | Arrow cluster placement?         | **Inverted-T, bottom-right** -- dedicated row  |
| 4 | Enter: wide (2 switches) vs 1?   | **Single switch** -- saves matrix position     |
| 5 | Fn combos for \[ \] \\ / ?      | Fn+, Fn+. Fn+' Fn+; -- see Shared Fn Layer    |
| 6 | Board width match brain board?   | **No, allow wider** (~123mm) -- QWERTY demands 10+ cols |
| 7 | Target: kid or adult?            | **Both** -- traditional positions transfer either way |

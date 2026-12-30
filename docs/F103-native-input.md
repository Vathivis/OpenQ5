# Native G-code and travel tests

The [reader](../firmware/f103/gcode.c) and [travel state](../firmware/f103/travel.c) run in ARM tests. Neither is in DEV-03. No motor, heater, extruder or file operation is connected to this code.

## Input

The receiver accepts a byte at a time. CR, LF or end of file finishes the line. It drops a damaged or oversized line through its terminator. It distinguishes an empty line, a valid command, a duplicate, a resend request, invalid syntax and a stop. A recognizable M112 or M81 takes priority over a bad line number or checksum. A stop result still needs a caller to stop the machine.

The [reconstructed receiver](../src/f103/command_input.c) supplies the command families, text handling, XOR checksum and low 16-bit sequence rules. The native version keeps filename spaces and has no fixed SRAM address. It uses 159 bytes before the terminator, accepts one command per line and rejects repeated or missing numeric words. G28 permits bare X, Y and Z. Arguments use four decimal places. Adjacent E starts a new word. The parser does not accept a decimal exponent. These are native implementation choices.

## Planned position

The planner supports G0, G1, G20, G21, G90, G91, G92, M82 and M83. A fixture supplies a known starting point. G92 cannot establish a position on its own. Each request first prepares a candidate. The caller must consume the validated path before it can commit a change to the planned position. A rejected request leaves that position unchanged. Planned position does not measure physical position.

Relative requests retain fractions smaller than one tower step. Extrusion uses integer steps per millimeter from the machine profile. The tests use a simulated ready input to exercise the numeric conversion. A cold request rejects the whole move. This differs from the [comparison build](../src/f103/linear_move.c), which can keep the XYZ motion while suppressing E. There is no extruder pulse output.

## Verification

Run the following commands with the [native toolchain](F103-native.md#build-and-test-offline).

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/native_gcode_test.py
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/native_travel_test.py
```

The [parser test](../reconstruction/native_gcode_test.py) covers 18,458 bytes in 567 framed lines. The [travel test](../reconstruction/native_travel_test.py) passes 37 synthetic commands through the parser and checks 937 segments against a separate numerical model. Tests include a failed move near the top, changing units, origin offsets, cold extrusion, duplicate commands and an attempt to commit a partial path. No commands were sent to a printer.

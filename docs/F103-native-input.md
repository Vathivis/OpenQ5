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

## Establish the reference position

The [native home sequence](../firmware/f103/homing.c) is a calculator for switch samples and step masks. It runs only in the ARM tests. There is no GPIO or serial route to it in DEV-03. It needs a validated geometry, the corresponding positive-home Q5 profile and a separate distance limit for the first approach. The assigned limit must fit the actual available travel.

The [reconstruction](../src/f103/sd_home_delta.c) uses two approaches, a backoff and the saved switch trims. For the Q5 the [derived configuration](../src/f103/config.c) sets a 2 mm backoff at offset `0x88` and zero extra Z clearance at `0x94`. [The delta switch code](../src/f103/delta_endstops.c) stops individual towers. The native version keeps the 2 mm and the second approach at one third speed. It adds the following checks and changes.

1. Start with three open samples. Freeze an axis on its first raw contact. Require three consecutive active samples in at most eight samples. Keep each confirmed switch active until all three have closed.
2. Descend 160 steps on each tower. Require stable release before the second approach. Reject a second contact more than 20 steps from the expected 160. Stop if a tower misses its own limit.
3. After the second contact, move down by the saved trim on each tower plus a common 160 steps. This extra 2 mm leaves all three switches open. With the profile read from the test Q5 the three distances are 186, 178 and 160 steps. The calculated center Z after this descent is 17,322 steps (216.525 mm).
4. Reject early or late ticks, probe contact, cancellation, unstable inputs and failed release. Suppress every pending step on a fault. A failed sequence has no alignment move and produces no position.

The [ARM test](../reconstruction/native_homing_test.py) ran 49 sequences with 15,615 samples and 12 invalid profile or distance cases. It checked the step count on each tower and the position after release. These switches are simulated. The test does not qualify the initial distance, switch repeatability, time limits, speed, driver polarity or carriage travel on hardware. Before a driver can use this code it must check the interlocks and actual live inputs at each pulse. Drop the reference on a missed pulse, stop or drive release.

## Schedule all four drives in RAM

The [feed scheduler](../firmware/f103/feed.c) takes an accepted travel request. It shares the E steps among all segments with an integer remainder. For a move with no XYZ travel it uses segments of at most 1 mm of filament. For mixed motion it preserves the path duration or extends it if E needs more time. The event spacing is at least 200 µs. A step mask can select several of the four drives. The direction bits are logical. There is no driver output.

The consumer must acknowledge each event before asking for the next one. Completion after the last event commits the modal position. A stop, a switch input, a failed path or loss of the extrusion condition discards the position. A real motion backend would also need to watch the interlocks throughout each interval. The current scheduler uses rest-to-rest moves without lookahead, and extrusion-only speed changes have no acceleration ramp.

The [ARM test](../reconstruction/native_feed_test.py) checked 18 input lines and 5,012 events. An independent calculation checked each interval, mask and direction. The test included retracts, moves with more E steps than tower steps, cold rejection, loss of heat and cancellation on the final acknowledgment. No motor or heater was connected.

The [native interpreter](F103-native-executor.md) uses these components in a synthetic job with simulated switch and temperature feedback.

## Buffer one accepted move

The [pulse queue](../firmware/f103/pulse_queue.c) holds at most 256 events. It uses 8 bytes per event. Each event gives the delay, step mask, direction, end flag and extrusion requirement. The foreground code computes the delta geometry. A separate consumer can read one event without calculating another segment. At a 200 microsecond interval a full queue spans 51.2 ms.

The consumer checks the raw inputs and the extrusion interlock before an event. It needs a second event in the queue unless the first is the last in the move. A late interrupt or failed operation can latch a fault. An acknowledgment is valid only after the check. The interpreter retains its old position until all steps finish. The final acknowledgment and a separate completion check are both necessary. A stop invalidates the position.

The [ARM test](../reconstruction/native_pulse_queue_test.py) compares the delay, directions and masks for 3,058 events with an independent calculation. It tests a full queue, index wrap, cancellation, lost temperature readiness, an empty queue, missing and out-of-order acknowledgments and an input change after the last event. These checks do not measure interrupt latency or electrical pulse width.

## Circular moves in the development model

The development build with `OPENQ5_ARCS` accepts clockwise `G2` and counterclockwise `G3` in the XY plane. The [reconstructed Q5 handler](../src/f103/arc_move.c) accepts a center offset or a signed radius. Its [segment routine](../src/f103/arc_segments.c) leaves Z unchanged. The native version rejects a change of Z on an arc. It also rejects mixed center and radius forms, an impossible chord, a zero radius and a request that would round a short move into a full circle.

| Form | Meaning |
| --- | --- |
| `G2 X12 Y0 I6 J0` from X0 Y0 | Clockwise half circle with its center 6 mm to the right of the start. |
| `G3 X12 Y0 R10` from X0 Y0 | Short counterclockwise arc of radius 10 mm. A negative R selects the long arc. |
| `G3 I4` | Full counterclockwise circle with its center 4 mm to the right. A full circle requires a center offset. |

The examples assume absolute millimeter coordinates. I and J are offsets from the starting point in both absolute and relative modes. The reader converts inches when G20 is active. The same extrusion checks, speed and flow percentages, map and tower travel limits apply as for a line.

The [native calculation](../firmware/f103/arc.c) uses fixed point. It keeps the center at 1/256 of a step and the angle in millidegrees. It checks radii up to 400 mm and lengths up to 660 mm. It permits up to two steps of radial discrepancy after endpoints are rounded. The [planner](../firmware/f103/path.c) computes each intermediate position from the original radius vector and uses the exact requested endpoint. Before starting it checks every chord boundary, including the correction from an active map. It reserves half the acceleration for curvature and limits the chord spacing to 0.5 mm or less. This is an independent implementation. It does not duplicate stock floating-point rounding or segment sizes.

The [ARM test](../reconstruction/native_arc_test.py) checked 2,700 interior points against double-precision geometry. The largest observed distance was 0.00926 mm. The test also checked 3,285 segments and 7,106 interpreted events. A separate [board test](../reconstruction/development_test.py) submitted a fixed 4 mm circle to the timer with a 150 percent speed request. It checked each of the 1,110 compare deadlines and the three tower counts. The test used the ARM emulator and no physical drive.

# Native G-code interpreter

The [interpreter](../firmware/f103/executor.c) links the [reader, home sequence and four-axis scheduler](F103-native-input.md) to the [two-channel temperature controller](F103-native-temperature.md). It runs in the ARM emulator and in [DEV-04](F103-controller.md). It can calculate motor steps and heater duty. It cannot change a pin. DEV-03 does not contain the interpreter.

Use the [PC job preview](F103-job-preview.md) to run a local file through the DEV-13 or DEV-14 interpreter and find the exact line of a pause or error.

DEV-14 permits an E-only `G92` before homing in the file model. The [recovered handler](../src/f103/dispatch_g.c) changes the planned E coordinate without inserting a move. The [native interpreter test](../reconstruction/native_extruder_origin_test.py) checks this rule in metric and inch modes, the transition through `G28`, and loss of position at `M84`. Both travel and extrusion still require a known position. No USB motion command is enabled.

## Command handling

| Commands | Behavior in the interpreter |
| --- | --- |
| G0, G1, G20, G21, G90, G91, G92, M82, M83 | Travel, units, coordinate origin and extrusion modes. A move requires a known position. |
| G2, G3 | [XY arcs in DEV-06](F103-native-input.md#circular-moves-in-the-development-model). A changed Z is rejected. |
| G33 | Run one circular survey in the model after an explicit probe setup. Block further commands until removal. |
| G28 | Reference all three towers. Preserve the units, relative modes, feed and E coordinate. |
| G4 P or S, M400 | Wait for a time in milliseconds or seconds. Each move completes before the next command. |
| T0, M104, M109, M140, M190 | One nozzle and one bed. S waits only for heating on M109 and M190. R also waits for cooling. |
| M106, M107, M117 | Set the fan request or store a display message. |
| M0, M1, M25 | Pause at a command boundary. A separate resume operation is required. |
| M18, M84 | With no arguments, discard the known position. See [inactivity timing](#q5-slicer-checks-in-the-development-model). |
| M110, M112, M81 | Reset line numbering or latch a stop. |
| M220, M221 | Change the speed or flow percentage in DEV-06. See [limits](#speed-and-flow). |
| M323 | Use [temporary grid correction](F103-reference.md#use-a-completed-grid-in-a-file-preview) in the DEV-09 model. A request to write settings stops the preview. |

This table describes the supported forms only. The interpreter stops on unsupported commands, bad arguments and damaged or repeated numbered file lines. It accepts a final line without a newline. At end of file it finishes the last event and clears the heater targets, power requests, fan request and position reference. An external stop takes priority over a pending operation. A pause can last up to 60 seconds and a heater wait up to five minutes in this test model.

The caller supplies the current clock, fresh sensor pairs and switch inputs. It also acknowledges step events. These inputs represent a simulated printer. They are separate from the settings, command decisions, heater control and movement calculations that the compiled code supplies.

### A pause at end of file

From DEV-14, a pause request and end of file can take effect together. The executor shuts down its virtual outputs and clears the position. It then waits for one resume. The preview stays active until its next service call so the controller can close the file. A controller pause during a move freezes the preview immediately. A pause requested directly from the executor takes effect at the command boundary.

The [FAT32 test](../reconstruction/native_program_file_test.py) covers four pause commands with no line ending, LF, CR and CRLF across read or cluster boundaries. The [buffered test](../reconstruction/native_buffered_test.py) checks all 1,322 events in the last move against an uninterrupted run. The [PC and ARM test](../reconstruction/preview_job_test.py) counts file and card close calls after resume, cancel and rejection. See [final pauses](F103-job-preview.md#check-a-pause-on-the-last-line) for the DEV-13 difference.

## Speed and flow

The [native model](../firmware/f103/override.c) implements the percentage ranges in the [reconstructed Q5 code](../src/f103/extruder.c). `M220 S75` selects 75 percent of the programmed feed. `M221 S80` selects 80 percent of the calculated E steps. Each command without `S` resets its own value to 100. The speed range is 25 through 500 and the flow range is 25 through 200. Values outside those ranges select the nearest limit. Only integer percentages and the single tool T0 are supported. These options require `OPENQ5_OVERRIDES`. DEV-06 enables them for previews. DEV-04 and DEV-05 keep their original interpreter.

The program stores F and the logical E coordinate separately from the adjusted move. Each new speed uses the original F. The planner limits the result to 12,000 mm/min and rejects a result below 1 mm/min. Flow applies to signed E step differences, including retraction. The planner carries the unused fraction into the next move. This prevents a long series of short requests from losing all extrusion at a low percentage. The cold extrusion check still applies before scaling.

This is an independent fixed-point implementation for linear filament length. It omits the stock volumetric mode. The original `M204` handler calls the [heater PID settings routine](../src/f103/dispatch_m.c). This interpreter rejects that command. It does not interpret it as a change of acceleration.

The [ARM test](../reconstruction/native_override_test.py) compares 3,612 events with an independent calculation. It also checks 1,000 fractional E requests, a buffered move, invalid inputs, a pause and an emergency stop.

## Verification

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/native_executor_test.py
```

The [test](../reconstruction/native_executor_test.py) ran a synthetic 24-command stream with two homing approaches, temperature waits, a descent, fan settings, extrusion, pause, resume, retraction and shutdown. It checked the carriage positions against a separate geometric calculation and the E coordinate against 367 steps/mm. There were 27,985 scheduled events and 1,051 temperature sample pairs. The test clock crossed the 32-bit millisecond wrap. A separate 38 streams stopped on bad configuration, missing or invalid readings, switch faults, missed deadlines, cancellation, source errors and invalid commands. These tests did not use a physical printer or a vendor image.

## Read a fragmented FAT32 job

The [stream reader](../firmware/f103/program_file.c) takes the mounted FAT32 volume, first cluster and file size from a directory entry. It checks one cluster link per call. The number of links must match the file size and the last cluster must have an end marker. A short chain, a loop or extra clusters stop the program before its first command. These checks assume the card contents remain stable during the job.

After validation, the reader calls the reconstructed [FAT](../src/f103/sd_fat.c) and [file](../src/f103/sd_file.c) code. It reads a maximum of 128 bytes per call and stops consuming data while the interpreter waits. File errors, a changed volume identifier and a removed card stop the job. The stream never requests a write.

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/native_program_file_test.py
```

The [file test](../reconstruction/native_program_file_test.py) used a mounted volume description and [synthetic sectors](../reconstruction/native_card_fixture.c). It ran the 24-command stream from 1,111 bytes in clusters 5, 9 and 3. Two commands cross cluster boundaries. It produced the same four step totals as the direct stream. A second case used two sectors per cluster. The test rejected or stopped 22 other jobs without any write request. It did not use a physical card or select a real file.

## Check a G33 survey and the first corrected move

The [level sequence](../firmware/f103/level.c) uses the circle and optional penultimate ring from the [native grid](F103-native.md#survey-code-under-test). The [reconstructed Q5 survey](../src/f103/survey.c) uses a fixed matrix and writes individual measurements. The native implementation holds a complete old map and a new draft in RAM.

- Reference the center first. The separate attachment operation checks the selected grid, known position, cold readings and zero heat requests. A plain G33 from a file cannot supply this permission.
- Travel at 5 mm above the nominal contact height. Check the planned path and lowest search position. Only a centered probe is supported. A contact during lateral travel stops the operation.
- Stop descent at the first raw contact. Check three consecutive samples while stationary. Accept a height within ±2 mm of the nominal probe height. Abort if contact is absent at the lower bound. On ascent require release within 2 mm. These distances are model settings, unverified on hardware.
- Return to the center after the last ascent. Require three open samples before publishing the last measurement and switching maps. On any earlier failure discard the draft and the position reference. Do not start a recovery move with unknown coordinates.
- Require explicit removal with clear inputs before accepting another command. Convert the physical center Z back to logical Z by subtracting the active correction. Apply that conversion after subsequent homing too. This avoids applying the center correction twice.

DEV-14 checks the position again when it receives the end of the G33 command. With a one-second inactivity timeout, a newline 999 ms after homing can start the scan. At 1,000 ms the position has expired. The interpreter stops before starting the survey. The same check applies at the end of a file and when the millisecond counter wraps.

In DEV-14 the timeout for probe removal starts at the last tower step on the return to center. Settling and removing the probe do not restart it. For example, removal at 999 ms leaves one millisecond of a one-second interval. Removal at or after 1,000 ms cannot restore a position. The standalone interpreter keeps the completed map. The [controller](F103-reference.md#use-a-completed-grid-in-a-file-preview) copies a survey to the separate saved grid only after the entire preview succeeds. These rules apply when the model has an inactivity timeout. The built-in survey has none.

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/native_level_test.py
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/native_g33_test.py
```

The [level test](../reconstruction/native_level_test.py) calculates virtual contacts using a separate geometric model. The [fixture](../reconstruction/native_scan_fixture.c) advances its three towers from step masks. The 5 by 5, 10 by 10 and 13 by 13 scans finished in 119,918, 245,601 and 337,239 events respectively. The 13 by 13 case used the 89 mm and 95 mm outer rings. Another 22 failures left the previous map active.

The [interpreter test](../reconstruction/native_g33_test.py) ran the 169-contact scan from G28, blocked commands pending removal, then checked a corrected descent, a second G28 and the next move. It checked the physical and logical center positions throughout 355,297 events. It also checked missing setup, cancellation and sensor changes. The test did not touch a printer or persist a map.

## Standalone simulation

The [preview](../firmware/f103/preview.c) supplies virtual endstops, probe contacts and paired sensor readings in C. It holds a separate grid, geometry, controller state, fan request and clock. A simulation pause freezes that clock. The preview never uses a measured temperature as a virtual input and never passes the calculated power or steps to GPIO.

The [ARM test](../reconstruction/native_preview_test.py) ran the built-in job and the same commands from three synthetic FAT32 clusters. Both produced the same 18,262 X, 18,030 Y, 17,872 Z and 459 E steps as the independent Python feedback model. The fully automatic 13 by 13 virtual survey reached all 169 points and ended at the center after 338,120 events. The test also checked pause, cancel, invalid configuration, a file with an unarmed G33 and card loss. These examples do not qualify machine geometry or thermal performance.

## Q5 slicer checks in the development model

The [file tests](../reconstruction/native_slicer_test.py) use original, synthetic programs. They include two patterns from public Q5 profiles. Cura uses an absolute E coordinate, a fan-off command with T0 and a priming arc. [Cura Q5 definition](https://github.com/Ultimaker/Cura/blob/main/resources/definitions/flsun_q5.def.json#L16-L23) OrcaSlicer uses relative E, a similar arc, an optional pause command and a stepper timeout. [OrcaSlicer Q5 definition](https://github.com/OrcaSlicer/OrcaSlicer/blob/main/resources/profiles/FLSun/machine/FLSun%20Q5%200.4%20nozzle.json#L180-L185)

The changes below apply to the model for revision 9 and later. They do not update a previously installed image.

| Input | Result |
| --- | --- |
| `M107 T0` | Turn off the modeled part fan. Reject a different tool. The extra T form is specific to M107. |
| `M400` | Finish prior motion. The interpreter already waits for each move. |
| `M400 U1` | Pause at a command boundary. Resume through the existing control. Reject other U values. |
| `M18 S180` or `M84 S180` | Set a 180 second inactivity timeout. A completed move restarts the timer. Expiry during a wait invalidates the position. S0 clears the timer. With no arguments the position becomes unknown immediately. [Marlin timeout reference](https://marlinfw.org/docs/gcode/M018.html) |
| `G28 X0 Y0` | Reference all three towers. A known low point near the rim can first need a straight lift in the file model. |

### Why a file could stop at the edge

The new SD preview reads the heater gains from the same checked settings as the geometry. A missing or invalid record blocks the preview. Only the numerical heater model uses these values. The demo retains the fixed gains so its results stay comparable. A long arc with the original synthetic gains lost the required temperature hold. The same arc finished with the gains read from the test Q5. No change was made to the temperature limits.

The opposite carriage can be more than one machine height from its upper switch after a move near the edge. For a known position the [lift calculation](../firmware/f103/travel.c) checks the three carriage coordinates, the surface correction if present and the saved switch trims. If necessary it raises all three towers by the same amount before the switch search. It validates every segment and leaves at least 2 mm below the nominal carriage limits after the lift. The lift keeps X, Y, E and the programmed feed unchanged. It cannot run from an unknown position or with a shorter custom search limit. The switch search has its original bound.

**The original shutdown order still matters.** A retraction after a zero nozzle target stops with a cold extrusion error. In the successful synthetic programs the retraction comes before the heaters turn off. This is a deliberate safety difference. The tests do not establish that an unmodified slicer profile can print.

| Synthetic FAT32 program | Commands | Events | Simulated time | X / Y / Z / E steps |
| --- | ---: | ---: | ---: | --- |
| Absolute E | 27 | 77,813 | 131.410 s | 37,250 / 52,984 / 55,480 / 15,634 |
| Relative E, pause and resume | 20 | 83,861 | 197.488 s | 36,798 / 52,532 / 55,512 / 13,946 |

Both arc commands cross a cluster boundary. Both programs return to the expected tower positions. The separate geometry check uses 120 low positions, with 96 lifts and 24 cases where the switch search can start immediately. No GPIO or physical card is used.

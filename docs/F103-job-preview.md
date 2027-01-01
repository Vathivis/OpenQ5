# Check a G-code file on the PC

Run a local file through the [OpenQ5 file interpreter](F103-native-executor.md) before you try it on a machine. The PC computes the commands, the simulated heater response and the steps for each tower and the extruder. It never opens a serial port or writes to the input file. A successful result does not establish that the job is safe to print.

## Run a check

Use the repository root, Node.js and uv with free-threaded Python 3.15. The script builds the model with the pinned Zig compiler. The first run can download the Python package. Once it is cached, you can add `--offline` after `uv run`. The tests used Python 3.15.3 and Node.js 26.12.1.

```powershell
uv run --python 3.15t reconstruction/preview_job.py "C:\Jobs\part.gcode"
```

To test a survey, save a profile with the [grid editor](F103-grid-editor.md). Replace the path below with the path to your job. The repository has an example [Q5.CFG](../Q5.CFG) with a 9 × 9 grid and an 89 mm inner ring.

```powershell
uv run --python 3.15t reconstruction/preview_job.py "C:\Jobs\part.gcode" --profile Q5.CFG --correct
```

- `--profile` runs the survey on the model surface before the job. The points are synthetic. Each run starts with a new model.
- `--correct` applies that map from the start of the job. Without this option, correction starts off. A file can switch it with `M323 S1` or `M323 S0`. It cannot enable correction without a completed map.
- The model stops at the first pause. To start over and continue through all virtual pauses, add `--resume-pauses`.
- The default is DEV-28. Select `--revision 27`, `--revision 26`, `--revision 14` or `--revision 13` to reproduce earlier file checks. The PC selection does not change the [firmware on the printer](F103-readiness.md#first-print-on-the-native-controller).
- `--json` returns the selected revision, the complete survey and job reports and the number of pauses resumed.

## Read the result

| Exit code | Meaning | Next check |
| --- | --- | --- |
| 0 | The interpreter consumed every byte and completed the job. | Check the simulated moves, settings and expected operations. |
| 1 | The interpreter rejected the job, or setup failed. | Check the reported fault, command and source location, or the setup message. |
| 2 | The interpreter paused, or the command line was invalid. | Check the pause location or the usage message. |

Line numbers start at 1. The offset is the number of bytes before the line. The consumed byte count can be higher because the parser must read the command before it can reject it. Step counts include both directions. They do not give the final position. Time is the elapsed time in the model.

For a reproducible rejection, run the supplied [motion fixture](../fixtures/moves.gcode) by itself.

```powershell
uv run --offline --python 3.15t reconstruction/preview_job.py fixtures/moves.gcode --revision 13
```

DEV-13 reports `POSITION UNKNOWN` on line 5 at `G92 E0`, with zero steps. The fixture normally runs after an earlier homing command in the reconstruction tests. The standalone preview starts with an unknown position. It does not insert homing, heating or any other command.

Run the same file with the DEV-14 interpreter.

```powershell
uv run --offline --python 3.15t reconstruction/preview_job.py fixtures/moves.gcode --revision 14
```

DEV-14 accepts `G92 E0` before homing and after `M84`. This changes only the extruder coordinate. The next line is `G1 Z0.20 F1200`. The interpreter stops there, on line 6, with `POSITION UNKNOWN` and zero steps. A reset that also specifies X, Y, Z or feed still fails before homing. The live USB command remains disabled.

## Check a pause on the last line

With DEV-14, a final `M0`, `M1`, `M25` or `M400 U1` pauses even if the file ends without a newline. Add `--resume-pauses` to complete that file. The report counts one resume for each pause. With `--revision 13`, a final pause without a newline is skipped.

When the interpreter already knows the file has ended, it clears the simulated heater targets, power, fan and position before it waits. With a line ending, it reads the end of the file after resume. In both cases the preview clock stops during the pause. Resume does not repeat the last command.

## Check a move at the rim

DEV-14 keeps the 105 mm radius. The following file has two valid endpoints. DEV-13 rounds the middle of the last line to X74.25 Y74.25, outside the bed. The preview stops on line 4.

```gcode
G28
G1 Z100
G1 X74.2375 Y74.25
G1 X74.25 Y74.2375
```

For an interior sample of a straight line, DEV-14 selects the nearest corner of the coordinate cell inside the circle if normal rounding puts the sample outside. The choice is the same when the line runs in reverse. The planner still checks the exact endpoints, the actual arc points, the corrected height and all three tower ceilings. Changing the last line to `G1 X74.25 Y74.25` must still stop the file.

## Check the height when switching a grid

DEV-14 checks the new logical height at 0.0001 mm resolution before applying `M323`. A 13 × 13 virtual survey with `rim=89` gives a +0.1000 mm offset at X89 Y0. At Z0.0999, switching correction on would leave a negative logical height. DEV-14 stops at `M323 S1` with correction off. At Z0.1000, the new height is exactly zero and the next XY move can proceed.

The same check applies when switching correction off. Older models could accept a fractional overrun and let the next explicit Z command move the coordinate back into range. DEV-14 rejects that change at the switch. No tower steps occur during a switch. The [ARM tests](../reconstruction/native_rim_test.py) check both limits and the saved `G92` origin.

DEV-14 checks the logical coordinates against the bed radius and height. It adds the grid correction before it checks the actual height of each carriage. For example, the virtual 13 × 13 profile with `rim=89` gives −0.1000 mm at X−89 Y0. With this profile active, the file can reach logical Z196.8375 at that point. Z196.8500 exceeds the corrected tower ceiling by one step and stops the preview. Neither a positive nor a negative correction can permit a machine height below zero.

The planner and the switch checks are separate. At Y105 with a uniform −2 mm test map, a legal geometric endpoint at Z191.9375 also closes the simulated rear switch. The file preview stops when it checks that last step. It reads no further commands. The separate, unbuffered interpreter stops on the next move before its first step. One step lower, at Z191.9250, the file can switch the grid off and on and return to Z180. A target one step above the limit fails during planning.

## Check a lower nozzle target

This example is for the PC preview only. All temperatures and steps are simulated.

```gcode
G28
M109 S215
M109 S200
G1 X1 E0.1
M104 S0
M84
```

With `--revision 14`, the third line requests 200 °C and skips the wait for cooling. The nozzle is outside the ready range. The preview reports `COLD EXTRUSION` at line 4, byte 24. It generates zero extruder steps. Replace line 3 with `M109 R200` to wait for cooling as well as heating. The preview then completes with 36 extruder steps. See the [temperature tests](F103-native-temperature.md#dev-14-target-changes) for the fault timers.

## DEV-26 square test

Select `--revision 26` for the file interpreter in the DEV-26 images. This example tests a file that has no homing command. It must stop at line 6 with `POSITION UNKNOWN` and zero steps.

```powershell
uv run --offline --python 3.15t reconstruction/preview_job.py fixtures/moves.gcode --revision 26
```

The [regression test](../reconstruction/preview_job_test.py) builds four temporary files for a 20 mm square. The PC runs each file and compares the full report with the linked ARM program in an emulator. Every run ends with the outputs locked. The test checks that the program did not erase or write flash.

| Virtual file | ARM slot | Result | Extruder steps |
| --- | --- | --- | ---: |
| Request feed with a cold nozzle | B | `COLD EXTRUSION` on the first side | 0 |
| Move around the square at Z30 without feed | A | All four sides complete | 0 |
| Set the bed to 65 °C and the nozzle to 215 °C, then run at Z0.20 | B | All four sides complete | 1,027 |
| Insert `M112` after the first heated side | A | `STOP COMMAND` before the second side | 256 |

These files use a simulated bed and nozzle. The [stationary heater check](F103-hotend.md) runs separate control code on the printer. The preview does not load the measured 208-point map or set the nozzle clearance.

Another 16 [feed checks](F103-readiness.md#extruder-permission-in-dev-26) isolate a 1 mm filament request after homing. They cover a cold start, a target without a wait, a 215 °C wait, heater switch-off, stop and motor release. Both ARM slots also run five targets near the stock minimum. The test repeats the four square cases and all 16 feed checks on DEV-27.

## DEV-27 extrusion limit

Both the requested and measured temperatures must reach 175 °C. Three fresh readings within 1 °C of the target are still necessary. The first sample that permits the wait to end can thus be too cold for a feed. The test observes the operands in the linked ARM program and compares the PC and ARM job reports.

| Virtual target | Reading at the first feed check | Result for 1 mm |
| --- | --- | --- |
| 175 °C | 174.0 °C | `COLD EXTRUSION`, zero steps |
| 176 °C | 175.0 °C | Complete, 367 steps |

The [preview tests](../reconstruction/preview_job_test.py) also approach the limit from 215 °C. With `M109 R175`, the simulated sensor read 175.8 °C at the start of the move. The first reading below the limit was 174.9 °C. Both the forward and reverse moves stopped at 201 of 367 steps with `EXTRUSION TEMP LOST`. With `M109 R176`, the lowest reading during the move was 175.3 °C. Both moves completed. The PC and the two linked ARM slots agreed.

These readings describe the simulated ramp. A separate [controller test](../reconstruction/feed_control_test.py) accepts 175.0 °C at both inputs. It rejects 174.9 °C at either input. The [physical extruder check](F103-feed.md) has a fixed target of 215 °C and cannot execute this file.

## DEV-28 feed direction

The PC and both linked DEV-28 slots agreed on 26 file results. These include the four square cases, 16 feed checks, four cooling cases and two changes of direction. The test read the direction bit at [each simulated step acknowledgment](../firmware/f103/pulse_clock.c) on the ARM controller. The PC report still counts steps in both directions together.

| Virtual file at 215 °C | Forward | Reverse | Total | Net |
| --- | ---: | ---: | ---: | ---: |
| Relative extrusion on A, +1 mm then −1 mm | 367 | 367 | 734 | 0 |
| Absolute extrusion on B, from 0 to 1 mm and back to 0 | 367 | 367 | 734 | 0 |
| 20 mm square on B, four sides at 0.700 mm each | 1,027 | 0 | 1,027 | 1,027 |
| Same square on A, stop after one side | 256 | 0 | 256 | 256 |

In the first two files the test requires all 367 forward events before the first reverse event. A total of 734 alone would also accept the wrong direction. The file preview leaves the motor outputs locked. The [stationary feed test](F103-feed.md#check-the-filament-direction) uses a separate driver and needs a physical measurement.

## What runs

The [Python launcher](../reconstruction/preview_job.py) compiles the firmware C sources for 32-bit WebAssembly. The [adapter](../tools/q5-preview.c) supplies a fixed Q5 machine profile, simulated heater settings and a single file on a virtual FAT32 volume. It uses a contiguous cluster chain and reads one sector at a time. The [Node runner](../tools/q5-preview.mjs) supplies only two operations to WebAssembly. It reads from the selected input file and receives report lines.

The controller, file reader, command parser, travel planner, temperature model and pulse queue run locally. The model omits the physical card interface, board startup, GPIO, USB, display and hardware timer interrupts. It cannot test lost steps, actual temperatures, probe clearance or the contents of the printer's EEPROM. The survey is independent of the installed printer and its saved measurements.

## Verify the model

```powershell
uv run --offline --python 3.15t reconstruction/preview_job_test.py
```

The [test](../reconstruction/preview_job_test.py) compares 12 complete job reports across both linked DEV-13 ARM slots. It runs the ARM controller with emulated peripherals and selects each file by touch. It compares all reported counters, line positions, errors, grid state and queue results. Cases include two slicer patterns, four pauses in one file, 169 virtual contacts, cold extrusion, missing homing, a stop command, and CRLF across a sector boundary. Fifteen more reports compare the PC and the DEV-14 ARM code. Two compare the cooling waits above. Seven check rim travel, grid changes and the corrected tower limits. Six cover the reset alone, the fixture, a mixed-axis reset, cold extrusion after homing and two heated simulations. From `G92 E1.25`, the virtual move `G1 E1.5` gives 92 steps in absolute mode and 551 in relative mode at 367 steps/mm. The controller truncates each endpoint separately.

Nine additional DEV-14 cases check final pauses, a comment, two pauses, CRLF, cancellation and invalid parameters. The test records the ARM calls that open the file, close it and end the SD session. The session must stay open while paused. Each exit must close it once.

The CLI test checks that `M25` with no newline returns exit code 2 by default, returns 0 after one resume and keeps the DEV-13 result when requested. A separate PC check of each revision reads 240,020 bytes with 20,003 commands. It then adds an invalid command and verifies the line, byte offset and unchanged step totals.

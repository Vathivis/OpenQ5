# Compare planned moves with stock Q5 firmware

Use the exact F103 image from the 2.5 package as the reference for movement. Use 2.6 as the reference for the 9×9 correction that 2.5 cannot read. The input image hashes are in [the benchmark](BENCHMARK.md). The experiment reads only local files.

## Repeat the checks

First run [the full build](../README.md). From the repository root, use the directory containing your own Q5.zip.

```powershell
uv run --python 3.15.3 gcode_replay.py C:\firmware
uv run --python 3.15.3 gcode_replay.py C:\firmware --flat
uv run --python 3.15.3 gcode_replay.py C:\firmware private\moves.gcode --old private\old.txt --new private\new.txt --trace
```

The first command runs [the small fixture](../fixtures/moves.gcode) with synthetic, nonuniform maps. The second runs the same commands with every point set to +4 steps. The third uses two saved G33 reports and a local motion file. Omit both map options to use synthetic grids. Each run starts from zero Cartesian coordinates and a common synthetic RAM configuration. It runs both math modes.

Use one uppercase command per line with spaces between parameters. The supported subset includes G0 and G1 with X, Y, Z, E or F, G21, G90, G91, G92 E0, M82, M83 and M204 S with an integer value. Comments after a semicolon are ignored. Commands longer than 78 characters, duplicate fields and unsupported syntax stop the test. Extract the motion section of a print and include the coordinate and extrusion modes that apply to it. Do not silently drop arcs, coordinate resets or mode changes. The fixture is for simulation only.

## What must agree

| Comparison | Required result |
| --- | --- |
| 2.5 and 2.6 with the same legacy map | Exact motion match |
| 2.5 and TEST9 with the same legacy map | Exact motion match |
| 2.6 and TEST9 with the same dense map | Exact motion match |
| All five runs with uniform +4 step correction | Exact motion match across both grid sizes |
| Two different calibration surfaces | Same Cartesian endpoints and segment coordinates. Only a common shift of all three towers is allowed at a given segment. |

The checker compares commanded XYZE step endpoints, XYZ and feed float bit patterns, and the complete sequence of XYZ segment coordinates, tower heights, direction flags and pulse counts. The two arithmetic modes are checked separately because the original firmware rounds them differently. For a required match, a single different step fails the test. The included negative control changes one recorded tower value by one step and checks that the failure names the correct line and segment.

The trace option writes `build/trace-double.json` and `build/trace-single.json`. A later trace run replaces them. Each file contains image, map and G-code hashes, the commands, end states and segments for the five runs. A segment has the form `[[x,y,z],[towerA,towerB,towerC],flags,[stepsA,stepsB,stepsC]]`. The low three flag bits give the positive direction for each tower. Heights and counts are in motor steps. The checker also reconstructs each signed height change from the direction and pulse counts.

## Where the measurements come from

1. The emulator writes one NUL-terminated command to RAM and enters the original ASCII interpreter at file offset 0x26fd4. Python checks the input syntax. The ARM code parses the numbers, applies modes and calculates destinations.
2. The command dispatch at 0x14a30 calls the G handler at 0x113cc or the M handler. Linear moves go through 0x15ea4 and the delta queue at 0x1eaa0. The probe test's motion stubs are disabled.
3. At 0x1f960, the three heights at RAM 0x20001fe0 and the completed segment at R11 + 12 are available. The checker reads them before the next iteration. It checks which arithmetic branch ran.
4. The harness drains the queue at 0x1f644 after publication. It stops at 0x278fa after command dispatch, before the hardware wait. It substitutes the serial output call at 0x232c8.

The configuration uses 80 XYZ steps/mm, 95 E steps/mm, 70 travel and 180 print segments/s, the geometry in [the benchmark](BENCHMARK.md), and a simulated extruder. It does not import a printer EEPROM dump. The tests cover the planned positions and segment records. They do not certify step interrupt timing, acceleration under load, actual extruder pulses, heating, homing, endstops or nozzle clearance.

## Reproduced results

The public fixture runs 31 commands and generates 1,072 segments per image and mode. All required exact matches passed. The flat run had zero height differences. With the two synthetic nonuniform maps, 670 segment heights changed by up to 5 steps. The test stops if the stock fixture count changes.

A separate private run used a sliced first-layer pad section with a short setup and two recorded printer maps. It ran 157 commands and generated 4,151 segments per image and mode. The same-map checks had zero mismatches. Across different maps, 4,147 segments changed height by up to 6 steps. The private file and measurements are excluded from Git.

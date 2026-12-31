# Cold bed survey

The full DEV-17 survey will measure 100 switch positions on the FLSUN Q5. It returns the results to the PC. The printer keeps its previous settings. This test does not apply compensation, save an offset, move the extruder or heat the printer.

**Hardware status.** [DEV-15 is installed](F103-center.md#dev-15-on-the-q5). It completed [two separate center runs](F103-center.md#physical-center-results). DEV-16 and DEV-17 have not run on the Q5. The grid results below use modeled switches and positions.

## Two contacts per point

DEV-17 uses the default **10 × 10** pattern with a 95 mm outer radius. The center test and the grid use the same contact sequence. At each point, the fast approach stops at the first contact. The probe goes up 2 mm. The controller checks that the switch opened. It then moves down again at one third of the approach step rate. Only the second contact supplies the height.

The operator must first observe this sequence at the center. A real 10 × 10 scan requires a separate local confirmation. It makes 200 contacts and returns 100 heights. It has no point exactly at the center. The average of the four innermost heights is a reference for the CSV file only.

## Conditions for a survey

First check the [center contact and return](F103-center.md) on this printer. A hand press establishes the electrical signal only. Check that the switch actually stops the descent, opens on return and leaves clearance at the bed. Review the measured contact against the saved 18.5000 mm and the travel limits below. A contact at the lower search limit leaves no margin for a lower part of the bed.

The test uses the saved Q5 geometry, an original removable probe at the nozzle and a clear bed. The probe lead must stay clear of all three arms throughout the trip to the edge of the bed. The controller checks the saved profile and inputs. It cannot verify the probe mount or cable routing. Follow the [center test conditions](F103-center.md#conditions-for-a-run) for installation, the cold watchdog check and a fresh manual press and release. A reset clears the contact counts.

The operator must stay at the printer. The local screen reads `PROBE 10 X 10` in DEV-17. It requires a new hold and release. An unexpected movement, a trapped lead or a probe that continues to press into the bed requires power off. A stop releases the motors and can leave the probe close to the bed. Check the actual position before another request. There is no automatic retry or recovery move.

## Earlier DEV-16 model

The [route planner](../firmware/f103/grid_route.c) checks each XY segment before the drives can start. The earlier DEV-16 model uses **5 × 5 with a 95 mm outer radius** and one contact per point. It does not change the default 10 × 10 card profile. The [grid editor](F103-grid-editor.md) controls the simulation. Its custom size and rim do not change this physical test.

| Stage | Commanded position or count |
| --- | --- |
| Two-pass home | Find each tower switch, back off, repeat and apply the three saved trims. Finish at X0 Y0 Z208.5250 mm. |
| Approach | Move straight down 14,802 groups to Z23.5000 mm. |
| Lateral movement | Start at the center. Visit 25 positions in alternating directions. Return to the center. The route has 84,623 step groups. |
| At each point | Lower from Z23.5000 mm until the probe closes. Accept Z18.0000 through Z20.5000 mm. Retract by the same count. |
| Final lift | Move up 14,802 groups to Z208.5250 mm. Check the final tower counts and inputs. Lock the outputs. |

A group can move one, two or three towers. A lateral group can move different towers in opposite directions. The three step counts do not directly give a horizontal distance. The [board driver](../firmware/f103/reference.c) holds the step pins low when it changes direction. It reads the inputs again and checks the timer before each grid pulse.

The scan order below uses the printer's XY coordinates. Row 0 has negative Y. Column 0 has negative X. The outer points lie on a circle. Rows and columns have unequal spacing in millimetres. Point 13 is at the center.

| Row | Column 0 | Column 1 | Column 2 | Column 3 | Column 4 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | 21 | 22 | 23 | 24 | 25 |
| 3 | 20 | 19 | 18 | 17 | 16 |
| 2 | 11 | 12 | **13** | 14 | 15 |
| 1 | 10 | 9 | 8 | 7 | 6 |
| 0 | 1 | 2 | 3 | 4 | 5 |

At the saved contact height, each stroke is 400 steps down and 400 up. The survey uses 134,227 motion groups after homing. At 5 ms per group, that is at least 11 minutes 11 seconds. The actual run also includes homing, stationary samples, controller work and restart. The firmware limits the two-pass home to 120 seconds and the remaining survey to 960 seconds. A separate limit of 6 ms applies before each grid pulse.

## When a result is valid

The first detected closure stops the downward steps. The [contact logic](../firmware/f103/level.c) needs three consecutive closed samples within eight scheduled checks. It does not resume a descent after a brief closure. The switch must open within the first 2 mm of the return. The [grid cycle](../firmware/f103/grid_cycle.c) checks the commanded tower positions at each leg and after retraction. The controller checks the total descent against the sum of the 25 reported heights. These are commanded steps. They cannot detect a slipping belt or missed motor steps.

A successful DEV-16 command reports five homing phases, the travel totals, five rows of heights, the sensor report and the final lock. An abort sends `COUNT:0` and no heights. The [PC client](../reconstruction/bench_client.py) rejects missing, duplicate and inconsistent rows. It waits for the watchdog restart, the confirmed image, locked outputs, open inputs and cold readings before it presents the heights.

The optional `--save-grid` argument selects a new CSV file on the PC. The [exporter](../reconstruction/grid_results.py) writes each row in increasing column order, including the rows measured in reverse. Each point includes X, Y, contact steps, contact height in millimetres, the difference from 18.5000 mm and the difference from the center in DEV-16. A positive difference means that the switch closed higher on that pass. The difference includes geometry, probe and motion errors. A single survey cannot separate them.

## Offline evidence

The [planner test](../reconstruction/grid_route_test.py) compares 18 layout combinations from 5 × 5 to 13 × 13 with independent geometry. The [cycle test](../reconstruction/native_grid_cycle_test.py) checks each acknowledged group on a simulated uneven bed. It requires the complete lift before the private map can pass the completion check. The [PC tests](../reconstruction/grid_client_test.py) check the 25 coordinate pairs, travel totals, missing reports, late reads, restart checks and refusal to overwrite a file.

The first run of the linked program in the emulator stopped at XY group 12,620. The emulator advanced the clock by 200 microseconds on every timer read. It also advanced the idle wait relative to a different sample from the one the firmware used. A heartbeat arrived between two polls. The timer then reported 6,200 microseconds before the next edge. The firmware refused that pulse and sent no heights. The corrected test uses the same starting sample as the firmware. The full DEV-16 run then completed 134,983 groups in 135,102 sensor windows. The controller returned all 25 modeled heights. The firmware deadline stayed at 6,000 microseconds. This test does not measure real CPU or serial timing.

# Cold bed survey

DEV-17 through DEV-25 can measure 100 switch positions on the FLSUN Q5. DEV-22 through DEV-25 also have a separate 208-point test. A complete survey returns the results to the PC. These cold tests do not apply compensation, save an offset, move the extruder or heat the printer. For the separate bed heater test, see the [DEV-25 heated survey](F103-heated-survey.md).

[DEV-24 completed the 208-point survey](#first-complete-208-point-survey) in slot B. [DEV-23](#dev-23-on-the-q5) was in A at that time. [DEV-21 completed the full 10 × 10 survey](#full-grid-on-the-q5) in slot A. DEV-17 completed a [two-stage center test](#two-stage-center-result) and [stopped at point 94](#stop-at-point-94) of the grid. [DEV-15 completed two separate center runs](F103-center.md#physical-center-results). DEV-16 stayed offline.

## DEV-22 three-ring survey

**The `rings` test measures 208 positions with 416 contacts.** The `grid` test keeps its original 100 positions. Both use the same two-stage probe and the [DMA sensor check](F103-clocks.md#dev-22-adc-transfers). Neither changes the saved map or the `Q5.CFG` profile.

| Visits | Pattern | Radius |
| --- | --- | ---: |
| 1–100 | 10 × 10 grid projected onto a disk, with alternate rows reversed | Up to 77 mm |
| 101–136 | 36 points, starting at 133⅓° | 83 mm |
| 137–172 | 36 points, starting at 120° | 89 mm |
| 173–208 | 36 points, starting at 106⅔° | 95 mm |

The 77 mm inner radius leaves a 6 mm radial gap to the first ring. Each ring advances 10° counterclockwise from its starting angle, measured from positive X. Adjacent rings have a 3⅓° offset within that spacing. The [firmware](../firmware/f103/rings.c) converts millimetres to steps at 80 steps/mm and rounds each coordinate toward zero. The [viewer](../tools/q5-survey.html) shows the positions and visit order.

The controller prepares all 209 horizontal moves before local approval. They include the return to center and use 191,217 pulse groups. The [ARM test](../reconstruction/rings_route_test.py) completed a synthetic uneven surface with 428,345 groups after homing. Its scheduled intervals totaled 756.175346 seconds. Actual time also includes homing, computation, panel approval and restart.

The three-ring test uses a private RAM array. The controller checks the final return, position, inputs and travel totals before it sends the 208 heights. The report contains ten grid rows, then four blocks of nine values for each radius. The PC checks those rows and the restart before writing a new CSV. The file uses zero-based `index`, `order` and `ring_point` fields. The viewer numbers visits starting at one. The existing 25-point and 100-point file formats stay unchanged.

## Two contacts per point

The original grid test uses the default **10 × 10** pattern with a 95 mm outer radius. The center test and the grid use the same contact sequence. At each point, the fast approach stops at the first contact. The probe goes up 2 mm. The controller checks that the switch opened. It then moves down again at 1.042 mm/s. Only the second contact supplies the height.

The operator must first observe this sequence at the center. A real 10 × 10 scan requires a separate local confirmation. It makes 200 contacts and returns 100 heights. It has no point exactly at the center. The average of the four innermost heights is a reference for the CSV file only.

## Conditions for a survey

First check the [center contact and return](F103-center.md) on this printer. A hand press establishes the electrical signal only. Check that the switch actually stops the descent, opens on return and leaves clearance at the bed. Review the measured contact against the saved 18.5000 mm and the travel limits below. A contact at the lower search limit leaves no margin for a lower part of the bed.

The test uses the saved Q5 geometry, an original removable probe at the nozzle and a clear bed. The probe lead must stay clear of all three arms throughout the trip to the edge of the bed. The controller checks the saved profile and inputs. It cannot verify the probe mount or cable routing. Follow the [center test conditions](F103-center.md#conditions-for-a-run) for installation, the cold watchdog check and a fresh manual press and release. A reset clears the contact counts.

The operator must stay at the printer. The local screen reads `PROBE 10 X 10` for the grid or `PROBE 208 POINTS` for the three rings. It requires a new hold and release. An unexpected movement, a trapped lead or a probe that continues to press into the bed requires power off. A stop releases the motors and can leave the probe close to the bed. Check the actual position before another request. There is no automatic retry or recovery move.

## DEV-24 panel controls

Only **Cancel** cancels a pending test by touch. If you tap yellow too briefly or touch the space between buttons, lift your finger and try again. Hold yellow until it turns green. Then release it to start. You still have [one minute](#dev-21-panel-window) from the original prompt. Once the test starts, a touch anywhere stops it.

The [display code](../firmware/f103/display.c) uses the same bounds to draw and check both buttons. A touch outside both buttons clears any hold in progress. Sliding off yellow or touching again during release changes green back to yellow. The [controller](../firmware/f103/bench.c) requires three clear samples, 26 samples on yellow and three clear samples after release. Samples are at least 40 ms apart. A failed touch read, an active switch or a lost USB link still blocks the test.

## DEV-21 panel window

The Q5 allows **60 seconds** for the operator to press, hold and release the button. On `TWO PASS HOME`, wait one second, hold the yellow button until it turns green, then release it. Leave time for the controller to read three samples after release. The last sample must finish before the minute ends.

The [PC client](../reconstruction/bench_client.py) allows two more seconds to receive the start messages. It continues sending heartbeats during the wait. DEV-20 and earlier builds keep their 30-second panel window. Neither the [500 ms link timeout](#dev-20-timing-and-homing) nor the movement limits change. A timeout locks the outputs. A restart and a fresh request are necessary.

The [linked ARM test](../reconstruction/panel_window_test.py) accepted the final sample at 59,999,999 µs and refused it at 60,000,000 µs in both slots. In slot B the timer wrapped during the final read. A switch that closed before release blocked the request. The test stopped accepted requests before `START` to check the output locks. The [PC test](../reconstruction/relaxed_client_test.py) covered late approval, explicit refusal and a silent link. Each case sent one request.

## DEV-20 timing and homing

DEV-20 keeps the [20 mm/s first pass](#dev-18-speeds), the slow second pass and the 10 mm descent from the switch datum. The controller checks each switch separately. It stops sending steps to a tower at the first contact.

| Check | DEV-20 behavior |
| --- | --- |
| Temperature | The 64-pair check before motion still requires both sensors to read 12–32 °C. With both heaters locked off, a single temperature or a 16-pair average outside the old limits no longer stops motion. The ADC still stops on a conversion timeout or an electrical limit below 4 or above 4,091. |
| Saved settings | Homing accepts trims from 0 to 40 steps. At least one must be zero. A matching frame permits the [additional first-pass travel](#dev-19-cold-checks-and-homing) with the actual trims. Other valid frames use the normal saved height limit. The center test accepts different valid trims. The 10 × 10 grid still requires the measured profile. |
| Upper switches | Three consecutive closed observations must occur within 16 checks on each approach. A confirmed switch that opens during the approach still stops the test. The probe keeps its separate eight-check limit. |
| Fast scan | Above 525 µs the controller records a warning. Above 1,250 µs it stops. The idle clock has its separate 4,000 µs limit. |
| Step timing | A delay over 1,000 µs or one scheduled interval, whichever is shorter, gives a warning. A delay over 2,500 µs stops the test. The next interval starts at the last actual step edge. |
| USB | The PC requests a heartbeat every 40 ms. The controller stops at 500 ms without one. A stop byte, receive error or panel cancellation still acts immediately. After a clock change, the drivers stay off until a fresh heartbeat arrives. |

The [firmware](../firmware/f103/bench.c) reports the number of slow fast scans in `SLOW`, late ticks in `LATE` and maximum delay in microseconds in `LAGUS`. It sends the report after locking the outputs. The [PC client](../reconstruction/bench_client.py) displays warnings and checks the measurements. The [complete-map rule](#when-a-result-is-valid) and the installer rule remain in force. Only a confirmed DEV-19 can start a DEV-20 installation.

The [linked ARM test](../reconstruction/relaxed_board_test.py) changed X trim from 26 to 27 and completed the two-pass home with switch bounce, a 1,250 µs scan, and delays during acceleration and slow approach. The first implementation shortened a 15 ms interval to 12.825 ms after a late pulse. Measuring from the previous rising edge gave 15.150 ms in the same model. Separate tests stopped before pulse group 65 on a stop byte, an invalid clock, a 1,251 µs scan or excessive planning time. These tests use simulated inputs.

## DEV-19 cold checks and homing

DEV-19 uses the [20 mm/s first pass and fast leveling moves](#dev-18-speeds). The following two changes address separate issues from the [interrupted survey](#stop-at-point-94).

**Independent temperature checks.** The [controller](../firmware/f103/adc.c) and [PC](../reconstruction/bench_client.py) accept different nozzle and bed temperatures. Each channel must be between 12.0 and 32.0 °C. Both heaters stay off. The controller checks every conversion for an invalid, hot or cold reading and every set of 16 pairs for the individual temperatures. A sensor timeout stops the test. The `D10` field still reports the largest difference in tenths of a degree. It cannot stop the test. In the [linked ARM test](../reconstruction/edge_board_test.py), the simulated difference of 5.1 °C after group 64 permitted a complete home. On DEV-18 the same inputs stopped the run before group 65.

**Homing from the edge.** At the edge the arms have different vertical projections. Each tower can need a different distance to reach its upper switch. The [first pass](../firmware/f103/homing.c) starts with the original 17,642-step limit. A raw contact stops that tower immediately. Only a stable contact permits extra travel on the remaining towers. The [geometry check](../firmware/f103/grid_cycle.c) uses the 95 mm survey radius, 18 mm lower probe limit, 2 mm allowance and saved tower offsets. The measured profile is required for the shared bench check, including the locked sensor and watchdog tests.

| Tower | Maximum first pass in steps | Maximum extension from first stable contact in steps |
| --- | ---: | ---: |
| X | 25,369 | 11,615 |
| Y | 25,361 | 11,607 |
| Z | 25,346 | 11,592 |

For each tower, add its extension to the smallest confirmed first-pass count. Use the smaller of this sum and the maximum in column two. Apply this new limit only if it exceeds 17,642. A lost stable contact stops all motion. The slow second approach remains limited to 140 through 180 steps after the 160-step backoff. An upper switch must work. For example, a missing X signal from the estimated point 94 start would permit up to 2,752 steps (34.4 mm) past its expected contact before the distance limit stops the request.

The [geometry test](../reconstruction/edge_geometry_test.py) compares 301 ARM positions and calculates nozzle movement as each tower stops. From the estimated point 94 position the order is Z, Y, X. The nozzle rises first, then moves sideways toward the center near the top. For 100 starts at Z18, the model gives up to 95.32 mm of lateral movement. In 38 cases the nozzle descends slightly near the top as the last towers rise. The lowest modeled height during these descents is 211.09 mm. The model assumes correct step counts and intact arms. It cannot confirm cable clearance, slip or physical switch operation.

## DEV-18 speeds

DEV-18 sets the first homing pass and the fast leveling movements to **20 mm/s**. The slow second contact still supplies the measurement. The speed settings in the [homing header](../firmware/f103/homing.h) and [probe header](../firmware/f103/center.h) apply to this test. They do not change the stored Q5 profile.

| Movement | DEV-17 | DEV-18 |
| --- | ---: | ---: |
| First pass to the upper switches | 2.5 mm/s | 20 mm/s |
| Second pass to the upper switches | 0.833 mm/s | 0.833 mm/s |
| Vertical travel, fast probe contact and lift | 3.125 mm/s | 20 mm/s |
| Second probe contact | 1.042 mm/s | 1.042 mm/s |
| Travel between points | 5 ms per tower step group | 20 mm/s XY target and 20 mm/s limit per tower |

The table shows requested rates. A tower needs 80 step pulses per millimetre. At full speed the shortest interval is 625 µs. The [planner](../firmware/f103/grid_route.c) can slow the XY path if a tower needs more travel. It limits the rate on 1,163 segments in this grid. The [driver](../firmware/f103/reference.c) uses 300 mm/s² acceleration for the fast moves. Each tower stops at its first switch signal. The other towers continue. The controller checks that signal at 5 ms intervals. It slows all three towers to a stop before it applies the individual trims at 15 ms per step.

The [fast clock check](F103-clocks.md#dev-18-fast-clock) runs with the outputs off. It measures the two thermistors and reads the touch panel 160 times. Each window must finish within 525 µs. During motion the controller still checks 16 fresh sample pairs before each step group. DEV-18 still applies the 5.0 °C difference limit. DEV-19 removes it.

After locking the outputs, DEV-18 reports `FAST US SEEK`, `LEVEL` and `MAX`. Each pair gives a count of consecutive full-rate intervals and their total duration in microseconds. The two counts cover the first home pass and the leveling routine separately. The 8 mm transfer after homing is excluded. `MAX` gives the longest such interval in either phase. The PC checks the totals and group counts before it displays the timing result. These are pulse intervals. They cannot establish actual carriage travel.

### Speeds from the original settings

On this Q5 the read-only `SPEEDS?` command returned `SAVED MM/S HOME XY PROBE 30.000 15.000 2.000`. The [settings reader](../firmware/f103/eeprom.c) reads the saved Z homing rate and the two probe rates. These are the values in this printer, which can differ from factory defaults.

| Movement | Q5 2.5 with these settings | DEV-19 cold test |
| --- | ---: | ---: |
| First homing pass | 30 mm/s | 20 mm/s |
| Second homing pass | 10 mm/s | 0.833 mm/s |
| Travel between probe points | 15 mm/s | Up to 20 mm/s |
| Probe descent to first contact | 2 mm/s | 20 mm/s |
| Probe descent for the second contact | No second contact in this survey | 1.042 mm/s |

The [original homing routine](../src/f103/sd_home_delta.c) divides the first feed by three for the backoff and second pass. The [original delta survey](../src/f103/survey.c) skips four corners of a 5 × 5 grid. It calls the [probe routine](../src/f103/probe.c) with a sample count of one. This gives **21 contacts**. The requested 10 × 10 two-stage routine makes **200 contacts**. The comparison uses requested rates. A short move can end before a motor reaches that rate.

### Same grid at both rates

Both ARM planners ran the same 100 pairs of simulated contacts, including a delayed release and two late closures. Each run used 279,406 commanded groups and 280,213 scheduled events. The table excludes homing, application overhead and reset time.

| Scheduled time | DEV-17 | DEV-18 |
| --- | ---: | ---: |
| Horizontal moves | 749.490 s | 123.148 s |
| Initial descent and final lift | 118.416 s | 18.636 s |
| Fast contact, backoff and retract | 337.660 s | 70.821 s |
| Slow contact | 195.516 s | 195.516 s |
| Final checks | 0.015 s | 0.015 s |
| **Total** | **1,401.097 s** | **408.136 s** |

The calculated speed increase is **3.43 times**. The two runs use the heights from the [fast route test](../reconstruction/fast_route_test.py). This case uses a second contact at 1,520 steps for the first point. The separate DEV-17 regression below uses 1,560 steps there. Its different group count is expected.

## DEV-17 movements

The [route planner](../firmware/f103/grid_route.c) checks all 101 XY legs before the operator can start motion. The survey uses the saved tower trims and the fixed 10 × 10 pattern. The size and rim in `Q5.CFG` continue to control the simulation. They cannot change this physical test.

| Stage | Action | Scheduled interval |
| --- | --- | ---: |
| [Home](../firmware/f103/homing.c) | Each tower stops at its upper switch. Back off 2 mm. Approach again, use the second contact, apply the saved trims and finish at X0 Y0 Z208.5250 mm. | 5 ms on the first approach, 15 ms on the second |
| Approach | Lower all three towers by 14,802 steps to Z23.5000 mm. | 4 ms |
| XY travel | Visit the points in the order shown below. Return to the center. All legs together use 149,898 groups. | 5 ms |
| First contact | Lower the probe from Z23.5000 mm until the switch closes. Hold at the contact. | 4 ms |
| Backoff | Raise all three towers 160 steps. Confirm release. | 4 ms |
| Second contact | Lower again until the switch closes. Use this Z for the measurement. | 12 ms |
| Retract | Return to Z23.5000 mm and verify clearance before the next XY move. | 4 ms |
| Final lift | After three open samples at the center, lift 14,802 steps. Check the tower counts and lock the outputs. | 4 ms |

A group can move one, two or three towers. A lateral group can move different towers in opposite directions. The [board driver](../firmware/f103/reference.c) holds the step pins low when it changes direction. It checks the inputs again and reads the timer before each grid pulse. A pulse more than 1 ms late stops the test. The intervals in the table exclude computation time. They are not measurements of actual speed.

The table shows the **visit number** at each row and column. Row 0 has negative Y. Column 0 has negative X. The outer points lie on a circle. Use the actual X and Y in the CSV file for distances. The four bold entries supply the inner mean.

| Row | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 9 | 100 | 99 | 98 | 97 | 96 | 95 | 94 | 93 | 92 | 91 |
| 8 | 81 | 82 | 83 | 84 | 85 | 86 | 87 | 88 | 89 | 90 |
| 7 | 80 | 79 | 78 | 77 | 76 | 75 | 74 | 73 | 72 | 71 |
| 6 | 61 | 62 | 63 | 64 | 65 | 66 | 67 | 68 | 69 | 70 |
| 5 | 60 | 59 | 58 | 57 | **56** | **55** | 54 | 53 | 52 | 51 |
| 4 | 41 | 42 | 43 | 44 | **45** | **46** | 47 | 48 | 49 | 50 |
| 3 | 40 | 39 | 38 | 37 | 36 | 35 | 34 | 33 | 32 | 31 |
| 2 | 21 | 22 | 23 | 24 | 25 | 26 | 27 | 28 | 29 | 30 |
| 1 | 20 | 19 | 18 | 17 | 16 | 15 | 14 | 13 | 12 | 11 |
| 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |

## What can stop a DEV-19 test

| Stage | What the controller checks |
| --- | --- |
| Before the panel prompt | The application is confirmed, the watchdog test has passed, inputs are open, the saved profile matches and the SD card has no pending update. A center or grid test also needs a probe press and release since the last reset. A home alone does not. |
| Panel | The operator has 30 seconds to hold the marked area and release it. An input change, a short hold, another touch or a stale USB link cancels the request. |
| During a move | The controller checks the clock, the pin states, the touch panel and the sensors. The fast scan must finish within 525 µs. A missing heartbeat for 150 ms, a serial error or a byte other than the heartbeat stops the move. |
| At a switch | A contact stops the corresponding tower. The switch must stay closed for confirmation, then open during the 2 mm backoff. The second approach must return to the same contact within 0.25 mm. |
| At the bed | The probe must close between Z18.0 and Z20.5 mm. It must open during the lift. The two contacts must agree within 0.25 mm. |
| At the end | The PC checks the step counts, completed rows, restart, sensor values and released switches. A failed check prevents it from exporting the result. |

The [bench controller](../firmware/f103/bench.c) locks the outputs on a stop. A motor can move under its own weight after release. A temperature difference by itself is no longer a stop condition on DEV-19.

## When a result is valid

The [probe code](../firmware/f103/center.c) latches the first observed closure on each descent. Even a short closure inhibits another downward pulse. Three consecutive closed samples must occur within eight scheduled checks. The switch must open by the 160th step of each lift. An input that closes again after three open samples stops the test. If the switch opens at the end of the backoff, the controller waits at rest for the remaining open samples.

Both contacts must be between Z18.0000 and Z20.5000 mm. The slow contact must be within 20 steps (0.25 mm) of the fast contact. A second approach can therefore use 140 through 180 steps. A missing contact at a limit ends the test before the next pulse. Only the second height goes into the private map. The [grid cycle](../firmware/f103/grid_cycle.c) checks the commanded tower positions and the final lift. A stopped scan returns `COUNT:0` with no height rows. The controller does not reuse a partial map.

The [PC receiver](../reconstruction/bench_client.py) checks five homing phases, the motion totals, all grid rows and any ring blocks, the sensor report and the final lock. It waits for the watchdog restart, the confirmed image, locked outputs, open inputs and cold readings before it presents the heights. A successful center test shows both contacts. For a grid the controller reports only the slow heights. The PC cannot check the first-to-second difference on each grid point independently.

For a center reading in steps, total descent and ascent must each equal 16,682 + 160 − Z. For a grid, each point contributes 1,880 + 160 − Z to the count in each direction. The backoffs contribute 16,000 steps for 100 points or 33,280 for 208 points in each direction. The first contact cancels out of this sum. The aggregate check cannot detect two opposite height errors that cancel. Commanded steps do not detect a slipping belt or a missed motor step.

For DEV-17 at the saved contact height of 1,480 steps, each point uses 400 steps down, 160 up, 160 down and 400 up. With 291,502 motion groups after homing, the scheduled pulse intervals alone total 1,443.906 seconds. Allow additional time for stationary checks, calculations, homing and restart. The firmware limits homing to 120 seconds and the remaining grid cycle to 1,920 seconds. The center test has its own 200-second limit after homing.

## Save readings on the PC

The optional `--save-grid` argument selects a new CSV file on the PC. The [exporter](../reconstruction/grid_results.py) writes the points in increasing column order, including the rows measured in reverse. Each point includes X, Y, the contact in steps and millimetres, the difference from 18.5000 mm and the difference from the four inner points' mean. DEV-16 instead compares with its measured center. A positive value means that the switch closed higher on that pass. A single survey cannot separate bed shape, geometry, probe and motion errors. No value is a nozzle gap or a command to change it.

Open [the survey viewer](../tools/q5-survey.html) locally and select **Open survey CSV**. It checks all coordinates, step counts, heights and differences before drawing the dots. Use the slider or select a dot to inspect a point in travel order. **View example** shows simulated data and labels it as such. The viewer has no USB connection.

## Fast checks

For DEV-24, the first command checks the PC client and both survey routes. The second builds both slots, checks the [panel controls](../reconstruction/panel_buttons_test.py) on the linked firmware and tests USB installation and recovery in the emulator. Both commands run offline.

```powershell
uv run --offline --python 3.15t reconstruction/probe_check.py --dev24
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 24
```

### DEV-23 checks

For DEV-23, the first command checks the 208-point route, the original grid and the PC reports. The second runs the [locked clock tests](../reconstruction/clock72_board_test.py), including the failure cases, and checks both USB images. Both commands run offline.

```powershell
uv run --offline --python 3.15t reconstruction/probe_check.py --dev23
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 23
```

### DEV-22 checks

For DEV-22, run the first command for both ARM routes and the PC reports. The second runs the [viewer checks](../reconstruction/survey_view_test.py) with Node.js. The last builds both slots twice and tests the [linked board](../reconstruction/rings_board_test.py), [DMA model](../reconstruction/dma_board_test.py), USB installation and recovery. All three commands run offline.

```powershell
uv run --offline --python 3.15t reconstruction/probe_check.py --dev22
uv run --offline --python 3.15t reconstruction/survey_view_test.py
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 22
```

### Earlier DEV-21 checks

Use these commands for the DEV-21 ARM planner, panel timing, PC reports and linked application tests. The second command also tests USB updates and recovery. It produces a local development archive. Neither command accesses hardware.

```powershell
uv run --offline --python 3.15t reconstruction/probe_check.py --dev21
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 21
```

### Earlier DEV-20 checks

```powershell
uv run --offline --python 3.15t reconstruction/probe_check.py --dev20
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 20
```

### Earlier DEV-19 checks

```powershell
uv run --offline --python 3.15t reconstruction/probe_check.py --dev19
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 19
```

### Earlier DEV-18 checks

Use this command for DEV-18. It runs the full 100-point ARM route. It also checks PC reports and the order of the package checks with simulated inputs. It does not access a printer.

```powershell
uv run --offline --python 3.15t reconstruction/probe_check.py --dev18
```

The [DEV-18 package test](../reconstruction/controller_package.py) also checks the real linked controller code with simulated inputs. This includes a two-pass home, switch chatter, the 8 mm transfer, a timer wrap, a 5.1 °C difference, lost communication and a delayed sensor scan. The full grid runs as an ARM planner test. The peripheral tests use synthetic clock advances and cover selected paths. The package stays local.

```powershell
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 18
```

### Earlier DEV-17 checks

Run the following command from the repository root with the pinned packages cached. It compiles the probe and grid algorithms for ARM, checks every point and step without waiting for physical timers and tests the PC receiver. It does not emulate board peripherals or test an update. One run took 6.5 seconds after dependency setup.

```powershell
uv run --offline --python 3.15t reconstruction/probe_check.py
```

## Offline evidence

The following longer checks simulate the board, including its GPIO, ADC, serial link and watchdog. The second command also tests USB updates. It writes the regular local package only after the full tests pass.

```powershell
uv run --offline --python 3.15t reconstruction/native_suite.py --dev17
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 17
```

The [route test](../reconstruction/grid_route_test.py) covers 18 combinations of size and rim. The [independent ARM test](../reconstruction/native_repeat_grid_test.py) compares 279,326 pulse groups, 280,133 scheduled ticks and all 100 slow heights on an uneven model. The [probe tests](../reconstruction/repeat_probe_test.py) exercise the contact limits, release, bounce and late signal changes.

The [linked center test](../reconstruction/repeat_center_board_test.py) used a first height of 1,547 and a second height of 1,546. It observed 15,135 steps down, 160 up, 161 down and 15,136 up. The full report had 31,794 groups and 31,817 sensor windows. The test clock initially charged 200 µs per timer read. A heartbeat caused a modeled 5,200 µs interval before the next pulse. The firmware stopped at its 5,000 µs limit. The corrected idle wait starts at the same timer sample as the firmware. The center model charges 80 µs per read. An injected 1,200 µs delay still prevented the pulse.

The [linked grid test](../reconstruction/grid_board_test.py) derives both probe contacts from the simulated GPIO edges. The development run reached 60 of 100 positions with no assertion failure before we stopped the run to use faster checks. It did not produce a final linked grid report. The duplicate package run also stopped early. The full ARM algorithm test above completed separately. A missing release, a displaced second contact and a loss of the USB heartbeat on the second approach each blocked publication. The [PC tests](../reconstruction/repeat_client_test.py) check center results and the long grid heartbeat. The [grid receiver tests](../reconstruction/grid_client_test.py) check the 100 CSV coordinates and reject all 36 single-line drops and duplications after the start report. These models do not measure physical timing or motion.

## DEV-24 on the Q5

On 31 December 2026 the Q5 accepted the 73,824-byte USB image in slot B. Confirmation took 3.478 seconds. The monitor and application both selected B, sequence 24, CRC `596F563F`. Slot A retained DEV-23. The saved tower trims remained 26, 18 and 0 steps. The saved home, XY and probe speeds remained 30, 15 and 2 mm/s.

With outputs locked, the longest of 160 sensor checks took 2,414 µs at 8 MHz and 243 µs at 72 MHz. The fast test reported `CLOCK HSE PLL9 CFGR:1934858 BRR:78 TICKS:9`. The watchdog restarted the controller at 8 MHz. All four switches were open. The USB serial port reported no errors or dropped bytes.

The first 208-point request ended with `PANEL TIMEOUT` before `START`. The PC sent 1,088 heartbeats. The longest gap was 63.74 ms. The controller reported locked outputs and no serial errors. It restarted in B with all switches open. No movement or measurement occurred.

The next request reached `START`. The operator switched off the printer during the survey. The PC lost the serial connection 593.37 seconds into the request. It had sent 10,691 heartbeats with a maximum gap of 67.28 ms. No rows arrived before power went off. The survey stores intermediate heights in RAM, so the next run had to start at the first point.

On 1 January 2027 the Q5 restarted from slot B. The 72 MHz watchdog check passed with a maximum of 244 µs for 160 sensor windows. One survey request then ended with `PANEL SENSOR` before motion. The controller did not report the rejected ADC values. After restart, 60 temperature pairs passed. The lowest nozzle and bed readings were 13.2 °C and 12.6 °C.

### First complete 208-point survey

On 1 January 2027 the Q5 completed the [three-ring route](#dev-22-three-ring-survey). The PC sent one `BENCH RINGS` request. The 836.41 seconds included the approval screen, two-pass home, both contacts at each point, return and restart. The nozzle and bed readings before motion were 14.7 °C and 13.5 °C. Both heaters stayed off.

| Area | Points | Lowest contact (mm) | Highest contact (mm) |
| --- | ---: | ---: | ---: |
| Inner grid through 77 mm | 100 | 18.7875 | 19.3875 |
| 83 mm ring | 36 | 18.7125 | 19.2750 |
| 89 mm ring | 36 | 18.6250 | 19.2625 |
| 95 mm ring | 36 | 18.5500 | 19.2250 |

The four inner points averaged **19.334375 mm**. The full range was **0.8375 mm**. The lowest contact was visit 191 at X +27.2375, Y −91.0000 mm. The previous [100-point survey](#full-grid-on-the-q5) also measured 18.5500 mm at its lowest point, 2.94 mm away. The two locations differ. This comparison cannot establish repeatability at one coordinate.

The PC checked all 208 slow readings against the serial report. They account for 106,285 steps down and the same number up during probing. There were 191,217 horizontal pulse groups and 14,802 steps each way between the parked and survey heights. With homing, the total was 448,439 pulse groups. The longest of 450,148 sensor windows took 246 µs. The first pair was outside the cold range in 55,229 windows. The controller reported no slow windows or late step warnings. The largest step delay was 94 µs.

The PC sent 15,259 heartbeats with a maximum gap of 64.19 ms. The Q5 locked the outputs, restarted in B and reported all switches open. The serial port reported no errors or dropped bytes. The controller cleared the position. The PC saved the CSV. This run did not change the stored calibration or apply compensation.

## DEV-23 on the Q5

On 31 December 2026 the USB monitor received the 73,828-byte image in RAM and wrote it to A. Confirmation took 3.475 seconds. The monitor and application both selected A, sequence 23, CRC `2021A007`. Slot B retained DEV-22. The saved endstop trims were 26, 18 and 0 steps. The saved home, XY and probe speeds remained 30, 15 and 2 mm/s.

The [locked 72 MHz test](F103-clocks.md#dev-23-hardware-result) passed. The controller returned to 8 MHz with all four inputs open. The SD profile still specified grid 10 and rim 0. No heater or motor command was sent in the clock test.

Two requests for the 208-point survey stopped before `START`. The first timed out. The second reported `PANEL CANCEL` after the operator tapped yellow. DEV-23 treated any touch outside yellow as Cancel. It did not report the touch coordinates, so the exact location is unknown. Neither request moved the printer. See the [DEV-24 change](#dev-24-panel-controls).

## DEV-22 on the Q5

The USB monitor received the 73,600-byte image in RAM and wrote it to B. The trial passed. Confirmation took 3.425 seconds. Both the monitor and the application selected B, sequence 22, CRC `689A00A8`. A retained DEV-21.

The [DMA comparison](F103-clocks.md#dma-results-on-the-q5) and both 160-window tests ran with the outputs locked. The watchdog restarted the Q5. All four switches were open. The serial port reported zero errors and zero dropped bytes. The SD profile remained at grid 10 and rim 0. No probe or motor test ran on this build.

## DEV-21 on the Q5

**The Q5 completed a two-pass home from the rear of the bed.** The operator saw the fast upward move and a descent of about 10 mm. The controller recorded the slow second approach. The operator was unsure about that short move. The final carriage positions after motor release were not reported.

The monitor checked 70,928 bytes in RAM, then wrote the image to A. The confirmation request and reply took 3.345 seconds on the PC. The PC received `OK K`, read the selected slot, restarted through the monitor and verified A, sequence 21, CRC `BDD311CE`. DEV-20 remained in B. The serial port reported no errors or dropped bytes. The two locked checks took at most 2,778 µs and 398 µs per window over 160 windows each. The watchdog restarted the controller with all four inputs open.

### Fast home from the rear edge

The PC sent one `BENCH REFERENCE` request. The operator approved it on the panel. The controller recorded the following pulses on each tower. Each millimetre of commanded carriage travel takes 80 pulses.

| Phase | X | Y | Z |
| --- | ---: | ---: | ---: |
| Fast approach | 22,625 | 19,011 | 13,897 |
| Back off 2 mm | 160 | 160 | 160 |
| Slow approach | 154 | 153 | 154 |
| Move down 2 mm plus the saved trims | 186 | 178 | 160 |
| Move down 8 mm together | 640 | 640 | 640 |

Z reached its switch first. The additional [travel after an interrupted grid](#travel-after-an-interrupted-grid) let Y and X continue past the old 17,642-step limit. Each stopped on its own switch. The second approach covered 1.9250, 1.9125 and 1.9250 mm at 15 ms per step. The longest second approach took about 2.31 seconds. The second contacts set the reference. The downward commands totaled 826, 818 and 800 steps with the saved offsets.

The 20 mm/s target corresponds to 625 µs per step. The controller measured 22,570 consecutive full-rate intervals in 15,388,394 µs. Their mean was **681.81 µs**, equivalent to **18.334 mm/s** on a moving tower. The longest interval was 688 µs. The [driver](../firmware/f103/bench.c) waits for the scheduled interval before it calculates and checks the next pulse. The measured intervals include this work. The timing report excludes acceleration, backoff and the second approach. It cannot measure belt movement or the position of the head.

The controller completed 23,765 pulse groups and 23,780 sensor windows. The longest scan took 401 µs. The maximum step delay was 62 µs. Neither reached the warning threshold. The PC sent 414 heartbeats with a maximum gap of 64.03 ms. After restart the four switches were open, both heater targets were zero and the controller reported the position as unknown. The test did not probe the bed or save a map.

### Fast center check

The Q5 completed the cold two-stage center test before the full survey. The first contact was 1,542 steps, or 19.2750 mm. The probe backed off 160 steps and descended 154 steps to the slow contact at 1,548 steps, or **19.3500 mm**. The second contact was 0.0750 mm above the first and one step above the [DEV-17 slow reading](#two-stage-center-result).

The controller counted 15,294 steps in each direction during the probe cycle. Across the fast leveling movements it recorded 30,161 full-rate intervals in 19,943,544 µs, equivalent to 18.904 mm/s on a moving tower. It completed 32,562 pulse groups with no timing warnings. All four switches were open on restart. The 0.8500 mm difference from the saved 18.5000 mm probe setting does not establish a nozzle gap. No setting changed.

### Full grid on the Q5

**DEV-21 completed all 100 points and returned to the starting height by step count.** The Q5 made a fast contact and a slow contact at each point. Only the slow contact supplied the height. The PC measured 439.26 seconds from the request through the restart, including panel approval. It verified the complete report and saved the CSV locally. The Q5 left its saved map and probe offset unchanged.

| Measurement | Result |
| --- | ---: |
| Lowest contact | 18.5500 mm |
| Highest contact | 19.3625 mm |
| Range | 0.8125 mm |
| Mean of the four innermost points | 19.334375 mm |
| Mean of the 36 outer points | 18.978125 mm |
| Outer mean minus inner mean | −0.356250 mm |

The inner mean was 0.015625 mm below the separate center reading. The lowest contact was visit 7 at X30.0375 Y−90.1125 mm. Visit 94, where the [previous attempt stopped](#stop-at-point-94), measured 18.8875 mm. The heights include the effects of the bed, probe, motion and delta geometry. A single cold survey cannot separate those effects.

The controller counted 2,350 homing groups, 14,802 groups to reach the survey height, 149,898 XY groups, 51,076 downward and 51,076 upward probe groups, then 14,802 groups on the return. The total was **284,004 groups**. The PC checked both probe travel totals against all 100 heights. A separate check read back the CSV and verified the coordinates, visit order, step counts and differences. The [viewer](../tools/q5-survey.html) read the same 100 values.

The Q5 completed 284,839 sensor windows. The first pair was outside the 12–32 °C range in 120 windows. The highest difference between the 16-pair averages was 3.6 °C. The longest scan took 401 µs. The maximum step delay was 98 µs. The controller recorded no timing warnings. The PC sent 7,867 heartbeats with a maximum gap of 64.35 ms. The Q5 reported all four switches open and no serial errors or dropped bytes after restart.

Only the measurement and return ran on the printer. Physical compensation and nozzle clearance remain unverified.

## DEV-20 on the Q5

The monitor checked 70,928 bytes in RAM, then wrote the image to B. The PC received `OK K` in response to its next status query. Two subsequent status reads and the boot selector confirmed B, sequence 20, CRC `4011E373`. The serial error count went from one to zero after the restart. The PC now waits up to eight seconds for the confirmation reply before it queries the selected image. The [serial test](../reconstruction/usb_test.py) reproduces the error with a simulated 3.25-second delay and checks that an incorrect slot still fails.

The sensor checks took at most 2,778 µs at the idle clock and 398 µs at the fast clock over 160 windows each. Both reported zero timing warnings. The watchdog restarted the printer. All four switches were open and the serial port reported no errors or dropped bytes.

The first home request timed out on the panel before `START`. The PC sent 544 heartbeats with a maximum gap of 64.1 ms. The Q5 reported locked outputs and required a restart. The selector restarted the same image. No motor moved during this request.

## DEV-19 on the Q5

The monitor received 70,656 bytes in RAM and wrote the same image to slot A. The trial passed its checks. The PC could not decode the status after confirmation. Two later status queries and the boot selector confirmed A, sequence 19, CRC `B0C7CEF7`. The serial error count went from one to zero after the restart. All four inputs were open and heater and motion outputs were locked. The printer did not move on DEV-19.

## DEV-18 on the Q5

The USB monitor received the 70,404-byte DEV-18 image in RAM and wrote it to slot B. The trial passed its checks. The PC could not decode the first status after confirmation. We queried the status again without another write. The application and boot monitor both identified B, sequence 18, CRC `8CF6E07E` as the confirmed default. A fresh boot returned to B with no serial errors. A still held DEV-17.

With the motor and heater outputs locked, the longest of 160 slow windows took 2,822 µs. The longest of 160 fast windows took 404 µs. The watchdog restarted the application. The three top switches and the probe were open. The UART reported 149 received bytes, no errors and no dropped bytes. These measurements establish time for sensor checks only. The Q5 did not move on DEV-18.

### Travel after an interrupted grid

The operator confirmed the probe was near the rear edge after the stop. The last group counts put it near X30.0375 Y90.1125 Z20.6750 mm before the motors released. The commanded coordinates cannot give the current position. In the [delta model](../firmware/f103/delta.c) the estimated distances to the upper switches from that point are 22,617 steps on X, 19,006 on Y and 13,763 on Z. The previous 17,642-step limit applies to each carriage. It would stop the upward move before X and Y reached their switches.

## DEV-17 on the Q5

On 31 December 2026 the Q5 started from confirmed DEV-15 in slot B at sequence 16. The PC verified the saved profile and clear switches. It sent 68,104 bytes to RAM and then to the inactive slot. The trial passed. The controller restarted in slot A at sequence 17 with CRC `A12C1CBD`. The first cold readings were 20.8 °C at the nozzle and 20.7 °C at the bed. Both heater targets and power readings were zero.

The installation used a local development build from commit `5de7163`. Both slots and the monitor matched two other builds byte for byte. The linked center checks and USB recovery tests passed. The full linked grid simulation stopped early. The regular package test therefore has no full-grid pass for this installation. No firmware file is published.

The controller completed 160 sensor windows with outputs locked. The longest window took 2,861 microseconds. The watchdog restarted DEV-17 in slot A. Both temperature readings were 20.8 °C at the end of the check. The SD card reported the default grid size of 10 and a rim of 0. The serial port reported no errors or dropped bytes.

### Two-stage center result

The operator saw both contacts, the lift between them and the return. The three towers reached their upper switches after 827, 1,203 and 801 steps. Each backed off 160 steps and took 159 steps to reach the switch again. The controller applied the three saved endstop trims and moved to the center start position.

| Leg | Commanded steps per tower | Result |
| --- | ---: | --- |
| First descent | 15,136 | Fast contact at Z19.3250 mm |
| Lift | 160 | Switch released over 2 mm |
| Second descent | 159 | Slow contact at Z19.3375 mm |
| Final lift | 15,135 | Back at the start height by step count |

The slow contact was 0.0125 mm higher than the first. The controller used **19.3375 mm** for the measurement. It counted 15,295 steps in each direction during the probe cycle. The complete run had 32,938 motion groups and 32,961 sensor windows. The longest window took 2,873 microseconds. The controller locked the outputs and restarted. All four switches were open, the serial port had no errors or dropped bytes and the position was unknown after motor release.

The result was 0.8375 mm above the saved probe setting. This difference does not establish a nozzle gap. No offset or map changed.

### Grid checks on the printer

The first grid attempt stopped at the PC. The probe history did not show a complete press and release. The PC sent no motion request. After the break, the locked sensor scan and watchdog reset passed again. The PC read 18.1 °C at the nozzle and 18.4 °C at the bed. All switches were open.

### Stop at point 94

On the second attempt the switch history showed two probe presses and two releases. The PC sent one grid request. The controller completed homing and the initial descent. It then stopped at **point 94 of 100**. The first 93 points had completed both contacts. No map or height row reached the PC.

| Counter | Recorded value |
| --- | ---: |
| Groups to reach the survey height | 14,802 |
| XY groups through point 94 | 134,821 |
| Probe down / up groups | 47,883 / 47,657 |
| Groups in the return to the top | 0 |
| All motion groups, including homing | 247,540 |
| Completed sensor windows | 248,311 |
| Longest sensor window | 2,876 µs |

The [route calculation](../reconstruction/grid_route_test.py) places group 134,821 at X30.0375 Y90.1125 mm. The probe counts differ by 226 steps, or 2.825 mm below the travel plane. These numbers describe the commanded path. The motor release clears the position. The counters cannot establish the final physical gap or the contact height at point 94.

The controller reported `ADC DIFFERENCE`. One set of 16 sample pairs gave a temperature difference of 5.1 °C. The limit was 5.0 °C. No raw values from that set are available. The PC supplied 26,209 heartbeats. The longest gap was 67.94 ms. The controller locked the outputs, skipped the return and restarted. All four inputs were open. The first readings after restart were 20.8 °C at the nozzle and 19.7 °C at the bed. The next 50 idle reports showed differences from 0.6 to 2.4 °C. The cause of the higher reading during motion is unknown. The PC saved no CSV file.

## Earlier DEV-16 model

The earlier DEV-16 model uses **5 × 5 with a 95 mm outer radius** and one contact per point. It does not change the default 10 × 10 card profile. The [grid editor](F103-grid-editor.md) controls the simulation. Its custom size and rim do not change this physical test.

The scan order below uses the printer's XY coordinates. Row 0 has negative Y. Column 0 has negative X. The outer points lie on a circle. Rows and columns have unequal spacing in millimetres. Point 13 is at the center.

| Row | Column 0 | Column 1 | Column 2 | Column 3 | Column 4 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | 21 | 22 | 23 | 24 | 25 |
| 3 | 20 | 19 | 18 | 17 | 16 |
| 2 | 11 | 12 | **13** | 14 | 15 |
| 1 | 10 | 9 | 8 | 7 | 6 |
| 0 | 1 | 2 | 3 | 4 | 5 |

At the saved contact height, each stroke is 400 steps down and 400 up. The survey uses 134,227 motion groups after homing. At 5 ms per group, that is at least 11 minutes 11 seconds. The actual run also includes homing, stationary samples, controller work and restart. The firmware limits the two-pass home to 120 seconds and the remaining survey to 960 seconds. A separate limit of 6 ms applies before each grid pulse.

The first DEV-16 run of the linked program in the emulator stopped at XY group 12,620. The emulator advanced the clock by 200 microseconds on every timer read. It also advanced the idle wait relative to a different sample from the one the firmware used. A heartbeat arrived between two polls. The timer then reported 6,200 microseconds before the next edge. The firmware refused that pulse and sent no heights. The corrected test uses the same starting sample as the firmware. The full DEV-16 run then completed 134,983 groups in 135,102 sensor windows. The controller returned all 25 modeled heights. The firmware deadline stayed at 6,000 microseconds. This test does not measure real CPU or serial timing.

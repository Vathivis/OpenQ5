# Q5 extruder checks

OpenQ5 can request one stationary feed at a nozzle target of 215 °C. The bed heater, spare heater, part blower and tower motors stay off. The test cannot move the head or print a file. There is no filament encoder. Measure the filament at the inlet to check direction and distance.

## DEV-29 10 mm feed

DEV-29 adds a separate 10 mm request. The original 1 mm request keeps its timing. Neither command accepts a length, speed or target argument.

| PC action | Controller command | Panel approval | Stable time | Step commands | Deadline from start of hold |
| --- | --- | --- | ---: | ---: | ---: |
| `feed` | `BENCH FEED` | FEED 1 MM / 215 C | 5 s | 367 | 2 s |
| `feed10` | `BENCH FEED10` | FEED 10 MM / 215 C | 12 s | 3,670 | 20 s |

Use the [inlet mark](#check-the-filament-direction) to compare the distance before and after the test. For a 10 mm forward feed, a mark 20 mm from the inlet should finish about 10 mm from it. Keep the ruler away from the drive during the test. Keep clear of the hot nozzle and moving parts. [NIOSH guidance](https://www.cdc.gov/niosh/docs/2024-103/pdfs/2024-103.pdf#page=20)

The [Q5 heatsink fan](https://wiki.flsun3d.com/en/Q5Manual/Q5Introduction) must run. Leave the probe and lead off and the nozzle clear. The operator has one minute to hold the yellow button until it turns green and release it. After START, a touch stops the test. No automatic retry follows a stop.

Both previous [Q5 feeds](#dev-28-cold-and-warm-feeds) showed a short dip to about 213 °C after the first stable interval. A 10 mm feed takes about 16 seconds. The longer settling time lets the first dip pass. It cannot predict a later dip.

The [controller](../firmware/f103/hotend_control.c) starts the timer after three control readings within 214–216 °C. A reading outside the band restarts the timer. Entry into the hold also requires 214.5–215.5 °C. The [feed check](../firmware/f103/feed_control.c) tests the control average and a fresh 16-pair ADC window before each step. The average must stay in the 214–216 °C band. The window must meet the saved minimum, with a floor of 175 °C. The minimum pulse interval is 4 ms. The 30-second hold includes the feed. A 20-second cooling check follows.

The [PC reader](../reconstruction/hotend_results.py) compares the 10 mm report with the live control readings during settling and between the first and last pulses. A 213.9 °C reading during the feed invalidates a report with a minimum of 214 °C. A later dip during the rest of the hold can be valid. A stopped request can have a nonzero step count. Check the mark before any new request.

### DEV-29 offline checks

The [ARM tests](../reconstruction/long_feed_test.py) interpolate the previous two Q5 temperature traces. The warm trace needs one extra second at its last value to test a complete settling interval. Neither trace enables the motor before the dip. Separate tests check the last permitted pulse, the first millisecond past the deadline and a cold final window. A separate test introduces a dip after 600 steps. The first 213.9 °C control average blocks step 639.

With simulated sensors, the [linked slot test](../reconstruction/feed_board_test.py) counted 3,670 rising edges in each slot. The last edge occurred 16.817 seconds after the hold began. Both slots stopped at 600 edges on a simulated touch. In a separate check, a cold ADC window just before pulse 3,670 produced `ABORT GROUPS 3669 LOCKED RESET` in both slots. A failed readback on the final pulse produced an abort even with 3,670 commands. Only a measurement on the printer can confirm actual filament travel.

```powershell
uv run --offline --python 3.15t reconstruction/probe_check.py --dev29
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 29
```

## DEV-28 live temperatures

The nozzle and feed checks go directly to 215 °C. Both accept residual heat after a reset. The bed stays off. A second request no longer requires a return to room temperature or a stop at 60 °C. The operator still confirms each feed on the printer.

| Panel | What to expect |
| --- | --- |
| Approval | Current nozzle and bed readings update every 200 ms. Hold the yellow button until it turns green, then release it once. |
| Heating | The large values show the nozzle and bed sensor readings. The smaller line shows the requested target and phase. A touch stops the test. |
| `WAIT COOL` | The nozzle is above the target or needs to show a temperature change. Heater power stays off. |
| `SETTLING` | Three readings are within 1 °C of the target. The five-second timer restarts if the temperature leaves the band. |
| `FEED 1 MM` and `FEED DONE` | The motor receives one set of 367 step commands. The second label means the controller sent all commands. Check the filament separately. |
| `HEAT OFF` and `COOLING` | The controller checks the temperature drop for 20 seconds, then restarts. The nozzle is still hot. |

### How the warm start works

The [bench](../firmware/f103/bench.c) and the [PC client](../reconstruction/bench_client.py) accept nozzle readings from 5 °C up to, but below, 225 °C. The idle bed can be between 5 °C and 70 °C, with 70 °C excluded. These ranges apply to the stationary nozzle and feed checks and the locked status, sensor and watchdog checks. Motion, bed heating and the separate fan test keep their original starting conditions.

The [controller](../firmware/f103/hotend_control.c) first takes three samples with power off. The initial nozzle reading determines the response check.

| Initial reading | Required response |
| --- | --- |
| 5 to 32 °C | The reading must increase by at least 2 °C in 10 seconds. |
| Above 32 through 210 °C | The highest and lowest readings must differ by at least 2 °C in 10 seconds. A warm nozzle can still be cooling when heater power resumes. The regulator keeps its separate 20-second check for a temperature rise. |
| Above 210 to below 225 °C | Wait with power off until the reading drops at least 2 °C from the peak and is at or below 215 °C. While waiting, the total drop must be at least 2 °C at 20 seconds, 4 °C at 40 seconds and so on. |

The nozzle must stay within 214–216 °C for five seconds after three consecutive readings in that range. The first feed command also needs a reading in the center of the band, from 214.5 to 215.5 °C. This gives the nozzle some margin during the feed. Each step still requires a control average in the full band and a fresh reading at or above the effective extrusion limit. The limit cannot be lower than 175 °C.

When taking control close to the target, the regulator has little time to build its integral term. It now starts that term at zero up to 205 °C, increases the initial value linearly to 90 duty units at 210 °C and uses 90 above that point. The median hold requests on this Q5 were 87 and 89 out of 255 in the DEV-26 and DEV-27 runs. The regulator still limits duty to 192. The initial value does not switch on a pin.

The [display](../firmware/f103/display.c) uses the same accepted averages as the controller. It refreshes one changed character per pass. The bus timing changes with the drivers off before the first active heater sample. The 72 MHz timing uses `ADDSET=15` and `DATAST=71`. The timing fields follow [ST application note AN2790, page 14](https://www.st.com/resource/en/application_note/an2790-tft-lcd-interfacing-with-the-highdensity-stm32f10xxx-fsmc-stmicroelectronics.pdf#page=14). The firmware checks the register values before it enables any output.

### DEV-28 offline checks

The [ARM tests](../reconstruction/warm_start_test.py) use modeled sensors and the compiled controller. A constant 214.5 °C input previously allowed a complete feed. The revised controller stopped after 20 seconds with no heater or feed commands. Responsive models starting at 210.0, 210.1, 215 and 220 °C issued all 367 commands and completed cooling.

A separate model used the first DEV-27 run to estimate thermal delay. With a 192 °C start, the nozzle still read 2.6 °C below its starting temperature after ten seconds. The earlier check stopped the request there. The ARM regression now accepts that initial drop and stops a stalled recovery at 20.3 seconds. A simulated 224 °C nozzle cooling at 0.4 °C per second reached the target with power off. A signal that fell to 222 °C and stayed there stopped the check with no power or feed.

In the same model, a feed from a 198 °C start stopped after 324 commands when the temperature left the band. With the new start condition, all 420 simulated starts across four thermal models completed 367 commands. These results use the controller compiled to WebAssembly. They cannot establish actual filament movement.

The [linked tests](../reconstruction/live_temperature_test.py) read the text that the ARM code writes to the simulated panel. They compare the temperatures with sensor averages, check the displayed phase and check that the stop control stays visible. A failed display timing readback blocked heater setup. The simulator cannot measure the physical panel signal timing.

```powershell
uv run --offline --python 3.15t reconstruction/probe_check.py --dev28
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 28
```

## DEV-27 cold start

### Conditions for this check

The [DEV-26 fan and nozzle checks](F103-hotend.md#dev-26-on-the-q5) identified the part blower and the fan on the metal fins. The operator must check that the latter is running. The controller cannot detect a stopped fan. For DEV-27, start cold. For all versions, load PLA, remove the leveling probe and lead, and leave space for hot filament below the nozzle. Keep hands and tools clear. Stay at the power switch. Switch off if the fan stops, the head moves, the drive continues or heat does not stop.

Confirmed DEV-27 through DEV-29 images accept the PC action `feed`. The client sends one fixed `BENCH FEED` request. The command accepts no length, speed, target or G-code. A local hold and release on **FEED 1 MM / 215 C** is necessary within one minute. After the start, a touch stops the test. The PC must continue sending heartbeats. There is no automatic retry.

### Temperature and timing

- The [file model](../firmware/f103/temperature.c) and the [physical feed check](../firmware/f103/feed_control.c) require a target and a measured temperature of at least 175 °C. The model uses a fixed floor. The physical check also reads the saved limits and tool count twice. It rejects inconsistent reads, an invalid range, more or fewer than one tool and any value other than 367 steps/mm for E0. A lower saved minimum cannot lower the floor.
- On DEV-27 the [nozzle controller](../firmware/f103/hotend_control.c) first checks the response at 60 °C. After the change to 215 °C it needs three consecutive control samples in the 214–216 °C band. The reading must then stay in that band for five seconds before the hold starts. A reading outside the band restarts this interval. A loss of readiness during the feed stops the request.
- Before each pulse the controller checks a new 16-pair ADC window against the effective minimum. It also checks the latest control average, its age, the switch inputs, link, clock and outputs. A control average older than 125 ms cannot authorize a pulse. A gap of 500 ms without a heartbeat stops the request.
- The [bench driver](../firmware/f103/bench.c) sets direction with E0 disabled. It enables E0, waits for another sensor window and sends one rising edge at a time. It checks the high and low levels of STEP. A new interval of at least 4 ms starts after each pulse. The feed must finish within two seconds of the start of the hold. There are no catch-up pulses.
- E0 switches off after the last pulse. The 30-second hold includes the feed. The controller then switches off the heater and checks cooling for 20 seconds. An abort disables the outputs before the final report. The watchdog restarts the controller.

The [reconstructed GPIO table](../src/f103/gpio.c) and [extruder code](../src/f103/thermal_extruders.c) give PD6 for STEP, PD3 low for forward with the saved inversion, and PB3 low for enable. The [Klipper Q5 configuration](https://github.com/Klipper3d/klipper/blob/master/config/printer-flsun-q5-2020.cfg#L73-L80) uses the same pins and polarity. The step count comes from this Q5's saved settings.

### Check the filament direction

The [bench driver](../firmware/f103/bench.c) checks for the saved inversion and a low level on PD3. It compares the pin mode, output latch and digital input before it enables E0 and during the feed. A successful report establishes which signal the controller sent. It cannot detect a reversed motor cable, a slipping drive or movement of the filament.

For a separate supervised check, use a fine line on the filament and a fixed reference at the extruder inlet. With the printer cold and idle, put the line about 20 mm from the inlet on the spool side. Record the distance along the filament or take a close photo with a scale. Remove the scale before the test. Keep clear of the drive during the feed. Compare the same points after the drive stops and the printer is idle.

- A smaller distance means the drive pulled the filament toward the nozzle. For a 1 mm feed, a change from 20 mm to 19 mm is the expected result.
- A larger distance means the filament moved toward the spool.
- If the change is too small to measure, record the result as inconclusive. The sound of the motor and PLA at the nozzle cannot establish the direction.

This short test can check direction. A longer measured feed is needed to calibrate steps per millimeter.

### Read the result

The [PC reader](../reconstruction/hotend_results.py) checks the `NOZZLE` report, then the `FEED` report, scan status and final lock. It checks the image, reset, switches and heater power again before it reports success.

| Field | Meaning |
| --- | --- |
| `STEPS` | Rising edges commanded, including an edge with failed readback |
| `START` and `END` | Elapsed milliseconds at the control windows for the first and last edges |
| `MIN` and `MAX` | Lowest and highest control averages at the edges in tenths of a degree Celsius |

All four timing and temperature fields are zero if there was no edge. An abort is a failed test even if the controller sent all 367 or 3,670 commands. Do not assume the filament returned to its starting point. The controller does not retract it.

### Offline verification

Run these commands from the repository root with the dependencies cached.

```powershell
uv run --offline --python 3.15t reconstruction/probe_check.py --dev27
uv run --offline --python 3.15t reconstruction/preview_job_test.py
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 27
```

The [controller tests](../reconstruction/feed_control_test.py) check the 174.9 and 175.0 °C boundary directly. In the first design a simulated eight-second cycle of ±2 °C around the target started the feed and stopped it after 299 steps. The revised controller issued no steps on that trace. With a ±0.5 °C cycle it requested all 367.

The [linked tests](../reconstruction/feed_board_test.py) observe GPIO writes in an emulator. The default run uses slot B for a complete synthetic heat and feed cycle. We also ran that cycle separately in slot A. Both images issued 367 pulses. Fault cases use a saved thermal state just before the hold. The firmware still performs admission, panel approval and watchdog setup. For both slots, the tests cover the stop byte, a missing heartbeat, a touch, a DMA error, a cold reading, failed readback and the fault vector with STEP high. A mismatch between two reads of a saved temperature limit or the tool count blocked the test before the panel prompt. The [client tests](../reconstruction/hotend_client_test.py) use scripted serial reports. These checks cannot measure motor or filament movement.

On both DEV-27 and DEV-28 slots, a simulated high PD3 input with a low output latch gave `FEED DIR` before motor enable. The driver stayed off and the step count was zero. The same mismatch after pulse 12 gave `FEED PINS`. The driver switched off without pulse 13. The [file preview](F103-job-preview.md#dev-28-feed-direction) checks forward and reverse commands separately.

## Q5 hardware

The Q5 reported 367 steps/mm for E0 before the update. The USB monitor checked the 80,864-byte image in RAM and wrote it to slot A. The trial passed. The controller confirmed A27 with CRC `0BDF0C2D` and kept DEV-26 in slot B.

The 16-pair ADC read, both 160-window sensor checks and the 72 MHz clock check passed. The independent watchdog restarted the controller with the outputs locked. The nozzle read 20.3 °C and the bed read 19.1 °C. Both power reports and targets were zero. All four switch inputs were open.

### First stationary feed

The PC sent one `BENCH FEED` request. The operator approved it on the panel. The nozzle reached 215.1 °C in the 150.506-second report. The regulator started its hold at 153.611 seconds.

| Measurement | DEV-27 on the Q5 |
| --- | --- |
| First and last E0 commands | 153.616 and 155.193 s |
| Feed command | 367 pulses in 1.577 s, nominally 1 mm |
| Nozzle during the feed | 214.9–215.2 °C |
| Nozzle during the 30.095 s hold | 213.0–215.2 °C, mean 214.10 °C |
| Peak over the whole run | 215.3 °C |
| Bed during the 204 live reports | 18.2–19.1 °C |
| First 20.037 s after heater cutoff | 214.6 to 201.5 °C |

The controller recorded 50,784 sensor windows and no timing warnings. It reported 367 groups, locked the outputs and restarted. The longest gap between the 4,016 PC heartbeats was 71.11 ms. The serial port reported no errors or dropped bytes. After the restart the PC confirmed zero power and zero targets in 92 further readings over 462 seconds. The last readings were 31.8 °C at the nozzle and 19.4 °C at the bed.

The operator heard the motor. The direction, actual filament displacement and nozzle flow were unconfirmed. The running screen showed no temperature readings. The test did not print a file or measure temperature with a separate instrument.

### DEV-28 cold and warm feeds

The Q5 confirmed DEV-28 in slot B, sequence 28, size 82,404 bytes, CRC `ECBD0A75`. DEV-27 remained in slot A. The 16-pair ADC read, both 160-window sensor checks, 72 MHz clock check and independent watchdog restart passed. The operator saw both temperatures on the panel and saw the nozzle reading change.

The operator approved two separate requests. The bed heater and tower motors stayed disabled. Times start at the beginning of each control run, after local approval.

| Measurement | Cold start | Warm repeat |
| --- | ---: | ---: |
| Initial nozzle average | 20.4 °C | 116.9 °C |
| First E0 command | 104.593 s | 70.012 s |
| E0 commands | 367 in 1.581 s | 367 in 1.581 s |
| Nozzle during feed | 214.8–215.2 °C | 215.0–215.3 °C |
| Peak over the whole run | 215.3 °C | 215.4 °C |
| Mean during the 30.057 s hold | 214.10 °C | 214.11 °C |
| Bed during live reports | 19.1–19.9 °C | 19.2–19.8 °C |
| Nozzle after 20.020 s with power off | 201.5 °C | 201.5 °C |
| Sensor windows | 38,578 | 29,953 |

The cold feed started 49.023 seconds sooner than the first DEV-27 feed. There was no 60 °C stop. The warm repeat passed its initial check at 138.9 °C. While the panel waited for approval the nozzle cooled to 117.0 °C. After heating started the reading fell to 115.2 °C before it rose. At 10.120 seconds it was 118.8 °C. The range was 3.6 °C, with a net rise of only 1.9 °C from the initial average.

Both requests ended with all 367 commands, no timing warnings or serial errors, a locked restart and zero heater targets and power readings. The operator reported possible filament movement and saw PLA ooze from the nozzle. The direction and distance remain unmeasured. The two DEV-28 runs and the DEV-27 run total 1,101 step commands, or 3 mm at the saved setting. There was no print or separate temperature measurement.

### DEV-29 hardware result

The [USB update](F103-usb.md#dev-29-on-the-q5) installed DEV-29 in A, sequence 29, CRC `BED15A2D`. The two 160-window sensor checks, 16-pair DMA read and 72 MHz watchdog test passed. The controller restarted in A29 with both heaters off.

The PC sent one `BENCH FEED10` command. The operator approved it on the panel and saw the filament move into the feeder. This confirms forward movement by sight. There was no mark on the filament, so the distance remains unmeasured. The saved setting stays at 367 steps/mm.

| Q5 reading | Result |
| --- | --- |
| First nozzle control average | 17.6 °C |
| First peak and following dip | 215.2 °C and 212.7 °C, before the feed |
| First and last step commands | 135.252 s and 151.068 s after START |
| Feed interval | 3,670 commands in 15.816 s, nominally 10 mm |
| Nozzle control averages during the feed | 214.5 to 215.0 °C |
| Full hold, including the feed | 30.009 s, mean 214.75 °C, range 214.5 to 215.1 °C |
| Cooling with heater power off | 214.7 to 201.9 °C in 20.072 s |
| Sensor checks | 45,957 windows, maximum 246 µs, no timing warnings |

The Q5 reported `DONE GROUPS 3670 LOCKED RESET`. After the watchdog restart all switches were open. The serial port reported no errors or dropped bytes. Both heater targets and power readings stayed at zero. The nozzle reading fell from 192.7 to 150.6 °C in the next 45.2 seconds. There was no second request or print.

See [first print readiness](F103-readiness.md#first-print-on-the-native-controller) for the remaining checks.

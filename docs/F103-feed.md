# DEV-27 extruder check

DEV-27 adds one supervised feed of 1 mm of filament at a nozzle target of 215 °C. The bed heater, spare heater, part blower and tower motors stay off. The check cannot move the head or print a file. The extruder has no feedback sensor. A count of 367 step commands cannot establish direction, distance or flow through the nozzle.

## Conditions for this check

The [DEV-26 fan and nozzle checks](F103-hotend.md#dev-26-on-the-q5) identified the part blower and the fan on the metal fins. The operator must check that the latter is running. The controller cannot detect a stopped fan. Start cold with PLA loaded, the leveling probe and lead removed, and space for hot filament below the nozzle. Keep hands and tools clear. Stay at the power switch. Switch off if the fan stops, the head moves, the drive continues or heat does not stop.

Only the confirmed DEV-27 image accepts the PC action `feed`. It sends one fixed `BENCH FEED` request. The command accepts no length, speed, target or G-code. A local hold and release on **FEED 1 MM / 215 C** is necessary within one minute. After the start, a touch stops the test. The PC must continue sending heartbeats. There is no automatic retry.

## Temperature and timing

- The [file model](../firmware/f103/temperature.c) and the [physical feed check](../firmware/f103/feed_control.c) require a target and a measured temperature of at least 175 °C. The model uses a fixed floor. The physical check also reads the saved limits and tool count twice. It rejects inconsistent reads, an invalid range, more or fewer than one tool and any value other than 367 steps/mm for E0. A lower saved minimum cannot lower the floor.
- The [nozzle controller](../firmware/f103/hotend_control.c) first checks the response at 60 °C. After the change to 215 °C it needs three consecutive control samples in the 214–216 °C band. The reading must then stay in that band for five seconds before the hold starts. A reading outside the band restarts this interval. A loss of readiness during the feed stops the request.
- Before each pulse the controller checks a new 16-pair ADC window against the effective minimum. It also checks the latest control average, its age, the switch inputs, link, clock and outputs. A control average older than 125 ms cannot authorize a pulse. A gap of 500 ms without a heartbeat stops the request.
- The [bench driver](../firmware/f103/bench.c) sets direction with E0 disabled. It enables E0, waits for another sensor window and sends one rising edge at a time. It checks the high and low levels of STEP. A new interval of at least 4 ms starts after each pulse. The feed must finish within two seconds of the start of the hold. There are no catch-up pulses.
- E0 switches off after the last pulse. The 30-second hold includes the feed. The controller then switches off the heater and checks cooling for 20 seconds. An abort disables the outputs before the final report. The watchdog restarts the controller.

The [reconstructed GPIO table](../src/f103/gpio.c) and [extruder code](../src/f103/thermal_extruders.c) give PD6 for STEP, PD3 low for forward with the saved inversion, and PB3 low for enable. The [Klipper Q5 configuration](https://github.com/Klipper3d/klipper/blob/master/config/printer-flsun-q5-2020.cfg#L73-L80) uses the same pins and polarity. The step count comes from this Q5's saved settings.

## Read the result

The [PC reader](../reconstruction/hotend_results.py) checks the `NOZZLE` report, then the `FEED` report, scan status and final lock. It checks the image, reset, switches and heater power again before it reports success.

| Field | Meaning |
| --- | --- |
| `STEPS` | Rising edges commanded, including an edge with failed readback |
| `START` and `END` | Elapsed milliseconds at the control windows for the first and last edges |
| `MIN` and `MAX` | Lowest and highest control averages at the edges in tenths of a degree Celsius |

All four timing and temperature fields are zero if there was no edge. Even `ABORT GROUPS 367` is a failed test. Do not assume the filament returned to its starting point. The controller does not retract it.

## Offline verification

Run these commands from the repository root with the dependencies cached.

```powershell
uv run --offline --python 3.15t reconstruction/probe_check.py --dev27
uv run --offline --python 3.15t reconstruction/preview_job_test.py
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 27
```

The [controller tests](../reconstruction/feed_control_test.py) check the 174.9 and 175.0 °C boundary directly. In the first design a simulated eight-second cycle of ±2 °C around the target started the feed and stopped it after 299 steps. The revised controller issued no steps on that trace. With a ±0.5 °C cycle it requested all 367.

The [linked tests](../reconstruction/feed_board_test.py) observe GPIO writes in an emulator. The default run uses slot B for a complete synthetic heat and feed cycle. We also ran that cycle separately in slot A. Both images issued 367 pulses. Fault cases use a saved thermal state just before the hold. The firmware still performs admission, panel approval and watchdog setup. For both slots, the tests cover the stop byte, a missing heartbeat, a touch, a DMA error, a cold reading, failed readback and the fault vector with STEP high. A mismatch between two reads of a saved temperature limit or the tool count blocked the test before the panel prompt. The [client tests](../reconstruction/hotend_client_test.py) use scripted serial reports. These checks cannot measure motor or filament movement.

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

See [first print readiness](F103-readiness.md#first-print-on-the-native-controller) for the remaining checks.

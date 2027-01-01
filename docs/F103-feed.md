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

The [linked tests](../reconstruction/feed_board_test.py) observe GPIO writes in an emulator. A synthetic temperature trace drives the full check in slot B. Fault cases use a saved thermal state just before the hold. The firmware still performs admission, panel approval and watchdog setup. The tests cover the stop byte, a missing heartbeat, a touch, a DMA error, a cold reading, failed readback and the fault vector with STEP high. The [client tests](../reconstruction/hotend_client_test.py) use scripted serial reports. These checks cannot measure motor or filament movement.

## Q5 hardware

Before the upgrade, DEV-26 reported B26, open switches and 367 steps/mm for E0. The nozzle and bed readings were 18.8 and 18.1 °C. A supervised run is still required.

See [first print readiness](F103-readiness.md#first-print-on-the-native-controller) for the remaining checks.

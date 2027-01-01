# DEV-26 nozzle and fan checks

DEV-26 adds two stationary checks to [DEV-25](F103-heated-survey.md). Each check needs a separate request and approval at the printer. The checks keep the bed heater, spare heater and all motor drivers off. They do not feed filament, move the head, print or write settings.

The Q5 owner selected **215 °C** for the loaded PLA. This is the target at the nozzle thermistor for this test. The firmware does not measure the temperature at the nozzle tip. The target is fixed in the [controller](../firmware/f103/hotend_control.c).

## Before a check

Use only the stock Q5 with the confirmed USB1 application, working panel and a clear bed. Remove the magnetic probe before the nozzle test. Let the printer cool, switch it off and unplug USB before disconnecting the probe. An open probe input cannot distinguish a released switch from a disconnected probe.

Check that the fan on the metal fins runs at idle. The [Q5 FAQ](https://us.store.flsun3d.com/pages/q5-faq) identifies two fans and a 24 V, 40 W nozzle heater. The [Klipper Q5 configuration](https://github.com/Klipper3d/klipper/blob/master/config/printer-flsun-q5-2020.cfg#L73-L104) and [reconstructed output code](../src/f103/thermal_pwm.c) agree on the PC3 nozzle output and PB1 fan output. The controller cannot measure airflow or fan speed.

Run the locked sensor and watchdog checks first. Each active check needs a live USB connection, released switches and separate cold readings of 12–32 °C for the nozzle and bed. The panel waits up to one minute. Hold the yellow button until it turns green, then release it. **Cancel** ends a pending request. Touch the screen anywhere to stop a running check.

Stay at the printer with the power switch in reach. Switch off if the heatsink fan stops, heat continues after shutdown, a motor moves or the wrong part heats. PLA can drip without extruder movement. Keep clear of the nozzle after the restart. It can still be hot.

## Separate requests

| PC action | Panel | Expected result |
| --- | --- | --- |
| `fancheck` | FAN CHECK / 8 S | The blower aimed at the print runs for about eight seconds. Both heaters stay off. Check that the fan on the metal fins keeps running. |
| `hotend` | NOZZLE 60 THEN 215 C | The nozzle heats to 60 °C, settles, then heats to 215 °C. The controller measures a 30-second hold and a 20-second cooling interval. |

Do not start the nozzle test until the two fans have been identified. The blower test is a separate operator check. The firmware cannot verify which fan moved. Neither request accepts a target, pin, power level, time or G-code payload.

## What the controller checks

- The [bench code](../firmware/f103/bench.c) reads a new DMA window of 16 ADC pairs about every 4 ms. It checks the input switches, panel, clock, USB link and output pins. A missing heartbeat for 500 ms ends the run.
- The [temperature controller](../firmware/f103/temperature.c) receives a mean every 100–125 ms. Three accepted samples must precede the first target. The next accepted pair can produce the first power request. Only an accepted control sample refreshes the watchdog during the active loop.
- The request limit is 128 of 255 at 60 °C and 192 of 255 at 215 °C. The output uses whole 4 ms windows. Both the number of windows and elapsed time limit each pulse. The nominal maximum pulse widths are 48 and 72 ms.
- The nozzle must rise at least 2 °C in the first 10 seconds. A bed rise of 3 °C during the first 20 seconds stops the check. The controller retains its slow-rise, temperature-loss and inactive-channel checks. A window at or above 70 °C during the first approach or 225 °C during the second approach, hold or cooldown ends the test.
- At each target, three successive control readings within 1 °C start a five-second settling interval. Leaving the 5 °C band restarts that interval. The controller must be within 1 °C for three samples again at the end. The low stage must complete within 90 seconds. The complete nozzle test has a five-minute limit.
- The 30-second hold uses the 210–220 °C band. Its statistics include the first and last samples. At shutdown the controller records the temperature, switches off PC3 and keeps sampling. After 20 seconds the reading must be at most 210 °C and at least 5 °C below the shutdown reading.
- A stop clears PC3 and PB1 before the final report. The application fault handler also clears both outputs. A restart does not resume a request.

## Read the report

The [PC client](../reconstruction/bench_client.py) reads a `NOZ` line about once a second. Temperatures use tenths of a degree Celsius. Stages 1 through 5 mean fan, 60 °C approach, 215 °C approach, hold and cooldown. `PWM` is the controller request. `ON` and `FAN` in the final `NOZZLE` line are accumulated output times in milliseconds. Neither value measures electrical power.

`HOLD` and `OFF` are elapsed times. `CUT` is the temperature at switch-off. The [report reader](../reconstruction/hotend_results.py) checks the drop from that reading even when the cutoff falls between two live reports. The PC checks the sample timing, statistics, zero motion groups, output locks, watchdog restart, image identity, open inputs and zero heater requests. A missing live report for two seconds stops the PC heartbeat. The client never retries an output request.

## Offline verification

```powershell
uv run --offline --python 3.15t reconstruction/probe_check.py --dev26
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 26
```

The [ARM controller tests](../reconstruction/hotend_control_test.py) use a synthetic heater and a delayed sensor. The [linked tests](../reconstruction/hotend_board_test.py) use the actual slot programs, simulated GPIO and DMA inputs. They check output selection, shutdown, watchdog refresh and the fault vector. The [PC tests](../reconstruction/hotend_client_test.py) inject malformed reports, missing telemetry and failed restarts. These tests cannot establish the temperature accuracy, heater power or fan wiring on a physical Q5.

The USB client accepts DEV-26 over a confirmed DEV-25. The update test starts with A25 and B24. It writes the new application to B and keeps A25 available.

The first offline update reached the emulator limit of 16 million instructions during the final checksum. The application had written its confirmation word. It still had 1,116 bytes to check. The same run returned `OK K` in fewer than 125,000 more instructions with no further flash writes. The [emulator](../reconstruction/usb_model.py) now permits 18 million instructions for a confirmation. This change leaves other commands, explicit test limits and the real USB timeout unchanged.

| Application | Bytes | CRC32 | SHA-256 |
| --- | ---: | --- | --- |
| A | 79,676 | `E41C0961` | `af3e999b03f98987eb8caeffbefdc0ee1bfbc7d49dd37d83040cb3a8bf79c45a` |
| B | 79,676 | `467B1C21` | `2153bc972760c672f73dbd2ec2acd8e403d6d07643e432a81aa033e5ea0e7932` |

## DEV-26 on the Q5

On 1 January 2027 the operator removed the magnetic probe and its lead. The printer reported 19.4 °C at the nozzle and 19.1 °C at the bed before installation. The RAM pass transferred 79,676 bytes in 178.8 seconds. The last write acknowledgement arrived 403.4 seconds after the start of the update check. The Q5 confirmed B26 with CRC `467B1C21` and retained A25. A clean build from commit `85bf5ba` reproduced both applications and the complete local USB archive. The archive had SHA-256 `109d8b891ef638918e9d449e489dfd392784d20d0a5e20e92439aa38644df0b3`.

The locked DMA check returned 16 pairs with nozzle ADC 3946 and bed ADC 3951. The 72 MHz check completed 160 windows. The longest took 247 µs. No timing warnings occurred. The watchdog restarted B26. The next readings were 19.4 °C at the nozzle and 18.4 °C at the bed. The controller reported both heater targets and power readings at zero, all switches open and no serial errors or dropped bytes.

### Cold fan test

One `BENCH FANCHECK` request drove the blower output for 8.006 seconds. The operator saw the blower start and stop while the fan on the metal fins continued to run. The controller reported no heater activity or motion. All 2,001 sensor windows passed. The controller locked the outputs and restarted.

### Stationary nozzle test

One `BENCH HOTEND` request heated the nozzle with PLA loaded. The bed heater, part blower and all motors stayed off. The first control reading was 18.6 °C at the nozzle. The 203 live reports showed bed temperatures of 17.5–18.4 °C. These readings come from the printer sensors. There was no independent temperature measurement.

| Event | Time from start | Nozzle reading |
| --- | ---: | ---: |
| Highest one-second reading during the 60 °C stage | 41.171 s | 64.3 °C |
| First report of the 215 °C stage | 63.244 s | 60.8 °C |
| First live reading at 215 °C | 150.528 s | 215.0 °C |
| Start of the hold | 153.536 s | 215.2 °C |
| Heater off | 183.621 s | 214.6 °C |
| End of the cooling check | 203.677 s | 201.4 °C |

The **301 control readings** during the 30.085-second hold ranged from **212.8 to 215.2 °C**, with a **mean of 214.05 °C**. The highest reading in the full test was 215.3 °C. The longest control interval was 101 ms. The output was on for a total of 81.567 seconds. The nozzle reading fell 13.2 °C in the first 20.056 seconds after switch-off.

The Q5 reported 50,776 sensor windows, a maximum of 248 µs per window and zero motion groups. All timing checks passed. The PC sent 3,995 heartbeats with a maximum gap of 71.09 ms. The watchdog restarted B26. The first readings after restart were 192.5 °C at the nozzle and 19.4 °C at the bed. All switches were open. The serial port reported no errors or dropped bytes.

The next 60 USB checks over 301.3 seconds showed zero heater targets and power readings. The nozzle reading fell from 187.1 to 47.6 °C. A separate read-only session verified B26 and collected 27 more readings. The nozzle reading did not increase during these 87 checks. The last readings were 31.8 °C at the nozzle and 18.8 °C at the bed. The controller reported no serial errors or dropped bytes. The controller did not drive the extruder or start a print.

See [first print readiness](F103-readiness.md#first-print-on-the-native-controller) for the remaining feed, height and motion checks.

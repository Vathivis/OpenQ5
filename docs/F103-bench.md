# DEV-03 supervised checks

**Development equipment only.** DEV-03 starts with the drives disabled, all step outputs low and all heater commands off. It has no print operation, homing sequence, extrusion, SD write or EEPROM programming path. This build contains three fixed physical tests. Do not treat its idle lock message as a guarantee that output is impossible. Do not use this build for printing.

## Before any output test

Use the [USB1 update procedure](F103-usb.md) and a reviewed pair built from [the native sources](F103-native.md). Only use this procedure on the specific stock Q5 with the confirmed 8552 screen and the checked USB1 installation. Do not use the test with a modified board. Keep the printer in view and the power switch accessible. Keep hands, cables and tools clear. Stop and remove power if heat or movement continues unexpectedly. Keep any update file off the card. Do not change the SD card while the test is in progress.

The first two PC actions only read state or compute a route. The third action deliberately starts the independent watchdog with outputs locked. This resets the board through its SD loader. Use the actual Q5 serial port.

```powershell
uv run --offline --python 3.15t reconstruction/bench_client.py check --port COM7
uv run --offline --python 3.15t reconstruction/bench_client.py preview --port COM7
uv run --offline --python 3.15t reconstruction/bench_client.py timer --port COM7
```

- The [PC client](../reconstruction/bench_client.py) requires a confirmed DEV-03 image, matching identity and CRC, both locks, zero thermal targets and power, and a successful board check. It never repeats a test after an incomplete reply.
- The [controller](../firmware/f103/bench.c) checks the board, pin modes, latches, digital inputs, idle temperatures, endstops, probe, serial errors, root directory and saved settings. It blocks a test if the card is unreadable or a root file has a `.BIN` extension. This check is a precaution. It cannot certify what an uninspected bootloader will do.
- The PC must see the same confirmed image after the timer test and read the independent watchdog flag. The flag is a reset history bit. It cannot prove a particular heater has turned off.
- The route uses the selected grid and the measured machine profile. The controller checks all intermediate positions at 5 mm above the configured probe height. It reports scheduled times and counts. It does not drive a motor or collect a probe reading.

## Limits of the three output checks

Each physical check needs a new USB request and a local decision. The controller first requires three clear touch samples. The operator must hold the indicated button until it turns green, then release it. An early release, a touch elsewhere or a 30-second timeout cancels the request. Touch the screen again to stop. The PC must keep sending short heartbeat signals during the decision and the test. The timer-only check has no physical output and does not use this prompt.

| Check | Maximum request in normal operation | Separate prerequisite |
| --- | --- | --- |
| Lower | 40 pulses on each tower over 400 ms, nominally 0.5 mm down | Check travel clearance in both directions. The three upper switches and the probe must be open. The head must stay up with the drives disabled. |
| Nozzle | One pulse on PC3 with a 400 ms software deadline | Cold start. Inspect the machine and compare the response of both channels. |
| Bed | One pulse on PA0 with a 700 ms software deadline | Cold start. Check both channels independently. The bed may respond slowly. |

These times are software limits. The watchdog is a separate, longer cutoff if execution stops. Do not infer motion direction or displacement from the scheduled count. A single pulse cannot qualify the thermistor curve, controller gains, hot-range operation or runaway protection.

The drives and heaters are mutually exclusive. Spare heaters and both extruder sockets stay disabled. A serial error, loss of the heartbeat, a change on any switch input or another touch ends a check. During a heat pulse both sensors must stay within the cold limits and each acquisition has a deadline. The PC sends a heartbeat every 40 ms. The controller uses 150 ms from receipt and leaves 50 ms for sensing and shutdown in the 200 ms simulation check. The timer is independent of USB. No normal code reloads the watchdog after the start of an output check. Each completed check disables the outputs and waits for a reset. A cancelled request before watchdog start latches a stop.

## Evidence and limits

The board profile assigns PE3, PE0 and PB5 to the three tower step inputs. It uses PE2, PB9 and PB4 for direction, with active-low enable on PE4, PE1 and PB8. The saved polarity settings are checked separately. [FLSUN Q5 configuration](https://github.com/Flsun3d/Flsun_Speeder_Pad/blob/bb4bb2dcf55ee68572bbdf0c14a005d1be01e9a8/firmware/Q5-klipper/printer.cfg#L24-L100)

The direction check preloads the direction pins while the drivers are disabled. The step pulse has a delay of at least 5 µs at the specified clock. This is a source timing check. There is no oscilloscope measurement or verified driver identification. [Allegro A4988 timing](https://www.allegromicro.com/~/media/files/datasheets/a4988-datasheet.pdf#page=6) and [Analog Devices TMC2208 timing](https://www.analog.com/media/en/technical-documentation/data-sheets/tmc2202_tmc2208_tmc2224_datasheet_rev1.13.pdf#page=57)

The independent watchdog uses 3,600 counts with a divider of 16. The specified 30–60 kHz clock gives a nominal timeout range of 0.96–1.92 s. The controller checks the update flags and the register values before the single counter reload. [ST datasheet, table 26](https://www.st.com/resource/en/datasheet/stm32f103ze.pdf#page=63) and [ST watchdog initialization](https://github.com/STMicroelectronics/stm32f1xx-hal-driver/blob/master/Src/stm32f1xx_hal_iwdg.c#L161-L188)

The [ARM tests](../reconstruction/firmware_bench_test.py) check each GPIO transition, watchdog programming, local confirmation, cancelled requests, missing heartbeats and 17 aborts during modeled operation. The original diagnostic guard runs outside each permitted window. The tests stop after the final report. They do not model watchdog oscillator timing, actual resets, electrical faults or thermal response. The [PC tests](../reconstruction/bench_client_test.py) cover six actions, fragmented replies, slow restarts and 16 failure cases with a scripted transport.

## Watchdog on the Q5

The first timer check returned `DONE TIMER 0 LOCKED RESET`. The PC tried to identify the application after seven seconds. That check failed. A fresh query confirmed the same image, locked outputs and a new watchdog flag. The next locked timer check measured the USB1 greeting after 4.319 seconds and the full DEV-03 greeting after 7.233 seconds, relative to the final timer report.

The PC now waits up to 20 seconds for the correct monitor selection, DEV-03 identity, locks and application selection in order. It sends nothing during that interval. It then requests the identity, health, reset flag and temperature reports. A timeout or mismatch ends the test. The PC never repeats the output request.

A third locked timer test passed with the revised PC tool. The Q5 returned to A, sequence 5, CRC `E1AB8AC2`, with the watchdog flag set. The nozzle and bed readings after restart were 21.4 °C and 20.3 °C. These measurements include the loader and application startup time. They do not measure the delay between watchdog expiry and electrical shutdown.

## First supervised checks on this Q5

All three checks ran separately with the owner at the printer. For each check the PC verified the confirmed image, both locks, cold inputs, open switches, saved settings and SD status. After the local hold and release, the device reported completion and locked the outputs. The PC observed a watchdog restart to DEV-03, A, sequence 5 in each case.

### Tower direction

The owner reported at least 3 mm to the upper switches before the test. The Q5 reported 40 steps per tower and returned to the locked application. The owner saw apparent movement and the restart but could not confirm the direction of each carriage. This was an open-loop 0.5 mm request. The count cannot establish physical distance, direction, synchronized motion or travel limits. Leave the machine position unknown. Do not start automatic homing on this evidence.

### Cold heater response

The durations are firmware timer readings. Temperatures are controller estimates in °C. Each range covers 20 additional readings, about one second apart, after restart. There are no samples from the restart interval.

| Request | Time (µs) | Nozzle / bed before | Just after | At restart | Nozzle range | Bed range |
| --- | ---: | --- | --- | --- | --- | --- |
| Nozzle | 368,944 | 21.0 / 20.6 | 21.4 / 20.1 | 21.4 / 20.7 | 21.5–22.6 | 20.1–20.8 |
| Bed | 665,815 | 21.8 / 20.6 | 22.2 / 20.4 | 21.7 / 20.6 | 21.4–22.5 | 20.4–21.0 |

The nozzle response is consistent with the assigned channel. The average of the 20 readings after the nozzle pulse was 22.20 °C for the nozzle and 20.48 °C for the bed. The corresponding averages after the bed pulse were 22.07 °C and 20.69 °C. These intervals include cooling after the first pulse. The bed change is small relative to the spread of the readings. The test did not establish the bed heating response. Neither test verified the temperature at the part, hot operation, control stability or shutdown under a real fault.

The final separate USB check showed 21.8 °C and 20.6 °C, both targets and both power reports zero, all switches open and the output locks set. The UART reported no errors or dropped bytes. No print, extrusion, homing or settings write ran.

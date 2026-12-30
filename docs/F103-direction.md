# DEV-07 supervised tower check

DEV-07 is a development build for one stock FLSUN Q5. It adds one fixed motor check to [DEV-06](F103-timing.md#dev-06-live-reports-and-circles). Both heaters and both extruder sockets stay disabled. This application cannot home the machine or print from the card or USB. It cannot change the EEPROM or write an SD file.

**The idle lock report describes the current outputs.** This version can enable the three tower drivers after a separate PC request and a local hold and release. It does not accept a travel distance, speed, direction, pin mask or heater request. Leave the machine position unknown after every reset.

## Why this test exists

[The first 40-step request](F103-bench.md#tower-direction) did not establish the direction of the three towers. The new request uses the same three low direction levels and checks the settings for 80 steps/mm. The controller requests 160 synchronized pulses over 640 ms, with a nominal distance of 2 mm. There is no upward request or automatic return. Counts and digital pin readings cannot establish actual movement.

## Checks before motion

- The PC must identify a confirmed DEV-07 and match its length, slot and CRC. It checks the live locks, ADC and display, cold readings and a successful `BENCH?` report. The PC rejects tests for a different build.
- The [board checks](../firmware/f103/bench.c) require the 8552 panel, open switches and probe, idle drive and heater pins, the Q5 wiring profile, a valid saved geometry and a readable SD card with no update pending. A stopped board, a trial, an active preview or a running timer cannot start a motion check.
- The separate `BENCH WATCH` check starts the independent watchdog with outputs locked. An application reset is expected. Both the PC and the board require the watchdog reset flag before the direction check. The flag can persist across software restarts. Perform a new locked check on the selected build. DEV-07 clears and checks the old flag before starting the movement watchdog. The firmware uses bits 24 and 29 of RCC_CSR. [ST device header](https://github.com/STMicroelectronics/cmsis-device-f1/blob/master/Include/stm32f103xe.h#L1676-L1690)
- Only `BENCH DESCEND` can display the local authorization screen. The panel must first be clear. A new continuous hold inside the marked rectangle must last until it turns green. Three release samples start the check. A tap, a prior touch, cancellation, a timeout or loss of the PC heartbeat ends the request. The PC sends the request only once.
- The independent watchdog starts before driver enable. The program does not reload it during the move. A normal test ends in a reset with the outputs off. The watchdog is a separate fallback. The [watchdog timing limits and earlier measurements](F103-bench.md) apply.

## During the check

The [ADC input check](../firmware/f103/adc.c) reads one new nozzle and bed pair before every pulse. The full 64-pair filter is still used before the test. A conversion failure, rail reading, temperature outside 12 to 32 °C or difference above 5 °C stops the request. The program also checks the upper switches, probe, direction pins, enable pins, heater locks, PC heartbeat, serial errors, touch input and step deadline. It checks all three step levels high and then low. A fault stops the remaining pulses. The final count records requested edges even when the program cannot confirm the last pin level.

The PC waits for the selected USB1 and application startup messages, the expected firmware, output locks and the watchdog flag. The PC never repeats the request after a timeout. The person at the machine must confirm each direction independently. No homing, extrusion or heat check follows automatically.

## Offline verification

```powershell
uv run --python 3.15t reconstruction/native_suite.py --descent
uv run --python 3.15t reconstruction/controller_package.py --revision 7 --with-previous
```

[The linked ARM test](../reconstruction/descent_test.py) observes every GPIO write. It supplies simulated electrical levels, sensor samples, time, heartbeat and touch input. It checks the 160 pulses on each tower, the separate locked watchdog path, 18 startup refusals, 11 active stop conditions and exclusion during a preview, pause, timer run or stop. These checks do not measure physical pulse widths or the load on any connector.

## Sensor service during USB traffic

The timer model keeps the 125 ms maximum sample interval. The main loop now services the ADC during partial requests and between reply lines. It defers a second periodic scan and the initial SD scan during a timing run. The report keeps the original sample count when another scan finishes during transmission. `TIMING AGE?` gives the longest interval between completed sample pairs, the longest ADC scan time in microseconds and the number of pairs acquired during USB work. The first two values use the same internal clock as the timer test.

The [serial regression](../reconstruction/descent_test.py) reproduces a stale reading in DEV-06 by sending parts of a request across the sampling deadline. It checks continued sampling in DEV-07 during that request and between three reply lines. A failed temperature input still stops the timer.

## Reviewed USB1 pair

The [package test](../reconstruction/controller_package.py) reproduced both 53,968-byte images twice. It checked the modeled transition from DEV-06 B to DEV-07 A, rejection of both new bench requests during trial, confirmation with a lost reply, return to DEV-06 and fallback after a failed LCD or ADC test.

| Slot | CRC32 | SHA-256 |
| --- | --- | --- |
| A | `BDD48B7C` | `9dd39d68473d7acc0312218a19c2a00c285e798feb97fb1d96109627e8d20f8e` |
| B | `C6974286` | `72a1824df3346ebd503ca8ffb613743622374bb9bdda6ee749898b32c112e75c` |

The local file `build/openq5-f103/dev07/OpenQ5-F103-DEV-07.zip` contains 80,061 bytes. Its SHA-256 is `ef372a50f7f6bbe3a51bfbb5b262129ce65e58c83533aa9ab43e455f4db643a6`. The [USB1 client](F103-usb.md) and [bench client](../reconstruction/bench_client.py) use `--release dev-07`. The update client sends no direction command. The PC tests covered both bench versions and 32 failure cases.

## DEV-07 hardware result

The [USB1 update](F103-usb.md#native-application-update) selected A, sequence 9. The Q5 identified DEV-07, confirmed the locks and reported a working ADC and panel. [Eleven timing tests](F103-timing.md#dev-07-board-result) completed with no sensor stop.

The four inputs were open. The settings and SD checks passed. A prior watchdog flag was present. A separate `BENCH WATCH` request ended with `DONE TIMER 0 LOCKED RESET`. The PC received the selected boot and application messages, the lock report and `IWDG FLAG SET` after the restart. The nozzle and bed readings were 21.8 °C and 20.7 °C at the final check. Both targets and power reports were zero. There were no serial errors or dropped bytes. This check did not enable a driver or heater.

### Supervised direction request

With the owner's clearance check and local hold and release, the controller reported 21.8 °C at the nozzle and 21.2 °C at the bed. It then sent `START` and **`ABORT STEPS 0 LOCKED RESET`**. The owner observed no motion or sound. The watchdog restarted the same confirmed application. A subsequent check found all four inputs open, zero heater targets and power, no serial errors, and 21.4 °C and 20.7 °C. There was no retry. Tower direction remains unknown.

DEV-07 does not report which check failed before the first pulse. A separate set of twelve `ADC?` checks found calibrated single conversions from 3,903 to 3,976 on both channels. In every 64-pair block at least one channel reached 3,976. The table maps that count to 11.3 °C. This is below the 12 °C cutoff in `q5_cold_pair`. The filtered nozzle values were 3,934 to 3,937 and the bed values were 3,939 to 3,944. This establishes that the single-pair check can reject the cold inputs. It does not identify which guard fired on the earlier attempt. The readings were taken after the reset with the motor outputs off.

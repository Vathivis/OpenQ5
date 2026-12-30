# OpenQ5 F103 native application

[DEV-04](F103-controller.md) adds an on-board simulation of a job or survey. It has no heater or motor test commands. The following DEV-03 build instructions reproduce the earlier application.

**DEV-03 is a development build for an idle Q5 with the USB1 monitor.** It starts with heat and motion locked. It has [three supervised output checks](F103-bench.md) and a separate locked watchdog test. It has no printing, homing, extrusion, probe movement or settings write. The planned first release is 2.6.

The application links C source into each of the two [USB1 slots](F103-usb.md). It starts at its own vector table. It needs no copy of stock flash, assembly fragments from the vendor, PC service replies or address map from the emulator. The SD loader and the installed USB1 monitor stay in place. The code at [src/f103](../src/f103) still serves as the comparison build for the [962 tracked functions](F103.csv). The native application uses only the components that have a board interface. The full emulator executable has a different memory map and must stay off the printer.

## What runs on the controller

| Component | Implementation and limit |
| --- | --- |
| Startup | [Main](../firmware/f103/main.c) uses the tested board startup, [8 MHz HSI](F103-clocks.md), checked output latches and a polled clock. Handler vectors stop the board on a fault. |
| Temperature | [ADC1 driver](../firmware/f103/adc.c) starts calibration and checks for completion. It filters 64 samples per channel and uses the type 1 thermistor table. A rail sample invalidates that reading. A timeout invalidates both readings. |
| Display and touch | [Home](../firmware/f103/display.c) shows nozzle and bed estimates. Tap either for history. The 8552 starts with the axis swap observed on this printer. Hold the screen or use System → Align for a five-point check. The result lasts until reset. |
| SD | [Card adapter](../firmware/f103/storage.c) reads FAT32 with 512-byte sectors through the [reconstructed file reader](../src/f103/sd_file.c) and [directory reader](../src/f103/sd_list.c). It lists up to 32 ASCII G-code names in the root. It does not open a job. Each scan has a 128-sector budget after the initial volume checks. |
| Serial | [Commands](../firmware/f103/commands.c) report state. The [USART3 interrupt](../firmware/f103/serial.c) queues up to 255 bytes during display, ADC and storage work. It rejects a damaged line and discards an overflow through the next line ending. `M112`, `M81` and System → Stop latch a stop. A reset is required to exit that state. `M114` reports position unknown. |
| Updates | The USB1 monitor owns erases and image transfers. Only a valid trial can change its own confirmation marker. The PC checks the identity, lock report and `CHECK?`. The application repeats its output, panel ID and ADC checks before accepting confirmation. |

## Read a survey profile

A confirmed application scans the card once after three seconds of uptime. An unconfirmed trial skips that scan. Select SD Files → Rescan or send `M21` to read a changed card. Open Profile or send `M503` to see the active values. Use `GRID?` to preview all points. The printer stays still.

Place a plain ASCII file named `Q5.CFG` in the root directory. For example, the following file requests a 13 by 13 survey with the second outer ring at 89 mm.

```ini
grid=13
rim=89
```

- The [native parser](../firmware/f103/profile.c) accepts a required `grid` from 5 through 13 and an optional `rim=89`. The file limit is 128 bytes. Use LF or CRLF and no extra spaces, blank lines, comments or duplicate keys.
- A readable FAT32 card with no profile selects grid 10 and no extra ring. A failed scan or an invalid profile clears the previous selection and reports `UNAVAILABLE` with grid 0.
- The [earlier CFG patch](COMMUNITY.md) limits the grid to 10 and the file to 64 bytes. Its flash layout and survey storage are separate.

## Check the board

Use the [USB1 serial settings](F103-usb.md#pc-commands). A closed port can reopen with a reset. Wait for the application greeting. Send one command at a time.

| Query | Meaning |
| --- | --- |
| `Q5?` | Monitor or application, slot, sequence, byte count, CRC and trial state |
| `M115`, `STATUS`, `CHECK?` | Application ID, output locks and the current trial checks |
| `M105` | Temperature estimates. Both targets and both power values remain zero. |
| `M119` | Raw switch and probe pin states plus the configured polarity |
| `REPORT?` | Board, touch mapping, switch states, temperatures, recent card status and profile |
| `ADC?` | Compare the two sensor inputs before and after ADC calibration at 239.5 cycles and again at 55.5 cycles. Show the internal reference count. Restore long sampling. |
| `M503`, `GRID?` | Show the profile and preview the survey order with signed X and Y coordinates in units of 1/80 mm |
| `SWITCHES?` | Show the state and transition counts since startup. A change requires two matching background samples. The counts are for observation only. |
| `UART?` | Received bytes, hardware errors and bytes dropped by the queue |
| `SETTINGS?` | Read and validate version 16 settings. Show named fields without applying them. |
| `BENCH?`, `PATH?` | Check idle conditions or simulate the full survey route from the saved geometry. These queries leave the outputs locked. |
| `RESET?` | Report the independent watchdog reset flag. The SD loader can affect reset history. |
| `M20` | Refresh the card and list short names without accessing the job contents. |

The nozzle uses PC1 and the bed uses PC0. The official Q5 configuration specifies EPCOS 100 kΩ thermistors. [FLSUN Q5 configuration](https://github.com/Flsun3d/Flsun_Speeder_Pad/blob/bb4bb2dcf55ee68572bbdf0c14a005d1be01e9a8/firmware/Q5-klipper/printer.cfg#L24-L100)

The internal reference is ADC1 channel 17. It has a typical value of 1.20 V and a part-dependent tolerance. Use this reading to check for a large reference error. It cannot determine room temperature or provide a correction to either thermistor. [ST ADC channel definitions](https://github.com/STMicroelectronics/stm32f1xx-hal-driver/blob/master/Inc/stm32f1xx_hal_adc.h#L280-L282) and [STM32F103xE datasheet, table 13](https://www.st.com/resource/en/datasheet/stm32f103ze.pdf#page=46)

A successful register check cannot measure connector voltage, establish switch direction, prove thermal accuracy or show that a load is disconnected.

## Build and test offline

To run the native ARM components, synthetic jobs and the DEV-03 peripheral tests together, run the following command. Omit `--board` to skip the DEV-03 build and peripheral tests. Neither option opens a serial port.

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/native_suite.py --board
```

Use the [diagnostic toolchain](F103-diagnostic.md#build-and-test-offline). From the repository root with the packages cached, run the following command.

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/firmware_package.py
```

The [builder](../reconstruction/firmware_f103.py) checks the resident monitor hash, vectors, SRAM, sections and the linked write-protection stub. The [packager](../reconstruction/firmware_package.py) rebuilds the two slots, checks the reviewed digests and runs the [ARM tests](../reconstruction/firmware_test.py). The tests supply register inputs and observe GPIO, flash, serial, screen and SDIO accesses. The modeled USB cable runs the PC client through updates in both directions. It tests a lost request, a lost reply and failed trials with a missing display or failed ADC calibration.

The local ZIP contains only `A.slot` and `B.slot`. It cannot install USB1 on a stock board. The command above does not access a serial port or create an SD installer.

Add `--with-previous` to test an upgrade from the local reviewed DEV-01 A and DEV-02 B pair and a return to it. The default tests build the earlier USB1 applications from source.

| DEV-03 output | Bytes | CRC32 | SHA-256 |
| --- | ---: | --- | --- |
| A | 30,300 | `E1AB8AC2` | `ede640c3010eabf84d257e02e913bc56d56c2e6a8a79337ca1b399fe40d76e0f` |
| B | 30,300 | `19D23791` | `0dda34858392ba39f3598604670a921c14af92cd1746698b0355a05290bb083f` |
| `OpenQ5-F103-DEV-03.zip` | 44,676 | — | `67fcbf9df5d88c9646e2aa544b41d980e60d4cc41f1e34a548f40e66c5f41975` |

Both DEV-03 links use 9,324 bytes of zero-initialized RAM. The simulated SD test observed 1,328 bytes of stack use. This is a sample from one code path. See the [supervised checks](F103-bench.md) for the limits of the hardware tests. The [earlier DEV-02 source](https://github.com/Vathivis/OpenQ5/tree/b34bdee) produced the following pair.

| DEV-02 output | Bytes | CRC32 | SHA-256 |
| --- | ---: | --- | --- |
| A | 23,312 | `7BC1F81D` | `934ae3aae938d4077bbfc751f424b0fd86e5f3ba344df5a0b3738ca070cc901a` |
| B | 23,312 | `1193B824` | `bbc277013a9706b3419c9377229fd5dda856ebf1faf5dc6551d52ee758157276` |
| `OpenQ5-F103-DEV-02.zip` | 34,426 | — | `3da50c632e2ecce4ac29ada4ed14105691f97a60f49d73378865937247bb8f2b` |

Both DEV-02 links use 9,316 bytes of zero-initialized RAM. The simulated SD test observed 1,336 bytes of stack use. The application reserves 8,192 bytes for the stack. The [earlier DEV-01 source](https://github.com/Vathivis/OpenQ5/tree/72d221b) produced the following pair.

| DEV-01 output | Bytes | CRC32 | SHA-256 |
| --- | ---: | --- | --- |
| A | 19,228 | `88FED147` | `e88afa71874df51b154c7fef116f97a61fc62d93a22b4c8517d29894a54e236a` |
| B | 19,228 | `6B50B3F5` | `eed4ff5cd125b6f52ac2b3cc84c48ef12b35f425df294bc5e0e26520646a2a9b` |
| `OpenQ5-F103-DEV-01.zip` | 28,454 | — | `36a2dc2c2a989b885af987e2d86c7dc3936f7585604255514ca6e04c6ecdc9f4` |

Both DEV-01 links use 6,684 bytes of zero-initialized RAM. The linker reserves 8,192 bytes at the top of application RAM for the stack. The simulated SD test observed 1,320 bytes of stack use. This sample is not a worst-case bound.

## First hardware result

On 30 December 2026 a Q5 Robin Nano V1.2 with DIAG-02 Tools in B reported sequence 2 and CRC `2AE01C44`. A full RAM pass returned `CHECKED 88FED147`. The first A transfer reached 19,228 acknowledged bytes but the PC did not receive a complete final reply. It did not issue a trial or confirmation. A new USB session verified B as the running default.

The [updated PC client](../reconstruction/usb_client.py) retains partial lines across serial reads. The repeat passed the RAM and slot checks. A read returned just the first byte of the final response. The next read completed `STAGED 88FED147`. The PC started A, checked the ID, both locks, panel and ADC, then received `OK K`. The selector and restarted application both reported A, sequence 3, 19,228 bytes, CRC `88FED147`, `OK`. The repeat took 250 seconds including checks and restart. A separate USB session confirmed the same result. This was a software restart. A power-cycle check is still open.

The owner measured room air at **20.1 °C**. No heater was requested. Four `ADC?` comparisons used the same two inputs on the same board. The counts in the table are the range of four filtered readings per setting.

| Measurement | Tool PC1 | Bed PC0 |
| --- | ---: | ---: |
| Before calibration, 239.5 cycles | 3875–3879 | 3880–3882 |
| After calibration, 239.5 cycles | 3943–3944 | 3945–3948 |
| After calibration, 55.5 cycles | 3942–3945 | 3945–3948 |
| Four subsequent `M105` readings | 20.4–20.8 °C | 19.4–20.6 °C |

The previous large error at room temperature followed the calibration state. Shorter sampling made little difference in this test. No manual temperature offset was applied. The internal reference returned 1488–1499 counts. The temperature reports showed both targets and both power values at zero. This check leaves sensor identity under heat, hot-range accuracy and heater shutdown unverified.

The owner verified that the screen was upright. Endstops and Home both responded at the expected touch positions. The Q5 reported a 512 KiB flash size, display 8552, three open tower inputs and an open probe. The MCU debug ID register returned zero, so it did not identify the part. The SD scan found five root files, including four G-code files, and no `Q5.CFG`. The profile was 10 with no extra ring. The scan read directory entries only. Some short queries needed a retry during peripheral work. DEV-02 adds an interrupt receiver for this case.

## DEV-02 hardware result

On 30 December 2026 the same Q5 accepted the complete B payload in RAM and returned `CHECKED 1193B824`. It verified the inactive slot, returned `STAGED 1193B824` and started a trial. The trial reported DEV-02, locked outputs and a ready panel and ADC. The PC completed a split `OK K` reply. Both the selector and the restarted application reported B, sequence 4, 23,312 bytes, CRC `1193B824`, `OK`. The update and restart took 293 seconds. A new USB connection confirmed B. A still holds DEV-01. No power interruption or physical rollback was tested.

The board returned a version 16 settings record with a valid checksum. The [reader](../firmware/f103/eeprom.c) uses open-drain PB6 and PB7, a repeated start and a final NACK. The start of a read selects the address without sending data to store. The additional polarity and driver fields must agree on two reads because they are outside the checksum. [ST serial EEPROM read protocol, sections 5.2.1 and 5.2.3](https://www.st.com/resource/en/datasheet/m24c16-f.pdf#page=12)

| Saved setting | Result on this Q5 |
| --- | --- |
| Steps/mm, X Y Z E | 80, 80, 80, 367 |
| Z length, rod, delta radius, printable radius | 218.529, 214.100, 106.900, 105.000 mm |
| Angles, X Y Z | 210°, 330°, 90° |
| Tower radius and rod adjustments | All zero |
| Upper switch offsets, X Y Z | 26, 18, 0 steps |
| Home direction and speed | Positive on all towers, 30 mm/s |
| Probe offsets, X Y Z | 0, 0, 18.500 mm |
| Drive, sensor types, probe | Drive 3, both sensors type 1, active low probe |
| Direction inversion, X Y Z E | 0, 0, 0, 1 |
| Enable level | Low on all four drives |

These are observations on one printer. They are not verified physical distances or defaults for another machine. The card had no `Q5.CFG`. The controller returned all 100 preview nodes for the default profile.

In one serial session the PC received all 25 pairs of `M105` and `M119` replies in one second. The receive counter advanced by exactly 256 bytes including the last `UART?`. It reported zero errors and zero drops. All four inputs stayed open. With the room at 20.1 °C the nozzle averaged 20.81 °C (20.6–21.1 °C) and the bed averaged 20.07 °C (19.4–20.4 °C). Both power values and targets stayed at zero. This short run checks serial handling and cold readings only.

A separate idle test sent `M112`. The board reported `STOPPED`, kept both output locks and returned `NOT READY` to `CHECK?`. Both targets and both power reports stayed at zero. The stop stayed latched through further status queries. A monitor restart restored the confirmed DEV-02 application and both locks. This verifies the idle stop. Shutdown under load still needs a separate check.

The owner operated the three upper switches with the drives locked. The display showed front left X, front right Y and rear Z. The subsequent USB query showed two hits and two releases on X, two of each on Y and one of each on Z. All three inputs were low and open. The probe stayed high and had no transitions. This check identifies the inputs. It does not measure bounce, travel direction, switch position or stopping distance.

## DEV-03 hardware result

On 30 December 2026 the USB1 monitor accepted 30,300 bytes for A. The RAM check and the flash readback matched CRC `E1AB8AC2`. DEV-03 passed the trial, with the panel and ADC ready and both locks set. After confirmation the monitor and application agreed on A, sequence 5. The update and restart took 393 seconds. A new connection confirmed the same image. B retained DEV-02. There was no interrupted update or forced rollback.

With the printer idle the cold readings were 21.1 °C at the nozzle and 20.3 °C at the bed. The three upper switches and the probe were open. The board checked the pin configuration, the saved profile and the SD card. The UART reported no errors or dropped bytes. The default 10 by 10 `PATH?` calculation returned 100 nodes, 4,182 segments, 149,898 scheduled ticks and 65,931 ms of planned travel. This was a computation on the Q5. No carriage moved and no bed contact was measured.

The [watchdog check](F103-bench.md#watchdog-on-the-q5) restarted the application through the installed loader. The reset flag changed from clear to set. The [three supervised checks](F103-bench.md#first-supervised-checks-on-this-q5) each ended with a lock and restart. Direction, travel distance, bed heat response and hot temperature accuracy still need independent evidence.

## Survey code under test

The [native survey module](../firmware/f103/survey.c) supplies the preview in DEV-02. It computes a circular pattern, keeps two maps in RAM and activates a new map only after the last valid measurement. An interruption discards the draft. The [ARM test](../reconstruction/native_survey_test.py) covers all 18 combinations of grid size and ring position. It checks all 1,578 points, 10,368 interpolation queries, out-of-range samples and an abort after 168 of 169 points. No physical probe movement was involved.

## Delta geometry under test

The [native transform](../firmware/f103/delta.c) is used by the DEV-03 route preview. It uses the decoded settings to locate each tower, round the horizontal coordinates, truncate the adjusted rod lengths and compute the three carriage heights. The angles use fixed-point arithmetic during setup. Subsequent points use integer square roots. The reference is [the reconstructed transform](../src/f103/kinematics.c). The native code checks the printable disk, Z travel, the floor and each upper carriage limit. It rejects all three results together if a target is invalid.

The native version supports the 80-step Q5 profile and relative switch trims with one zero reference, as stored by [G132](../src/f103/dispatch_g.c). Invalid settings disable the transform. The conversion of saved floats to thousandths can change a result close to a rounding boundary. The tests cover this printer's profile and synthetic adjustments. They do not prove equivalence for all saved floats.

Run the following command for the standalone [ARM test](../reconstruction/native_delta_test.py). Add `--compare` after building `build/reconstruction/compare.elf` to call the reconstructed ARM code as well.

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/native_delta_test.py
```

The independent model checked 1,002 square roots and 5,687 targets including 1,262 rejected points. It tested 128 adjusted profiles and 16 invalid profiles. For the saved Q5 profile the two ARM programs gave identical carriage heights at the center, the top and all 1,578 survey positions at the configured probe height. Both programs ran without any original flash contents. No motor output was involved.

### Travel paths

The [path planner](../firmware/f103/path.c) checks the start, the end and every intermediate sample before it releases the first segment. It divides a line into chords of at most 0.5 mm before rounding. An optional completed survey changes the Z target at each sample. Both the uncorrected endpoints and the corrected samples must fit. A line starts and ends at rest. Each interval uses the speed limits from the requested feed, acceleration and braking distance. The scheduler spaces events by at least 200 microseconds and distributes the remaining time across the steps.

One test moves from (−60, 40, 205) to (60, 40, 205) mm in the numerical model of this Q5. Both endpoints fit. The rear tower would pass its upper limit near the middle. The planner rejects the line and leaves no pending steps.

The [ARM path test](../reconstruction/native_path_test.py) covered 225 lines, 13,343 segments and 17,494 scheduling events. It checked the full 13 by 13 route with an 89 mm ring, level correction, invalid requests, time totals, axis directions and final positions. These are scheduled events in RAM. The tests do not measure electrical timing or motor movement. The planner has no junction blending or extruder output. DEV-03 runs this planner for a numerical survey preview.

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/native_path_test.py
```

The [native command and homing tests](F103-native-input.md) cover modal travel, independent switch stops, the second approach and the release of all three towers. These tests are separate from the DEV-03 board software.

The [native temperature controller](F103-native-temperature.md) decodes both controller profiles and checks paired sensor readings, warmup and shutdown in an ARM simulation. It has no output driver in DEV-03.

The [G33 integration test](F103-native-executor.md#check-a-g33-survey-and-the-first-corrected-move) now follows 169 simulated probe contacts through a corrected move and a second homing sequence. Physical probing is still disabled.

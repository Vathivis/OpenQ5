# OpenQ5 F103 native application

**DEV-01 is a development build for an idle Q5 with the USB1 monitor.** It has no print command, motor drive, heater control, homing, extrusion, probe movement or settings write. A test of this build cannot qualify those functions. The planned first release is 2.6.

The application links C source into each of the two [USB1 slots](F103-usb.md). It starts at its own vector table. It needs no copy of stock flash, assembly fragments from the vendor, PC service replies or address map from the emulator. The SD loader and the installed USB1 monitor stay in place. The code at [src/f103](../src/f103) still serves as the comparison build for the [962 tracked functions](F103.csv). The native application uses only the components that have a board interface. The full emulator executable has a different memory map and must stay off the printer.

## What runs on the controller

| Component | Implementation and limit |
| --- | --- |
| Startup | [Main](../firmware/f103/main.c) uses the tested board startup, 8 MHz HSI, checked output latches and a polled clock. Handler vectors stop the board on a fault. |
| Temperature | [ADC1 driver](../firmware/f103/adc.c) starts calibration and checks for completion. It filters 64 samples per channel and uses the type 1 thermistor table. A rail sample invalidates that reading. A timeout invalidates both readings. |
| Display and touch | [Home](../firmware/f103/display.c) shows nozzle and bed estimates. Tap either for history. The 8552 starts with the axis swap observed on this printer. Hold the screen or use System → Align for a five-point check. The result lasts until reset. |
| SD | [Card adapter](../firmware/f103/storage.c) reads FAT32 with 512-byte sectors through the [reconstructed file reader](../src/f103/sd_file.c) and [directory reader](../src/f103/sd_list.c). It lists up to 32 ASCII G-code names in the root. It does not open a job. Each scan has a 128-sector budget after the initial volume checks. |
| Serial | [Commands](../firmware/f103/commands.c) report state. `M112`, `M81` and System → Stop latch a stop. A reset is required to exit that state. `M114` reports position unknown. |
| Updates | The USB1 monitor owns erases and image transfers. Only a valid trial can change its own confirmation marker. The PC checks the identity, lock report and `CHECK?`. The application repeats its output, panel ID and ADC checks before accepting confirmation. |

## Read a survey profile

A confirmed application scans the card once after three seconds of uptime. An unconfirmed trial skips that scan. Select SD Files → Rescan or send `M21` to read a changed card. Open Profile or send `M503` to see the active values. DEV-01 does not start a survey.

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
| `M20` | Refresh the card and list short names without accessing the job contents. |

The nozzle uses PC1 and the bed uses PC0. The official Q5 configuration specifies EPCOS 100 kΩ thermistors. [FLSUN Q5 configuration](https://github.com/Flsun3d/Flsun_Speeder_Pad/blob/bb4bb2dcf55ee68572bbdf0c14a005d1be01e9a8/firmware/Q5-klipper/printer.cfg#L24-L100)

The internal reference is ADC1 channel 17. It has a typical value of 1.20 V and a part-dependent tolerance. Use this reading to check for a large reference error. It cannot determine room temperature or provide a correction to either thermistor. [ST ADC channel definitions](https://github.com/STMicroelectronics/stm32f1xx-hal-driver/blob/master/Inc/stm32f1xx_hal_adc.h#L280-L282) and [STM32F103xE datasheet, table 13](https://www.st.com/resource/en/datasheet/stm32f103ze.pdf#page=46)

A successful register check cannot measure connector voltage, establish switch direction, prove thermal accuracy or show that a load is disconnected.

## Build and test offline

Use the [diagnostic toolchain](F103-diagnostic.md#build-and-test-offline). From the repository root with the packages cached, run the following command.

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/firmware_package.py
```

The [builder](../reconstruction/firmware_f103.py) checks the resident monitor hash, vectors, SRAM, sections and the linked write-protection stub. The [packager](../reconstruction/firmware_package.py) rebuilds the two slots, checks the reviewed digests and runs the [ARM tests](../reconstruction/firmware_test.py). The tests supply register inputs and observe GPIO, flash, serial, screen and SDIO accesses. The modeled USB cable runs the PC client through updates in both directions. It tests a lost request, a lost reply and failed trials with a missing display or failed ADC calibration.

The local ZIP contains only `A.slot` and `B.slot`. It cannot install USB1 on a stock board. The command above does not access a serial port or create an SD installer.

| DEV-01 output | Bytes | CRC32 | SHA-256 |
| --- | ---: | --- | --- |
| A | 19,228 | `88FED147` | `e88afa71874df51b154c7fef116f97a61fc62d93a22b4c8517d29894a54e236a` |
| B | 19,228 | `6B50B3F5` | `eed4ff5cd125b6f52ac2b3cc84c48ef12b35f425df294bc5e0e26520646a2a9b` |
| `OpenQ5-F103-DEV-01.zip` | 28,454 | — | `36a2dc2c2a989b885af987e2d86c7dc3936f7585604255514ca6e04c6ecdc9f4` |

Both links use 6,684 bytes of zero-initialized RAM. The linker reserves 8,192 bytes at the top of application RAM for the stack. The simulated SD test observed 1,320 bytes of stack use. This sample is not a worst-case bound.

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

The owner verified that the screen was upright. Endstops and Home both responded at the expected touch positions. The Q5 reported a 512 KiB flash size, display 8552, three open tower inputs and an open probe. The MCU debug ID register returned zero, so it did not identify the part. The SD scan found five root files, including four G-code files, and no `Q5.CFG`. The profile was 10 with no extra ring. The scan read directory entries only. Some short queries needed a retry during peripheral work. The next application needs reliable serial service during these operations.

## Survey code under test

The [native survey module](../firmware/f103/survey.c) is separate from the installed DEV-01 image. It computes a circular pattern, keeps two maps in RAM and activates a new map only after the last valid measurement. An interruption discards the draft. The [ARM test](../reconstruction/native_survey_test.py) covers all 18 combinations of grid size and ring position. It checks all 1,578 points, 10,368 interpolation queries, out-of-range samples and an abort after 168 of 169 points. No physical probe movement was involved.

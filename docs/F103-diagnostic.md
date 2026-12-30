# OpenQ5 F103 DIAG-02 Tools

**DIAG-02 Tools booted on the Q5. Temperature accuracy is unresolved.** The owner reported that the DIAG-01 display was upside down. DIAG-02 Tools corrects the orientation and adds read-only diagnostics. The first release name, 2.6, remains reserved.

This is a small program for the Robin Nano V1.2 with an STM32F103VE. It contains our own startup code, application and font. It cannot print, move, heat, home, calibrate the printer, upload a file or save settings. It does not link the printer application. The [stock reconstruction count](F103-readiness.md) is unchanged.

The [SD compatibility and recovery review](F103-recovery.md) uses the frozen raw archive as input to a separate packaging check. It covers the actual V1.2 update history, SD format, rollback options and limits of USB recovery. Never use the raw archive or a renamed raw binary for an update.

## First hardware observations

The owner installed the 46,012-byte DIAG-02 Tools build on 30 December 2026. The owner confirmed an upright menu, advancing uptime and working touch buttons. The photo of the TEMP page at 00:03:20 shows 28.0 °C for the tool (ADC 3886) and 27.8 °C for the bed (ADC 3888). The owner reported room air at 18.7 °C and no recent bed heating.

USB at 115200 baud returned `FIRMWARE_NAME:OpenQ5 F103 DIAG-02 TOOLS UNVERIFIED`. The first full report at 00:05:40 showed 27.9 °C and 27.7 °C. Some requests timed out or returned an error. A retry with complete lines returned nine pairs from 00:07:01 through 00:07:14. The following table separates those readings from the device history.

| Channel | ADC in nine readings | Mean | Difference from room air | Device range since startup |
| --- | --- | --- | --- | --- |
| Tool | 3884–3886 | 28.1 °C | +9.4 °C | 27.6–28.6 °C |
| Bed | 3886–3890 | 27.7 °C | +9.0 °C | 27.1–28.1 °C |

There was no sustained rise in the recorded samples. Room air is not a measurement of either sensor. The readings do not establish bed temperature or heater power. Replaying the four ADC counts from the photo and first USB report in the linked ARM program reproduced the displayed values. The type 1 table gives 18.8 °C at 3952 counts. A shared measurement error is possible. The [diagnostic ADC sequence](../diagnostic/f103/sensors.c) resets ADC1 for each batch and omits the calibration in [the reconstructed startup](../src/f103/thermal_adc.c#L113-L118). [ST describes ADC self-calibration](https://www.st.com/resource/en/application_note/an2834-how-to-get-the-best-adc-accuracy-in-stm32-microcontrollers-stmicroelectronics.pdf#page=20). Test calibrated and uncalibrated counts against a separate temperature measurement before considering any correction.

The USB report identified LCD `8552`, 320 × 240 and 512 KiB flash. The MCU and revision fields were zero and do not identify the part. Touch alignment passed in RAM with swapped axes, X reversed and Y forward. The tower inputs were low and the probe input high. All four showed open. Switch transitions and the application SD reader remain untested. The firmware reported heater and motor locks and disabled writes. Their electrical effect was not measured.

## Using the menu

The header shows uptime in hours, minutes and seconds. The counter restarts on reset. It uses the nominal 1 MHz SysTick source without interrupts. It counts elapsed time across counter wrap if the main loop polls at least once every 16.77 seconds. It cannot record a past freeze after power loss.

Tap and release a button. Use **MENU** to go back. A stable press and release each need two samples, normally about 100 ms. If the screen does not respond at the expected location, **hold one point for two seconds**. Lift your finger before touching the first target.

| Page | Check |
| --- | --- |
| TEMP | The two traces show the last 32 scheduled samples, normally 8 seconds. Each trace uses its own scale. A red mark indicates a failed sample. Minimum, maximum and span use valid scheduled readings since startup. |
| ENDSTOPS | Read the logic level and the expected active state for X, Y, Z and the probe. No motor moves. A floating or disconnected input can give a misleading state. |
| TOUCH | Compare raw coordinates with pixels. Select **ALIGN TOUCH**. Tap the four corner crosses in order, then the center. Lift after each tap. The test checks both axis directions and detects swapped axes. A failed fit or a 30-second pause keeps the previous map. A reset discards the map. |
| SD CARD | Select **READ CARD** to scan the FAT32 root. Opening the page does not access the card. The program reports the root file count and whether `Q5.CFG` exists. It reads at most 512 bytes from that file, or from `Q5TEST.TXT` when the configuration file is absent. It displays the byte and line-feed counts. It never interprets the text. |
| HARDWARE | Read the MCU device and revision IDs, flash size in KiB, LCD ID and nominal clock with the RCC configuration register. These are register readings. Clock frequency is not measured. |
| DISPLAY | Check the corner labels, eight color bars and four gradients by eye. The report can confirm only that the firmware drew the pattern. |

The [Q5 pin assignments](https://github.com/Flsun3d/Flsun_Speeder_Pad/blob/bb4bb2dcf55ee68572bbdf0c14a005d1be01e9a8/firmware/Q5-klipper/printer.cfg#L26-L61) specify PA15, PA12 and PC4 for the three tower switches and inverted PA11 for the probe. The diagnostic uses input mode and the board bias. It does not change the four latches. Hardware identification uses the [ST device header](https://github.com/STMicroelectronics/cmsis-device-f1/blob/master/Include/stm32f103xe.h#L757-L772) for the read-only register addresses. The initial [touch map](../diagnostic/f103/touch.c) uses the [Q5 landscape endpoints](../src/f103/application.c). The test requires at least 1,400 raw counts on each axis and an error of at most 16 pixels per axis at all five targets.

See `pages/` in the local build folder for simulated captures. These results do not confirm the physical wiring or panel orientation.

## Build and test offline

These commands use Windows x64 and free-threaded Python 3.15. Run them at the repository root with the dependencies in the local uv cache. The [Windows helper](../reconstruction/windows_unicorn.py) prepares the Unicorn wheel in `build/python-3.15t/wheels`. Keep that folder in the search path for both commands. The diagnostic requires no original firmware archive.

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/diagnostic_package.py
```

The [package script](../reconstruction/diagnostic_package.py) builds twice, compares the results and runs the [Cortex-M3 tests](../reconstruction/diagnostic_test.py). It then verifies the archive contents, checksums and load addresses. It takes no device or firmware path. The Python script header lists the dependency versions. The local run used free-threaded Python 3.15.3 and Zig 0.14.1.

The output directory is `build/diagnostic-f103/diag-02-tools/`. This keeps both earlier builds intact. The file `OpenQ5-F103-DIAG-02-TOOLS-UNVERIFIED-OFFLINE.zip` contains the following files. The adjacent `.zip.sha256` file identifies the complete archive.

| File | Purpose |
| --- | --- |
| `OFFLINE-ONLY.txt` | Limits and open hardware checks |
| `OpenQ5-F103-DIAG-02-TOOLS-UNVERIFIED.bin` | Plain application bytes for the emulator |
| `.elf` and `.map` with the same name | Linked program, sections, symbols and memory locations |
| `.json` with the same name | File hashes, source hashes and memory layout |
| `OpenQ5-F103-DIAG-02-TOOLS-UNVERIFIED-screen.png` | Pixels written by the ARM program to the simulated display |
| `OFFLINE-TESTS.json` | Test counts and the SHA-256 of the tested application |
| `SHA256SUMS` | SHA-256 of each of the seven other files |

The reviewed application is 46,012 bytes. Its SHA-256 is `de526bf56d9517c10f5095c8e71b9d89091f0417fe99087f17f36b25c9373637`. A separate build from 24 staged source and test files plus the pinned packaging tool matched both ZIPs, the map, the executable, the serial transcripts and all eight page captures. Neither build required a vendor image. A later source change requires a new review.

## Replay the packaged program

The [session test](../reconstruction/diagnostic_session.py) loads the binary from the local ZIP and checks it against the ELF. The reviewed archive is 33,820 bytes. Its SHA-256 is `a1e2add1cf800ad2e263404df28b38b9dd16f3e4a08233432faa5fa6264facde`.

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/diagnostic_session.py
```

In each display model, the program reads a simulated card and reports the touch point and temperatures. It rejects nine control commands. The test then forces a temperature conversion timeout, a touch transfer timeout and a card data error. It restores the inputs and checks that every pixel returns to its previous value. The test keeps the output checks active during all three failures.

Open `build/diagnostic-f103/diag-02-tools/session/` to see `simulated-read-only.png`, `simulated-timeouts.png` and the two serial transcripts. They come from the program in the archive. They contain no measurements from the printer.

## Display orientation

The [diagnostic](../diagnostic/f103/panel.c) now uses the reversed landscape values from the [reconstructed Q5 controller setup](../src/f103/lcd_setup.c). LCD command `0x36` reverses both address directions. The pixel format, color order and 320 × 240 window stay the same. The [workflow tests](../reconstruction/diagnostic_workflow.py) operate all six pages through the simulated touch controller.

| Panel ID | DIAG-01 | DIAG-02 |
| --- | --- | --- |
| `9341` | `0xE8` | `0x28` |
| `8552` | `0xA4` | `0x64` |

The previous simulator ignored the address mode. The [display model](../reconstruction/diagnostic_panel.py) now uses the observed mounting for each possible panel ID. It checks the header stripe at the top left, the touch row and a small window written in the old mode. The DIAG-02 Tools menu has identical startup pixels in both models. The installed panel reported ID `8552`.

## What the program reports

The [console](../diagnostic/f103/board.c) reports `FIRMWARE_NAME:OpenQ5 F103 DIAG-02 TOOLS UNVERIFIED` and the lock status at startup. The emulator tests these eight exact requests. End a line with CR or LF. The diagnostic has no other command handler.

| Request | Result |
| --- | --- |
| `M115` | Build identity |
| `STATUS` | Heater and motion lock policy, persistent writes off |
| `M105` | Tool and bed estimates for sensor type 1, plus filtered ADC counts, range warnings or timeouts |
| `LCD?` | Panel ID and resolution, or unsupported ID |
| `TOUCH?` | Raw X and Y, released state or SPI timeout. Touch can only operate the diagnostic pages. |
| `SD?` | One read of sector zero on an SD version 2 card. It reports capacity class and whether bytes 510 and 511 are 55 AA. It does not mount a volume or read a file. |
| `FILES?` | Run the FAT32 test. Check the root and sample a named file if present. |
| `REPORT?` | Return identity, locks, uptime, hardware, visual test status, switches, temperatures, ranges, touch mapping and the last SD result. It never starts an SD read. |

The serial test uses USART3 at a nominal 115200 baud, 8N1. Input is polled. A long display or card operation can delay the next request. Unsupported commands, including `M112`, return a diagnostic error. There is no printer emergency-stop interface. An `ok` terminates a recognized report even when its text reports a device error.

The [display](../diagnostic/f103/panel.c) recognizes IDs `9341` and `8552`. It shows output requests, estimates, touch coordinates and SD status. The screen cannot measure heater power or motor current. It polls the touch input and switches every 50 ms and samples temperatures every 250 ms when idle. A slow card or page draw can delay a poll. An unknown ID leaves the backlight off and the console available.

The [sensor code](../diagnostic/f103/sensors.c) samples PC1 and PC0 in 64 pairs. The tests compare the type 1 curve with the 28 endpoints in the [reconstructed table](../src/f103/thermal_sensor.c). The count discards two low bits per conversion before accumulation. No saved calibration or sensor selection is loaded. These values cannot support heater control.

The [SD check](../diagnostic/f103/card.c) uses a one-bit bus on demand. Only CMD17 transfers sector data. The [volume reader](../diagnostic/f103/volume.c) supports 512-byte sectors, a FAT32 volume at sector zero or the first type 0B/0C primary partition. It checks the partition and FAT bounds and stops after 64 root sectors. It skips deleted names, long-name entries, labels and directories. It never opens an update file by name. The [card model](../reconstruction/diagnostic_card.py) checks command numbers, arguments, inbound direction and transfer length. A 55 AA signature alone cannot establish that the filesystem is valid.

## Startup and output checks

The [linker script](../diagnostic/f103/diagnostic.ld) uses the [project memory layout](MEMORY.md). The [inspection code](../reconstruction/diagnostic_f103.py) compares the four load segments with the sections and the raw bytes. It rejects undefined symbols, an unexpected load below the application and a wrong vector.

| Region | Location in this build |
| --- | --- |
| Application vectors | `0x08007000`, 76 words. Five reserved words are zero. The other 69 exception and interrupt slots select the common fault handler. |
| Unused space after vectors | 32,464 bytes of `FF` in the local binary. No instructions, constants or stock data. |
| Instructions | `0x0800F000`, 10,536 bytes. Reset vector `0x0800F001`, fault vector `0x0800F043`. |
| Constants | `0x08011928`, 2,708 bytes. The exclusive end is `0x080123BC`. |
| Zeroed globals | `0x20000000`, 1,844 bytes. No initialized RAM payload. |
| Stack | 8 KiB reserved below `0x2000F690`. This reservation is not a measured worst case. |

The [reset handler](../diagnostic/f103/entry.S) masks configurable interrupts and selects the application vector table. It calls the output shutdown code before clearing globals. The code uses the internal oscillator and no motor or heater timer. The target clock is the nominal 8 MHz HSI described in the [ST datasheet](https://www.st.com/resource/en/datasheet/cd00191185.pdf#page=1).

| Assumed function | Pins | Requested state |
| --- | --- | --- |
| Tool, bed and spare heater | PC3, PA0, PB0 | Low |
| X, Y, Z, E0 and E1 enable | PE4, PE1, PB8, PB3, PA3 | High |
| X, Y, Z, E0 and E1 step | PE3, PE0, PB5, PD6, PA6 | Low after the enable checks |

The [Makerbase V1.2_003 drawing](https://github.com/makerbase-mks/MKS-Robin-Nano-V1.X/blob/master/hardware/MKS%20Robin%20Nano%20V1.2_003/MKS%20Robin%20Nano%20V1.2_003%20SCH.pdf) and [V1.2_004 drawing](https://github.com/makerbase-mks/MKS-Robin-Nano-V1.X/blob/master/hardware/MKS%20Robin%20Nano%20V1.2_004/MKS%20Robin%20Nano%20V1.2_004%20SCH.pdf) show the same connections. Sheet 1 identifies the controller pins. Sheet 9 shows a pull-up on the active-low driver enable. Sheet 10 shows pull-downs on the three heater control lines. These are design references. They cannot establish which parts or wiring are on the printer.

The [Q5 tool code](../src/f103/thermal_extruders.c) does not assign a second step pin. The [heater pulse code](../src/f103/thermal_pwm.c) controls one tool and the bed. The earlier 38,840-byte diagnostic could leave PB0 high, PA3 low and PA6 high if it inherited these levels. It still sent a greeting. The current diagnostic also disables those spare outputs. It provides no second-tool controls.

PA3 needs particular attention on this printer. The [Q5 startup code](../src/f103/application.c) sets PA3 high. The [file completion code](../src/f103/command_input.c) can drive it low when the configuration byte at offset `0xF8` is 1. This is a separate use from tool selection. The diagnostic only requests high on PA3 and leaves PA1 unchanged. Check the actual wiring before any hardware test.

The program checks each data latch before selecting output mode. It checks modes and latches again before the greeting and on each pass through the main loop. A failed check transfers control to a loop that repeatedly requests the inactive levels. PB3 has a debug function at reset. The code requests release of PB3 after the high latch and output mode checks. It keeps SWD on PA13 and PA14. See [ST RM0008, GPIO and debug pins](https://www.st.com/resource/en/reference_manual/rm0008-.pdf#page=177).

If a data latch stays active, the program requests a floating input and stays in the fault loop. This also applies if the previous program left the output on. The external circuit then determines the pin voltage. A locked pin mode can prevent this change. See [ST RM0008 on input mode](https://www.st.com/resource/en/reference_manual/cd00171190-stm32f101xx-stm32f102xx-stm32f103xx-stm32f105xx-stm32f107xx-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf#page=163) and [GPIO locks](https://www.st.com/resource/en/reference_manual/rm0008-.pdf#page=174).

After all 13 output checks pass in the fault loop, the handler deselects touch on PA7 and returns the SD clock, data and command pins to input mode. The SPI and SDIO clocks stay off. The SDIO power register can retain its previous value. The handler never restarts a failed controller to clear it.

## What passed in the emulator

The [output tests](../reconstruction/diagnostic_gpio.py) observe register writes during normal operation and require repeated shutdown attempts in the fault tests. The program itself generates each console reply and each pixel. The test supplies device inputs. No firmware routine is replaced.

| Test | Result |
| --- | --- |
| Load and runtime | Five invalid ELF layouts rejected. All 64 linked functions entered with aligned stacks. The largest observed stack sample was 288 bytes. This sample excludes physical exception handling. |
| Faults | 13 locked modes, 13 failed preloads, 13 changes at idle and two clock timeouts. No success report after a forced fault. |
| Active pins at entry | All 13 outputs reached their requested inactive states before the first report with and without a supported panel. The five direction signals were unchanged. |
| Failed latches | With each of 13 latches forced active in two initial modes, the affected pin returned to input mode. All 26 tests restarted after removal of the fault. The model assumes the mode remains writable. |
| Interrupted transfers | Six touch transfers and three card transfers entered the fault handler. The select and bus pins were released. All nine restarted and completed a new read. |
| Reports and peripherals | 78 rejected command lines, 12 serial error cases, ADC and SPI timeouts, two known panel IDs, one unsupported ID, five successful sector reads and 19 SD failure cases. |
| FAT32 | 22 scans including SDHC and SDSC, partitions, a root chain, absent and empty files, malformed volumes, read errors and a cyclic chain. The test card exposes no update file data. |
| Menu | Both displays, all 16 switch combinations, both standard touch maps, swapped and reversed axes, rejected points, timeout, temperature history, nominal uptime across multiple counter wraps and display ramps. |

The separate thermal test harness ran on DIAG-02 Tools. Its in-memory model supplied the new ID, switch and clock readings and startup ADC samples. The test used the new serial identity, polled timer events and a 5,000-instruction trace budget for the larger RAM clear. The output checks stayed active. It checked all 69 nonreserved exception and interrupt vectors by direct dispatch. It interrupted the startup sequence at 568 instruction boundaries in two initial states. These 1,136 runs and four clock cases completed 1,140 simulated restarts. The checks began after the vector table change and its two barriers. They cannot establish behavior before that point or reproduce hardware exception latency. These separate review counts are outside `OFFLINE-TESTS.json`.

The independent review also interrupted 44 peripheral operations. Each case restarted successfully. Seven interruptions left the SDIO power register at 3 with the controller clock off. When a latch was stuck active and the mode was writable, 39 cases returned the pin to input mode. **If the output was already active and both the latch and mode were stuck, the program detected the fault but could not stop the drive.** The review forced that combination separately on all 13 pins. This is a simulated failure condition. The actual board has not been tested.

## Remaining hardware checks

1. The owner confirmed V1.2 and previous successful F103 updates on this board. Verify the exact MCU marking, heater and driver polarity, and pin mapping before electrical tests. Record the physical off levels across power-up, reset, the bootloader handoff and faults with the loads isolated. Firmware cannot control the interval before its first instruction. A register check cannot measure connector voltage.
2. Keep the two verified recovery applications separate from the test card. The owner reported successful DIAG-01 and DIAG-02 Tools updates. These boots did not measure erase behavior, watchdog timing or electrical states during handoff.
3. Check the clock frequency, temperature accuracy, switch transitions, SD timing and intermittent serial timeouts. Keep the printer out of service until the results support the next step.

**Do not rely on USB for recovery.** The [archived GRID10 log](GRID10.md#hardware-checks) shows a previous application answered serial commands. The [board drawings and ST bootloader table](F103-recovery.md#why-the-usb-socket-is-not-the-fallback) explain the limitations of that port. The separate [USB1 updater](F103-usb.md#first-hardware-test) completed an application update on the Q5 after an SD installation. USB1 requires a working resident monitor.

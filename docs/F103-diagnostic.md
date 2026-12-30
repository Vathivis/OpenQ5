# OpenQ5 F103 DIAG-02

**DIAG-02 is for offline review.** On 30 December 2026 the owner reported that DIAG-01 started on the Q5 and the display was upside down. DIAG-02 changes the screen orientation and the build identifiers. It has no hardware result yet. The first release name, 2.6, remains reserved.

This is a small program for the Robin Nano V1.2 with an STM32F103VE. It contains our own startup code, application and font. It cannot print, move, heat, home, calibrate, upload a file or save settings. It does not link the printer application. The [stock reconstruction count](F103-readiness.md) is unchanged.

The [SD compatibility and recovery review](F103-recovery.md) uses the frozen raw archive as input to a separate packaging check. It covers the actual V1.2 update history, SD format, rollback options and limits of USB recovery. Never use the raw archive or a renamed raw binary for an update.

## Build and test offline

These commands use Windows x64 and free-threaded Python 3.15. Run them at the repository root with the dependencies in the local uv cache. The [Windows helper](../reconstruction/windows_unicorn.py) prepares the Unicorn wheel in `build/python-3.15t/wheels`. Keep that folder in the search path for both commands. The diagnostic requires no original firmware archive.

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/diagnostic_package.py
```

The [package script](../reconstruction/diagnostic_package.py) builds twice, compares the results and runs the [Cortex-M3 tests](../reconstruction/diagnostic_test.py). It then verifies the archive contents, checksums and load addresses. It takes no device or firmware path. The Python script header lists the dependency versions. The local run used free-threaded Python 3.15.3 and Zig 0.14.1.

The output directory is `build/diagnostic-f103/diag-02/`. This keeps the earlier DIAG-01 files intact. The file `OpenQ5-F103-DIAG-02-UNVERIFIED-OFFLINE.zip` contains the following files. The adjacent `.zip.sha256` file identifies the complete archive.

| File | Purpose |
| --- | --- |
| `OFFLINE-ONLY.txt` | Limits and open hardware checks |
| `OpenQ5-F103-DIAG-02-UNVERIFIED.bin` | Plain application bytes for the emulator |
| `.elf` and `.map` with the same name | Linked program, sections, symbols and memory locations |
| `.json` with the same name | File hashes, source hashes and memory layout |
| `OpenQ5-F103-DIAG-02-UNVERIFIED-screen.png` | Pixels written by the ARM program to the simulated display |
| `OFFLINE-TESTS.json` | Test counts and the SHA-256 of the tested application |
| `SHA256SUMS` | SHA-256 of each of the seven other files |

The reviewed application is 38,956 bytes. Its SHA-256 is `89c8378141ba05337f2a4fd3bf38d8556ba26287bb2084f2a1703edf6ce9053a`. The build needs 17 input files and no vendor file. A later source change requires a new review.

## Replay the packaged program

The [session test](../reconstruction/diagnostic_session.py) loads the binary from the local ZIP and checks it against the ELF. The reviewed archive is 19,919 bytes. Its SHA-256 is `9b9c6ac63161da2c690b2fc0b33c377305a9a27fb252ca415c12a8e1f7f2f955`.

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/diagnostic_session.py
```

In each display model, the program reads a simulated card and reports the touch point and temperatures. It rejects nine control commands. The test then forces a temperature conversion timeout, a touch transfer timeout and a card data error. It restores the inputs and checks that every pixel returns to its previous value. The test keeps the output checks active during all three failures.

Open `build/diagnostic-f103/diag-02/session/` to see `simulated-read-only.png`, `simulated-timeouts.png` and the two serial transcripts. They come from the program in the archive. They contain no measurements from the printer.

## Display orientation

The [diagnostic](../diagnostic/f103/panel.c) now uses the reversed landscape values from the [reconstructed Q5 controller setup](../src/f103/lcd_setup.c). LCD command `0x36` reverses both address directions. The pixel format, color order and 320 × 240 window stay the same. The diagnostic reports raw touch samples. It has no touch buttons or coordinate conversion.

| Panel ID | DIAG-01 | DIAG-02 |
| --- | --- | --- |
| `9341` | `0xE8` | `0x28` |
| `8552` | `0xA4` | `0x64` |

The previous simulator ignored the address mode. The [display model](../reconstruction/diagnostic_panel.py) now uses the observed mounting for each possible panel ID. It checks the header stripe at the top left, the touch row and a small window written in the old mode. Replaying both archived programs showed exactly 56 changed pixels after accounting for the rotation, all in the last digit of the header. This held at startup, after a touch and after an SD read on both models. The installed panel ID is unknown.

## What the program reports

The [console](../diagnostic/f103/board.c) reports `FIRMWARE_NAME:OpenQ5 F103 DIAG-02 UNVERIFIED` and the lock status at startup. The emulator tests these six exact requests. End a line with CR or LF. The diagnostic has no other command handler.

| Request | Result |
| --- | --- |
| `M115` | Build identity |
| `STATUS` | Heater and motion lock policy, persistent writes off |
| `M105` | Tool and bed estimates for sensor type 1, plus filtered ADC counts, range warnings or timeouts |
| `LCD?` | Panel ID and resolution, or unsupported ID |
| `TOUCH?` | Raw X and Y, released state or SPI timeout. A touch cannot issue a command. |
| `SD?` | One read of sector zero on an SD version 2 card. It reports capacity class and whether bytes 510 and 511 are 55 AA. It does not mount a volume or read a file. |

The serial test uses USART3 at a nominal 115200 baud, 8N1. Input is polled. A long display or card operation can delay the next request. Unsupported commands, including `M112`, return a diagnostic error. There is no printer emergency-stop interface. An `ok` terminates a recognized report even when its text reports a device error.

The [display](../diagnostic/f103/panel.c) recognizes IDs `9341` and `8552`. It shows output requests, estimates, touch coordinates and SD status. The screen cannot measure heater power or motor current. It updates changed cells at a nominal four polls per second when idle. An unknown ID leaves the backlight off and the console available.

The [sensor code](../diagnostic/f103/sensors.c) samples PC1 and PC0 in 64 pairs. The tests compare the type 1 curve with the 28 endpoints in the [reconstructed table](../src/f103/thermal_sensor.c). The count discards two low bits per conversion before accumulation. No saved calibration or sensor selection is loaded. These values cannot support heater control.

The [SD check](../diagnostic/f103/card.c) uses a one-bit bus on demand. Only CMD17 at address zero transfers sector data. The [card model](../reconstruction/diagnostic_card.py) checks command numbers, arguments, inbound direction and transfer length. A 55 AA signature alone cannot establish that the filesystem is valid.

## Startup and output checks

The [linker script](../diagnostic/f103/diagnostic.ld) uses the [project memory layout](MEMORY.md). The [inspection code](../reconstruction/diagnostic_f103.py) compares the four load segments with the sections and the raw bytes. It rejects undefined symbols, an unexpected load below the application and a wrong vector.

| Region | Location in this build |
| --- | --- |
| Application vectors | `0x08007000`, 76 words. Five reserved words are zero. The other 69 exception and interrupt slots select the common fault handler. |
| Unused space after vectors | 32,464 bytes of `FF` in the local binary. No instructions, constants or stock data. |
| Instructions | `0x0800F000`, 4,872 bytes. Reset vector `0x0800F001`, fault vector `0x0800F043`. |
| Constants | `0x08010308`, 1,316 bytes. The exclusive end is `0x0801082C`. |
| Zeroed globals | `0x20000000`, 256 bytes. No initialized RAM payload. |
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
| Load and runtime | Five invalid ELF layouts rejected. All 40 linked functions entered with aligned stacks. The largest observed stack sample was 152 bytes. This sample excludes physical exception handling. |
| Faults | 13 locked modes, 13 failed preloads, 13 changes at idle and two clock timeouts. No success report after a forced fault. |
| Active pins at entry | All 13 outputs reached their requested inactive states before the first report with and without a supported panel. The five direction signals were unchanged. |
| Failed latches | With each of 13 latches forced active in two initial modes, the affected pin returned to input mode. All 26 tests restarted after removal of the fault. The model assumes the mode remains writable. |
| Interrupted transfers | Six touch transfers and three card transfers entered the fault handler. The select and bus pins were released. All nine restarted and completed a new read. |
| Reports and peripherals | 72 rejected command lines, 12 serial error cases, ADC and SPI timeouts, two known panel IDs, one unsupported ID, five successful sector reads and 19 SD failure cases. |

The separate thermal test harness ran on DIAG-02 with its expected serial identity updated. It checked all 69 nonreserved exception and interrupt vectors by direct dispatch. It interrupted the startup sequence at 569 instruction boundaries in two initial states. These 1,138 runs and four clock cases completed 1,142 simulated restarts. The checks began after the vector table change and its two barriers. They cannot establish behavior before that point or reproduce hardware exception latency. These separate review counts are outside `OFFLINE-TESTS.json`.

The independent review also interrupted 44 peripheral operations. Each case restarted successfully. Seven interruptions left the SDIO power register at 3 with the controller clock off. When a latch was stuck active and the mode was writable, 39 cases returned the pin to input mode. **If the output was already active and both the latch and mode were stuck, the program detected the fault but could not stop the drive.** The review forced that combination separately on all 13 pins. This is a simulated failure condition. The actual board has not been tested.

## Remaining hardware checks

1. The owner confirmed V1.2 and previous successful F103 updates on this board. Verify the exact MCU marking, heater and driver polarity, and pin mapping before electrical tests. Record the physical off levels across power-up, reset, the bootloader handoff and faults with the loads isolated. Firmware cannot control the interval before its first instruction. A register check cannot measure connector voltage.
2. Keep the two verified recovery applications separate from the test card. The owner reported a successful DIAG-01 update. DIAG-02 still needs a hardware check. The first boot did not measure erase behavior, watchdog timing or electrical states during handoff.
3. Validate the actual clock, display controller, touch wiring, sensor types, SD timing and serial interface under a separately authorized bench test. Keep the printer out of service until the results support the next step.

**Do not rely on USB for recovery.** The [archived GRID10 log](GRID10.md#hardware-checks) shows a previous application answered serial commands. The [board drawings and ST bootloader table](F103-recovery.md#why-the-usb-socket-is-not-the-fallback) explain why this does not establish a USB update path.

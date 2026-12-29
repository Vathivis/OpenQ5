# Rebuild the Q5 application from source

We are reconstructing the F103 application first. The [F103](F103.csv) and [F407](F407.csv) lists refer to the unmodified Q5 2.5 files. Each row gives the physical file offset, flash address and current status. The [index](ATLAS.md) estimates function boundaries from control flow. It can miss functions or split one function into several entries. A project name describes our interpretation of the code.

## What runs today

The [F103 list](F103.csv) separates naming, implementation, the direct stock check and inclusion in the combined ARM build. Each direct check uses separate machines for the original and the C code. The comparison can use simulated inputs and service calls. A partial entry has known gaps and stays out of the complete rewrite count.

The command redirect column counts entries from the original application into the C code during the two command sequences. Internal calls between C functions do not increment this counter. The open direct calls column lists targets in the mapped application without a complete C rewrite. It does not resolve indirect calls or external transfers. Even an empty list cannot establish full verification. That requires an independent application with its startup and services in place.

The C files in [src/f103](../src/f103) compile together into a freestanding Cortex-M3 library and link into an emulator executable. Both steps run without any files from FLSUN. The common build rejects unresolved symbols and service imports. Partial implementations can still stop at a service request or omit a path. Boot, display resources and external services need more work before board tests.

| Command from the repository root | Result |
| --- | --- |
| `uv run --python 3.15.3 reconstruction/run.py --build-only` | Build `libopenq5.a` and the [three emulator links](F103-emulator.md#which-build-to-use) under `build/reconstruction/` |
| `uv run --python 3.15.3 reconstruction/run.py --self-test` | Test the linked code without Q5.zip |
| `uv run --python 3.15.3 reconstruction/run.py C:\firmware` | Build, compare with the original code and check the README and CSV files |
| `uv run --python 3.15.3 reconstruction/run.py C:\firmware --update` | Regenerate the tracker after all comparisons pass |

For the full comparison, use your own Q5.zip with both matching images. Replace `C:\firmware` with its directory. The tool checks both hashes before it publishes counts. Use `--offline` after `uv run` once the dependencies are cached. Run one reconstruction build at a time. The comparison ELF uses addresses chosen only for the emulator. Never install it.

## Test without a firmware archive

The `--self-test` command needs no stock flash. A jump or data read there fails the test. The [reset test](../reconstruction/boot_check.py) checks all 76 words of the [linked vector table](../src/f103/vectors.c) and enters with its stack pointer and Thumb reset address. The [C initializer](../src/f103/initial_state.h) sets 10,422 bytes of data, preserves the two alignment bytes and clears the zero-initialized section. Resource identifiers refer to the original address space. The initializer contains no resource files.

The test uses three initial RAM patterns and four clock sequences, including a timeout and a lost ready signal. With the archive, the two machines compare all RAM below the test stack and every peripheral transaction. Without it, the test checks saved digests and untouched RAM directly. The original stops before the third constructor. The C program stops at entry to main after the first two constructors. This checks only their common work. It does not verify the two remaining calls, hardware interrupt routing or a full boot.

The command tests start the reconstructed ASCII parser and settings code separately. The test supplies EEPROM access, serial output, switch sampling, motion completion, relative moves, homing and stopping. It checks the queue before the simulated consumer drains it. It does not start the board, drive the motors or measure the interrupt timing.

The [reference file](../reconstruction/command_reference.tsv) contains a digest for each of seven settings starts and each command. The [digest](../reconstruction/command_evidence.py) covers RAM below the stack, EEPROM, the write log, serial output, contacts, motion segments and queue snapshots. A full run compares those fields directly on three independent machines and checks that both rebuilt paths visit the same C functions. Only a run with the stock archive and `--update` can refresh the digests. The inputs come from [the command tests](../reconstruction/command_check.py) and [the motion fixture](../fixtures/moves.gcode).

## Free-threaded Python on Windows

On Windows x64, the free-threaded interpreter needs a compatible Unicorn package. Run these commands from the repository root in PowerShell. The first command prepares the package once. The second sets the search path for this PowerShell session.

```powershell
uv run --python 3.15t reconstruction/windows_unicorn.py
$env:UV_FIND_LINKS = (Resolve-Path -LiteralPath 'build/python-3.15t/wheels').Path
uv run --python 3.15t reconstruction/run.py C:\firmware
```

The [helper](../reconstruction/windows_unicorn.py) checks the selected Python build. It verifies the hashes of the Unicorn 2.1.4 source archive and Windows wheel from PyPI. It uses the two native engine libraries from that wheel and builds the Python bindings from source. All files stay under `build/python-3.15t` and the normal uv cache. The helper does not change the system Python. In a new shell, set the search path again or add `--find-links build/python-3.15t/wheels` to the uv command.

## What qualifies as a rewrite

1. Trace the entry, callers, return paths and memory accesses in the original application. Use [the local analysis guide](PATCHING.md) to check the instructions when the decompiler is ambiguous.
2. Give the entry a descriptive name in [atlas.py](../atlas.py). Confirm that the offset is a function entry. Keep separate board addresses.
3. Write the function in C. Prefix the project name with `q5_`. Preserve the argument order, data widths, side effects and return value. Keep helper functions local to the module.
4. Add comparison cases under [reconstruction](../reconstruction) and register the suite in [run.py](../reconstruction/run.py). Check normal operation, boundary values and observed failure paths. Exercise each exported function directly, even if another function calls it.
5. Run with `--update`. Review the changes to the README and the two CSV files. Run again without that option to detect stale counts. Commit the sources, cases and tracker together. Keep the original archive, firmware images, generated listings, private calibration data and build products local.

The tracker uses the compiled symbol table and successful calls, so helper functions, partial models, generated C listings and stubs cannot increase the rewrite count. Two entry points with the same implementation count separately only if each has its own original address, public function and test cases.

## How a comparison works

[The comparison runner](../reconstruction/machine.py) creates two separate Cortex-M3 machines. One executes original instructions from the known F103 application. The opaque prefix stays unmapped. The other executes the newly compiled code without access to any original instructions or data. The test linker assigns simulated external calls to a separate address range.

Both machines receive matching inputs. Each call must return within an instruction limit, restore its stack pointer and preserve R4 through R11. The tests compare declared return registers, the first 60 KiB of RAM, accesses to modeled peripheral registers and the selected external calls in order. The top 4 KiB of RAM is reserved for test stacks. Different compiler stack layouts are permitted. Test cases can also trace the order and width of specific RAM writes.

The checks establish agreement for these inputs. Timing, real interrupts, device behavior, untested paths and physical clearances still need independent validation. A project label alone says nothing about test coverage.

## Settings and the original mesh

[Settings code](../src/f103/settings.c) and [its cases](../reconstruction/settings.py) cover the checksum over 1,100 bytes, the excluded checksum byte, conditional refresh, 32-bit writes, and the original 25-cell reset. The tests capture EEPROM requests and the RAM value at each request. When a simulated read returns different data, the original code keeps the value it wrote in RAM. The reconstruction preserves this behavior. The reset case compares the message, all 25 writes, their readbacks and the order of the unaligned RAM stores.

The earlier [native C models](../recovered/q5.c) use simplified, logical inputs. They remain useful as independent checks. The [earlier SD configuration work](COMMUNITY.md) is a separate experiment and does not change the original functions used here.

## Timers and interrupts

[Timers](../src/f103/timers.c) and [interrupts](../src/f103/interrupts.c) include the timer period conversion, all six TIM2–TIM7 update handlers, external interrupts and tick counters. The register names and IRQ numbers follow the [ST device header](https://github.com/STMicroelectronics/cmsis-device-f1/blob/master/Include/stm32f103xe.h). The [tests](../reconstruction/timers.py) compare ordered register accesses, callback dispatch and the final interrupt mask. They supply register values directly. They do not model elapsed wall time.

- The TIM2 and TIM4 handlers acknowledge an enabled update before calling the stepper and PWM services. The other four handlers only acknowledge it. External interrupts 5–9 and 10–15 check just lines 5 and 11 respectively.
- The timer uses 72 ticks per microsecond and a 16-bit divisor. The tests include the transition at 911 microseconds, the zero request and arithmetic wraparound. The emulator has divide-by-zero trapping disabled.
- For a tick change from 0xffffffff to 0, the original difference function returns 0. The rewrite preserves this observed behavior. Changes to the time calculation belong in a separate patch.

## Clock tree and GPIO

[Clock selection](../src/f103/clocks.c) reads the PLL and bus divider fields. The [cases](../reconstruction/ports.py) supply the initial divider tables at 0x20002840. [GPIO](../src/f103/gpio.c) maps 89 logical pins, configures input pulls and output modes, and initializes PB6 and PB7 for EEPROM access. Pin 32 maps to PA11. The tests cover the register descriptions, including ports that may have no physical pin on a particular package.

The pin tests compare IDs 0–88 and the out-of-range guard at 90 and above. The original range check also accepts 89, where the port and mask are both zero. The C interface treats this unused slot as unconnected. Modes 0–6 have defined configurations. The interface ignores other modes because the original then uses uninitialized stack data. These cases are outside the equivalence claim.

The harness maps peripheral registers as devices. A Unicorn 2.1.4 memory read hook on the original conditional load at 0x2ab3a changed a remap result. The regression case compares the instrumented result against the value from an independent run with no hooks. It checks that clearing selection 1 in 0xc2da9697 produces 0xcfda9696.

## Serial transport

[Serial transport](../src/f103/serial.c) implements two different receive queues. The console uses 96 bytes, with the write index first. USART1 uses 1,024 bytes with the read index first. Both reserve one slot and discard a new byte when full. After receiving a byte, the USART1 path sets PC7 even if the buffer is full. The USART3 vector uses the console at 0x2000ba5c.

[The transport tests](../reconstruction/uart.py) supply sequences of register values. They check parity, overrun and framing errors, interrupt masks, a delayed transmitter, wraparound, full and empty queues, and the 9-bit data register. Both vector handlers run with the reconstructed queue code. No UART is opened.

## Reports and numeric conversion

[Reports](../src/f103/report.c) send text, integers, floats and arrays to the console or the alternate buffered service. The console sends CR then LF. The buffered service receives LF. [The message tests](../reconstruction/reports.py) compare the actual console register writes and the boundaries of each buffered request. The settings reset test now runs the same reporting code.

[Number conversion](../src/f103/numbers.c) preserves the observed signed and unsigned saturation rules, including special float encodings. The test linker uses the compiler runtime supplied by the pinned Zig toolchain for ordinary software arithmetic on Cortex-M3. No compiler runtime function counts as an OpenQ5 rewrite. The application routines count only when a separate source function has its own comparison with the corresponding entry in the original file.

## Endstops and travel limits

[The limits module](../src/f103/limits.c) samples six switch inputs and the probe. A contact must appear on two consecutive samples. Release clears the stable bit immediately. The latched bits retain earlier contacts. When the Z minimum switch is enabled, its input supplies the probe bit. Otherwise the separate probe uses logical pin 32. The [cases](../reconstruction/limits.py) check short pulses, polarity, each switch combination, and both output paths. The trace includes the serial register writes for the original endstop report.

The tests also exercise the three signed travel limits with each enable mask, both Z exceptions and the shared bypass flag. Separate cases check copying axis settings, fan startup duty, debug level changes and clearing target temperatures. The last check covers the in-memory target and duty values. It cannot establish physical heater shutdown.

## Coordinates and bed correction

[Position conversion](../src/f103/position.c) applies the stored basis or its transpose, sets G92 offsets and reconstructs the current position from planned steps. The [comparisons](../reconstruction/bed.py) check the order of writes to the current and last commanded coordinates. Disabling correction recalculates the current position without updating the last command.

[The original correction code](../src/f103/correction.c) handles delta and rectangular spacing, including unequal X and Y steps. It clamps the cell indices and allows extrapolation past the edge. The tests cover the enable and inhibit flags, both fade boundaries, stored enable changes, edits near and beyond the limits, and full 25-line G33 reports through both transports. They do not use an experimental mesh layout.

## Delta towers and acceleration

The [tower transform](../src/f103/kinematics.c) recalculates correction on a change in Z or the fifteenth call. The single-precision path rounds to the nearest step. The double-precision path truncates toward zero and emits a specific error for each tower and failure stage. The [kinematics cases](../reconstruction/kinematics.py) check 2,400 moves with unequal rod lengths plus scripted failures. They compare the correction cache, all output words including partially written results, and the error text. Both machines run the full correction and tower calculations.

The acceleration routine computes start and finish rates and limits the two ramps on short segments. Cases exercise the two bypass flags, an already calculated segment, rates at and above the requested peak and short and long moves. If twice the acceleration wraps to zero, the original division routine at 0x38a18 returns the dividend. Comparing the queue after G33 exposed this case. Direct tests use both 0 and 0x80000000. Square-root tests include signed zero, subnormal inputs, overflow limits and the math error value stored at 0x200028b0.

The [angle functions](../src/f103/angles.c) reduce radians by multiples of π/2 and evaluate sine or cosine. The [comparisons](../reconstruction/trigonometry.py) use the exact return bits. A cosine close to 1 exposed a difference of one bit at −1.6406785417686667 × 10⁻⁵ radians. The [double arithmetic functions](../src/f103/double.c) preserve how the original library combines low bits when subtracting numbers with very different exponents. The tests include both signs, subnormal values, infinities, and inputs near the limit for integer angle reduction.

The geometry update at 0x152f0 computes the coordinates of the towers, minimum and maximum travel, acceleration in steps, the correction range and the limit at the top center. It selects the format of the squared rod lengths from the first adjusted rod and the unadjusted diameter. The tests vary both sides of the 65,535-step threshold. They assume the top center is reachable. If that first tower value is absent, the original uses an uninitialized stack word and the C code starts from zero.

## G-code comparisons

The [command test](../reconstruction/command_check.py) starts two emulators with the same verified stock file and initial RAM. The reference runs the original code. In the second emulator, calls to reconstructed functions go to the separately linked ARM library. The test records the actual entry counts under `runs` in `build/reconstruction/results.json`. A call between two compiled C functions does not count as another redirection.

The second controller decodes the script with the [C parser](../src/f103/command_input.c). The test checks that each controller reaches the idle service after dispatch. Both use the original queue and simulate homing, the probe switch, EEPROM, serial transport and motion completion. They execute the same sequence of reports, saves, moves, G33 survey and mesh edits, G32 plane measurements and settings reload. The tests run the motion fixture before G32 S2 because that command can change the tower calculation mode.

The test compares each segment and every 408-byte queue entry at publication. After each command it also checks RAM below the stack fixture, serial output, probe contacts, EEPROM write locations and EEPROM contents. The stock application still supplies the rest of the code. No flash image is produced. These checks do not measure interrupt timing, mechanical motion or thermal behavior on a printer.

## Configuration and M500

The [F103 configuration code](../src/f103/config.c) derives settings from the RAM block at 0x2000a448. Mode 3 selects the Q5 tower angles. Modes 3 through 5 also select a separate set of defaults. When both conditions apply, the probe defaults routine issues 49 writes and 42 readbacks. It writes one byte at 0x3dc and preserves the high byte at 0x3dd. The mesh begins at 0x546 and stays intact.

The [configuration tests](../reconstruction/configuration.py) compare the order, location, length and contents of EEPROM transfers, RAM mirror updates, and the watchdog store for each extruder. They vary the bed flag, tool count, geometry mode and reset argument. The command comparison also uses the new configuration and probe routines during setup and the save routine during M500. These functions use a simulated EEPROM interface.

The [reload tests](../reconstruction/reload.py) cover settings versions 0 through 17 and 255. They check matrix fallback and reset, selection of extruder records, the bed integral limits and the four M206 data types at valid offsets. The direct cases intercept the final kinematics update and tool selection. The command runs use the reconstructed geometry update, tool selection, M206 and M501 together, then move with the restored acceleration.

The [M502 handler](../src/f103/config.c) loads axis lengths before origins from configuration. The EEPROM record stores the origins first. The tests check all six values. The handler writes the probe defaults twice, disables auto leveling and resets the live rotation matrix. The saved matrix and 25 mesh readings remain unchanged in the simulated EEPROM mirror. The tests also check that a second reset avoids a redundant checksum write. The G-code replay runs the C reset with the C geometry and tool routines.

The [travel tests](../reconstruction/travel.py) cover rejected positions, step rounding, the feed rate and the extruder temperature limit. They compare the arguments to both motion queues, the destination in steps, and the order of tool scripts and waits. The simulated queues do not turn motors. During command replay the survey fixture still supplies the relative move service. The direct tests run the complete C relative move through the queue call.

The two percentage controls have distinct limits. The [speed and flow routines](../src/f103/extruder.c) limit speed to 25 through 500 percent and flow to 25 through 200 percent. A positive filament diameter changes the flow calculation. The original M220 and M221 cases contain their own copies of the arithmetic at `0x13f94` and `0x13fe4`. The command replay exercises those cases. The direct tests call the separate routines used elsewhere.

Seven more checks start at the settings initializer after board setup. In this one-extruder fixture, valid version 16 settings cause no writes. A missing marker with a matching checksum causes 118 writes. An incorrect checksum causes 169. The extra writes include a second call to the probe defaults routine. The tests compare the RAM and simulated EEPROM after each case. They do not execute the board reset vector.

## SD card and FAT

The [disk interface](../src/f103/sd_disk.c) accepts drives 1 and 2 for initialization and status. Only drive 1 transfers blocks. The [FAT code](../src/f103/sd_fat.c) handles two directory locks and a 512-byte sector window. The [tests](../reconstruction/sd_blocks.py) give the two emulators separate copies of the same simulated card. They check the result, memory, sector requests and data, including a FAT12 entry across a sector boundary.

The first FAT write determines success. Stock ignores failures on the additional copies and the FAT32 information sector. The tests preserve this behavior. The caller must pass a nonnegative volume index. The tests use simulated block transfers and do not establish SD card timing.

The [file tests](../reconstruction/sd_files.py) start with open files. They cover fragmented clusters, unaligned reads, end of file, dirty buffers, partial transfers and lock release after sync. The [path tests](../reconstruction/sd_names.py) compare short names, long names, case conversion, entry checksums and nested directories. They supply synthetic records for the external character table. The contents of a physical SPI chip remain unverified.

Add `--all-characters` to the verification command to compare every 16-bit input to the uppercase routine. These 65,536 optional comparisons stay separate from the README counts.

The [allocation tests](../reconstruction/sd_allocation.py) cover split FAT12 entries, wraparound, a full volume, directory growth and short name collisions. The [open tests](../reconstruction/sd_open.py) register simulated cards, mount a volume or the first partition, open files by name, read and close them. They also check creation and truncation. All sector writes go to in-memory copies.

The [stream tests](../reconstruction/sd_streams.py) compare writes, seeks and readback against a separate byte array. A full volume can return success with a short write. Check the returned byte count. A read-only seek stops at the end of the file. The [directory tests](../reconstruction/sd_list.py) check short names, long names and file metadata. After a directory call the original object can retain the address of a temporary name buffer. The C code preserves this value for the tested Thumb compiler. Do not dereference it after the call.

The [creation tests](../reconstruction/sd_mkdir.py) and [removal tests](../reconstruction/sd_remove.py) exercise nested directories on synthetic FAT12, FAT16 and FAT32 volumes. They check dot entries, cluster allocation, full cards, read and write errors, and attempts to remove a directory that still contains files. They cannot establish persistence after a power loss.

The [rename tests](../reconstruction/sd_rename.py) move a directory with a file in it, check the parent entry and read the file from its new path. The [card tests](../reconstruction/sd_card.py) check all 256 type bytes and each bit of the identification and configuration records for four types. They also call the SDIO interrupt handler with all 1,024 combinations of the low ten status bits. The completion flag takes priority over a transfer error. These tests check the register sequence and RAM, including delayed status changes. They do not measure interrupt latency.

The [power tests](../reconstruction/sd_power.py) check the order of SD and MMC commands and the final allowed poll. The [initialization tests](../reconstruction/sd_init.py) run the interrupt setup, card identification and bus width selection with simulated register responses. A type 3 card can continue on a narrow bus after an error. Add `--sd-retry-limits` to include the full reset and power negotiation loops. These extra comparisons run separately from the tracker counts.

The [media tests](../reconstruction/sd_media.py) run the C filesystem and SDIO driver together. Each emulator has a separate card in memory. The cases include initialization, partial overwrites, FAT copies, directory changes, failures, reopening and readback. The [read](../reconstruction/sd_reads.py) and [write](../reconstruction/sd_writes.py) tests compare register traffic. The optional retry tests also cover the DMA and interrupt timeouts.

**Stock behavior to review before release.** In the unaligned buffer path, successive 512-byte requests reuse the first sector. A simulated 1,024-byte write replaced the first sector with the second half of the source. Reading with an unaligned buffer returned the first sector twice. Both transfers reported their full length. The reconstruction retains this behavior for comparison. The tests use no physical media.

## External memory transfers

The [SPI reader](../src/f103/spi.c) selects the external memory on PB12, sends command 3 and a 24-bit address, and uses polling for up to 32 bytes. Longer transfers can use [DMA](../src/f103/dma.c) channels 4 and 5. The [transfer tests](../reconstruction/transfer.py) compare the access width, value and sequence of each peripheral operation. They exercise both wait limits, a partial transfer and character conversion through the reader. The emulator supplies register responses. These tests check DMA setup and completion handling. They do not model bus timing or the physical DMA transfer.

## Display

The [LCD tests](../reconstruction/display_bus.py) compare the sequence of command and data transfers for eight panel IDs. A deliberate ID mismatch must produce a different command. The original software accepts coordinates up to and including (320, 240). The [drawing tests](../reconstruction/display_shapes.py) check clipping, reversed ranges, color conversion, inversion and window restoration. They include the write just before the color array when mode bit 2 is set.

The [bitmap tests](../reconstruction/display_images.py) use synthetic images, palettes and callbacks. They check packed samples, transparency, scaling and the order of pixel writes. At `0x5e86c` the original routine adds the incoming value in register R6 to the row. The [C interface](../src/f103/display_bitmap.h) takes that value as its last argument. The direct comparison supplies both inputs. The command replay keeps the original entry for callers that supply only R6. No test checks a physical panel or bus timing.

The [text tests](../reconstruction/display_letters.py) use synthetic fonts and one-byte and two-byte encodings. They check alignment, clipping, callbacks, line breaks and cursor movement. The two window visibility calls are simulated. At `0x5eddc` a custom drawing target can leave a local rectangle without initial values. For this target with a separate clip the rewrite supplies an inverted rectangle. This combination has no verified result. The tests cover the normal target with a clip and the custom target without one.

The [touch tests](../reconstruction/display_samples.py) supply SPI2 responses and check the sample filter, timing threshold and wake flag. The [mapping tests](../reconstruction/display_mapping.py) follow a simulated press through calibration and the movement threshold to a pointer record. The original code uses the previous valid position. The record stores the original callback address as data. These tests do not call it.

## Interrupt setup and shared SPI2 port

The [interrupt tests](../reconstruction/ports.py) check all eight priority groups, enable and disable operations across register boundaries, and the vector table mask. The [SPI2 test](../reconstruction/transfer.py) checks the separate routine used by touch and temperature sampling. Each wait accepts a response on poll 501. A transmit timeout sends no byte. A receive timeout returns zero after the write. The serial memory reader uses a separate transfer routine.

## Command storage and memory operations

The [command record](../src/f103/command.h) is 92 bytes wide. The original slot starts at `0x200024bc`. The [tests](../reconstruction/command_slots.py) check all 32 field bits individually, signed numbers, text, echo control and queue counters. They compare buffered output and direct UART output separately. A queued command at index zero wraps directly to index zero when consumed.

The [memory routines](../src/f103/runtime.c) copy disjoint buffers and fill a byte range. The tests check the source and destination alignments and lengths on either side of the block boundaries. On the first 16-byte test, the compiler runtime generated a branch from `__aeabi_memcpy` to itself. The C routine now copies each block inline. The comparison linker also resolves that runtime symbol to `q5_copy_bytes` and verifies the address before testing.

The backward fill tests compare plain RAM with guard bytes and then use a separate mapped page to record the order and width of writes. A Unicorn 2.1.4 RAM write hook can change the outcome of the conditional store at `0x29cda`. Plain RAM and the mapped page agree without that hook.

## Windows and touchscreen menus

The [window tests](../reconstruction/display_events.py) follow touch samples through the input queue, target selection and callbacks. They check capture, modal windows, coordinate translation and event order with an emulated display. Menu tests include all 256 selector values, saved menu positions and separate close handlers. Synthetic handles and font addresses stand in for the display resources.

The [leveling menu](../src/f103/display_level.c) and [confirmation actions](../src/f103/display_actions.c) use simulated printer services where needed. Tests compare requested operations, parameters and changes to RAM. They also check the home command, grid choices and language selection. No command goes to a printer.

Two confirmation paths in `q5_dialog_event` leave the application. The tests omit confirmation for dialog types 1 and 2. The function list marks this entry as partial. Its comparisons and code bytes do not contribute to the total for complete functions.

## Print recovery and screen titles

The [recovery tests](../reconstruction/sd_position.py) use synthetic saved positions, heater targets and file offsets. Marker `0xa8` keeps the current coordinates. On a two-heater setup the firmware uses the first heater again for the second display value. The [restart scan](../src/f103/sd_scan.c) keeps the position before the last queued command. It ignores the seek return value. The tests verify both the return code and the file error bit when a simulated read fails.

The [language selector](../src/f103/display_catalog.c) sets 50 shared label pointers and up to 161 additional pointers. The tests compare the changed and untouched slots for every selector. The C table represents resource offsets. It preserves the final pointer values with a different order of writes to ordinary RAM. File name and title tests use synthetic strings. No language pack or font is included.

## EEPROM transfers

The [EEPROM driver](../src/f103/nv.c) uses PB6 for the clock and switches PB7 between input and output. Each byte transfer selects an address separately. A read sends the high address bits with the first device byte, then uses a fixed `0xa1` after the repeated start. When the input stays high through 251 samples, the stock routine sends a stop and the caller continues. The C driver preserves that behavior.

The [bus tests](../reconstruction/nv_bus.py) compare the order, width and value of peripheral accesses. They cover all 256 byte values, both acknowledgment levels, delay limits, address rollover, zero lengths and missing responses at each stage. Three mesh writes also go through the full C path with different simulated readback data. Higher-level settings and screen tests still use a simulated EEPROM to check their requests separately. The tests do not establish clock timing, electrical behavior or successful persistence on hardware.

## Pulse outputs and temperature inputs

The [PWM output routine](../src/f103/pwm.c) uses the timer and channel selected by the logical pin. Other connected pins have a digital threshold of 128 at eight-bit resolution. Timer outputs first round down to a whole percent. The period register is 999 and full duty writes a compare value of 1000. The [tests](../reconstruction/pwm.py) cover all 89 connected pins, first and repeated writes, every byte value on a timer and a digital output, and separate external interrupts on lines 0 and 4.

The [timer 4 service](../src/f103/thermal_pwm.c) latches duty requests at the start of each cycle. The test compares simulated pin writes and RAM over 780 calls. It includes fan startup, zero and full duty, and sample accumulation over 64 inputs. Timer dispatch tests use a separate simulated service to check interrupt routing.

The [temperature tests](../reconstruction/thermal_sensor_test.py) use synthetic samples and SPI responses. Add `--sensor-curves` to compare all 4,096 inputs on each of the 11 fitted curves, including the floating-point bits. Sensor types 5, 6, 7, 50, 51 and 52 refer to missing tables. The reference checks stop before the load from address zero. The C routine traps on those types. These 12 boundary checks do not count as successful returns. The sensor function remains partial. No test establishes physical temperatures, output timing or heater safety.

## Window drawing, directory pages and ADC setup

The [widget tests](../reconstruction/display_widgets_test.py) check allocation failures, captions, bitmaps and progress updates. The [visible-region tests](../reconstruction/display_visible_test.py) account for every visible pixel of a small desktop with two overlapping children. The [paint tests](../reconstruction/display_paint_test.py) compare callback arguments and the full drawing context before and after each window update.

The [reopen path](../src/f103/sd_reopen.c) selects the next screen after an unsuccessful file open, a failed restart scan or a successful seek and restart. The browser entry resets its folders and path. The [page builder](../src/f103/sd_browser_page.c) reaches an external directory scan at `0x4794c`. Tests stop there. A separate set of synthetic directory pages exercises the continuation at `0x47950`. Both sets count under one partial entry. No scan implementation is included.

The [ADC setup](../src/f103/thermal_adc.c) selects channels 11, 12, 10 and 13 and configures four halfword transfers. Only the first three slots are used in the sample service. The reset routine at `0x2a828` uses register `0x4002100c`. Its corrected name follows the APB2 reset register in the [ST header](https://github.com/STMicroelectronics/cmsis-device-f1/blob/master/Include/stm32f103xe.h). The calibration tests use synthetic register responses. Two more checks keep each calibration bit set and confirm that sampling does not start within 30,000 instructions.

## Desktop, browser events and heater requests

The [desktop startup test](../reconstruction/display_start_test.py) initializes the 100 identifier slots and checks root creation and the first repaint with a simulated LCD. [Callback dispatch](../src/f103/display_callbacks.h) routes the recovered window tokens to their C handlers. The [browser event test](../reconstruction/sd_browser_event.py) stops before the scan requests at `0x46c02` and `0x4711c`. Tests with fresh directory records enter the two continuations separately. Neither continuation increases the function count.

The [heater request tests](../reconstruction/thermal_targets_test.py) check limits, cancellation, standby, temperature waits and retraction with simulated time, temperature and movement. They include both signs of a nonnumeric floating-point value because a compiler comparison initially changed the auxiliary duty. No physical load is connected to these tests.

The [usage tests](../reconstruction/thermal_usage_test.py) reproduce an accounting discrepancy. A stored 2.5 m and a session of 1.5 m produce a saved total of 4 m. The immediate report then adds the same session again and displays 5.50 m. The reconstruction retains this behavior for comparison.

## ARM comparison support

The pinned compiler runtime returned true for `NaN > 15.0f` in the linked ARM executable. This changed an auxiliary output in a heater test. The [ARM runtime specification](https://github.com/ARM-software/abi-aa/blob/main/rtabi32/rtabi32.rst) requires a false result for unordered operands in `__aeabi_fcmpgt`.

The [library helper](../src/f103/aeabi.c) uses the single-precision bit patterns to compare ordered values. The [runtime test](../reconstruction/arm_runtime.py) calls the resolved symbol in the final test executable. It checks both signs of zero, finite extremes, subnormal numbers, infinities, both signs of NaN and random pairs. This support function and its tests are separate from the recovered firmware counts.

## Script input and numbers

The [script tests](../reconstruction/command_input.py) compare the field masks, every field selected by a mask, command text and the order of calls to dispatch and idle. The input scanner cuts a line at 79 bytes. It scans letters inside a number after it converts that number. The eight letters D, C, H, A, B, K, L and O have separate flags and share one value at offset `0x34`. The last letter sets that value. Tests also cover a missing argument, semicolon comments, text fields, line numbers and incorrect checksums.

The [number reader](../src/f103/numeric_decimal.c) handles decimal and hexadecimal input. Tests compare the two return words, the first unused byte, the local error and the shared error. The [arithmetic helpers](../src/f103/numeric_arithmetic.c) preserve the firmware's rounding and handling of subnormal values and NaNs. Add `--arithmetic-limits` to test 100,000 extra multiply and divide cases and 10,000 extra input strings. The [equality test](../reconstruction/numeric_scale.py) compares the original Z flag against the C return value. The command test keeps the original flag interface.

## LCD setup and fonts

The [LCD tests](../reconstruction/lcd_setup_test.py) check eight recognized controller IDs and the fallback. They compare the bus transactions for probing, reset, orientation and startup. These tests cannot check timing on a physical screen. The [fixed](../reconstruction/display_fixed_test.py) and [proportional](../reconstruction/display_proportional_test.py) font tests use synthetic glyphs. They check cursor updates, clipping, flash reads and pixel writes. An invalid external character clears 32 bytes at the address in R7. The C entry takes that address as its second parameter. Direct tests supply a scratch buffer. The command replay keeps the original callback.

## Heater control

The [heater loop](../src/f103/thermal_control.c) samples each channel and refreshes the watchdog. It keeps a four-sample history for the controller. A channel under tuning skips normal power control. The temperature bounds and the checks for loss of thermal contact share an error counter. The direct tests cover its transition from ten errors to a latched fault, a good sample, elapsed time across counter wrap, notifications and shutdown.

The [feedback test](../reconstruction/thermal_control_test.py) sends synthetic readings through the filter and sensor conversion. It compares both controllers and continues through 512 PWM service calls after the fault. The emulator supplies the register banks. This test checks software behavior only.

## Arithmetic and output

The [single-precision tests](../reconstruction/thermal_runtime_test.py) check division, equality and both comparison orders. A biased exponent of 254 can produce infinity in the original division routine. The [double-precision tests](../reconstruction/numeric_convert.py) include every exponent and check the integer quotient and remainder. The C interfaces return flags as data. The C division helper stores the remainder through a pointer. These interfaces are excluded from stock command redirects. The optional `--arithmetic-limits` checks also cover single-precision addition, subtraction, division and comparisons.

The [output tests](../reconstruction/format_output.py) compare the writer callback, byte count, padding and integer formatting. The [digit layout tests](../reconstruction/format_digits.py) cover fixed and exponential notation and decimal and hexadecimal exponents. The [text bindings](../src/f103/display_text_bindings.h) map the known method tables to C callbacks. The display tests use synthetic fonts and compare the output through the LCD bus.

## Serial and SD command reception

The [receiver](../src/f103/command_input.c) shares the field parser with the script reader. It checks the pending slot before it consumes a byte. A colon ends a primary serial command outside a comment. The auxiliary ring waits for a NUL or line break. The stock decimal reader saturates at a signed limit before the receiver compares the low 16 bits of line numbers. The [receiver tests](../reconstruction/receiver.py) cover split commands, a wrapped ring, repeated line numbers, the resend budget, two timeout thresholds, error reporting and the M999 exception to a pending fatal message.

The two entries for the immediate M112 notification consist of a branch and a return. The receiver can also queue that command. An acknowledgment only means that the receiver handled the line. It gives no evidence that the motors or heaters have stopped.

The SD tests write and read a synthetic print file on FAT12, FAT16 and FAT32 media. A move crosses a sector boundary. The receiver must publish the move, a display message and a homing command in order. A separate test checks file completion, the resume marker, operator messages and output changes. A short read and a byte of `0xff` both leave the stock sentinel unchanged. The recovery tests check remount, reopen and seek. If the file cannot reopen or the next read fails, the comparison ends at the application call site `0x28ed2`. The external call remains unresolved.

## Pin and heater limits

The pin routines accept an index below 90 in the original code. The table contains 89 usable entries numbered 0 through 88. At index 89 the port and mask are zero. The [boundary checks](../reconstruction/ports.py) stop the original before the clock change or port access and confirm that the C guard leaves peripherals alone. The six routines remain partial in the tracker.

The two [integral limits](../src/f103/thermal_channels.c) use the recovered single-precision division. Regression tests compare the exact results for a signaling NaN and a very small gain. The [autotune tests](../reconstruction/thermal_tune_test.py) check completion, timeout, overshoot, cycle limits, and optional saving with simulated inputs. The [extruder tests](../reconstruction/thermal_extruders_test.py) check channel initialization, sensor setup and step and direction outputs. The tests do not send commands to a printer.

## Print screen and text output

The [print screen](../src/f103/display_print.c) updates time, tool and bed labels, progress and the event queue. A measured temperature with a fractional part of at least one half can cause the firmware to add one to the stored reading before it prints the value. The [formatter](../src/f103/format.c) handles the variable argument list, writer return value and final terminator. The optional arithmetic tests also run 15,000 extra output cases.

## Dispatch and periodic service

The [command dispatcher](../src/f103/dispatch.c) checks G before M and M before a tool selection. Debug bit 4 (mask `0x10`) ignores G and M commands except M111. The ignored commands still update the activity time. The [routing tests](../reconstruction/dispatch.py) check all eight combinations of G, M and tool flags. On a tool change they compare the inlined motion wait against the separate [C wait routine](../src/f103/thermal_periodic.c). A simulated consumer drains the queue while the receiver, heater controller, touch screen and watchdog receive service.

The command replays use the C script parser and dispatcher. They observe dispatch at its linked address. The G and M cases still use the original selectors. The fixture completes waits at the same motion boundary on both sides. The [periodic tests](../reconstruction/thermal_periodic_test.py) check the actual wait code separately, including timer wrap, display sleep and idle shutdown. The critical section helpers set the interrupt mask only when requested on entry. Exit always clears the mask.

The [settings report](../src/f103/settings_report.c) reads the configuration mirror and writes typed fields. Add `--settings-reports` for 128 more configurations. The fan and retraction tests check queued duty changes and the requested movement parameters with simulated motion services.

## Panel events and print view

The [panel action tests](../reconstruction/display_dispatch_test.py) supply the original edit delta in R4 and the C delta as a third argument. The queue tests use actions that do not depend on that register. Actions 1016 and 1017 stop at the application boundary and remain partial. The [refresh tests](../reconstruction/display_refresh_test.py) check page selection and the update of print values, including the final time label. The [print view tests](../reconstruction/display_print_page_test.py) cover button releases, file position, close failures and drawing through the window callbacks.

## Startup, timers and serial output

The [startup code](../src/f103/startup.c) sets the timer number and peripheral pointer in each of eight timer objects. Motion setup copies one configuration word and clears the low half of eight four-byte records. The tests compare the remaining bytes with the original input. The [constructor tables](ATLAS.md#f103-constructor-tables) use relative pointers. The tests run synthetic tables on both machines with native callback addresses. The stock constructor sequence stops before the first transfer outside the mapped application.

The [timer tests](../reconstruction/thermal_timer_test.py) follow TIM4 setup through 64 interrupts to a heater update. The [tick tests](../reconstruction/thermal_tick_test.py) check both percentage updates, counter wrap and GPIO timeouts. The bed integral limits use the same arithmetic as the other heaters. Two regression cases check a signaling NaN and overflow during division.

The [serial driver](../src/f103/transfer_serial.c) constructs two 48-byte port objects. Tests compare the register sequence, queue setup and shutdown. The [transfer buffer](../src/f103/transfer_buffer.c) recognizes complete lines, filters status messages and drops an overfull line. The [status tests](../reconstruction/transfer_status.py) supply complete synthetic records and simulate the UART response.

The [home screen](../src/f103/display_home.c) draws tool values, bed readings, fan animation and status. The [image tests](../reconstruction/display_assets_test.py) use synthetic SPI data and palettes. They compare writes to both supported LCD controllers. The name buffer holds at most 51 characters plus a terminator. The C lookup stops when a name does not fit.

## RAM initialization and exit paths

The [startup records](../src/f103/scatter.c) clear 42,452 bytes at `0x200028b8` and initialize 10,422 bytes at `0x20000000`. The two intervening bytes retain their previous values. The initializer uses a 534-byte data stream at file offset `0x731fc`. No copy of that stream is in the source tree. Tests place these bytes in non-executable RAM and compare the two machines up to the third constructor. A separate test substitutes a constructor service and verifies completion of the table walk.

The [record tests](../reconstruction/scatter_test.py) check split ranges, overlapping copies, both count extensions, backwards references and base-relative output. The original uses R9 for the base. The C functions receive it as an explicit argument. If an output record cannot accept another byte, the original calls the [runtime exit handler](../src/f103/termination.c). The test intercepts the breakpoint in the emulator and checks three successive requests. This path does not return.

## Transfer, endstops and panel controls

The [packet tests](../reconstruction/transfer_packet.py) compare escaped data, timeouts, command mismatches and queue movement. The `--sd-retry-limits` option includes a 65,535-byte reply through a 1 KiB receive queue. The [update tests](../reconstruction/transfer_update.py) simulate file reads, serial progress, retries and shutdown. The [startup selection tests](../reconstruction/transfer_startup.py) check the selected file and rename result on a synthetic card.

The [endstop tests](../reconstruction/thermal_endstop_test.py) compare axis masks, direction, remaining steps and the hit counters for every indexed block. A probe contact saves and clears the remaining count. A three-tower positive limit during probing saves it and leaves it in the move. The [small Z step tests](../reconstruction/thermal_step_pins_test.py) compare direction changes, pulses and restoration of simulated pin levels. These checks do not measure electrical timing.

The [jog controls](../src/f103/display_jog.c), [pause and resume screens](../src/f103/display_job.c), [extrusion page](../src/f103/display_extrude.c) and [rate controls](../src/f103/display_rates.c) connect button releases to the event queue. The rate tests include the different upper limits used on increase and decrease.

## Reset and exceptions

The [reset code](../src/f103/platform.c) selects the internal oscillator first. It polls the external oscillator up to 1,280 times, then reads the ready bit again. If that bit is set, the code sets the flash latency and waits for the PLL and the clock switch. The [clock tests](../reconstruction/platform_test.py) check register order and both outcomes of that last read. A separate reset test uses the real RAM initialization with simulated constructors and a simulated application entry. It checks the exit value from that entry.

The [vector checks](../reconstruction/default_irq_test.py) require a linked function at every populated vector slot. The interrupt names follow the [STM32F103xE device header](https://github.com/STMicroelectronics/cmsis-device-f1/blob/master/Include/stm32f103xe.h). The stock NMI, HardFault, SVCall, DebugMonitor and PendSV entries return immediately. Three other faults and 43 unused peripheral handlers each branch to their own entry. The tests observe 16 consecutive visits and compare registers, RAM and the interrupt mask. These 51 simple handlers have separate rows in the tracker.

## Linear moves and step execution

The [linear move tests](../reconstruction/linear_move_test.py) check G0 and G1 with absolute and relative coordinates, inch conversion, retraction, cold extrusion, movement limits, feed rates and rotated axes. If the firmware rejects an absolute extrusion it can still update the logical E coordinate. A regression test checks how the original selects the integer limit after a nonfinite rotation. The coordinate save test waits for motion and checks the four stored coordinates and feed rate.

The [stepper interrupt](../src/f103/stepper_timer.c) selects the [delta](../src/f103/step_delta.c) or [linear](../src/f103/step_linear.c) queue. Tests include all eight slots, locked and warm-up records, ramps, sensor changes and completion. Both implementations halve the interval on completion. The linear branch shifts a signed value. The delta branch shifts an unsigned value. Comparison runs with and without RAM tracing check the result. The tests omit a write hook at `0x2000ce70` because that hook changes conditional execution in Unicorn 2.1.4. They still compare the final value and check the rate independently.

## Transfer input and panel data

The [receiver](../src/f103/transfer_receive.c) handles split headers, command lines and file uploads. The [DMA and polling tests](../reconstruction/transfer_poll.py) check channel 5, queue saturation, incomplete data and cleanup after a timeout. Simulated file transfers include reopening the files and checking their contents. The [heater page](../src/f103/display_heat.c) and [QR layout](../src/f103/display_qr_grid.c) use synthetic readings, messages and data. A 21 by 21 grid leaves 208 cells for payload bits.

## Application entry and print recovery

The [application entry](../src/f103/application.c) reads eight 256-byte EEPROM blocks. It uses the panel identifier and the byte at SPI offset `0x104e` to select the touch range. The [startup tests](../reconstruction/application_test.py) check both orientations of panels 9341, 8989, 1505 and 8552, plus an unknown identifier. They check both serial ports, touch argument order and the menu override. Values `0xa7` and `0xa8` select print recovery. Twelve cases run from reset to the application exit with simulated constructors and device services.

The [startup file reader](../src/f103/sd_resume_file.c) reads up to 100 bytes. The first match for each key supplies up to ten characters. A successful open sets the scan marker even if the read fails. C adds a terminator after the 100-byte buffer. The original does not define the bytes that follow a full unterminated record. The [tests](../reconstruction/sd_resume_file.py) include three linked restores and a simulated EEPROM bus.

## Arc moves and display output

The [arc code](../src/f103/arc_move.c) uses the recovered angle, length and segment routines. Separate [move tests](../reconstruction/saved_move_test.py) check the move target and the restoration of saved coordinates. The [display encoder](../src/f103/display_qr.c) has complete comparisons for 21 by 21 cells. For larger inputs the tests stop before grid placement. This entry remains partial.

## Stop requests and error handling

The [stop routines](../src/f103/stop.c) have two separate behaviors. The motor-only request sets bit 0 at `0x20002024` and disables the axes and extruders. A full stop also requests zero for every configured hotend and the enabled bed, then sets bit 3 at `0x20002025`. An existing full-stop latch blocks both requests.

On the path with no active SD print, the fatal routine waits for motion and calls the motor-only stop. The message says that the heaters are disabled. The [linked tests](../reconstruction/stop_test.py) check that the targets remain at 205, 215 and 65 °C. A separate full stop clears them. The original [fault and PWM tests](VERIFICATION.md#fault-handling-and-heater-outputs) also check simulated output writes. Do not use the message as evidence of heater shutdown. The active SD path stops at an unmapped service call in this reconstruction.

## Motion queue and command tests

The [queue planner](../src/f103/queue_planner.c) adjusts the speed limits in both directions. The [tests](../reconstruction/thermal_planner_test.py) check the eight ring positions, the 36,000-tick reserve, fixed edges and changes to the interrupt mask. The queue calculation ends with interrupts enabled even when it starts with them disabled. The [probe travel tests](../reconstruction/probe_travel_test.py) check the initial tower approach and the upper Z switch. A missed switch returns −888 and leaves the probe bit set.

The command tests count stock calls redirected into a C function separately from visits to the linked C entry. The latter include calls from other reconstructed functions, such as the planner calling the ramp code. Both counts exclude substituted services. Each column in [F103.csv](F103.csv) counts its own observations. Do not add them together.

## Serial commands and SPI writes

The [main loop queues](../src/f103/sd_loop_queue.c) handle saved scripts, manual leveling points and the separate G333 sequence. The [SPI tests](../reconstruction/sd_spi_setup.py) verify page boundaries, address wrap and a simulated readback. An aligned transfer of an exact multiple of 256 bytes sends a final empty page program command. The original also sends one for a zero-byte request. The test uses simulated registers and does not program any storage.

## Printer setup and the main loop

The [printer setup](../src/f103/printer_setup.c) configures the step, direction, enable and switch pins. The tests stop before the external call at `0x16ad4`. They check the remaining application code separately from `0x16ad8`. The [main loop](../src/f103/sd_main_loop.c) also has separate tests for the code after the external scan and recording calls. These tests compare recovery file writes, pause requests, command processing and the next loop iteration. Both functions remain partial.

## G33 survey and probe measurements

The [survey](../src/f103/survey.c) starts at the highest Y row. A rectangular grid needs 25 measurements. Delta geometry needs 21. It calculates the four corner values in the order 0, 20, 4 and 24. Each measurement goes directly to the unaligned settings table at offset `0x546`. A failed measurement leaves the earlier writes in place and correction disabled.

The [survey tests](../reconstruction/survey_test.py) check all 46 possible failure positions across the two geometries. Separate [probe tests](../reconstruction/probe_test.py) check repeated contacts up to 127 samples. The [result tests](../reconstruction/probe_result_test.py) check the reported position and measurement arithmetic. Switch inputs and motion completion are simulated.

## Cartesian motion and panel controls

The [Cartesian queue](../src/f103/cartesian_queue.c) uses the recovered single-precision multiplication for ramp calculations. The [tests](../reconstruction/thermal_cartesian_test.py) include 20 short moves with simulated TIM2 interrupts. For an inconsistent geometry setting the original reads a fifth distance from stack memory. The comparison supplies those bytes explicitly. This case does not establish a default value on a printer.

Separate checks cover the configuration report, leveling point selection, height controls, diagnostic screens and touch calibration targets. The two unsigned conversion tails use the intermediate registers of their callers. They have direct tests and are excluded from general command redirection.

## G command dispatch

The [G dispatcher](../src/f103/dispatch_g.c) selects 25 commands. The [direct tests](../reconstruction/dispatch_g_test.py) check the command arguments, output bytes, settings writes, order of service calls and final RAM. They supply motion, heating and measurement services. The command replay also runs the linked survey and probe code.

- G0 and G1 save the print position before checking the saved Z height. A skipped move leaves the command time unchanged.
- G4 uses seconds when both S and P are present. It still services the printer once at zero duration.
- G28 with E alone resets the extruder position. It does not home the three axes.
- G29 uses a three-point average. Failure at a point can leave leveling disabled. G30 requests one measurement. The low two bits of P control the start and end sequences.
- G100 checks each axis separately. Valid changes can reach EEPROM even when another axis exceeds 10 mm.
- G134 compares tools over three passes. The original uses arrays of six elements. The C implementation accepts the six available slots and returns early for a larger count or a reference outside that storage. The tests cover valid storage indices. No behavior is inferred for an out-of-bounds access in the original.

## Startup configuration and tower homing

The [startup settings](../src/f103/sd_config_defaults.c) use a check word at EEPROM offset `0x7fc` and a version at `0x5dc`. A new record writes the version last. If ten attempts to read the check word fail, the original stays in a loop. The [tests](../reconstruction/sd_config_defaults.py) compare the state at this loop. They also check the order of the field reads and writes. The optional bus test uses simulated EEPROM signals for all 481 bytes written and 424 bytes read.

The [configuration initializer](../src/f103/sd_config_init.c) stops before the external call at `0x3f6f8`. A separate test starts at `0x3f6fc`. It covers all 64 combinations of changes to the six offset fields. The SPI setup writes two commands in succession to the same address, `0x920`. The external request between the two tested sections remains unresolved.

The [delta homing routine](../src/f103/sd_home_delta.c) uses two approaches and signed 16-bit trim values. The [tests](../reconstruction/sd_home_delta.py) run both tower calculation modes. They vary switch states between writes and sample reads. Tool selection and motor motion use simulated services.

## Touch calibration, images and widget edges

The [five-point touch sequence](../src/f103/display_calibration.c) accepts readings from 51 through 4059. Failed geometry checks restart calibration. The saved Y values are in reverse order from the active values. Two [combined cases](../reconstruction/display_calibration_test.py) use the target drawing code and simulated SPI and LCD signals.

The [RGB565 adapter](../src/f103/display_image_method.h) routes the image method at table `0x73134` and its RAM copy to C. Tests use synthetic pixels. The three [widget styles](../src/f103/display_effects.c) have five callbacks each. The zero-width table at `0x72f48` contributes four separate returns and a branch to the client rectangle function.

## Delta motion and timer interrupts

The [delta producer](../src/f103/delta_producer.h) splits a move into queue records. Each record holds up to 22 segments in reverse order. The [command replay](../reconstruction/motion_trace.py) reads each Cartesian point at the start of the tower calculation. It compares all three signed changes with the resulting tower positions and checks the completed record against the original. The simulated consumer drains the queue at publication. The relative probe move has a separate producer without the upper clamp. Its final motion wait supplies the simulated probe contact.

A later invalid segment can leave earlier records in the queue. A tower change of 65,535 steps shares the failure code. With the scaling override active the original can read a previous stack word for the E distance. The wrappers preserve the observed offsets for the current Thumb frame convention. The tests set those bytes explicitly. A compiler change requires a new comparison.

The [linked tests](../reconstruction/thermal_linked_motion_test.py) run 262 foreground comparisons. Each machine also runs 2,944 TIM2 interrupts and 602 TIM4 interrupts. They share RAM with the foreground calls. The tests schedule interrupts at input polls. They check GPIO writes, both ring buffers, the endstops and heater faults. They do not model interrupt priority or elapsed hardware time.

In one fault case the next heater latch has zero duty on both channels. A new extrusion is suppressed. All 300 pulses of the previously queued extrusion still occur. These observations apply to the simulated stock sequence only.

## Probe plane

The [plane calculation](../src/f103/probe_plane.c) has [tests](../reconstruction/thermal_plane_test.py) for three contacts, grid measurements, failed contacts and degenerate points. In the stock application, an unknown method can report an error and return success with nonfinite coefficients. A missed contact can leave the probe bit set. The test compares these results with the original code.

## G32, homing and window movement

The [G32 tests](../reconstruction/thermal_g32_test.py) check 492 cases with a simulated plane and 96 with the reconstructed plane measurement. They compare the rotation matrix, Z height, movement limits, feed and storage decisions. Another 144 comparisons check the limit arithmetic. In particular, changing the operand order for two nonfinite height words can reverse the signed Z limit. The calculation now uses the same floating-point helpers and operand order as the original.

The [delta axis entry](../src/f103/sd_home_axes.c) requests all three towers even if only one axis was selected. It reports a missing maximum switch and still calls the homing routine. The [direct comparisons](../reconstruction/sd_home_axes.py) include 384 runs through that routine. The command replay supplies the homed coordinates at this boundary. It checks the rest of the G32 path, including the three simulated contacts.

The [window tests](../reconstruction/display_geometry_test.py) compare moves and resizing in a seven-window tree. The [focus tests](../reconstruction/display_focus_test.py) compare both parent notification paths, stacking order and child visits. The pointer at `0x5f104` identifies the additional child invalidation entry at `0x5f0b0`.

## M commands and SD requests

The [M dispatcher](../src/f103/dispatch_m.c) selects 80 command numbers. The [comparisons](../reconstruction/dispatch_m_test.py) check temperature waits, cancellation, fan control, motion, pin requests, configuration reports, storage and error paths. M665 processes the first matching primary parameter and then each selected tower. The write to EEPROM offset `0x371` saves settings without updating the kinematics. The pair of writes to `0x734` and `0x375` updates the kinematics before saving.

M20, M21, M22, M23, M24, M25, M27, M28, M30 and M32 call services outside the mapped application. Each comparison stops before the original call and at the named stop in C. The test checks the print state, path, mode where applicable, timer and RAM. It tests the M23 file name copy and the M24 and M25 menu transitions with separate post-call inputs. The other seven paths restore the stack and return immediately after the call. A block trace reached 871 of the 878 indexed block starts. It excluded those seven returns. The calls themselves remain unresolved, so the dispatcher stays partial.

## Connected startup, motion and display tests

[Early startup](../reconstruction/sd_startup_link.py) runs from main through the first configuration request. [Late startup](../reconstruction/sd_startup_resume.py) starts with its own inputs at `0x22c36` and runs to the first external request in the main loop. [Recovery](../reconstruction/sd_resume_link.py) follows a saved job through an actual FAT file on simulated media. These are separate runs. The startup services between the two runs remain unverified.

[Axis homing](../reconstruction/sd_home_xyz.py) and [homing order](../reconstruction/sd_home_cartesian.py) check each switch direction, tool offsets, restored temperatures and the final move. The [linked probe tests](../reconstruction/thermal_linked_probe_test.py) compare TIM2 step pulses during probe moves and G32. In the simulated one-step linear path a contact after six steps produces seven negative and six positive Z pulses. The delta path stops before that extra pulse. The [motion wait tests](../reconstruction/thermal_motion_services_test.py) exercise serial input, the step and heater timers, and SysTick during a move. The test schedules interrupts and does not measure real-time deadlines.

The [button](../reconstruction/display_button_test.py) and [progress bar](../reconstruction/display_progress_event_test.py) tests pass messages through the reconstructed window callbacks. The three bitmap method pointers at `0x59cd8` and a button release branch to `0x59210` identify four additional function entries.

The [manual leveling tests](../reconstruction/display_level_point_test.py) exercise forward and reverse visits to 21 points. They compare two moves per point and check the resulting mesh cells. The Q5 panel omits the four corners. On other machine geometries the original helper inherits coordinates in R11 and R4. The C helper takes them explicitly. The single-argument wrapper only handles the Q5 delta setup and remains partial.

## Print completion, recording and heater waits

The [print tests](../reconstruction/sd_print_link.py) feed commands from simulated FAT media through the receiver and dispatcher. At the end of a job the code sets the completion marker at EEPROM offset `0x44c` to `0xa9`. A separate lock can prevent removal of `1:/REC.TXT` while the job still reports completion. The [drain tests](../reconstruction/sd_drain.py) compare the motion and command loop and stop at both recording requests. The [retry tests](../reconstruction/sd_receiver_retry.py) also stop before the external call on repeated failure.

The [queue tests](../reconstruction/thermal_full_queue_test.py) fill all eight slots and service TIM2 and TIM4 while the ninth move waits. A move accepted before a heater fault can still enter the queue after shutdown. The next extrusion request is suppressed. The tests reproduce the observed order with simulated inputs. No heater or motor was connected. The optional `--sensor-curves` check compares all 65,536 input words on each of eleven curves in two acquisition modes.

The [display tests](../reconstruction/display_driver_test.py) check 63 method slots in 14 tables and route messages to all 33 window handlers. The [QR tests](../reconstruction/display_qr_layout_test.py) compare complete symbols through version 4. In versions 5 to 13, clearing or writing the grid can change the stored size or version. The tests stop before placing the data in those cases. The encoder remains partial.

## Restart and fault behavior

The [job close tests](../reconstruction/sd_job_close.py) compare the file handle and the completion path after retries. One retry sequence can leave the last 15 bytes unread. The [cold recovery tests](../reconstruction/sd_cold_resume.py) use 72 cases with three starts each. Each machine retains its own SD sectors and EEPROM. When a lock prevents deletion of the recovery file, the next start can select the saved job despite its completion marker. The tests use separate inputs at the known startup and loop boundaries.

The [heater startup tests](../reconstruction/thermal_startup_channels_test.py) check 11 profiles with blank, retained and damaged settings. The [fault tests](../reconstruction/thermal_linked_faults_test.py) compare queued motion, controller requests, heater outputs and recovery. During a wait, a command that passed its initial checks can write a new target after shutdown. The following control pass keeps both duties at zero in the tested fault cases. A general fatal stop without a heater fault can leave the targets and PWM active. The tests preserve these differences.

The [action tests](../reconstruction/display_action_sources_test.py) follow menu selections to the outgoing file requests. The [continuation tests](../reconstruction/display_request_blocks_test.py) enter the later blocks with separate inputs. No external operation or return value is inferred. The [overlay tests](../reconstruction/display_overlay_test.py) exercise the remaining display callbacks during clipping and painting.

## SD settings parser

The [mapped parser](../src/f103/sd_config_tail.c) has three independent sections. The [comparisons](../reconstruction/sd_config_tail.py) supply the file object in R4 and use R5, R6 and R7 for the EEPROM mirror, machine settings and display settings. These inputs agree with the known storage and field layouts. No prologue establishes them in this part of the file. The tests execute all 390 indexed block starts. This does not establish every possible branch result.

| Offset | Visible operation | Limit of the comparison |
| --- | --- | --- |
| `0x8004` | Search for an inherited key, skip 21 bytes and copy a padded 96-byte value | The test supplies a synthetic key because the original text is unknown. |
| `0x8084` | Search for 31 visible keys, convert values and update settings | Seven branches after the screen option leave the application. We stop at each boundary. |
| `0x9538` | Close the input, remove the old destination and rename the input | This section starts with its own file handle and path pointers. |

The parser searches the entire supplied line once per key. A match does not end the search for other keys. Numeric fields omit spaces and tabs. Command and message text retains them. The first coordinate of each endstop pair stops at a comma or a space. The second stops at a carriage return, line feed or `#`. Temperature presets store floating point values in RAM and truncated integers in EEPROM. The screen option reads two hexadecimal digits after skipping one character past the initial zero.

File tests compare the close, unlink and rename requests, including failures. Separate tests operate on FAT12, FAT16 and FAT32 media with missing, existing and locked destinations. All media and storage devices are simulated. The earlier configuration request, line reader and return from the external branches are still unresolved. This code is not an SD configuration installer.

The [power interruption tests](../reconstruction/sd_restart_fault.py) compare recovery after sector writes and failed transfers. The [heater tests](../reconstruction/thermal_startup_defaults_test.py) use the C initializers and restart from the resulting EEPROM data. The [screen tests](../reconstruction/display_setup_test.py) check the transition to manual leveling and back with simulated graphics and touch.

## Panel startup, file transfers and serial motion

The [independent panel test](../reconstruction/display_panel_linked.py) checks startup and navigation with a simulated 0x9341 panel in both orientations. It uses synthetic resources and simulated services. The same 56 calls run in the full comparison. The [menu checks](../reconstruction/display_menu_paths_test.py) cover additional window paths, including synthetic callback cases.

The [recovery read tests](../reconstruction/sd_cold_fault.py) include a second startup after each injected read failure. The [upload](../reconstruction/sd_uart_upload.py) and [fault](../reconstruction/sd_upload_fault.py) tests combine USART1 interrupts, DMA, file services and a simulated SD card. In 48 failed-close cases the application reported 1,025 bytes and success. The handle stayed locked and the file was empty after remount. A separate close attempt recovered the data in 36 of those cases.

The [motion](../reconstruction/thermal_startup_motion_test.py) and [wait](../reconstruction/thermal_startup_waits_test.py) tests send commands through USART3 after startup. They exercise the timers during command processing, including a heater shutdown while an extrusion finishes. The interrupt schedule is an input to the tests. The results describe that schedule only.

## Connected reset and serial commands

The [board test](../reconstruction/board_link.py) starts at the reset vector. It runs the reconstructed startup, serial constructors, configuration, planner, timer setup and command loop on one machine. It repeats the same inputs on the original code. A second boot uses each machine's own EEPROM. Tests cover both the default Cartesian settings and a delta profile. The delta test changes the drive selector to 3 at the configuration request. Other settings start at their compiled defaults. This is not a full Q5 calibration profile.

Four [call sites](../src/f103/boundaries.h) have no mapped implementation. Only the connected test resumes those paths. The original machine stops before each transfer and continues at the next visible instruction. The C test supplies the same input at `openq5_resume`. These test responses do not establish the behavior of the original services.

| Request | Test response |
| --- | --- |
| Third constructor | No change to memory. Run the separate serial constructor next. |
| Configuration file | Retain compiled defaults or select delta motion. |
| Print setup | No active print. Continue with timer initialization. |
| Print poll | No card event. Deliver console bytes through the USART3 interrupt. |

The tests also simulate the EEPROM, three serial flash reads and three display operations. They supply register replies to the card, clock and ADC code. The original flash is absent from the C machine. The interrupt schedule includes two groups of 250 SysTick calls during the wireless startup wait. After a move the test services the timer handlers in deadline order until the movement queue empties. This does not measure instruction time, preemption or the actual pulse widths.

The two programs compare peripheral and service events, all 2 KiB of EEPROM and RAM through the end of the zero-initialized section at `0x2000ce8c` after reset and after each command. The compiler uses a different stack layout. The [saved results](../reconstruction/board_reference.tsv) let `--self-test` check the same states without any original code. The connected reset column in the function list counts C entry visits, excluding substituted functions. A visit can exercise just one path of a partial routine.

The [display resource test](../reconstruction/display_resources_linked.py) uses synthetic text, fonts and computed QR coefficients. The [serial transfer](../reconstruction/sd_uart_send.py) and [fault](../reconstruction/sd_send_fault.py) tests use generated files and simulated peer replies. The [missing sensor tests](../reconstruction/thermal_missing_sensor_test.py) stop before the unavailable read. None of these fixtures supplies a missing sensor table.

## Stock configuration file and storage

The [file test](../reconstruction/sd_profile.py) reads the verified 10,598-byte configuration file from a local Q5.zip. It writes the bytes to separate FAT12, FAT16 and FAT32 media. It opens each copy and reads it back in chunks of 127, 512 or 1,024 bytes. All 305 lines enter the mapped parser blocks with explicit line boundaries. The test supplies the inherited register state and the two names for the final rename. It reopens the renamed file and checks every byte. The 918 block comparisons are separate from the function totals.

Each pass records 20 EEPROM writes, 12 EEPROM reads and five serial flash writes. The orientation line with `:0xEE` gives the byte `0xee`. The later line with whitespace and `1` does not match that branch. The test covers the visible parser fragment. The earlier keys, file selection and original line reader still need evidence. The test does not change the mesh size.

The independent [filesystem](../reconstruction/sd_independent.py) and [resume](../reconstruction/sd_independent_resume.py) tests cover 48 sessions with generated FAT volumes. The [SPI display](../reconstruction/display_flash_linked.py) and [network menu](../reconstruction/display_network_linked.py) tests use simulated devices and generated resources. They need no network connection. The [digital sensor](../reconstruction/thermal_digital_fault_test.py) and [PID](../reconstruction/thermal_pid_restart_test.py) tests compare faults, tuning and saved coefficients after restart. Add `--pid-cycles` to the stock comparison to run all timer intervals during tuning.

## Serial stop observation

In the [serial input test](../reconstruction/thermal_board_incoming.py), the simulated UART received `M112`, `M105` and a move during a wait for the hotend or bed. Both machines echoed all three lines. The command queue retained the input until the wait ended. At the next poll the notification ran. The mapped notification at offset `0x14b60` branches to a single return at `0x0f04e`. The interpreter acknowledged the command and then printed `Unknown command:M112`. Both targets remained active. One output duty stayed at 255. The next queued move produced 90 simulated extruder pulses.

The [device test](../reconstruction/board_devices.py) checks a separate `M112` outside either wait. The temperature reports before and after the command match. The tool and bed target fields retain 185 and 55. This result is limited to the mapped code under the four simulated service responses. The unknown print poll, physical outputs and printer behavior remain unverified. These tests make no change to the command interpreter.

## Devices from reset

The [device test](../reconstruction/board_devices.py) runs the EEPROM, serial flash and panel drivers from reset. The [EEPROM model](../reconstruction/eeprom_device.py) reads PB6 and PB7 transitions. It decodes the page, address, repeated start, data and acknowledgements. The simulated flash checks chip selection, SPI traffic and DMA requests. Both programs use generated graphics and a simulated LCD. The first boot reads 3,028 bytes and writes 1,080 bytes through the EEPROM bus. The restart reads all 2,048 bytes without a write.

A scale change to 81.25 steps per millimetre survives `M500`, a second change, `M501` and restart. In this synthetic delta profile the move first reports X 41.00, Y 42.00 and Z 6.000. The first position report after reloading the changed scale gives X 44.92, Y 49.85 and Z 9.923 without a new move. This is a comparison of the coordinate calculations, not a calibration measurement.

The [touch test](../reconstruction/display_reset_board.py) changes language through the touch controller and checks the selection after restart. Additional tests cover [motion and faults](../reconstruction/thermal_board_test.py), [PID tuning](../reconstruction/thermal_board_pid.py), [saved gains](../reconstruction/thermal_board_gains.py), [idle timeouts](../reconstruction/thermal_board_idle.py) and the [SD diagnostic](../reconstruction/sd_card_diagnostic.py). Reset coverage combines the entry counts of the connected runs. A simulated function contributes no visit. Direct comparisons and connected visits have separate columns.

## Manual leveling inputs

The [point wrapper](../src/f103/display_level_point.c) narrows the point number to a byte and transfers control to the grid visitor. Its explicit input record represents four preserved ARM registers. Outside geometry 3 the visitor takes X and Y from R11 and R4. Indices above 24 can retain a column and row from R9 and R7. The [tests](../reconstruction/display_level_point_test.py) check every byte in four geometries, including wraparound when the next corner would have index 256. The panel calls the wrapper without a record. That path accepts defined delta points only. The caller remains partial. Neither entry is suitable for direct binary redirection with the C calling convention.

The [GPIO tests](../reconstruction/ports.py) check 5,400 requests from both mode functions. With a mode above 6 the original reuses two stack bytes. Pin 89 has a zero port and mask. The tests stop at simulated clock and port requests. The six C entries reject pin 89 and the mode functions also reject unknown modes.

## SD commands, recording and restart

The [M command tests](../reconstruction/sd_command_service.py) supply replies to M20, M21, M22, M23, M24, M25, M27, M28, M30 and M32. The 720 comparisons cover card status, path selection and changes that the caller can see after a request. M23 copies the name after the call. M24 and M25 read the active flag again before they change the page and timer. The [drain tests](../reconstruction/sd_record_service.py) check 180 combinations of the recording flag, command type, debug level and queue state.

A [serial test](../reconstruction/board_card.py) sends 16 lines from reset. The fixture sets the recording flag on M28 and clears it on M29. During recording, G1 and M106 reach the record request without executing. M23 JOB.GCO selects `1:/JOB.GCO`. With M23 1:/PET.GCO, the receiver treats the colon as a separator. The first request contains `1:/1` and the next pass consumes the remaining nine bytes. The tests compare the requests and subsequent application behavior. The missing services still need implementations. No file format is inferred from these replies.

The [mount](../reconstruction/sd_board_mount.py), [recovery](../reconstruction/sd_board_resume.py) and [interrupt](../reconstruction/sd_board_irq.py) tests provide drive registration as a separate input. They use generated FAT12, FAT16 and FAT32 media. The interrupt test delivers 930 SDIO interrupts over 140 starts and injects 64 transfer failures. The [device test](../reconstruction/sd_board_devices.py) retains sectors and EEPROM contents across three starts. It compares 8,231 EEPROM byte accesses. A failed data read after a successful open still sets marker `0xa8`. A successful read on the next start restores the saved Z, fan and rate values.

## Additional panel and timeout observations

The [identifier tests](../reconstruction/display_identifier_board.py) take the 20-byte status field through the panel. Of 665 [test inputs](../reconstruction/display_qr_field_linked.py), 418 produced a version 1 symbol, 246 produced version 2 and one produced no symbol. All 246 larger draws overwrote generator pointers. The large QR paths remain partial.

The [timed motor tests](../reconstruction/thermal_board_disable.py) compare the order of the simulated pin writes. When the M85 timeout occurs during M99 X Z S1, the shutdown disables all motors. M99 then restores the selected X and Z pins. The stop latch stays set and the following M84 issues no motor writes. These results describe the test inputs and simulated devices only.

## Service requests and replies

The [service list](F103-services.csv) uses the file offsets of the visible call instructions. The [coverage check](../reconstruction/service_coverage.py) compares the list with the direct calls in the application index. It also checks the indirect constructor call when the loader reaches the third table entry. A row is a call site. The same service can have several rows. Other indirect transfers can still need review.

On the original machine each test stops before the call, supplies the agreed state and advances to the following instruction. On the C machine it returns through [openq5_resume](../src/f103/boundaries.h). The tests compare the subsequent events and memory on both machines. The two reply columns count only the direct comparisons and the [serial card test](../reconstruction/board_card.py), respectively. Other board scenarios do not add to these columns. A missing row or a caller with no reply in its assigned test fails the full run. A supplied reply does not verify the missing service.

The [caller tests](../reconstruction/storage_replies.py) cover repeated retries and cancellation after failed reads, a missing path and the byte `0xff`. They compare the SD controller commands and directory state on six generated cards. Page tests supply skipped records, names, folders and end markers to all three scan sites. Confirmation tests check which return values lead to another request, a recovery seek or a page change. The active fatal-stop path still issues the motor-only stop after the supplied reply. Its serial text says the heaters are disabled, but the tested targets remain set.

The [recovery touch test](../reconstruction/sd_board_touch.py) reaches the print request from the pause page with file input still inactive. The [completion test](../reconstruction/sd_board_complete.py) then supplies the file activation separately. Four commands from the retained file reach dispatch. The [wake test](../reconstruction/display_wake_board.py) checks that the first short contact restores the screen without pressing a button. The [identifier route](../reconstruction/display_qr_routes_board.py) also checks a delayed first draw.

## Interrupted heater settings saves

The [GPIO EEPROM test](../reconstruction/thermal_board_eeprom.py) records the byte writes made during hotend and bed calibration. The [interruption test](../reconstruction/thermal_board_interrupted.py) restarts from each of 52 distinct byte images and then from the 24 distinct repaired images. The reset matrix uses a byte-array EEPROM. The two source runs use the signal-level device. A simulated interruption occurs only between completed byte writes.

In 49 cases the stored checksum is invalid. The tested delta startup restores the factory heater records and writes a new checksum. It retains bytes 3 through 72, even if a write changed only part of a motion value. All 24 repaired images pass the next startup check without another write. The comparison covers the stored bytes, live gains and the response to a temperature sample.

## Application data

The [data map](F103-data.csv) covers the 89,702 bytes outside the indexed instructions, the three parser fragments, the vector table, literal pools and branch tables in the mapped application. All ranges use file offsets with exclusive ends. The report contains offsets, lengths and roles only.

The [checks](../reconstruction/application_data.py) establish a structural role for 74,394 bytes. They follow the five font descriptors and 437 proportional font ranges, check 596 display labels, and recompute 32 QR parity generators. They check the lengths and addresses of the available temperature curves, the 89 GPIO descriptors, the FAT uppercase arrays, and the startup and callback tables. The presence of 40 QR layouts in flash does not establish that the display can draw all 40 sizes. These checks do not provide font artwork or translations for a new build.

Another 13,142 bytes look like terminated text at addresses used by the code. Their individual meanings still need confirmation. The other 2,166 bytes include many small gaps. They remain unclassified. None of these counts gives the amount of flash available for a patch.

The [settings check](../reconstruction/settings_catalog.py) creates a local `build/reconstruction/settings.csv` with key names, line numbers, marker offsets and the observed search order. It omits values and comments. The supplied profile has 177 records and 176 distinct names. There are 182 aligned marker names in the mapped data. The two sets share 167 names. The visible parser looks up 31 markers in the same order in both programs. Of these, 23 occur in the profile. A matching name alone does not establish a setting's format or behavior. For example, lines 298 and 301 have the same screen orientation key. Only line 298 matches the full `:0` marker.

## Link a test service in C

The [default service](../src/f103/boundaries.c) occupies its own member of the ARM library. Its return value stops a caller at a missing service. To supply a response, the test linker can accept one C source that exports only `openq5_resume` with the [declared signature](../src/f103/boundaries.h). The linker puts this object before the archive and checks for undefined symbols. It produces `serial_provider.elf` and `profile_provider.elf` separately from `compare.elf`. All these files use emulator addresses.

The [serial test provider](../reconstruction/serial_provider.c) supplies the profile selection, startup acknowledgements and recording state for one 16-command scenario. The C program makes ordinary calls and returns. The test pauses it at poll requests to deliver serial input. It never writes the C return register to simulate a response. The [comparison](../reconstruction/provider_test.py) checks the requests, serial output and machine state against the same input sequence as the ordinary card test. This adds no recovered service to the function count. The provider has no storage backend.

Use `--jobs 4` with a full comparison or `--self-test` to run independent board simulations in separate processes. The default is one process. The workers read the same linked program, run different scenarios and report separate counts for starts, commands, interrupts and entries. The direct function comparisons and command replay still run in order.

## Home screen temperature

The [profile test](../reconstruction/thermal_board_profile.py) checks 29 values against the supplied Q5 configuration file. It puts these values in a retained EEPROM image and resets the simulated controller. This bypasses the missing file reader. The test uses a type 1 sensor, a 175 °C minimum and 367 extruder steps per millimetre. The [display test](../reconstruction/thermal_board_display_temperature.py) also checks the unconfigured defaults.

When the fractional part is at least one half, the home screen code adds one degree to the live reading when it prepares a label. The first update can add two degrees. A later update adds one. The next control sample replaces this value. Both the serial report and the extrusion check can use the changed value before that sample.

At a constant filtered input of 684, the serial reading is normally 174.88 °C. At the fifth and fifteenth service intervals it is 176.88 °C and 175.88 °C. A relative 0.1 mm extrusion request produces 36 simulated pulses at each of those two intervals. It produces none at the four other test points. At 700 the first update alone lets the request proceed. At 701 the reported value of 173.50 °C is just below 173.5 in memory and neither update changes it. The original code and the reconstruction agree. These results describe the tested paths and timing in the emulator. No hardware test or correction is included.

## Settings from a generated card

The [reader fixture](../reconstruction/profile_provider.c) links the [visible parser](../src/f103/sd_config_tail.c) to the C file system. The fixtures are separate from the default application link. The compiler builds the three known parser fragments as ordinary C functions. They remain outside the 962-entry count because the original starts are missing.

The reader uses 128-byte reads. It accumulates a line through LF, adds LF to a final unfinished line, and supplies a zero-padded 1,024-byte buffer with an initial counter of zero. It rejects embedded NUL or a line longer than 740 bytes including LF. These are test inputs chosen for the recovered fragment. The missing reader's limits are unknown. An absent file leaves the defaults in place. The fixture closes the file without renaming it. It does not apply the screen result or the unknown address field. Earlier successful settings can remain if a later record fails.

The [tests](../reconstruction/profile_provider_test.py) check missing, empty, long and interrupted inputs. They exercise split markers, an unterminated last record, repeated keys, signed probe coordinates and mixed text and numeric settings on FAT12, FAT16 and FAT32. With the local archive, the tests compare the C reader with 305 individual calls into the original Q5 parser fragment. The supplied profile gives 20 EEPROM writes, 12 reads and five SPI writes. Each comparison checks the event order and contents as well as the final settings, mirror and EEPROM.

Three C reset tests also run the reader before the first serial command. The first retains radius 80 with no file. The second gets 92 from the synthetic file. The third uses the local archive and gets 86. All three execute `M114`. The no-archive run includes the first two. The constructor, print setup and polling have explicit acknowledgements. This test leaves the initial motion mode unchanged because the recovered 31 keys do not include drive selection.

## Polling and panel results

The [poller](../src/f103/display_print.c) now takes the value inherited in R4 as an ordinary C argument. Its callers at `0x105d6`, `0x28ecc` and `0x308cc` pass different values. The [queue tests](../reconstruction/display_action_sources_test.py) use all 113 supported actions at four head positions per site, including wrap, a skip record and the empty state. A separate [caller test](../reconstruction/display_poll_callers.py) enters the main loop, receive retry and PID tuning code. With a queued action 1111 and a zero correction the original writes +1. The previous C code wrote −1. These edit actions are injected. None of the 38 observed panel IDs needs the inherited value.

The [manual adjustment test](../reconstruction/thermal_board_manual.py) checks a second startup using the first startup's EEPROM image. The defaults 260 and 120 are stored as integers. Restore places those same bits in fields read as floating-point limits. In this test, a one-degree increase that originally produced targets 181 and 51 then produces values reported as zero. This applies to the tested panel path with no settings file response. The separate serial limits still work in the profile test. The omitted portion of the file reader could affect the result.

The [print screen test](../reconstruction/thermal_board_print.py) also reproduces the live temperature change with commands from SD. The [jog test](../reconstruction/display_jog_board.py) checks a different effect of rounding. At 400 steps per mm, a positive 0.1 mm request plans 40 steps. The return move truncates to 39. The serial report shows 0.003 mm while the screen shows 0.00 mm. The panel test uses the startup defaults.

### File selection and print controls

The [C browser](../reconstruction/browser_provider.c) is a test replacement for the missing scanner, selector and start service. It uses the reconstructed FAT implementation. It counts directory records, including rows that the filter skips. It reads a long name when present. Its test filter accepts folders and the extensions `.g`, `.gco` and `.gcode` in either case. The path limits are 99 bytes for a folder and 98 bytes for a job. The dialog reserves room for a line break and a terminator. The ten level records include the root. These choices do not establish the original file filter.

The [browser test](../reconstruction/browser_provider_test.py) sends touches and observes 176 scanner calls in seven starts. It does not write the results of those calls. On FAT12, FAT16 and FAT32 it opens the selected job, starts input, records the move and observes end of file. Removing the job before confirmation prevents activation. Short reverse pages put the remaining names in the high slots. The test removes six, seven or nine of ten jobs, then checks the label order and reopens the first visible file. The [paired test](../reconstruction/sd_board_reverse.py) also checks the effect of supplying names in the low slots. That arrangement leaves old paths on screen.

The [job comparison](../reconstruction/sd_board_job.py) separates a touch request from the service that would act on it. Pause and Resume can keep the same handle and both file positions. A Stop touch sets a request at the end of the current iteration. Without a response the application reads another move on the home page. Completion writes marker `0xa9`. The Options touch closes the handle. A second selection needs a fresh logical offset and history pointer as well as an open file. The [C browser control test](../reconstruction/sd_provider_job.py) checks 39 file commands, an empty file and a retained lock. It supplies explicit pause, resume and stop responses after observing the requests.

The [recovery test](../reconstruction/sd_board_restore.py) checks the automatic and confirmation paths on a fragmented FAT32 job. The caller seeks to byte 512, finds the matching command and rewinds to byte 1,021. On Stop during a recovered pause, the application deletes the recovery file. With only an inactive input and file close, the EEPROM marker stays at `0xa8`. A subsequent simulated reset offers recovery again or opens the job in the paused state. The missing service may perform further cleanup. Keep this case separate from observations on a physical printer.

### Identifier screen and motion state

The [idle screen test](../reconstruction/display_identifier_span_board.py) observes the first draw with a generated identifier and a version 2 QR symbol. The reconstructed placement loop and the original modify 16 bytes before the grid. These include the motion queue head and total. Both fields start at zero. The move count stays zero. A cached refresh does not place bits again. No move or stepper interrupt follows this test. The [direct checks](../reconstruction/display_identifier_span_linked.py) use both identifier encodings. The version 1 control keeps the preceding bytes unchanged. The shared build retains the observed write order for comparison. This behavior blocks use on a printer.

### Settings evidence and tool selection

The [controller settings](../reconstruction/thermal_board_config.py) and [motion settings](../reconstruction/thermal_board_axes.py) tests check 56 key names, their Q5 profile values, startup fields, storage locations and consumers. Four drive limit names occur only in the profile. The tests supply live values at the reader boundary. They do not establish how the original reader handled a line. On a blank EEPROM the initial save takes place before the delta setup copies Z settings to the two other towers. A later `M500` saves the effective values.

The [tool change test](../reconstruction/thermal_board_scripts.py) checks two tools in Cartesian and delta mode. Both installed default scripts represent the same empty string. The C interpreter recognizes that specific token without reading stock flash. Ordinary RAM scripts still run through the line interpreter. The [arc queue test](../reconstruction/thermal_board_arc_queue.py) changes sensor input during a 31-segment move. When the sensor recovered after 13 cold segments, one segment requested 166 extruder steps. With two sensor faults the total stayed at 118 of 367. These are simulated controller results.

### Independent direct comparisons

The `--jobs` option also runs direct comparisons in separate processes. Each test suite starts with fresh RAM, peripheral registers and counters. The runner combines counts by function and by service call site. A cross-check of the original 242 suites matched the earlier sequential run. The optional extended tests stay separate from the published comparison counts.

### Combined OpenQ5 services

The [application service link](../src/services/application_services.c) runs the same 962 C entry points with a single set of replacement services. The build produces `application_services.elf` at the emulator address. Both test modes build it. The comparison build still stops at the original call sites. Neither build is a printer image.

The [service list](F103-services.csv) separates supplied test replies from calls to the OpenQ5 services. The last two columns show how often the combined tests reached each request from reset and whether the original service body is available. The third constructor receives an acknowledgement. A poll counts once when the emulator pauses at entry. Returning to execute that instruction does not add a visit. These visits do not change the count of verified rewrites.

The [reader](../src/services/settings_reader.c) registers drive 1, reads `robin_nano_config.txt` in 128-byte blocks and leaves the file in place. It runs the 31 visible checks and adds [111 field mappings](../src/services/settings_fields.c) inferred from names, storage and consumers. The [tests](../reconstruction/application_service_test.py) check 118 of those fields, including seven in the visible code. They compare the EEPROM mirror, writes and SPI activity with a separate run of the 31 checks. OpenQ5 accepts complete decimal values and rejects numeric overflow on the added fields. The original framing, conversion rules, file lifetime and other keys remain unknown. There is no general validation of printer limits.

With blank EEPROM and no file, the simulated axes used 78.74, 78.74, 400 and 90 steps/mm. With the supplied Q5 profile, startup selected delta motion, 80, 80, 80 and 367 steps/mm and a minimum extrusion temperature of 175 °C. Both runs started from the reset vector. The test did not set the motion mode in RAM.

### Grid settings on the card

The [grid test](../reconstruction/grid_service_test.py) sends `G32 S0` and `G33` after startup. It checks every requested contact coordinate. Travel, homing, switch inputs and probe contacts are simulated. The last row uses the Q5 file from the local archive.

| Profile | `BED_LEVELING_METHOD` | `BED_LEVELING_GRID_SIZE` | `cfg_G33_delta_radius` (mm) | G32 contacts | G33 contacts |
| --- | ---: | ---: | ---: | ---: | ---: |
| Generated square | 1 | 3 | 86 | 9 | 21 |
| Generated square | 1 | 5 | 64 | 25 | 21 |
| Generated triangle | 0 | 5 | 86 | 3 | 21 |
| Q5 2.5 | 0 | 5 | 86 | 3 | 21 |

Method 0 uses three stored probe positions. Method 1 uses the grid size. The delta `G33` path reports 25 entries and skips physical contact at the four corners. A smaller radius moved the contacts closer together. Changing the number of `G33` contacts needs a separate firmware change.

### Job controls in C

The [print service](../src/services/card_job.c) handles listing, mount, release, selection, start, pause, progress and direct start. The [command and touch tests](../reconstruction/card_job_test.py) run a 157-byte file and inspect file position, locks, timer state, menu requests and dispatch. A touch pause keeps both offsets. The poll handles Stop before the next file read. At byte 140 the next two polls dispatch no further command. A refused selection restores the current path before the mapped caller copies it. The auxiliary port accepts a drive prefix. The primary port still treats a colon as a separator.

In the [recovery test](../reconstruction/recovery_service_test.py) the OpenQ5 poll sets the completion marker to `0xa9` on Stop when a recovery record is pending. With the same simulated EEPROM and sectors, the next reset reaches the home screen without a recovery prompt or active job. This is an OpenQ5 choice. The original service is unavailable.

### Power and filament inputs

The [input tests](../reconstruction/thermal_board_power.py) use the two original input timers and scheduled interrupts. With the simulated temperature at 25 °C, both builds still reported targets of 190 °C and 55 °C and duties of 255 after `M81`. The automatic power-off flag controlled the screen. The simulated power-loss and filament inputs changed the print or pause state and retained both targets on the next report. These tests supply an inactive print poll and have no open job or physical power module. They do not establish that physical power was removed. This remains an open release issue.

### Return paths for the remaining functions

The [partial function review](F103-partials.md) records each missing effect. The [service audit](../reconstruction/service_coverage.py) compares the destinations of the 27 visible direct calls. There are 16 distinct destinations. For example, setup, M21 and action 1017 have the same destination. The poll inside a read retry matches the poll in the main loop. The comparison uses the operands at the call sites only. No bytes from the unavailable destinations are needed.

The constructor wrapper at `0x72f90` returns the next record address in R0. It saves that address in R4 before running the constructor table. The [return tests](../reconstruction/startup_services.py) check 32 input and reply combinations through the fourth constructor. They change the caller-saved registers and supply a write to each of two memory areas. Serial setup clears one area and leaves the other intact. The actual actions of the third constructor remain unknown. The same test module checks 48 configuration returns and 64 printer setup returns with the original call frames.

The [active selection comparison](../reconstruction/sd_board_capture_reselect.py) starts one job and offers a second name at byte 9. The original continuation copies the name even if a service keeps the first file open. A failed read can then reopen the second file at byte 512. The tested OpenQ5 response restores the name of the current file before the copy. [Active and auxiliary selections](../reconstruction/sd_provider_paths.py) and [paused selections](../reconstruction/sd_provider_paused.py) check the next command, both file positions and the open handle on FAT12, FAT16 and FAT32.

The [recording comparison](../reconstruction/sd_board_capture_replay.py) observes the command at the record call. It uses a separate test frame to write the line and one LF. The 528-byte file crosses a sector and cluster boundary. A fresh reset replays all 13 commands on each of three file systems. The test checks the line bytes, parsed fields, fan output, history and completion marker. The missing original writer could use a different format.

### Active print, retry and recording services

The [active print test](../reconstruction/fatal_service_test.py) runs a file that reports a fatal error. With a close-only service the targets remained at 190 °C and 55 °C and both duty requests were 255 after clearing the error. The [OpenQ5 service](../src/services/card_job.c) now calls the existing heater target clear function before it closes the file. The test checks the targets and both duty requests at the close, the pin reset writes during a simulated 10 mm lift, and the temperature report after the error is cleared. It also checks that the next file command does not run. This policy applies to the active-file call only. The original service is missing. The issues with `M112`, `M81` and the display remain open.

The [retry checks](../reconstruction/sd_provider_retry.py) run the same C poll at the normal print call and after a read failure. [A missing file](../reconstruction/sd_provider_missing.py) can leave a paused job with no file handle. OpenQ5 consumes a refused Resume request once and retains the original name if a new selection fails. The [recovery checks](../reconstruction/recovery_service_test.py) now cover both a file found at startup and a job restored after removal and reinsertion. Both pause at byte 1,021. A confirmed Stop removes the recovery file in these tests. The next reset uses the same media and returns to the home screen.

The [recording service](../src/services/card_record.c) handles `M28`, each line, and `M29`. It stores the receiver text up to the first zero byte and appends LF. The [write and playback test](../reconstruction/record_service_test.py) writes 528 bytes on each of FAT12, FAT16 and FAT32, resets, starts the file with `M32` and checks all 39 commands. It then deletes each file with `M30` and checks that playback fails. The test uses the C file system and simulated card sectors. A failed write must keep consuming the upload as file data so that its remaining lines do not run as printer commands. The [retry checks](#upload-and-settings-errors) cover directory errors and short writes.

### Evidence for the display, temperature and pin limits

The [QR comparison](../reconstruction/display_qr_writes_linked.py) checks intermediate counts and store order. The extended run covers 665 status fields and 1,096,758 stores. It includes a repeated call after restoring RAM. The identifier screen still changes motion state. The [action](../reconstruction/display_card_requests_linked.py) and [dialog](../reconstruction/display_job_requests_linked.py) comparisons check the registers and state seen at the external calls and after each supplied response.

The [caller list](../reconstruction/thermal_partial_callers.tsv) records 234 direct calls to the seven temperature and pin entries and the common GPIO helper. The [audit](../reconstruction/thermal_partial_audit.py) checks the addresses and branch targets against the mapped application. The three C observation models in `reconstruction/` compile separately. They calculate conditional results in RAM. They are never linked into the printer application.

* The [six unsupported sensor types](../reconstruction/thermal_sensor_gaps.py) select three tables with no data. If both loads complete, the zero length leads to a zero result. This supplies no temperature calibration. The C application stops before the first load.
* With pin 89, [both mode functions](../reconstruction/thermal_pin_gaps.py) request a peripheral clock write with mask `0x20202020`. The zero pin mask prevents a port access. The data functions depend on a bus response at a low address. The C application rejects pin 89.
* For an [unknown mode](../reconstruction/thermal_mode_gaps.py) the original code uses two bytes left on the stack. The C application rejects the request. The helper loads the speed as a signed byte at `0x2a86a`. The C descriptor now has the same signed field. The direct test checks all 128 high byte values at 16 positions in three driven modes. At the observed supported call sites the speed is 3 or ignored.

Use `--partial-limits` with the stock comparison for the extended checks. It adds 131,072 conditional sensor observations, 175,394 mode observations and 1,331 panel calls per build. These checks stay outside the published comparison counts. A supplied load, a conditional bus result and an intentional C rejection give no evidence that the hardware would respond the same way.

### Coverage of the 20 partial functions

The [block report](F103-partial-blocks.csv) lists the original instruction addresses reached by the direct tests. The [collector](../reconstruction/partial_coverage.py) records the first address of each mapped block. It counts a function only in suites that call it directly. The tests reached 3,593 of 3,622 starts. The 29 remaining starts are in the QR encoder. Visiting an address does not verify each branch, the result of a peripheral access or an unavailable service. All 20 functions remain partial.

The [extra setup cases](../reconstruction/startup_services.py) supply two results of homing. They exercise the conditional survey move at `0x169d8`. The [settings transition test](../reconstruction/thermal_config_transition.py) checks the EEPROM widths, script marker and defaults before and after the missing call. The [address fragment test](../reconstruction/thermal_config_address.py) supplies one candidate key in RAM for 222 comparisons. Its spelling and length match a nearby literal. The register value at the missing entry is unknown. These comparisons do not establish which key the reader used.

The combined C service tests visit 26 of the 28 sites in the [service table](F103-services.csv) from reset. The [separate drain test](../reconstruction/sd_provider_drain.py) enters the other two on a separate stack after reset. It checks 69 passes across 30 starts. No caller for this entry has been established.

### Upload and settings errors

The [short write test](../reconstruction/sd_board_short_write.py) shows that the original file system can accept part of a line and return success when the card fills. This can change the last command on playback. The OpenQ5 writer checks the byte count and restores the position and length to the last complete line on failure. It consumes the rest of the upload until `M29`. The [playback test](../reconstruction/sd_provider_short_write.py) found no partial command after 12 failed lines and 12 restarts.

A [failed directory write](../reconstruction/sd_board_close_fault.py) can leave a dirty sector after the file's change flag clears. A second close can release the file without saving its new length. The OpenQ5 service validates the file and writes the pending directory sector on retry. The [error tests](../reconstruction/sd_provider_record_errors.py) cover 56 faults and 36 retries across 100 starts. An upload with an earlier error still reports failure.

The [settings reader](../src/services/settings_reader.c) uses defaults for a missing file. The default motion parameters are unsuitable for a Q5. Other open errors, read errors, a zero byte or a line longer than 740 bytes including LF stop the experimental build before motion and serial setup. The [failure tests](../reconstruction/settings_fault_test.py) check the exact ARM stop instruction and status in 21 cases, then check three starts with repaired cards. Earlier lines can already have changed RAM. The [staged reader](#settings-and-persistent-writes) delays profile writes until the file closes successfully. The [scalar checks](../reconstruction/thermal_provider_fields.py) cover 111 additional keys. An integer must start with a digit or an allowed sign immediately followed by a digit.

### Remaining control failures

* In the earlier [no-lift stop test](../reconstruction/thermal_provider_fatal.py), clearing the targets left two active pulses until TIM4 interrupt 245 or 111. On the simulated one-tool Q5 with a bed, the OpenQ5 service now clears both requests, both pulse latches and both output pins before the first file close. The test checks the low writes at close, the intervening interrupts and the next phase-zero writes. A serial report alone cannot confirm that either output is off.
* In the [recovery stop test](../reconstruction/sd_provider_stop_fault.py), two directory errors leave the recovery file on disk. A subsequent reset offers the job again. The [restore test](../reconstruction/sd_provider_restore_fault.py) checks how a read error affects the saved position.
* The [card action test](../reconstruction/display_action_provider.py) shows that a command already buffered before release can still execute. In the [dialog test](../reconstruction/display_dialog_provider.py) the original caller starts its timer before the replacement service reports that the selected file is missing.

### What the third constructor can change

The [startup state trace](../reconstruction/constructor_state.py) follows eight starts through the first position report. It compares two supplied effects at the unknown constructor. One leaves the cleared fields alone. The other sets a serial queue word and points the SD history cursor at the first saved position. Serial initialization clears the queue word in both cases. The cursor survives. No instruction reads it in this idle test. Both runs give the same serial traffic, interrupts and retained settings. This result rules out using that traffic to identify the constructor. In [six recovery runs](../reconstruction/constructor_recovery.py), the mapped code at `0x9798` rewrote the history cursor before `0x967e` read it. Both initial values gave the same first history entry and end-of-file result.

The mapped reads here use the LCD identifier at `0x22a3a`, the job status at `0x2277a` and the recording state at `0x105e6`. The [print state layout](../src/f103/sd_print_state.h) ends before the separate job status and LCD fields. The original constructor may have other memory or device effects. Its replacement still acknowledges the call without writing anything.

### File service results and selection

The [storage tests](../reconstruction/sd_partial_test_results.py) change the supplied result and volatile registers at 16 return sites. The [display tests](../reconstruction/display_reply_registers_linked.py) also vary the condition flags. The two selection calls in the dialog use the entire 32-bit result. A nonzero value is success. The caller ignores the result of the following start call. These results constrain the interfaces. They do not determine what the original services wrote.

The [busy dialog test](../reconstruction/display_busy_dialog_linked.py) shows why refusing a second file in the service can be too late. The caller can already have changed the path, timer and overrides. The [OpenQ5 checks](../reconstruction/display_busy_selection_provider.py) refuse the file touch before the path changes and refuse confirmation before the timer resets. If an idle selection fails, [the panel returns home](../reconstruction/display_selection_provider.py) and stops its timer. The previous behavior runs separately with `panel_guards=False`.

The [directory checks](../reconstruction/sd_provider_short_folder.py) cover short reverse pages. Other tests check [file filtering](../reconstruction/sd_provider_filter.py), [scan errors](../reconstruction/sd_provider_scan_fault.py) and [retry at the root](../reconstruction/sd_provider_root_retry.py). The original callers use supplied directory entries. The service tests use the C scanner.

With [a failed initial upload](../reconstruction/rejected_upload_test.py), the OpenQ5 service discards subsequent serial input up to and including `M29`. An idle poll cannot end this state. A reset clears it. The active print continues to read its own file. A file command cannot end the rejected serial upload. This is a separate policy for serial `M28`. The control link uses `reject_uploads=False`.

### Settings and persistent writes

The [additional card settings](F103-settings.md) include 19 new RAM fields. The [immediate write test](../reconstruction/thermal_settings_persistence.py) shows that a later bad line can leave an earlier preset and tool offset on the chip. In one restart without a file, an X offset of 2.25 changed the low settings before validation. Both heat manager selections reverted to their defaults.

The OpenQ5 service now [queues profile writes](../src/services/settings_reader.c) until a successful read and close. The [restart tests](../reconstruction/thermal_settings_staged.py) include a stale file ID at close. They check retained settings with a missing file and a repaired file. The control builds use `staged_settings=False` for immediate writes and `display_fields=False` for the previous field table.

### Recovery after an error

An [unsuccessful Stop](../reconstruction/sd_board_stop_result.py) can leave a deleted entry in RAM while the old directory sector is still on the card. A second unlink can report that the file is absent. Writing only the directory sector can lose the head of the allocated chain. The [OpenQ5 Stop test](../reconstruction/sd_provider_stop_guard.py) retains the head, retries one clean lookup or one failed directory flush and releases the chain after that flush succeeds. A repeated error still stops the print and reports a cleanup failure. Recovery can appear again at reset.

In the [fatal restart test](../reconstruction/thermal_fatal_restart.py), six of twelve restarts had a saved path and a readable recovery record. The automatic path restored the 200 °C and 65 °C targets. Both simulated heater requests reached 255 with the job paused. The [confirmation build](../reconstruction/thermal_confirm_restart.py) uses `confirm_recovery=True` and leaves both targets at zero until a response. The [touch test](../reconstruction/display_recovery_choice.py) checks OK, Cancel and another start with the retained card.

The [mapped restart test](../reconstruction/thermal_resume_targets.py) supplies a mounted card, a retained path and a record at byte zero. With no qualifying X/Y/E command in the job, both the original and the C code reported completion, displayed the home page and kept the file locked and both requests at 255. A further reset was cold. This failure occurs after loading the saved targets. Confirmation alone does not validate the job.

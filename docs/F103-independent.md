# Independent F103 startup in the emulator

**OpenQ5 starts an ARM executable from its own vectors.** It reads a generated SD card, draws Home and answers serial status requests. The three cold builds inhibit heater output and motor steps. A [serial print simulation](#run-a-job-with-simulated-outputs) and a [touchscreen simulation](#run-all-16-replacements-together) observe heater and step signals in the emulator. These builds cannot print a part or run on a Q5 board.

## Changes in the guarded program

- The [direction test](../reconstruction/settings_direction_test.py) accepts only 0 or 1 for the three tower directions and the extruder direction. The single-tool startup check runs before it saves any staged file changes. The test keeps a separate comparison with the original input rules.
- The [serial file tests](../reconstruction/display_serial_aliases.py) check that a name with spaces identifies the intended file. M20 reports the FAT alias for such names. A host can also send the full name. The protected receiver keeps spaces and the drive prefix. It does not expand the text over the saved line number. The touch dialog continues to show the full name.
- The [writer stop test](../reconstruction/stopped_writer_test.py) checks that the program turns off the outputs before it tries to close a file after Stop. If the close fails, the writer keeps its error and lock. A reset is required.

## Repeat the checks

Run these commands from the repository root with Python 3.15 and the [Windows emulator setup](RECONSTRUCTION.md#what-runs-today). No command needs a vendor archive, a printer or a physical serial port.

```powershell
uv run --python 3.15t reconstruction/cold_start.py
uv run --python 3.15t reconstruction/cold_start.py --inspect-job
uv run --python 3.15t reconstruction/cold_start.py --panel
```

Each command builds `application_services.elf` under `build/reconstruction`, in the `cold`, `inspection` or `panel` folder. Each compiles all 962 entries and links the selected C replacements. The [full test harness](../reconstruction/application_service_test.py) includes these builds and the separate simulator. The normal stock comparisons keep the original caller behavior.

## Run a job with simulated outputs

```powershell
uv run --python 3.15t reconstruction/simulated_board_test.py
```

The [simulator test](../reconstruction/simulated_board_test.py) builds `board_simulation/application_services.elf` under the same directory. It uses no vendor file, preloaded application data or supplied service returns. A separate CPU creates the card. The test starts the program with an empty EEPROM. The configuration, startup, display, serial and file code all run on the simulated processor. The temperature inputs come from the test. The tests do not model heating a real nozzle.

The serial port selects a generated job with `M23` and `M24`, or starts it with `M32`. The Home screen shows the job state. The test checks the actual LCD pixels after start, pause, resume, completion and stop. This build has no touch controls for printing. The touchscreen inspection build above still has both outputs inhibited.

| Test | Result in the simulator |
| --- | --- |
| Three fresh starts on FAT12, FAT16 and FAT32 | Six complete files reached 379 different entries. Each start includes a pause at byte 28, a resume and a second job on a new file handle. One move crosses byte 512. Another file ends without a newline. |
| Extrusion limit of 175 °C | At 175.20 °C each move produces 36 extruder pulses. At 174.88 °C none produces a pulse. The other three motors stay idle. |
| Completion without a heater shutdown line | The reader waits for the last queued move. Both heater targets, requests, latches and output registers clear before the file closes. The lock is free before the completion report. |
| Stop at the end of the file | The earlier simulator reported both Done and Stopped and wrote the completion marker. Five tests now interrupt output release, file closure or the Home update. A tool fault, bed fault or M112 leaves the marker unchanged in RAM and EEPROM. The file closes once. No Done message or recovery deletion occurs. The last check is immediately before the first success report. |
| Serial stop after 10 pulses | Both outputs clear in the receive interrupt. Another 32 step timer interrupts produce no pulses. The next foreground pass clears the queue and closes the file. |
| Bad sensor window while paused | The 64th sample gives a filtered count of 127. The timer handler shuts off both outputs while the reader is still open. The foreground reports the fault. |
| Stop in the file or card release during a job | The program closes the file once and requires reset. A later heat command in the file stays unread. Card release also stops a paused job. |
| Four SD read faults at a sector boundary and a byte of `0xff` | Each stops the job before the incomplete command can run. The program does not reopen a file by name on an uncertain medium. |
| The directory promises 516 bytes but the chain holds only 512 | All physical transfers succeed. On each FAT format a complete last line runs once. Without a newline the last line stays incomplete and never runs. Both cases stop at byte 512 without a retry. |
| Card identification timeout, first block timeout or invalid boot signature after setup reads the profile | The screen shows SD ERROR - RESET. Temperature reports work. A reset is required before a new job. If identification fails, the program does not issue a block command. |

Seven startup checks reject a missing file, missing heater limits, a second tool, an unsupported sensor, automatic diagnostics and two pending recovery markers. Eighteen build checks reject missing safeguards and incompatible cold test options.

The [completion timing test](../reconstruction/simulated_eof_test.py) interrupts the compiled code on each side of the final stop check. A serial stop just before the check prevents both completion messages and keeps the recovery data. A stop just after it can still produce both Done and Stopped. The test also checks the last heater target store with a tool fault and a bed fault. The simulator keeps interrupts enabled during storage, display and serial operations.

These are OpenQ5 decisions for a separate simulator. The original constructor and several print services are unavailable. The earlier service link can report completion with both heater requests and the file lock still set. That link remains available for comparison. The simulator tests cover a short extruder move. They do not prove axis positioning, recovery, a complete print, physical output levels or shutdown time on the printer.

## Run all 16 replacements together

```powershell
uv run --python 3.15t reconstruction/simulated_board_test.py --panel
```

The [combined panel test](../reconstruction/simulated_panel_test.py) starts a separate ARM program with the same stop and temperature checks as the serial simulator. It adds the file list, confirmation dialog and print screen. It uses generated graphics, an empty EEPROM and generated sensor samples. The test only observes the service entry points.

Each start on FAT12, FAT16 and FAT32 reached all [16 OpenQ5 operations](F103-replacements.md). The test ran three jobs per card.

1. Record two M105 lines through the serial port. Close the file. Release and mount the card. List the directory and select the new file. Pause after five bytes. Check M27, resume and finish.
2. Start the file by name. Check that the first read starts at zero and both lines run. Delete it and check the directory after another mount.
3. Choose PRINT.GCO on the touchscreen. Check the name and confirmation, tool and bed commands, simulated output requests and 36 extruder pulses. Check that the file closes, the outputs clear and Done returns to Home.

These three runs reached 474 distinct C entries. The program entered the abort operation during shutdown at file completion. The original fatal caller and two separate recording calls in the drain loop have separate tests. The 16 entries count operations. They do not count original firmware bodies or all 27 call sites.

### Interrupted jobs

The touch test pauses the reader at byte 48. Resume advances it to byte 53. Pressing Stop shuts down both outputs and closes the file before button release. The control stays on STOPPED and a serial restart fails.

In an earlier panel test, a refused upload left its next lines active as commands. The tool target became 177 °C and the bed target became 60 °C during a pause. The panel now discards the refused upload through M29. Three runs check nine heat and motion lines. The open job keeps its file position. An M112 before M29 still stops the job.

The tests cover the simulated touchscreen during ordinary foreground polling. They do not establish the response time of a physical stop control or the response of the panel during a blocked command.

## What executes

| Part | ARM program | Emulator |
| --- | --- | --- |
| Startup | Reset, memory initialization, constructor loop, clocks, settings and main loop | Initial stack and reset address from the linked table. SRAM starts filled with 0x00, 0x5c or 0xff. |
| Interrupts | Select the linked table with VTOR. Run the linked SysTick, TIM2, TIM4, USART3 and SDIO handlers. | Schedule interrupts and save and restore the foreground context. Check the selected vector on every entry. |
| Storage | Read the profile and directory with the FAT and SDIO drivers. Read and write settings through the EEPROM driver. | Supply disk sectors, card status and EEPROM signals. Another CPU prepares the disk before reset. Only sectors pass to the test. |
| Display | Draw Home with [local labels](../src/independent/home_panel.h), a [fixed font](../src/independent/home_font.h) and the reconstructed UI. | Simulate LCD, touch and SPI flash. Generated solid-color test images stand in for the icons and startup artwork. |
| Commands and temperature | Parse serial bytes. Filter ADC samples. Run heater control, reports and screen refresh. | Supply sensor samples, port levels and timer events. Observe output writes. |

The [cold board test](../reconstruction/cold_start.py) rejects mapped vendor flash, supplied return registers, injected calls and direct RAM fixes. After the initial pattern, a host write to SRAM must match the direction, peripheral, destination and length of an active ADC, SPI or SDIO DMA channel. The foreground pauses at a poll and resumes at its first instruction. The executable provides its own service result.

These checks do not model interrupt latency, exact hardware stacking, sensor wiring, heat transfer or mechanical loads. The ARM code uses emulator addresses. Board placement, memory limits, bootloader compatibility and the physical safety systems remain open.

### Third constructor

The original third initializer is unavailable in both 2.5 builds. The [OpenQ5 replacement](../src/services/application_services.c) runs after the motion initializer and before the serial initializer. It registers an empty FAT volume in RAM and points the next file position at the start of the 20-entry history. It sends no card commands. The separate heated simulator also clears its stop and sample flags here.

The [startup test](../reconstruction/startup_service_test.py) compares the global area and memory above the stack before and after the call. It checks all three initial RAM patterns in each build. Only the two pointers and, where applicable, the seven flag bytes can change. A separate simulated job reads 22 feed changes without motor steps. It pauses after the nineteenth entry, resumes, wraps the history and starts a second job from the first slot. All 66 recorded positions matched across the three FAT formats. The test checks the replacement. It cannot tell us which fields the original initializer wrote.

### Observed memory use

The [memory test](../reconstruction/inspection_memory_test.py) runs a 98-byte path on FAT12, FAT16 and FAT32. It reads a file, pauses, resumes and returns to Home. It records the stack pointer when the processor enters a named function. At each foreground stop it also checks which bytes below the initial stack pointer differ from the power-on pattern. Added memory access hooks changed execution in the emulator, so this test reads the stopped CPU state without those hooks.

| Measurement at `7bd1d84` | Result |
| --- | ---: |
| Bytes in the loaded sections | 223,924 |
| Span including the linker gaps | 289,640 |
| First address after global data | `0x2000ce8c` |
| Initial stack pointer | `0x2000f690` |
| Lowest sampled stack pointer, at SDIO interrupt entry | `0x2000e730` |
| Lowest changed byte above global data | `0x2000e720` |
| Distance from initial stack pointer to that byte | 3,952 bytes |
| Unchanged space between globals and that byte | 6,292 bytes |

These are observations for the test executable at `0x08100000`. The current run reports its own values. A write of the existing pattern can go undetected. A routine can reserve stack space between samples. These measurements do not establish the maximum stack use, free board RAM or a flash layout.

## Cold status checks

Three starts use FAT12, FAT16 and FAT32. Together the accepted runs reach 348 different application entries. The reader applies a synthetic 88 mm radius and a minimum extrusion temperature of 175 °C. These values are test inputs. Do not copy them to a printer.

- The test requires a card profile and an effective delta configuration with one type 1 tool and a type 1 bed. Defaults can supply omitted fields. Automatic hardware tests and pending recovery markers are refused.
- Ten negative cases check the specific settings fault before printer setup. The test compares the EEPROM state at entry to the profile reader. A blank chip already has its defaults by then.
- `M105`, `M114` and `M115` report status. The cold status build rejects `M104`, `M140`, `G1` and `M32`. The test checks requested targets, duty, output latches, heater set writes, queued motion and step pulses.
- The Home buttons have labels. Releasing a button leaves Home in place. The other pages still need independent resources. In the status build a simulated 174.88 °C reading stays unchanged over 16 control periods and three screen refreshes.

## Read a job without printing

The [inspection tests](../reconstruction/cold_job_test.py) add operator control of a read-only job. `M23` followed by `M24`, or `M32`, starts the job. `M25` pauses and `M27` reports the offset. The inspection stays on Home. It skips recovery writes and closes the file at the end. The card and EEPROM are compared with their contents after startup.

Three jobs pause after byte 5, resume at that offset and finish on an unterminated status line. The file cannot start another job or delete itself. Heater and motion commands receive an error. A fourth job reads a command across byte 512. The 346 entries reached across the first three runs overlap the cold status count.

These are deliberate OpenQ5 policies in a separate program.

- A parsed `M112` or `M81` stops inspection from the serial port, during pause or from the file. The serial reader stops even when the line number is out of sequence. A reset is required to admit another job. `M999` cannot clear this restriction. Status requests remain available.
- The byte `0xff` and a failed sector read are separate test inputs. The program stops instead of reopening a file by name on potentially different media. The four read error cases use the enabled SDIO interrupts for CRC, timeout, overrun and start bit failure.
- Five sensor inputs exercise the shared fault counter during a job. Each test observes the first ten bad measurements. On the eleventh it checks the warning, the closed file and the disabled outputs. The next two control periods must leave the file offset unchanged.

This is evidence for an inhibited file reader. A stop with existing heat, buffered motion, a blocked wait or a tuning operation needs separate tests. The [readiness assessment](F103-readiness.md) tracks the remaining work.

## Choose a file on the touchscreen

The [panel test](../reconstruction/inspection_panel_test.py) drives the touch controller and checks the LCD data. Files is the only active Home button. The browser and the confirmation use the reconstructed input handlers. The application supplies [new labels](../src/independent/inspection_resources.h), a [printable ASCII font](../src/independent/inspection_font.h) and an [inspection result](../src/services/inspection_panel.c). The SPI chip supplies generated blocks of color. No test draws the answer into the LCD.

| Action | Required result |
| --- | --- |
| Select a file and press Cancel | Return to the list without opening the file. The previous choice is cleared. |
| Press OK | The screen says READING. The reader opens the displayed path. The file cannot start another job. |
| Send `M25`, then `M24` | PAUSED keeps the reader and offset. READING resumes at the same byte. Touching the button during the pause cannot leave the page. |
| Read the last byte | A 100 percent indication alone cannot end the job. The next read must report end of file and the close must succeed. Release the screen and tap DONE to return to Home. |
| Lose a directory read | Close the idle reader, clear the list, unmount the card and return to Home. The message SD ERROR - RESET stays visible. A new job requires reset. |
| Stop or lose a read | STOPPED stays on the screen. The reader closes and another start requires reset. A sensor alarm after the display update closes the reader immediately. The next display update draws the warning. |

The three touch routes reach 430 different C entries across FAT12, FAT16 and FAT32. They check two jobs per boot, the final character on each line of a long path, the rendered button and the file lock. After Cancel and Back, idle `M24` and `M25` requests leave the card mounted. The counts overlap the serial and status tests. Separate tests check serial starts from Home, refusal of a second file during a pause, release of the card, four failed read interrupts, a final `M81`, a mid-file `M112`, the end marker and two sensor failures.

The test chip has no character conversion table. The panel omits unsupported names before converting a directory entry. Otherwise the program can attempt a read before the table or present two different names with the same missing glyphs. The tests put an unsupported long name and a short name with a high byte before a valid file. Both the serial list and the screen must show the valid job. A path up to 85 bytes uses the existing break at byte 32. Paths from 86 to 98 bytes break at byte 50, leaving room for the rest of the name on the second line.

### Touch and directory errors

The independent builds mount the card again during printer setup, after closing the settings file. The file system can still hold a directory sector from the first card. In an earlier test the screen showed PRINT.GCO from that sector, but the next read returned the contents of FRESH.GCO from a replacement card. Checking the file data alone missed this mismatch.

The [mount test](../reconstruction/inspection_mount_test.py) checks the fresh boot sector and root directory, displayed name, open call and data on three FAT formats. A bad boot signature or a timeout on the first block command removes the registration. The panel shows SD ERROR - RESET. File requests stay blocked and temperature reports still work. These tests let the card complete identification. They do not prove removal detection during a job or prove that a new card has the same settings. The test uses the settings it already read and keeps both heater and motor outputs inhibited.

The touch filter can register the first contact during READING and send the button event before the first DONE frame. A press event alone cannot establish that the user saw the result. The panel waits for a sample with no contact after completion. A new press and release on DONE can then close the page. Twelve tests put the end of file on each of the three contact samples and on release. Each checks the DONE pixels and the next tap.

The panel checks each valid position before the touch filter delays it by one sample. If a contact starts outside DONE or moves off the button, the page stays open until a fresh tap. The [touch tests](../reconstruction/inspection_panel_test.py) check a slide in, a slide out and a slide out and back. They check a new tap after each slide.

The file confirmation also requires a fresh tap. On the earlier panel, a press in the gap between the buttons followed by a slide onto OK started the reader. A press notification can arrive after this movement. The panel now checks each mapped position and the press and release messages. The tests include a one-pixel movement across the right edge, a valid tap on the edge and Cancel. A rejected contact cannot start the timer or open the file.

A position outside the calibrated rectangle can send the same button message as a release. The converter can still report contact. The panel cancels the tap in this case. The tests send raw converter values one count beyond each of the four edges over simulated SPI. Returning to OK or DONE before release must keep the current page open. A new tap must still work.

The filter sorts four readings on each axis. A difference of 51 between the middle readings rejects the group and produces two zeros. A release can also produce two zeros. The independent panel cancels a tap on a rejected group. It waits for a valid release before it accepts a new tap. The tests check both axes at OK and DONE. A difference of 50 still permits the tap on release.

An idle `M81` or `M112` closes the reader, removes the card registration and clears the file list and confirmation. Home shows STOPPED - RESET after the next refresh. The tests cover Home, the list and the confirmation. Five of the six stops occur on a button release. The old controls and a later `M32` cannot open a file. A stop on the job page keeps the last file position.

The [scanner](../src/services/card_browser.c) in the independent panel reports an I/O failure separately from the end of a directory. The earlier test link could leave old buttons on screen or show part of a new page. The panel now clears both page cursors, all five names and the outstanding selection. It does not retry the same name on an uncertain card. The tests inject four SDIO errors during Next and Previous, with an open serial reader and a file with the same name in a subfolder. Six of these cases also queue `M32` before the touch release. The command must remain blocked after the page changes, and `M105` must still work. These are OpenQ5 rules. The original scanner is missing.

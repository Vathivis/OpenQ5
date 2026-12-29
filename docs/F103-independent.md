# Independent F103 startup in the emulator

**OpenQ5 starts one ARM executable from its own vectors.** It reads a generated SD card, writes the Home screen and answers serial status requests. An optional build reads a job through the command loop. Both builds inhibit heater output and motor steps. They cannot print a part or run on a Q5 board.

## Repeat the checks

Run these commands from the repository root with Python 3.15 and the [Windows emulator setup](RECONSTRUCTION.md#what-runs-today). Neither command needs a vendor archive, a printer or a serial port.

```powershell
uv run --python 3.15t reconstruction/cold_start.py
uv run --python 3.15t reconstruction/cold_start.py --inspect-job
```

The first command builds `build/reconstruction/cold/application_services.elf`. The second builds `build/reconstruction/inspection/application_services.elf`. Each command compiles all 962 entries and links the selected C replacements. The [full test harness](../reconstruction/application_service_test.py) includes both variants. The normal stock comparisons keep the original caller behavior.

## What executes

| Part | ARM program | Emulator |
| --- | --- | --- |
| Startup | Reset, memory initialization, constructor loop, clocks, settings and main loop | Initial stack and reset address from the linked table. SRAM starts filled with 0x00, 0x5c or 0xff. |
| Interrupts | Select the linked table with VTOR. Run the linked SysTick, TIM2, TIM4, USART3 and SDIO handlers. | Schedule interrupts and save and restore the foreground context. Check the selected vector on every entry. |
| Storage | Read the profile and directory with the FAT and SDIO drivers. Read and write settings through the EEPROM driver. | Supply disk sectors, card status and EEPROM signals. Another CPU prepares the disk before reset. Only sectors pass to the test. |
| Display | Draw Home with [local labels](../src/independent/home_panel.h), a [fixed font](../src/independent/home_font.h) and the reconstructed UI. | Simulate LCD, touch and SPI flash. Generated solid-color test images stand in for the icons and startup artwork. |
| Commands and temperature | Parse serial bytes. Filter ADC samples. Run heater control, reports and screen refresh. | Supply sensor samples, port levels and timer events. Observe output writes. |

The [cold board test](../reconstruction/cold_start.py) rejects mapped vendor flash, supplied return registers, injected calls and direct RAM fixes. After the initial pattern, a host write to SRAM must match the direction, peripheral, destination and length of an active ADC, SPI or SDIO DMA channel. The foreground pauses at a poll and resumes at its first instruction. The executable provides its own service result. The third constructor still has a C acknowledgement with no recovered effects.

These checks do not model interrupt latency, exact hardware stacking, sensor wiring, heat transfer or mechanical loads. The ARM code uses emulator addresses. Board placement, memory limits, bootloader compatibility and the physical safety systems remain open.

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

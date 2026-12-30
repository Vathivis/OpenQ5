# Native G-code interpreter

The [interpreter](../firmware/f103/executor.c) links the [reader, home sequence and four-axis scheduler](F103-native-input.md) to the [two-channel temperature controller](F103-native-temperature.md). It is an offline ARM program. It can calculate motor steps and heater duty. It cannot change a pin. DEV-03 does not contain the interpreter.

## Command handling

| Commands | Behavior in the interpreter |
| --- | --- |
| G0, G1, G20, G21, G90, G91, G92, M82, M83 | Travel, units, coordinate origin and extrusion modes. A move requires a known position. |
| G28 | Reference all three towers. Preserve the units, relative modes, feed and E coordinate. |
| G4 P or S, M400 | Wait for a time in milliseconds or seconds. Each move completes before the next command. |
| T0, M104, M109, M140, M190 | One nozzle and one bed. S waits only for heating on M109 and M190. R also waits for cooling. |
| M106, M107, M117 | Set the fan request or store a display message. |
| M0, M1, M25 | Pause at a command boundary. A separate resume operation is required. |
| M18, M84 | Discard the known position. |
| M110, M112, M81 | Reset line numbering or latch a stop. |

This table describes the supported forms only. The interpreter stops on unsupported commands, bad arguments and damaged or repeated numbered file lines. It accepts a final line without a newline. At end of file it finishes the last event and clears the heater targets, power requests, fan request and position reference. An external stop takes priority over a pending operation. A pause can last up to 60 seconds and a heater wait up to five minutes in this test model.

The caller supplies the current clock, fresh sensor pairs and switch inputs. It also acknowledges step events. These inputs represent a simulated printer. They are separate from the settings, command decisions, heater control and movement calculations that the compiled code supplies.

## Verification

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/native_executor_test.py
```

The [test](../reconstruction/native_executor_test.py) ran a synthetic 24-command stream with two homing approaches, temperature waits, a descent, fan settings, extrusion, pause, resume, retraction and shutdown. It checked the carriage positions against a separate geometric calculation and the E coordinate against 367 steps/mm. There were 27,985 scheduled events and 1,051 temperature sample pairs. The test clock crossed the 32-bit millisecond wrap. A separate 38 streams stopped on bad configuration, missing or invalid readings, switch faults, missed deadlines, cancellation, source errors and invalid commands. These tests did not use a physical printer or a vendor image.

## Read a fragmented FAT32 job

The [stream reader](../firmware/f103/program_file.c) takes the mounted FAT32 volume, first cluster and file size from a directory entry. It checks one cluster link per call. The number of links must match the file size and the last cluster must have an end marker. A short chain, a loop or extra clusters stop the program before its first command. These checks assume the card contents remain stable during the job.

After validation, the reader calls the reconstructed [FAT](../src/f103/sd_fat.c) and [file](../src/f103/sd_file.c) code. It reads a maximum of 128 bytes per call and stops consuming data while the interpreter waits. File errors, a changed volume identifier and a removed card stop the job. The stream never requests a write.

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/native_program_file_test.py
```

The [file test](../reconstruction/native_program_file_test.py) used a mounted volume description and [synthetic sectors](../reconstruction/native_card_fixture.c). It ran the 24-command stream from 1,111 bytes in clusters 5, 9 and 3. Two commands cross cluster boundaries. It produced the same four step totals as the direct stream. A second case used two sectors per cluster. The test rejected or stopped 22 other jobs without any write request. It did not use a physical card or select a real file.

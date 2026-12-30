# OpenQ5 F103 DEV-04

DEV-04 runs the [Q5 interpreter](F103-native-executor.md) on the controller. It can preview a job and simulate bed leveling. It locks the motors and heaters. The fan request remains in the model. There is no print command. A preview uses a virtual clock, four step counts, a synthetic bed surface and a model of two temperature sensors. The home screen and `M105` still show the measured temperatures.

[DEV-05](F103-timing.md) also supports temporary profiles and two timer checks. [DEV-06](F103-timing.md#dev-06-live-reports-and-circles) adds G2 and G3 arcs at constant Z, M220 speed, M221 flow and a third timer check.

## Use the touchscreen

1. On the home screen tap **SIMULATE**. Choose **DEMO JOB** or **GRID TEST**.
2. The demo pauses at command 16. Tap **RESUME** to run the last eight commands. **CANCEL** ends the preview and discards the remaining commands.
3. For an SD job, open **SD FILES**. Tap the file and check the short name and size. Tap **SIMULATE**. A file can request a pause with `M25`. A file cannot start a real print.
4. Use **HOME** to see the physical readings. Return to **SIMULATE** to check progress. **SYSTEM** then **STOP** cancels the preview and locks the application until reset.

The reader accepts up to 32 G-code files in the FAT32 root. A rescan cancels an open file selection. The card reader checks the name, alias, first cluster and size again before it opens a file. It checks the chain before it sends the first line to the interpreter. These checks do not detect a change of content with identical metadata. Read errors, invalid lines and unsupported commands stop the preview. It does not write to the card.

### Set the grid

Use the [offline grid editor](F103-grid-editor.md) to create the file or check an existing one. You can also try it from the PC without changing the card on DEV-05 through DEV-13.

Put a small text file named `Q5.CFG` in the root of the card. This example selects 169 points. The outer ring is 95 mm from the center. The next ring is 89 mm from the center.

```ini
grid=13
rim=89
```

The supported grid sizes are 5 through 13. Omit `rim` for uniform spacing. A readable card with no configuration uses a 10 by 10 grid. An invalid profile or an unreadable card prevents the grid test. The virtual survey does not read the probe, move a carriage or replace the printer calibration.

## Serial controls

| Request | Result |
| --- | --- |
| `SIM DEMO` | Queue the 24-command example. |
| `SIM GRID` | Read the profile and simulate homing and a survey. |
| `SIM?` | Show the source, state, command count, event count, virtual time, contacts, byte count, step totals and fault. |
| `SIM PAUSE`, `SIM RESUME`, `SIM CANCEL` | Control only the preview. Pausing freezes the model clock. |
| `HEATCFG?` | Read both saved heater modes, output limits and PID gains in thousandths. DEV-04 through DEV-08 use fixed gains for the preview. [The later file model](F103-native-executor.md#q5-slicer-checks-in-the-development-model) uses the checked gains. No preview controls a heater. |
| `M105`, `M119`, `STATUS` | Read the physical sensors, switches and lock state. |
| `M112`, `M81` | Cancel a preview, close the SD reader and stop the application. |

The state codes are 0 ready, 1 running, 2 paused, 3 complete, 4 rejected and 5 cancelled. A count of simulated steps is not a measured position. The preview has no clock synchronization with the printer. The preview time does not predict the duration of a print. The demo uses fixed sample gains and a simplified thermal response. It cannot verify safe heater operation.

### Check a connected controller

The [preview client](../reconstruction/controller_client.py) verifies the firmware, reads the physical temperature and power reports, and checks the final state. Use the actual Q5 port in place of `COM7`. The two example commands run only the built-in simulations. The client does not select a card file.

```powershell
uv run --python 3.15t reconstruction/controller_client.py status --port COM7
uv run --python 3.15t reconstruction/controller_client.py gains --port COM7
uv run --python 3.15t reconstruction/controller_client.py demo --port COM7
uv run --python 3.15t reconstruction/controller_client.py grid --port COM7
```

The client leaves an existing simulation alone. In its own demo it resumes once at the expected `M25`. An unexpected pause ends the PC test. A lost connection can leave the simulation running or paused. Use the touchscreen to check it.

## Build and check

Run from the root of the repository. Neither command opens a serial port.

```powershell
uv run --python 3.15t reconstruction/controller_test.py
uv run --python 3.15t reconstruction/controller_package.py
```

To test the PC client without a printer, use `uv run --python 3.15t reconstruction/native_suite.py --controller`. The test uses a simulated cable and divides replies across several reads.

The package command also rebuilds DEV-03, checks the unchanged USB1 monitor, compares two independent DEV-04 builds, runs the board tests, emulates USB update and recovery, and checks both slots in the resulting ZIP. Use `--with-previous` to include the locally saved DEV-02 backup in the simulated starting layout. The [USB client](../reconstruction/usb_client.py) uses `--release dev-04` for this pair. It rejects a mixed pair or a change to an approved image. The local ZIP is for the [USB1 monitor](F103-usb.md). It is not an SD installer.

| Slot | Application address | Bytes | CRC-32 | SHA-256 |
| --- | --- | ---: | --- | --- |
| A | `0x08012200` | 43,716 | `E7CBC216` | `216c85d30325180349c50cdbf4dc596565437916b4c80ef1b08d5a8a48fecfef` |
| B | `0x08046200` | 43,716 | `AB4055B1` | `cf12ab1308cd0d02ce19ac128b1f1f932d4dbfbce7c0ce06071d5317702828d0` |

## Offline evidence

The [linked board tests](../reconstruction/controller_test.py) check GPIO writes in the device model. Both LCD types, the UART interrupt, the EEPROM reader, the ADC and FAT32 use the same test cases as the earlier application. DEV-04 excludes the DEV-03 output test commands and routines. Each slot contains a disk write function that always returns write protection.

* The demo and the three-sector file both completed 24 commands and 27,935 events. Both gave 18,262 X, 18,030 Y, 17,872 Z and 459 E virtual steps. The physical ADC model stayed at 25.0 and 20.0 °C while the nozzle and bed models reached 200.4 and 60.0 °C.
* The 13 by 13 survey used 338,120 events. It registered 169 virtual contacts. It left the virtual extruder count at zero.
* A changed directory, a changed file, a cyclic chain, a read failure, an unknown command and a bad EEPROM checksum prevented completion. Cancel, stop and entry into USB1 all closed the reader.
* These tests exercise new OpenQ5 behavior. They do not change the [stock comparison counts](F103.csv).

The [upgrade tests](../reconstruction/controller_package.py) start in DEV-03 A, sequence 5. They exercise the DEV-04 trial in B, a failed confirmation request, a lost confirmation reply, a second update into A and a return to DEV-03. Both the missing LCD and the ADC timeout leave DEV-03 selected during recovery and after a modeled reset. These are emulator results. Power interruption and recovery still need separate hardware evidence.

## Q5 hardware result

On 30 December 2026 the printer reported DEV-03 A, sequence 5, idle, with zero heater targets and power. The USB1 monitor verified 43,716 bytes in RAM, wrote B and reported CRC `AB4055B1` from flash. The DEV-04 trial reported output locks, a working ADC and a recognized LCD. The monitor selected B, sequence 6, after confirmation. A second connection verified the same image. Transfer, confirmation and restart took 556 seconds. The previous DEV-03 application remains in A. The local ZIP had SHA-256 `8673dc3b415575770499e3bcf1d65ad79abd55340466ce1dd3934d3d55be767b`.

Both examples ran on the physical F103 with synthetic feedback. The demo paused at command 16. The client resumed it once. The existing card had no `Q5.CFG`. The grid test used the default size. No user job file was opened.

| Result | Demo | Grid |
| --- | ---: | ---: |
| Elapsed time on the controller, including USB queries | 4.9 s | 31.8 s |
| Virtual time | 104.544 s | 323.134 s |
| Interpreter commands | 24 | 2 |
| Events | 27,935 | 246,590 |
| Virtual contacts | 0 | 100 |
| X / Y / Z / E activity in the model | 18,262 / 18,030 / 17,872 / 459 | 186,872 / 195,646 / 155,070 / 0 |

All totals matched the independent board test. The final physical readings were 21.1 °C on the nozzle and 20.4 °C on the bed. The target and power reports stayed at zero. The UART reported no errors or dropped bytes. These results verify the software execution and reports on this controller. They do not measure electrical drive timing, physical leveling, the temperature of a hot nozzle or real printing. The new touchscreen controls still need a user check. The [DEV-05 board test](F103-timing.md#q5-hardware-result) later ran a temporary 13 by 13 survey over USB.

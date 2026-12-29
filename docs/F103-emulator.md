# F103 emulator builds

Use the [build commands](RECONSTRUCTION.md#what-runs-today) from the project root. All the ELF files use addresses reserved for the emulator. They cannot run on the Q5 board. No installation file is produced.

## Which build to use

| Path under `build/reconstruction/` | Purpose |
| --- | --- |
| `compare.elf` | Reconstructed application. A missing call needs an explicit response from the test. Use this link for comparisons against the mapped 2.5 code. |
| `application_services.elf` | The [OpenQ5 services](../src/services/application_services.c) supply the missing calls. Tests include automatic recovery, delayed file errors and the original panel code. |
| `guarded/application_services.elf` | The same services with early sensor validation, confirmed recovery, file checks, refusal of competing job requests and the isolated identifier display. |
| `protected/application_services.elf` | Add saved-name checks, protect the recovery file, reject automatic hardware tests and keep display rounding local. This build still uses generated panel resources. |
| `selection/application_services.elf` | Keep a file confirmation tied to one choice and invalidate it on card release. |
| `simulated/application_services.elf` | Combine the file confirmation checks with a separate stop policy, simulated heater outputs, timer interrupts and active jobs. Use only a one-tool delta profile with a bed and two type 1 sensors. |
| `cold/application_services.elf` | [Independent startup](F103-independent.md) with local vectors and Home resources. Only status commands are available. |
| `inspection/application_services.elf` | [Independent file inspection](F103-independent.md#read-a-job-without-printing) with motion and heat inhibited. |
| `panel/application_services.elf` | [Touch and serial inspection](F103-independent.md#choose-a-file-on-the-touchscreen) with generated panel resources, status labels and the same output restrictions. |
| `board_simulation/application_services.elf` | [Independent print simulation](F103-independent.md#run-a-job-with-simulated-outputs) with serial commands, timer interrupts, heater outputs and extruder steps. |
| `print_panel/application_services.elf` | [Combined touch and serial simulation](F103-independent.md#run-all-16-replacements-together) with all 16 replacement operations in one program. |

The build command creates all eleven files. The [test harness](../reconstruction/application_service_test.py) also builds controls. `baseline` retains immediate settings writes and the earlier upload and panel behavior. `confirm` adds a prompt before automatic recovery. `checked` checks the saved file position and the result of the search after confirmation. `previous_screen` preserves the old screen rounding in the protected build. The [linker](../reconstruction/build.py) compiles the changed callers only for their selected link.

## Confirm the displayed file

The service tests reproduced a choice of `PRINT.GCO` on screen while the reader opened `SECOND.GCO`. A serial selection could change the retry name without updating the caption. In the reverse order, a touch could change that name and leave the old reader open after Cancel. Also, removing and remounting a card with the same names could start different contents from the old confirmation.

The [confirmation checks](../reconstruction/sd_confirmation_test.py) use the actual caption, file locks, EEPROM name, card contents and the first command read from each file. The two jobs have the same size. One returns temperature and the other returns position.

- A touch releases an earlier idle reader before it changes the name. Cancel leaves no reader. On the list, a request to start without a reader or pause without a running job leaves the card mounted.
- During confirmation, `M20` and `M27` remain available. The program refuses `M21`, `M23`, `M24`, `M25`, `M28`, `M30` and `M32`. It discards a refused upload through `M29`.
- `M22` clears the list and the old choice before it releases the card. Home appears. After `M21` the operator must make a new selection. An additional touch at the old OK location can now select Tools. It cannot confirm the previous job.
- An [input timing test](../reconstruction/sd_release_priority.py) places `M22` one scan before, on, and one scan after the release of OK. A release command already in the serial queue takes priority. No file opens and no name is saved. One scan later the file is already open. The release then closes it. An `M27` status request in the same scan still reports the accepted job.

The tests cover explicit card release on three simulated FAT types. They do not establish that the board detects physical removal. An open file confirmation and a pending recovery decision use different checks.

The [folder tests](../reconstruction/sd_folder_selection.py) put two jobs with the same file name in different directories. A serial `M23` uses the browser directory buffer while it builds the selection. The guarded version restores the folder after it saves the selected path, even if the file did not open. Next and Previous continue to scan that folder. The test checks the actual button captions and the first command after a failed sector read and retry. A direct `M32` on the file list is refused because it can start a different job behind the visible list.

## Check readings before tuning

The [tuning tests](../reconstruction/tuning_samples_test.py) use the two type 1 sensor channels in the generated Q5 profile. In the selection build, `M303` requests full power before the first temperature read. A timer interrupt at that point can turn on a heater. An empty filter then gives 500 °C. The error path clears the request. In this schedule the output register first receives a reset at timer event 257. A serial report of zero requested power does not establish that the pulse has ended.

The simulated build adds `check_samples=True` to the stop policy. Before tuning it ends any existing pulse and requires one full 64-sample filter window. The operator must repeat an early command. Both sensors must read at least −10 °C and stay within the corresponding maximum from the profile. The target must be positive, above the current reading and within the limit. The tuning loop checks both channels. A sensor failure clears the outputs before the first error byte and requires reset.

The heated simulator requires `MAX_EXTRUDER_TEMP` and `MAX_HEATED_BED_TEMP` in the current settings file. A missing file, an absent key or an invalid final value gives status 9 before setup. Both values must be positive and below the temperature at count zero on the type 1 curve. A limit at that endpoint let a zero count turn on the simulated bed output. This rule does not establish suitable limits for a physical printer.

The [restart test](../reconstruction/heater_profile_test.py) saves drive 3 with a serial command. The stored bed limit is 150 °C. The file sets 110 °C in RAM. The previous simulator accepted the higher stored limit after file removal and set the pin at timer event 513. The new test checks 11 refusals without a disk or EEPROM change. When the file returns, a complete window at count 2063 stops the request at event 512. Count 2064 permits one pulse. These are OpenQ5 startup decisions. The original file reader is missing.

The tests cover zero and 63 samples, the 64th sample, invalid targets, a hot first reading, an earlier full pulse and a fault in the other channel while the selected output is on. Both complete tuning runs match the earlier sequence of twelve power requests. The success tests supply elapsed times and temperature samples and execute each 256-interrupt cycle. They do not predict heater response or select calibration values for a printer.

The [timer interruption test](../reconstruction/tuning_interrupt_test.py) starts with both heater pins high. It places TIM4 event 769 at each executed instruction in the output release routine. The earlier order cleared the pins before the power requests. In some cases the interrupt set a pin again and the later stores left zero in both pulse latches. The corrected order clears both requests, then both latches, then the pins. Each case checks the last writes to both ports and the next complete timer cycle. The test models a timer interrupt during a foreground release. It does not measure electrical output or interrupt priority on a board.

The start message can take long enough for a new set of 64 samples to replace the first readings. In the earlier simulation, a new overtemperature or invalid reading on either channel could still let one pulse start. The simulated build checks both channels again if the filter changed. A second change during that check cancels the request. The final check and the two stores run with interrupts masked. The code restores the previous mask before any further message. Ten scheduled tests include both channels, a second change and an emergency stop during the message. These tests cover the first request. They do not measure sensor response after it.

## Check each temperature window

The normal controller runs every 390 TIM4 events. The ADC filter publishes a new pair every 64 events. The earlier simulator could request full power on an invalid low reading. It could also use the reading from event 390 to set a pin at event 513, even after the filter reported an error at event 512. Another good reading at 576 could hide the error from the controller at 780.

The simulated build computes the permitted counts at startup from the reconstructed type 1 curve and both configured upper limits. It uses integer comparisons in the interrupt. The [window tests](../reconstruction/heater_window_test.py) combine two adjacent ADC levels to reach exact counts. With limits of 275 °C for the tool and 150 °C for the bed, counts 131 through 4044 and 1067 through 4044 respectively are in range. The lower temperature limit is −10 °C. These values apply to this generated profile only.

While a target, power request or pulse is active, a complete out-of-range pair stops both channels. The timer clears both pins. The foreground reports the fault. The stop persists even when a good window replaces the bad one before the next control pass. A separate tuning test checks both pins at events 319 and 320 while the other sensor fails. This policy has no stock equivalence claim. A stale input that remains in range is still undetectable by this check.

## Check serial pin requests

The [pin tests](../reconstruction/simulated_pin_test.py) check each call to the pin driver and the reply on the serial port. A missing descriptor previously let `M42` report success. The fallback read of zero also kept `M226` waiting for a high input. The simulated build rejects pin numbers outside 0 through 88 before either command calls the driver. It protects pin 88 from setup and output because it shares PB11 with protected pin 70.

For `M226` with `X`, the stock caller uses the requested state `S` as a pin number. The simulator configures only the requested pin `P`. It refuses protected pins and states other than zero or one for setup. A wait without `X` leaves the mode unchanged. The tests check 33 refusals, five accepted commands on simulated pin 83, a wait without setup on pin 87 and a subsequent `M105` reply. They do not establish which physical pins are available on a printer.

An `M42` read also changes the pin mode. In the previous simulator that could change the two analog inputs or the serial transmit pin. A write of zero to pin 4 or 59 also replaced the period and divider on a running timer. The simulator reserves these pins before it calls a driver.

| Resource in the simulator | Logical pins |
| --- | --- |
| TIM4 for heater output and sampling | 4 through 7 |
| TIM2 for motor steps | 59 through 61 |
| TIM5 and the existing heater output | 58 |
| PC0 and PC1 for analog inputs | 54, 55 |
| PB10 and PB11 for USART3, including aliases | 70, 71, 87, 88 |

With both heater pulses active, the [pin tests](../reconstruction/simulated_pin_test.py) check 56 refusals across these 14 numbers. No pin driver ran for those commands. The timer registers, pin modes and pulse state stayed unchanged. The subsequent `M112` still reached the motor output driver and cleared the heater outputs.

## Stop with active outputs

The [stop code](../src/services/simulated_stop.c) is an OpenQ5 replacement for the emulator. The [earlier comparison](RECONSTRUCTION.md#serial-stop-observation) remains a separate test. The original handler for the active file is unavailable. This test does not change the stock comparison count.

The primary serial interrupt checks for a complete `M112` or `M81` line before the receive queue can discard it. It requests a stop even if the line number or checksum is wrong. It writes the two heater reset registers and clears targets, requested power and the two active pulse lengths. It makes no file calls. The step timer then acknowledges requests without issuing steps. The foreground drops the move, disables the drives and attempts to close the file. The simulated ADC and fan timer continue to run.

The [tests](../reconstruction/simulated_stop_test.py) start with both heater requests and pulse lengths at 255.

- Interrupt a heater wait, temperature tuning, a pin wait, a dwell, a timed motor disable and a wait for motion. Refuse a queued move after the stop.
- Fill the 95-byte queue. Check that the interrupt still detects the stop. Ignore a stop inside a comment, a message or a longer command number.
- Stop after ten extruder steps. Send 32 timer updates before the foreground releases the move. Require zero further steps. `M114` must report that the position is unknown. The planned endpoint cannot identify where the motor stopped.
- Stop three running files and one paused file. Check both heater outputs before the close attempt. The four causes are `M81`, a test fatal error, `M112` in the file and a failed sensor. No lift is requested. The earlier control test still checks the eleventh bad pass in a separate link without the window check. The new simulation stops the paused file at the first faulty window and stays off for eleven more control passes.

The stop lasts until reset. `M105` and `M115` remain available. Reset does not establish a known physical position or a safe recovery. The tests use generated panel resources and scheduled interrupts. They do not measure interrupt latency, simultaneous interrupts, external power switching or any physical output. The immediate serial check covers the primary port. File and auxiliary commands still depend on foreground parsing. The independent cold and inspection builds keep heat and motion inhibited throughout.

Each link contains 962 named application entries. The service and adapter functions do not contribute to that count. The [28-site report](F103-services.csv) counts OpenQ5 visits in the regular service build. It separates the two drain sites that require a test call frame. It excludes the other service variants.

## Heater checks before startup

Types 5, 6, 7, 50, 51 and 52 have no usable calibration tables in the available application. The original code attempts a load. The C reader stops before that load. Waiting until the conversion can be too late.

* The [tuning test](../reconstruction/thermal_tune_boundary.py) starts at reset with a retained type. It sends `M303` and schedules a TIM4 interrupt at the first conversion in 72 of 96 cases. In 18 cases, both machines issued a heater set write before the missing read. The [file test](../reconstruction/thermal_settings_tune.py) reproduced the 18 writes with the OpenQ5 reader. The observations stop at the missing load or the C trap.
* The [normal control test](../reconstruction/thermal_control_boundary.py) checks 72 cases with a missing type on a later channel. It also observed 18 set writes. A previous channel can already have a nonzero request.
* In the [live edit test](../reconstruction/thermal_sensor_edit.py), `M206` changed one saved type. The current heater continued using the working type through `M501`, `M502` and `M500`. The saved type took effect after reset.

With `check_sensors=True`, the [reader](../src/services/settings_reader.c) checks the active channels after loading settings and before committing profile writes. A missing file still requires a check of the retained values. A missing table on an active channel stops the emulator at `openq5_settings_fault` with status 7. The [early stop tests](../reconstruction/thermal_early_sensor.py) cover 66 rejections, 36 inactive channels, 24 corrections and nine normal controls. [Retained edits](../reconstruction/thermal_sensor_repair.py) exercise a file correction followed by a saved correction.

The [hardware test mode](../reconstruction/sensor_override_test.py) can enable the bed even when the file disables it. The check includes that case. Existing file read or line errors take priority. The change only addresses the six known missing tables on the supported channel layouts. It does not validate the installed sensor or the heater circuit.

## Recovery and file selection

The [mapped prompt test](../reconstruction/display_confirmed_scan_board.py) supplies a successful file selection with a real emulated handle. If no move with X, Y and E follows, the scanner reaches the end of the file. The original caller can leave the file locked and the heater targets set after the dialog disappears. The [marker test](../reconstruction/display_saved_marker_board.py) checks two separate EEPROM paths. Marker `0xa7` uses the saved position directly. Marker `0xa8` also searches for a move.

1. With `confirm_recovery=True`, a saved job first opens dialog 2. [A restart after a fatal error](../reconstruction/thermal_confirm_no_move.py) stays cold before a touch. [OK with no eligible move](../reconstruction/display_recovery_eof_choice.py) still exposes the earlier failure.
2. With `check_recovery=True`, the caller checks the initial position, the scanner result and the final seek where applicable. It restores heat only after these checks pass. The [short file and error tests](../reconstruction/checked_recovery_test.py) cover the exact end of a file and errors in either seek. On failure it requests a stop, attempts to close the file, reports `Error:SD recovery failed` and draws the home screen. The [touch test](../reconstruction/display_recovery_guard_checked.py) checks all three FAT types, including both simulated responses to a write with interrupts masked. A reported failure does not undo earlier changes to the card.
3. Without a hold, [starting a second job](../reconstruction/display_serial_recovery_overlap.py) during the prompt can leave the first job's name in EEPROM and the second job's settings on the card. With `hold_recovery=True`, the dispatcher refuses named `M23` and `M32` requests and refuses `M24` and `M25` while the decision is pending. The [two-job test](../reconstruction/display_serial_recovery_held.py) checks an initial prompt and another prompt after reset. Card removal and remount remain available.

These tests use generated files and simulated inputs. A successful search does not establish that the saved record belongs to this copy of the job or that a physical restart would be safe.

## Protected service tests

The [earlier recovery test](../reconstruction/recovery_media_test.py) demonstrated a saved position applied to a replacement file. The protected link refuses both `M30` and `M28` while waiting for the recovery decision. It consumes refused upload lines through `M29`. If Cancel cannot remove the recovery record, the [retry test](../reconstruction/recovery_cancel_test.py) requires the prompt to stay open until a successful remount and retry. A [fresh start](../reconstruction/sd_provider_saved_name.py) saves and checks the new name before the file becomes active.

The [name length tests](../reconstruction/recovery_name_limits.py) start jobs after Cancel on FAT12, FAT16 and FAT32. The 32-byte slot holds a complete 31-byte path and its terminator. At 32 bytes the program warns the operator, clears the old name and skips recovery writes. On reset the first case offers the correct job and the second opens Home. If a record survives release and remount, the protected link refuses to start a different job. A matching name alone cannot identify the contents of a file.

The [automatic test mode](../reconstruction/display_hardware_mode.py) can start heat and motion without a button press. The [new startup policy](../reconstruction/display_startup_mode_guard.py) refuses it even with a usable sensor. A missing active sensor still stops the reader first.

The [screen comparison](../reconstruction/panel_temperature_test.py) checks ten filtered inputs around the 175 °C extrusion limit. Each program receives 60 temperature queries and 60 relative moves. The previous screen allowed eight moves below the limit. The corrected screen allowed zero. Each permitted move still produced 36 simulated extruder steps. A separate set of calls checks the Home, Print and tool selection labels. These results apply to the service builds. The independent cold test inhibits motion throughout.

## Identifier display

With `panel_identifier=True`, page 23 uses a [separate encoder](../src/services/panel_identifier.c) and [renderer](../src/services/panel_identifier_draw.c) for the 20-byte status field. It keeps the previous text in the window and the packed symbol on the stack. It does not use the motion queue for scratch storage.

The [encoder test](../reconstruction/display_identifier_model.py) checks 673 inputs, including one blank. All 672 nonempty data and parity blocks matched. All 425 version 1 grids matched. For the other 247 inputs the original comparison stops before version 2 pattern generation. The [display test](../reconstruction/display_identifier_panel.py) reads the simulated LCD writes, decodes twelve symbols and checks 474,253 pixels including a clear operation. It protects the first 4 KiB of RAM against writes during the panel test. This replacement does not establish the missing behavior of the original general QR encoder.

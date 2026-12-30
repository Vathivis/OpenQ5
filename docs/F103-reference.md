# DEV-09 tower homing test

The [DEV-10 test](F103-park.md) uses one approach and a common 10 mm descent. This page describes the earlier DEV-09 test.

**Development test for one supervised Q5.** This application contains F103 motor output code. It permits a short tower test with local confirmation. It has no printing, extrusion or heater command. USB installation is limited to the reviewed pair. The [previous direction check](F103-sensing.md#first-direction-check) used DEV-08.

## What the test does

[reference.c](../firmware/f103/reference.c) connects [the native homing controller](../firmware/f103/homing.c) to the F103 inputs and tower drivers. This is a new OpenQ5 implementation. It does not change the stock comparison totals. The board test uses a fixed short approach. A serial test request alone cannot start a move. Its distance and rate are fixed. SD files still run only in the preview.

[bench.c](../firmware/f103/bench.c) requires a confirmed application, a previous watchdog reset, a cold idle machine, an 8552 panel and the expected wiring. It rejects a pending card update, a closed switch, an active probe, a serial fault or a fault in the output checks. It also checks the saved profile, including 80 steps/mm on the three towers, positive homing, a Z home setting of 30 mm/s and trims of 0 through 40 steps. At least one trim must be zero. The test uses its own slower timing.

A locked scan checks 160 groups of 16 fresh nozzle and bed readings. A separate local hold and release is necessary. A touch during the run, loss of the host heartbeat, another serial byte or a failed check stops the cycle. The test keeps both extruder drivers disabled and all heater commands low.

| Phase | Test operation | Conditions for the next phase |
| --- | --- | --- |
| Check | Read the open switches three times. | All four inputs remain clear. |
| Seek | Approach the upper switches. Allow at most 640 pulses per tower. | Each tower stops at its first detected contact. Require three consecutive confirmations. |
| Back | Move down 160 pulses. | All three switches must release and stay open. |
| Repeat | Approach again at the lower rate. | Require contact after 140 through 180 pulses on each tower. |
| Align | Move down 160 pulses plus each saved trim. | All three switches must release. The probe must stay clear. |

During a phase the difference between tower pulse counts cannot exceed 80. The controller checks the input modes, direction pins, step levels, enables and heater pins. It samples the switches during the wait and again before each pulse group. It allows at least 5 ms between groups on the first approach and 15 ms in the other phases. The interval starts after the previous step pins return low. The test stops if the scheduled check is more than 1 ms late or the cycle reaches 14 s.

Each pulse uses a pair of port writes for the rising edges and a pair for the falling edges. An unused port gets a zero mask. The F103 leaves all unselected latches unchanged. [ST RM0008, section 9.2.5](https://www.st.com/resource/en/reference_manual/rm0008-stm32f103xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=173)

The two passes take longer than the [watchdog interval](F103-bench.md#watchdog-on-the-q5). Only 32 new groups of checked pulses permit a refresh. The firmware checks the watchdog settings and link again first. It writes the reload key specified by ST. [STM32F1 watchdog definitions](https://github.com/STMicroelectronics/stm32f1xx-hal-driver/blob/master/Inc/stm32f1xx_hal_iwdg.h#L99-L104)

After an armed test the controller disables the drives before reporting the count for each tower in each phase. A group can contain one, two or three step pulses. The counts describe requested edges. They do not measure carriage travel. The watchdog resets the controller and the position stays unknown.

## Run the offline tests

```powershell
uv run --offline --python 3.15t reconstruction/reference_test.py
uv run --offline --python 3.15t reconstruction/native_suite.py --reference
```

The first command builds both application slots and runs the board tests. The second includes the native component tests. Neither command needs a serial port, removable media or a vendor binary.

The [test model](../reconstruction/reference_test.py) calculates switch state from the rising edges at PE3, PE0 and PB5. It reads the direction latches separately. The model uses a three-step difference between switch closing and release. It does not supply the homing controller with a result. The ordinary output guard remains in effect outside the one authorized test window.

| Slot | First contact X, Y, Z | Second contact X, Y, Z | Final downward pulses X, Y, Z |
| --- | --- | --- | --- |
| A | 56, 48, 30 | 160, 160, 160 | 186, 178, 160 |
| B | 18, 51, 47 | 160, 160, 160 | 186, 178, 160 |
| A | 47, 18, 51 | 160, 160, 160 | 186, 178, 160 |
| A | 640, 632, 614 | 160, 160, 160 | 186, 178, 160 |

The four runs cover all seven nonempty tower combinations. The B run crosses the 24-bit timer wrap. The tests check the selected pins, minimum intervals, fresh sensor groups and watchdog refreshes. The test clock advances on register reads. Use these results to check the sequence and bounds only. They cannot establish real pulse widths, switch wiring, physical clearance or available motor torque.

The guard tests rejected 23 requests before arming. After arming, 16 checks stopped on loss of control, bad inputs or output faults. Another nine tests covered missing contacts, failed release, premature release, contact after release, an early or late second approach, no switches, bounce and a probe signal before the final pulse. When only Z failed to close, X and Y stopped after 56 and 48 steps. Z stopped at 128. With all switches missing, all towers stopped at 640. These limits cannot prevent a collision if a real switch fails close to the mechanical stop.

Two issues appeared in the first emulated build. A delay before a rising edge could leave only 4.8 ms before the next edge. The revised sequence starts timing at the end of the pulse. An instruction trace of a Z-only step also showed a skipped register load in the emulator after a conditional port write. Both writes now run on every step, including an empty port mask. The tests observe the port addresses and values.

## PC checks for a supervised test

Use only the reviewed pair for this Q5. Earlier DEV-08 remains available as a separate fallback. The [USB client](../reconstruction/usb_client.py) verifies both slot images against the registered SHA-256 values, addresses, lengths, checksums and interrupt vectors. A normal installation first transfers the selected application to the monitor for a RAM check. Only the inactive slot is a write target. A stopped application fails the normal update check. The selector can restart the existing confirmed application before a fresh check.

```powershell
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 9 --with-previous
```

This command builds and tests the pair locally. It uses the previously reviewed DEV-07 archive for the older backup slot in the emulator. It does not open a serial port or create an SD installer. The upgrade tests start with DEV-08 B at sequence 10. They test an application restart, both transfer passes, refusal to move during a trial, loss of a confirmation request or reply, an invalid screen, a failed ADC and a return to DEV-08.

The [bench client](../reconstruction/bench_client.py) handles a single request. Before a tower test it checks the confirmed image, output locks, temperatures, watchdog flag, four open inputs, machine profile and saved switch trims. During local confirmation and movement the client sends heartbeat bytes. It never retries the movement request. It checks the four phase reports, sensor groups, total pulse count, restart image, watchdog flag and final switch states. A stop at the first approach limit is an incomplete test. Do not treat it as a reference position.

The owner must be at the printer. Check the three switches and motor directions first. Remove the probe and keep the path clear. Keep hands away from the carriages. Switch off immediately if the motion is wrong or a tower continues against a switch. See the [Klipper checks for endstops, steppers and homing](https://www.klipper3d.org/Config_checks.html#verify-endstops). The [FLSUN Q5 reference](https://github.com/Flsun3d/Flsun_Speeder_Pad/blob/bb4bb2dcf55ee68572bbdf0c14a005d1be01e9a8/firmware/Q5-klipper/printer.cfg#L24-L55) lists PA15, PA12 and PC4. The owner checked the mapping on this printer. The test uses its own travel limits and rates.

## DEV-09 hardware result

The local two-slot ZIP contained 88,140 bytes. SHA-256 was `92952c89083f9c3b398fe2ca88964fc3ece6424d816aad3a244473547fc344bd`. A clean source export and two local builds produced the same slot payloads. Each application used 60,196 bytes, with 19,468 bytes in BSS. Slot A used CRC `EB5BF907`. Slot B used CRC `C3442ED3`.

On 30 December 2026 the Q5 restarted the previously stopped DEV-08 through the selector. The saved checksum was valid. The three tower settings were 80 steps/mm with trims of 26, 18 and 0 steps. All four inputs were open. The RAM pass returned `CHECKED EB5BF907` after 134.4 seconds. The write pass returned `STAGED EB5BF907`. The trial reported both output locks and passed the ADC and display checks. After confirmation the selector started DEV-09 in A at sequence 11. The two passes and restart took 306.27 seconds and 472 data blocks. DEV-08 remains in B.

The separate watchdog check ended with `DONE TIMER 0 LOCKED RESET`. The Q5 restarted with the watchdog flag set. The first panel request ended with `CANCELLED` before `START`. The PC read the stop and closed the connection. This request did not move the carriages.

### First approach

After the owner confirmed readiness again, the selector restarted DEV-09. The new request at 17:58:54 local time required a separate hold and release. The board reported 21.4 °C on the tool and 21.1 °C on the bed before motion.

| Phase | X | Y | Z |
| --- | ---: | ---: | ---: |
| Seek | 557 | 637 | 637 |
| Back | 0 | 0 | 0 |
| Repeat | 0 | 0 | 0 |
| Align | 0 | 0 | 0 |

The controller reported `GUARD TOWER SPREAD` and `ABORT GROUPS 637 LOCKED RESET`. The difference reached 80 requested pulses, nominally 1 mm. The next group would have exceeded that limit. The limit stopped the test before the 640-pulse cap. The controller took 641 sensor groups. The longest scan took 2,870 µs, and the maximum difference between filtered temperatures was 3.0 °C. These readings cannot establish the exact position of the carriages.

After the watchdog restart all three switches and the probe read open. The tool read 21.2 °C and the bed 21.0 °C. Both power reports and targets were zero. There were no reported serial errors or drops. `M114` returned `Position unknown. Not homed.`

The owner saw upward movement. After release the estimated switch gaps were 5 mm on X, 10–15 mm on Y and 2 mm on Z. We did not establish when Y fell behind. The controller does not measure carriage position after it disables the motors.

The linked ARM test reproduced the same 557/637/637 stop and 641 sensor groups with simulated switch contacts set for 557/638/638 pulses. Contacts set for 557/637/637 completed the cycle in the model. This shows why the old first-pass limit can stop a working machine. These simulated contact locations are not measurements of the Q5.

## File preview

DEV-09 also runs the [Q5 slicer examples](F103-native-executor.md) on the linked board. A simulated card puts the arc command across a sector boundary. The two programs use absolute and relative extrusion. The second pauses before its final commands. They finish after 27 and 20 commands with all physical outputs disabled. An invalid heater power limit in a record with a valid checksum blocks the file before the first command. The demo retains its original model settings so that earlier tests remain reproducible.

### Find an error in a file

The SD preview page and `SIM LINE?` show the physical line, its starting byte offset and the parsed command. For example, `LINE 3 OFFSET 12 G1` identifies the move on the third line. The first line is 1. Its offset is 0. Comments and empty lines count. The optional G-code `N` field has no effect on these numbers. A CR and LF together end one line even across an SD sector boundary. A final line needs no terminator.

If the command is malformed, the report omits the command name. If a sector read fails, the report gives only the first unread offset. `NO SD LINE` means that no file line is available. The location stays available at a pause or rejection and clears for a new job. `SIM?` retains the full event count and fault details.

`COLD EXTRUSION` means the model rejected an E move because the nozzle was not ready. This can occur after `M104 S0`. `EXTRUSION TEMP LOST` means the model lost its required temperature during a move. The preview stops in both cases. It never silently skips the move.

### Check the motion queue

The SD model now prepares each feed move with the [pulse queue](../firmware/f103/pulse_queue.c) and [compare scheduler](../firmware/f103/pulse_clock.c) used by the TIM2 examples. The preview advances a virtual clock. It does not configure TIM2 or drive the step pins. Homing, the grid test and the temperature model still have their own feedback.

`SIM QUEUE?` reports feed moves started, batches prepared, timer comparisons, events issued, queue depth and the first queue fault. A long interval can span more than one comparison. Each batch adds up to 16 events. A pause freezes the queued move and the model clock. A cancellation discards the queued move. Only an acknowledged last event commits its endpoint.

The [event test](../reconstruction/native_buffered_test.py) compiles the direct interpreter and the buffered interpreter separately. It compares times, commands, modes, axes, step masks, directions, temperatures, fan and heater requests for all 289,775 events in six programs. The comparison includes 189,807 queued feed events. It tests agreement between two execution paths that share the same planner. It cannot verify the physical timing of a printer.

| Program | All events | Feed events | Timer comparisons |
| --- | ---: | ---: | ---: |
| Fragmented file | 27,245 | 17,526 | 17,526 |
| Absolute extrusion | 77,813 | 50,111 | 50,111 |
| Relative extrusion | 83,861 | 49,189 | 49,189 |
| Low speed | 2,169 | 1,322 | 4,094 |
| Cold extrusion stop | 55,836 | 39,167 | 39,167 |
| Loss of temperature during a move | 42,851 | 32,492 | 32,492 |

The test also checks that no further step occurs after a missing queue entry, a closed switch, a missed timer comparison, a direction mismatch or cancellation. The board test covers a pause with queued steps, resume, cancellation and `M112`. All tests use synthetic files and emulated peripherals.

## Use a completed grid in a file preview

The completed **model** grid stays in controller RAM until reset or another successful survey. The survey uses a simulated inclined surface. None of its points came from a physical probe. The model never stores these points in the Q5 settings or writes to the card.

1. In the board emulator, run `SIM PROFILE grid=13 rim=89` or select a grid on the screen. Wait for 169 contacts and `COMPLETE`.
2. Select a file under **SD FILES**. The file page shows the grid size and the ring setting. Touch **GRID OFF** to change it to **GRID ON**, then touch **SIMULATE**. You can also use `SIM MAP ON` or `SIM MAP OFF` before starting the file.
3. Read `SIM MAP?`. For example, `SIM GRID 13X13 RIM 89 NEXT ON FILE OFF` means the next file starts with correction on. The current or last file has correction off. `FILE NONE` means no file has the grid. `SIM GRID NONE` means no survey has completed since reset.

A new grid starts with correction off. A cancelled or failed survey preserves the previous grid and its setting. Starting a file takes a fixed reference to the grid. Neither a running file nor a paused one permits an external change. A different card profile does not replace the completed map. `M503` continues to show the card settings.

The [DEV-14 test](../reconstruction/grid_publication_test.py) delivers a cancellation during virtual probe removal, after all 36 contacts of a replacement scan. The next file still gets all 25 heights of the previous 5 × 5 grid with its 89 mm ring and correction enabled. A file can switch its own correction off and then cancel without changing the saved selection. After a successful 6 × 6 survey, the next file receives all 36 new heights with correction disabled.

The [stock command handler](../src/f103/dispatch_m.c) uses `M323` for Z correction. The file interpreter accepts whole `S` values. Values of one or more enable correction. Zero or less disables it. A bare `M323` leaves the state unchanged. Use `SIM MAP?` to read the state. Requests to enable a missing grid, fractional settings, unsupported arguments and requests for persistent writes such as `P1` stop the preview. `P0` is permitted. These commands apply only to the file model.

This is a community implementation. It uses [circular interpolation](../firmware/f103/survey.c) at each planned point, without the original 5×5 grid or its height fade. At a known position a change of state adjusts logical Z by the opposite of the correction change. It preserves fractional coordinates, `G92` offsets and all three tower positions. An invalid new position stops the preview. No setting can establish an unknown position.

The [interpreter test](../reconstruction/native_correction_test.py) compares independent tower calculations at both 89 and 95 mm. It also checks a nonzero center height, opposite arcs, fractional Z, relative motion, homing, invalid grids and both Z limits. The [linked board test](../reconstruction/reference_test.py) checks both display types and both application slots. On the synthetic surface at X0 Y−89 mm, returning to the same programmed Z with correction enabled adds eight steps on each tower. Switching correction alone adds none.

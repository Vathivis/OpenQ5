# DEV-09 tower homing test

**Offline only. Do not install this target.** The application contains real F103 motor output code. The tests run that code on emulated peripherals. The USB client does not accept this build. The last [physical direction check](F103-sensing.md#first-direction-check) used DEV-08 and stopped with the outputs locked. We did not test upward movement on the printer.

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

The three runs cover all seven nonempty tower combinations. The B run crosses the 24-bit timer wrap. The tests check the selected pins, minimum intervals, fresh sensor groups and watchdog refreshes. The test clock advances on register reads. Use these results to check the sequence and bounds only. They cannot establish real pulse widths, switch wiring, physical clearance or available motor torque.

The guard tests rejected 23 requests before arming. After arming, 16 checks stopped on loss of control, bad inputs or output faults. Another nine tests covered missing contacts, failed release, premature release, contact after release, an early or late second approach, no switches, bounce and a probe signal before the final pulse. When only Z failed to close, X and Y stopped after 56 and 48 steps. Z stopped at 128. With all switches missing, all towers stopped at 640. These limits cannot prevent a collision if a real switch fails close to the mechanical stop.

Two issues appeared in the first emulated build. A delay before a rising edge could leave only 4.8 ms before the next edge. The revised sequence starts timing at the end of the pulse. An instruction trace of a Z-only step also showed a skipped register load in the emulator after a conditional port write. Both writes now run on every step, including an empty port mask. The tests observe the port addresses and values.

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

# DEV-13 and DEV-14 two-pass homing and the first planned move

**[DEV-14 completed two-pass homing on the Q5](#two-pass-homing-on-the-q5).** Both contacts, the saved offsets and the planned descent ran on the same board. An earlier attempt stopped on an unstable contact. The [DEV-12 run](F103-full-home.md#dev-12-hardware-result) had established the direction and first contact on each tower.

DEV-13 and DEV-14 keep the drives on between the second contact and one planned vertical move. The [board routine](../firmware/f103/reference.c) uses the [same delta geometry](../firmware/f103/delta.c) and [line planner](../firmware/f103/path.c) as the motion simulation. A cold test has five phases. These counts apply to the saved settings from the test Q5.

| Report | What the board does | Pulses on X / Y / Z |
| --- | --- | --- |
| `SEEK` | Raise all towers. Stop each one at its first contact. | 1 through 17,642 per tower |
| `BACK` | Move all towers away. Check that each switch opens. | 160 / 160 / 160 |
| `REPEAT` | Approach each switch again at one third of the original rate. | 140 through 180 per tower |
| `ALIGN` | Move down 2 mm plus the saved offset for each tower. | 186 / 178 / 160 |
| `TRAVEL` | Use the planner to move down 8 mm at the centre of the bed. | 640 / 640 / 640 |

The second contact sets the reference. From there, the total downward commands are **826, 818 and 800 pulses**. The different counts include the saved 26, 18 and 0 step offsets. DEV-12 sent 800 pulses to each tower after the first contact.

## How the planner gets its position

The machine stores a Z length of 218.529 mm and a lift of 0 mm. The controller uses 80 units per millimetre. It first truncates the length to 17,482 whole steps. It then subtracts the lift and rounds the result down. For example, a 0.010 mm lift reduces the limit by one step. The [PC client](../reconstruction/bench_client.py) does the same calculation using the two settings rows. The first approach allows this height plus 160 steps.

For each tower the controller subtracts the actual alignment pulse count from the switch position. It compares all three results with the inverse kinematics at the start of the line. It rejects a mismatch before it sends a travel pulse. The offsets are already in the switch position. Adding them again to the line would move the start away from the centre.

With the saved settings the start is X 0, Y 0 and Z 216.525 mm. The end is X 0, Y 0 and Z 208.525 mm. These are commanded coordinates. The test does not measure nozzle clearance or detect belt slip. The 8 mm line uses a feed rate of 150 mm/min and an acceleration of 300 mm/s². Every pulse group on this line must move all three towers down. The first and last 40 groups have a target interval of 10 ms. The middle groups use 5 ms.

The source comparisons for the offset direction and height calculation are [switch offsets](../src/f103/delta_endstops.c), [saved values](../src/f103/dispatch_g.c), [homing](../src/f103/sd_home_delta.c) and [kinematics](../src/f103/kinematics.c). The native implementation reads settings in thousandths of a millimetre. Agreement on these examples does not prove equivalence for all stock floating-point values.

## Stop and reset

The panel shows `TWO PASS HOME`. The test requires a local hold and release. A USB update or a serial status check cannot start motion. A switch that closes between the two input reads stops its own tower on either approach. Three consecutive samples must confirm contact within eight checks. The PC must continue sending heartbeats. A lost contact, incomplete release, unexpected probe signal or invalid path stops the test. The timer limit is 120 seconds. A failed switch can let a carriage reach a mechanical stop before the pulse limit.

The test ends with the heaters off and the motors disabled. It clears the position at restart. It cannot run arbitrary motion commands, extrude, heat, print or save a calibration. It does not establish a persistent origin for a job.

## Reproduce the offline tests

Run from the repository root with the Python packages in the local uv cache.

```powershell
uv run --offline --python 3.15t reconstruction/two_pass_test.py
uv run --offline --python 3.15t reconstruction/native_suite.py --contact --two-pass
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 13 --with-previous
```

The [first test](../reconstruction/two_pass_test.py) reads the actual GPIO writes in both linked ARM applications. It checks pulse masks and timestamps separately from the serial reports. It also examines the call to the line planner while the drives are still on. The second command includes the earlier DEV-12 regression. The last command rebuilds DEV-12 and uses the existing local DEV-11 bundle for the backup slot. Omit `--with-previous` to use DEV-12 in both starting slots.

| Simulated input | Result |
| --- | --- |
| Initial gaps of 302 / 917 / 87 steps | 2,063 groups including the full planned line |
| X and Z close between reads on the repeat pass in B | The repeat counts are 160 / 160 / 160 even though the first counts are 17 / 47 / 76 |
| Repeat contacts at 140 / 180 / 160 and offsets of 0 / 40 / 9 | Alignment sends 160 / 200 / 169, then the line sends 640 per tower |
| Contact settles on sample eight or nine | Eight passes. Nine stops before alignment. |
| A switch or the probe closes after 639 travel steps | The last travel pulse is withheld |
| 230 mm length, last switch closes at 18,560 steps | All 19,706 groups complete within the simulated time limit |
| 230 mm length, 0.010 mm lift, missing Z contact | The test stops at 18,559 upward steps without reversal |

Both 61,200-byte applications linked with 19,704 bytes of static RAM and 43,416 bytes between the end of static data and the stack top. The model verified the transfer from DEV-12 in B to DEV-13 in A, the next transfer to B, a missing confirmation reply, and recovery after failed display or ADC checks. The CRC values are `5CE94FAA` for A and `B7441C32` for B. These are local development builds. No USB bundle is in Git.

## Stop checks at the first planned move

The [transition test](../reconstruction/reference_boundary_test.py) closes X and Y between the two switch reads on the second approach. The controller sends 160 repeat steps on X and Y, then six more on Z alone. The three alignment counts are 186, 178 and 160. In the successful case all 640 planned groups follow. This gives 1,175 pulse groups and 36 watchdog refreshes.

With a serial stop, a switch closure, a sensor at its upper rail or a conversion timeout at the start of the planned line, each run ends at 535 groups. No travel step occurs. A separate pair of tests fails the last bed conversion in a window during the second approach. Each stops at group 191, before the next watchdog refresh at group 192. The emulator checks heater outputs, driver disables and the order of the step writes up to the final report. It stops before the physical watchdog would reset the board.

The [temperature check](../reconstruction/cold_window_test.py) varies one conversion through all 4,096 counts on each channel in both ARM slots. The locked check uses 4 ms intervals. During motion the board takes 16 new pairs per scheduled interval. A rail reading stops the check after both conversions of the pair finish. A timeout sets a persistent ADC fault. A new serial byte received after the last check before a step can still be followed by one pulse group. The planned 5 and 10 ms intervals exclude the time spent sending and checking the pulses.

The raw and filtered limits apply at different stages. Each individual count must be between 3,847 and 4,012. The filter discards the low two bits of each conversion, then rescales the sum. A steady 3,847 becomes 3,844 and fails the filtered temperature check. A steady 3,975 becomes 3,972 and passes if the two sensors agree. These results describe the integer calculation. They cannot establish actual sensor accuracy or nozzle clearance.

Run the two checks separately or use `native_suite.py --two-pass`.

```powershell
uv run --offline --python 3.15t reconstruction/reference_boundary_test.py
uv run --offline --python 3.15t reconstruction/cold_window_test.py
```

## DEV-14 panel deadline

The panel requires three clear observations, a fresh hold of 26 observations inside the button and three observations after release. DEV-13 checked the 30 second limit at the start of the loop. A release could finish after the deadline. The [linked test](../reconstruction/panel_window_test.py) reproduces a confirmation at 30.004500 seconds in DEV-13. It sends a cancellation immediately after permission so the request stops before `START`.

DEV-14 checks the elapsed time again after the last touch read. It uses that same time to check the age of the last received heartbeat. The final heartbeat must be less than 100 ms old. A release at 29.999999 seconds passes. Releases at 30.000000 and 30.004500 seconds time out. Both slots use the Q5 panel ID. Slot B also tests a counter wrap during the last read. A second request after either cancellation or timeout fails until reset. These are synthetic clock readings. They do not measure display latency.

```powershell
uv run --offline --python 3.15t reconstruction/panel_window_test.py
```

## DEV-14 card check before reset

A watchdog reset can pass through the original SD loader. OpenQ5 checks the card before a watchdog or homing test. The controller must finish a root directory scan and refuse the request when it detects a pending `.BIN` file. Leave the card in place for the test. The check covers the card at the time of that scan.

In DEV-13, the text filter for the panel could discard a row before this check. On a simulated card, `Robin_nano.bin` blocked the request. The status check reported `SD OK` with `Původní.bin` and a short name ending in `.BIN` on the same card layout. A bad FAT link at the end of a full root cluster could also make the scan stop early and select the default grid.

DEV-14 checks the original three extension bytes and the validated UTF-16 long name before the display filter. It continues scanning after the 32 visible job slots fill. A bad, reserved or out-of-range link in a FAT32 root chain now reports a directory error. A valid end marker still allows the default profile if the directory has no `Q5.CFG`.

The [ARM test](../reconstruction/card_reset_test.py) runs both `BENCH WATCH` and `BENCH REFERENCE` against both slots. It covers hidden entries, names in separate clusters, a short name with an extended character, recovery after a failed read and adding or removing an update between scans. It checks for zero watchdog starts, motor steps, heater activity and flash writes on refusal. All directory data is synthetic. The test does not determine which names the original loader accepts.

```powershell
uv run --offline --python 3.15t reconstruction/card_reset_test.py
```

## DEV-14 update and recovery

The [package test](../reconstruction/controller_package.py) skips DEV-13. It starts with the recorded DEV-11 image in A at sequence 13 and DEV-12 in B at sequence 14. The USB status query identifies only the selected slot. The emulator uses the recorded contents of the other slot.

| Slot | DEV-14 bytes | CRC32 |
| --- | ---: | --- |
| A | 61,864 | `557BE844` |
| B | 61,864 | `1BD14744` |

The [USB client](../reconstruction/usb_client.py) checks both files against their registered SHA-256 values and the selected slot address. Before erasing a page, it checks the transfer in RAM. The trial must return the expected identity, output locks, ADC and display checks. The PC confirms the new slot only after those checks pass. The model also checks the previous slot and monitor byte for byte.

A lost reply after confirmation can make a successful install look incomplete. Repeating the old command in the emulator erased 31 pages in B and replaced DEV-12. For a DEV-14 install, the PC now requires a confirmed DEV-12 source. If DEV-14 is already selected, it stops after one status query. Status and recovery remain available. This check applies to the PC client. The monitor still supports other upgrades.

The [confirmation tests](../reconstruction/usb_confirmation_test.py) use the same flash contents immediately before and after the confirmation word changes. The model selects B14 before the write and A15 after it. A reset during a real power failure remains untested.

Run these checks offline. The first command rebuilds DEV-11 for the backup slot. Add `--with-previous` to check an existing local DEV-11 archive instead. The package stays in the ignored build directory.

```powershell
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 14
uv run --offline --python 3.15t reconstruction/usb_confirmation_test.py
uv run --offline --python 3.15t reconstruction/native_suite.py --dev14
```

## DEV-14 hardware result

The Q5 ran DEV-12 in B at sequence 14. The PC verified the 61,864-byte transfer in RAM, wrote A once and started a trial. The trial passed its identity, lock, ADC and panel checks. The PC confirmed A at sequence 15 with CRC32 `557BE844` and restarted the selected application. It did not issue another install. USB reports the active slot. There was no readback of B.

The idle Q5 reported a Z length of 218.529 mm, zero lift and offsets of 26, 18 and 0 steps. The first approach limit was 17,642 steps per tower. The selected grid was the default 10 × 10 with no second ring.

The locked sensor test passed 160 windows. The longest took 2,859 µs. The independent watchdog restarted the application in A. All four inputs were open. The nozzle read 21.0 °C and the bed read 20.7 °C with both targets and power readings at zero. The serial report had no errors or dropped bytes. These checks requested no motor steps or heating.

## Two-pass homing on the Q5

The owner supervised two movements on 31 December 2026. Both used the same A15 application, the same saved profile and the same contact checks. Each column gives X / Y / Z pulses reported by the Q5.

| Run | First contact | Backoff | Second approach | Alignment | Planned line |
| --- | ---: | ---: | ---: | ---: | ---: |
| Stopped | 2,912 / 2,912 / 2,463 | 160 / 160 / 160 | 159 / 159 / 160 | 0 / 0 / 0 | 0 / 0 / 0 |
| Completed | 3,585 / 3,842 / 3,841 | 160 / 160 / 160 | 159 / 160 / 159 | 186 / 178 / 160 | 640 / 640 / 640 |

The first run stopped at `UNSTABLE` after 3,232 pulse groups and 3,248 sensor windows. The owner saw both approaches. When the motors released, Y slid down the most. The restart cleared the position. All switches were open on the next read.

On the second run, Z and X each needed one pulse less on the repeat approach than the backoff count. The planner used the position after alignment and kept the drives enabled for the full 8 mm line. The final downward commands from the second contacts were 826 / 818 / 800 pulses. The owner saw all three carriages descend and stay in place after the restart. This observation does not measure distance, nozzle height or motor slip.

The Q5 reported `GUARD OK` and `DONE GROUPS 4988 LOCKED RESET`. The longest of 5,003 sensor windows took 2,873 µs. The PC completed 685 heartbeat writes with at most 64.84 ms between them. After the watchdog restart, all four switches were open. The nozzle read 21.0 °C and the bed 20.7 °C. Both power readings and targets were zero. There were no serial errors or dropped bytes. The controller reported `Position unknown. Not homed.` after it released the motors.

### Why the first run stopped

A pulse group can step up to three towers. A sensor window also runs on a tick with no pulse. On the first run there were 16 windows without a pulse. Three belonged to the initial check, three to settling on the first approach and three to the backoff. That leaves seven after the last group of the second approach.

The [input latch](../firmware/f103/reference.c) saw X, Y or both close after pulse 159. At least one of those inputs was open at the next scheduled read. That tower stayed still. The latch and this read consumed two observations while Z took pulse 160. The [homing routine](../firmware/f103/homing.c) needs three consecutive closed samples within eight observations. The seventh remaining tick reached observation nine and stopped the run. Even a third closed sample at that point would be too late.

The raw switch samples were not logged. The totals cannot identify the affected tower, the cause of the signal or the stability of Z. The drop after power release does not identify a faulty switch.

The [ARM replay](../reconstruction/repeat_contact_test.py) uses the two sets of hardware counts with synthetic input changes. An isolated X signal and intermittent Y signals both reproduced the 3,248-window stop. Three closed samples ending on observation nine also stopped there. A contact held through the first scheduled read followed by a loss needed 3,249 windows. The successful replay checked all 4,988 masks, the call to the line planner and the output shutdown.

```powershell
uv run --offline --python 3.15t reconstruction/repeat_contact_test.py
```

### Two other requests ended before motion

One request returned `PANEL CANCEL` while the owner was moving the carriages by hand. This code means the panel reported a contact outside the hold area. The owner did not select Cancel. The evidence cannot establish why the reading occurred. A separate request returned `PANEL TIMEOUT` after the owner missed the 30-second window. Neither request produced a start report. Each time, the PC verified the stopped output locks and restarted the same confirmed application through USB1 without writing flash.

## Remaining checks

Measure the repeatability of the reference and the actual nozzle travel. Check lateral movement, sustained timing and position retention separately. The [manual probe input](F103-probe-input.md#q5-hardware-result) works on this Q5. The installed probe height, automatic contact during travel, live thermal control and printing still need independent verification. The native tests do not change the 942 verified stock functions or the 20 partial functions.

# DEV-11 and DEV-12 full travel homing tests

The [DEV-10 approach](F103-park.md#first-independent-approach) stopped after 320 upward pulses on all three towers. The owner had moved the carriages lower before the test. The estimated starting gaps were no longer suitable as travel limits.

## One continuous approach

Each carriage moves up until its own switch closes. The [controller](../firmware/f103/reference.c) suppresses further upward pulses on that tower at the first contact. The remaining towers continue upward. Three consecutive samples must confirm each contact. The controller does not need a measurement of the starting gaps.

When all three switches have closed, all three towers reverse once and move down together by 800 steps each. This is a nominal 10 mm at the checked setting of 80 steps/mm. The switch release tests, local confirmation and stop controls are the same as in [DEV-10](F103-park.md#one-approach-and-one-descent). No saved offsets or second approach apply to this test.

The [homing controller](../firmware/f103/homing.c) sets the limit for a missing switch from the available height plus 2 mm. The tested profile has a Z length of 218.529 mm and zero lift. The height converts to 17,482 whole steps. The approach can use up to 17,642 pulses on each tower. A switch on the last allowed pulse still counts. If a switch never closes, the controller reports `NO CONTACT` and omits the descent. A failed switch can permit a carriage to reach a physical stop first. Keep the power switch in reach and cut power if a carriage continues against a stop.

The minimum interval is 5 ms between pulse groups. The [board code](../firmware/f103/bench.c) adds successive timer differences so a long move can cross the 24-bit timer wrap more than once. It stops at 120 seconds. The [PC client](../reconstruction/bench_client.py) sends heartbeats during the continuous move and allows 122 seconds for the reply. The board still checks the link and cold sensors and refreshes the watchdog only after another 32 pulse groups. There is no automatic retry.

A physical request needs a local hold and release. A failure before motion now identifies the condition, such as `PANEL TIMEOUT`, `PANEL SHORT HOLD`, `PANEL INPUT` or `PANEL LINK`. A USB install alone cannot start the motors. Printing, extrusion and heater commands remain disabled.

The board counts step edges. It cannot measure a belt slip or a change after the motors switch off. It reports position unknown after the restart. This is a supervised development test. It does not keep a calibrated XYZ origin.

## Offline verification

```powershell
uv run --offline --python 3.15t reconstruction/full_home_test.py
uv run --offline --python 3.15t reconstruction/native_suite.py --full-home
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 11 --with-previous
```

The [ARM test](../reconstruction/full_home_test.py) calculates contact from the actual direction and step writes. The first command includes both ends of the search range. The second also runs the native component tests. The last checks the USB transfer and recovery in a model of the installed slots. It uses the DEV-09 archive for the older slot. Omit `--with-previous` to run the upgrade model without that archive.

| Simulated starting gaps in steps, X / Y / Z | Pulse groups | Downward pulses per tower | Result |
| --- | ---: | ---: | --- |
| 844 / 1,450 / 558 | 2,250 | 800 | All three switches beyond the former limits |
| 2,490 / 2,380 / 3,210 | 4,010 | 800 | Travel past the old 14-second stop |
| 17,310 / 17,642 / 17,592 | 18,442 | 800 | Y closes on the last permitted pulse |
| 17,502 / 17,592 / 17,643 | 17,642 | 0 | Missing Z contact, no extra pulse or descent |

The long successful run used 18,449 sensor groups and 576 watchdog refreshes. The simulated elapsed time was 103.761 seconds. The timer crossed multiple wraps. This result measures the model only.

## Q5 hardware result

The Q5 started from confirmed DEV-10 in B at sequence 12. The PC verified the DEV-11 archive before sending slot A. Both images contain 60,636 bytes. The RAM pass returned `CHECKED F20BF120` and the write pass returned `STAGED F20BF120`. The trial reported locked outputs and passed the ADC and display checks. The selector confirmed A at sequence 13 and restarted DEV-11. The update took 312.06 seconds and 474 data blocks. DEV-10 remained in B.

The Q5 reported 20.7 °C at the nozzle and 20.4 °C at the bed. The targets and power readings were zero. All four inputs were open. The serial report had no error or dropped byte. The saved switch trims were 26, 18 and 0 steps.

A separate test returned `DONE TIMER 0 LOCKED RESET`. DEV-11 restarted from A and reported the independent watchdog reset flag. Both output locks remained active. All four inputs were open.

### First continuous approach

The owner confirmed one continuous test at the printer. At 18:38:31 local time the PC requested the cycle. The Q5 reported 20.7 °C at the nozzle and 20.4 °C at the bed before motion.

| Tower | Upward step pulses | Nominal travel at 80 steps/mm | Downward pulses |
| --- | ---: | ---: | ---: |
| X | 4,224 | 52.8000 mm | 0 |
| Y | 6,327 | 79.0875 mm | 0 |
| Z | 3,458 | 43.2250 mm | 0 |

The owner saw all three carriages reach the switches. Y arrived last. The controller reported `GUARD NEW CONTACT` and `ABORT GROUPS 6327 LOCKED RESET`. The Q5 disabled its drives before the restart. The owner saw the carriages drop a little, with the largest drop on Y. The test did not command any descent.

The controller recorded 6,331 sensor groups. The longest scan took 2,873 µs. The largest filtered temperature difference was 3.4 °C. The PC completed 716 heartbeat writes with at most 63.7 ms between them. The controller restarted in A with all inputs open, zero heater power and targets, no serial errors or drops and unknown position.

## DEV-12 contact timing

DEV-11 checked the switch inputs when it planned a step and again just before the rising edge. If a switch closed between the two reads, the code stopped the whole run. The [revised pulse routine](../firmware/f103/reference.c) removes the step for that tower, restores its counter to the number of pulses actually sent, then checks the other towers before their pulses. If the last tower has arrived, there is no step to send.

The first contact holds the tower still. The switch must stay closed for three successive samples within eight checks. A short change of state while the switch settles cannot produce another upward step. Failure to settle stops the cycle. A loss of contact after confirmation also stops it. The controller keeps all three drivers enabled through the 800-step descent and disables them at the end. The carriages can still move under gravity after that.

### Reproduce the stop

```powershell
uv run --offline --python 3.15t reconstruction/contact_test.py
uv run --offline --python 3.15t reconstruction/native_suite.py --contact
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 12 --with-previous
```

The [test fixture](../reconstruction/contact_test.py) changes the modeled switch input after the planner reads both GPIO ports. The real printer supplied the three step counts and the last tower. The precise instant of contact is simulated. The fixture checks the actual GPIO writes in both linked programs.

| ARM program | Up X / Y / Z | Down X / Y / Z | Pulse groups | Sensor groups | Result |
| --- | --- | --- | ---: | ---: | --- |
| DEV-11 | 4,224 / 6,327 / 3,458 | 0 / 0 / 0 | 6,327 | 6,331 | NEW CONTACT |
| DEV-12 | 4,224 / 6,327 / 3,458 | 800 / 800 / 800 | 7,127 | 7,134 | DONE |

The test also closes several switches within one group, closes them on separate groups and checks the last valid settling sample. A switch that still needs a ninth sample stops the test before reversal. These results are independent of the stock comparison totals.

The ARM tests also close each pair of switches between the input reads. The remaining tower must continue alone. The tests compare the selected towers at every rising edge. They require 12 more Z steps after X and Y stop, 15 more Y steps after X and Z stop, and 10 more X steps after Y and Z stop. All three cases then require 800 downward steps on each tower. No printer input is used for these cases.

### DEV-12 hardware result

On 30 December 2026 the Q5 accepted the 60,744-byte slot B application. The RAM check returned `CHECKED CF8FBC28`. The write pass returned `STAGED CF8FBC28`. The trial reported locked outputs with the ADC and panel ready. The PC confirmed B at sequence 14 after 476 data blocks in 306.76 s. Slot A retained DEV-11 at sequence 13. A separate watchdog check restarted B with all four inputs open and the heater and motion locks active.

At 18:54:22 local time the PC requested one cycle. The owner confirmed it at the panel. Both temperature channels read 20.1 °C just before motion.

| Tower | Upward step pulses | Nominal travel at 80 steps/mm | Downward pulses |
| --- | ---: | ---: | ---: |
| X | 4,863 | 60.7875 mm | 800 |
| Y | 5,377 | 67.2125 mm | 800 |
| Z | 3,644 | 45.5500 mm | 800 |

Z stopped first, then X, then Y. The controller completed 5,377 upward pulse groups and 800 common downward groups. It reported `GUARD OK` and `DONE GROUPS 6177 LOCKED RESET`. There was no second approach or offset adjustment. The longest of 6,184 sensor scans took 2,875 µs. The PC sent 690 heartbeats with at most 63.8 ms between completed writes.

The owner saw all three carriages move down together and stay in place when the motors released. The commanded distance was 10 mm per tower. The test did not measure the actual distance or the final height of the nozzle.

After the restart, all three switches and the probe were open. The nozzle read 20.3 °C and the bed read 20.4 °C. Both power readings and both targets were zero. There were no reported serial errors or drops. `M114` returned `Position unknown. Not homed.` The next move that needs an absolute position must establish it again.

The [two-pass test](F103-two-pass.md) uses a second contact to establish the planner position before the drives switch off. DEV-13 stayed offline. DEV-14 passed its [USB and startup checks](F103-two-pass.md#dev-14-hardware-result) on the Q5.

# DEV-11 full travel homing test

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

# DEV-10 independent tower stops

The [first DEV-09 approach](F103-reference.md#first-approach) stopped when X had received 557 pulses and Y and Z had received 637 each. The 1 mm limit assumed that the carriages started at nearly equal distances from the switches. After the drivers switched off, the owner estimated the remaining gaps at 5 mm on X, 10–15 mm on Y and 2 mm on Z. We do not know when the gaps changed.

## One approach and one descent

DEV-10 is a cold test for this starting position. The [controller](../firmware/f103/reference.c) stops pulses to a tower as soon as its switch closes. The other towers continue upward. Three consecutive samples must confirm each contact. The controller checks each limit separately. It stops the cycle if a tower reaches its limit without contact.

| Tower | Maximum upward pulses | Nominal upward travel | Downward pulses after all contacts |
| --- | ---: | ---: | ---: |
| X, front left | 640 | 8 mm | 800 |
| Y, front right | 1,280 | 16 mm | 800 |
| Z, rear | 320 | 4 mm | 800 |

All three drivers stay enabled while the other towers approach. Once all switches close, the controller reverses direction once. All three motors receive the same 800 pulses. The saved setting is 80 steps/mm. The controller must see three consecutive open readings on each switch within the first 2 mm. A second contact stops the cycle. The minimum pulse interval is 5 ms in both directions. The time limit is 14 s.

There is no second approach or individual trim adjustment. The controller reports the ascent as `SEEK` and the descent as `BACK`. The two unused rows, `REPEAT` and `ALIGN`, must be zero. The [PC client](../reconstruction/bench_client.py) checks that the pulse group count equals the longest ascent plus 800. Seven extra sensor checks cover the initial open inputs, the last contact and the final release.

The [local confirmation and stop controls](F103-reference.md#pc-checks-for-a-supervised-test) remain active. The panel shows **HOME THEN DOWN 10 MM** and the three limits. Keep the probe off and the travel path clear. Use the power switch if a tower moves in the wrong direction or continues against a switch. This test has no heater, extrusion or print command.

The controller disables the drives and restarts. A carriage can move after the drives switch off. Equal pulse counts do not prove equal mechanical heights, a calibrated nozzle position or a retained home position. This application does not accept a normal `G28` command.

## Offline verification

```powershell
uv run --offline --python 3.15t reconstruction/native_suite.py --park
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 10 --with-previous
```

The first command runs the native component tests and the [linked ARM tests](../reconstruction/park_test.py). The second builds and checks the USB archive locally. The `--with-previous` option uses the reviewed DEV-08 archive for the older slot. Omit it if that archive is unavailable. Neither command opens a serial port.

| Model | First contact X, Y, Z in pulses | Descent X, Y, Z | Pulse groups |
| --- | --- | --- | ---: |
| Slot A, unequal gaps | 400, 1,000, 160 | 800, 800, 800 | 1,800 |
| Slot B, last permitted pulses | 640, 1,280, 320 | 800, 800, 800 | 2,080 |

The GPIO model derives the switches from the actual step masks and direction writes in each linked program. For each missing contact test, one switch is one step beyond its limit. The test checks that no extra pulse occurs. Other cases include a stuck switch, a lost contact, a second contact during descent and switch bounce. The PC tests reject an incomplete descent, any extra approach or offset, a wrong step count and a failed sensor check. These tests are separate from physical evidence and from the stock ARM comparison.

A separate test makes X the last tower to close. It activates the simulated probe on the 799th downward edge. The controller stops before pulse 800 and reports locked outputs. The tests also check that the board refuses a physical request during an active or paused preview, a timing test and a latched stop.

The USB model starts with DEV-09 in A and DEV-08 in B. It installs DEV-10 in B, checks both trial restrictions and restart, and tests a return to DEV-09. With a failed screen or ADC check it retains the earlier A image. These are simulated recovery results. The [USB procedure](F103-usb.md) keeps the current application in place during the transfer.

## Q5 hardware result

The Q5 started from confirmed DEV-09 in A at sequence 11. All four inputs were open. The PC verified the two reviewed slot images, each 60,476 bytes, and sent B for a RAM check. The Q5 returned `CHECKED 998759DE` after 134.1 seconds. The write pass returned `STAGED 998759DE`. The trial reported both output locks and passed the ADC and display checks.

The selector restarted DEV-10 in B at sequence 12. The two transfers, confirmation and restart took 309.24 seconds and 474 data blocks. Slot A retained DEV-09. The Q5 then reported 21.2 °C at the nozzle, 20.7 °C at the bed, both targets and power reports zero, all four inputs open and no serial errors or drops. It read the saved endstop offsets as 26, 18 and 0 steps. The test does not apply those offsets.

The separate watchdog check ended with `DONE TIMER 0 LOCKED RESET`. DEV-10 restarted in B with the watchdog flag set. The first request opened the panel at 18:19:09 local time. At 18:19:41 the PC received `CANCELLED` before `START`. The Q5 reported stopped with the outputs locked, all four switches open and no serial errors or drops. This request did not move the carriages.

A second request at 18:20:17 local time returned `CANCELLED` at 18:20:20. The locked scan completed but there was no `START` line. The four inputs were still open after the stop. This reply alone does not distinguish an early release, an invalid touch, a link stop or a change in a monitored input.

The owner reported that the screen closed before any touch. During the next 50 pairs of status queries all inputs were open. There were no recorded transitions, serial errors or dropped bytes. Nozzle readings were 20.7–21.7 °C and bed readings were 20.3–21.2 °C. The stopped controller rejected a separate `ADC?` query. These checks do not identify the reason for the earlier cancellation.

### First independent approach

On the next request at 18:22:00 local time, the owner confirmed the test on the panel. The board reported 21.1 °C on the tool and 20.6 °C on the bed at the start. All three motors received 320 upward step pulses. No upper input had closed. Z reached its 4 mm limit, so the board stopped with `GUARD Z LIMIT` and `ABORT GROUPS 320 LOCKED RESET`. The counters for the descent, repeat and offset phases all stayed at zero.

The controller reported 324 sensor groups, 49 first pairs outside the old single-pair rule, a longest scan of 2,869 µs and a maximum filtered difference of 2.7 °C. The PC completed 102 heartbeat writes with at most 64.1 ms between them. The controller restarted in B with all four inputs open and no serial errors or drops. It reported zero heater targets and power, locked motion and unknown position.

The owner had moved the carriages down before this test. All three moved up smoothly and stayed in place after the stop. The earlier visual estimate for Z stopped the approach before contact. [DEV-11](F103-full-home.md) uses the full configured travel range for all three towers.

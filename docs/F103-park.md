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

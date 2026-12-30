# DEV-13 two-pass homing and the first planned move

**Tested in the ARM emulator only.** The last [physical run](F103-full-home.md#dev-12-hardware-result) used DEV-12. Its three carriages stopped at the upper switches and moved down together. That check established the directions and the switch sequence. The controller had no position to give the motion planner after it switched off the motors.

DEV-13 keeps the drives on between the second contact and one planned vertical move. The [board routine](../firmware/f103/reference.c) uses the [same delta geometry](../firmware/f103/delta.c) and [line planner](../firmware/f103/path.c) as the motion simulation. A cold test has five phases. These counts apply to the saved settings from the test Q5.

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

## Remaining checks

Measure the repeat contacts, the actual vertical move and the released position on the Q5. Check sustained timing and position retention separately. The physical probe, workspace limits, live thermal control and printing still need independent verification. The native tests do not change the 942 verified stock functions or the 20 partial functions.

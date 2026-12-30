# DEV-08 cold sensor check

This development build addresses the [stop before the first step](F103-direction.md#supervised-direction-request). The earlier board did not record the failed condition. The new code checks the inputs with the motor outputs locked and reports a reason after a stop. The firmware has no heater, extruder, homing or printing operation.

## Check the sensors with the motors off

`BENCH SENSE` needs a confirmed application and the same cold, idle board conditions as `BENCH?`. It never starts a watchdog, displays a motion request, enables a drive, configures a direction pin or emits a step. An active preview, timer run, trial or previous stop blocks it. The program first reports `CHECKING LOCKED` and `SAMPLING LOCKED`. Then it checks 160 intervals of 4 ms each. Leave the screen clear during this check.

| Report field | Meaning |
| --- | --- |
| WINDOWS | Number of complete groups that passed the ADC checks. Each group uses 16 new nozzle and bed pairs. |
| SINGLE | Number of first pairs that the DEV-07 temperature rule would reject. A failure during a group can include its first pair here even if the group did not finish. |
| MAXUS | Longest measured time for one completed ADC, serial error and touch check, in microseconds. The test stops at 4,000 µs. |
| D10 | Largest absolute difference in the two filtered readings, in tenths of a degree Celsius. |
| GUARD | `OK` or the condition that ended the check. A stopped motor test also reports the number of requested step edges after it has locked the outputs. |

The PC [bench client](../reconstruction/bench_client.py) accepts a successful capture only with 160 complete groups, a valid count of first-pair rejections, a nonzero duration below 4,000 µs, a difference of at most 5 °C and `GUARD OK`. It checks the confirmed application, cold readings and idle conditions again. It sends no follow-up motor command.

## What changed

The [input check](../firmware/f103/adc.c) rejects a timeout, a reading at either rail and any individual reading outside counts 3,847 to 4,012. These are the limits for 0 to 32 °C in the [integer conversion table](../diagnostic/f103/sensors.c). The previous lower cutoff of 12 °C now applies to each group of 16 fresh readings. A single reading between 0 and 12 °C can pass only if the group passes. One reading above 32 °C still stops the test. The channel means must each be between 12 and 32 °C and agree within 5 °C. These checks are specific to the cold motor test.

The filter removes the two least significant bits of each conversion, then adds the counts and scales the total back to the 12-bit range. It keeps no samples from a previous interval. The preflight still uses 64 pairs. Averaging reduces the effect of individual noisy readings and takes additional conversion time. [ST application note AN2834, section 4.3.1](https://www.st.com/resource/en/application_note/an2834-how-to-optimize-the-adc-accuracy-in-the-stm32-microcontrollers-stmicroelectronics.pdf#page=39)

The [fixed direction check](../firmware/f103/bench.c) repeats the entire locked capture before the operator screen appears. It still requires a separate watchdog check, a fresh local hold and release, and a continuous PC connection. All [earlier mechanical limits](F103-direction.md#checks-before-motion) apply. The only possible request is 160 synchronized pulses with the same direction and interval. The controller reads a new group before every pulse and checks the switches, probe, latch levels, heartbeat and timing. A failed check ends the request. The client never repeats it. The controller cannot establish position from the pulse count.

## Offline checks

```powershell
uv run --python 3.15t reconstruction/native_suite.py --sensing
uv run --python 3.15t reconstruction/controller_package.py --revision 8 --with-previous
```

The [linked ARM tests](../reconstruction/sensing_test.py) put a single count of 3,976 before the first DEV-07 pulse. This reproduced a zero-step stop in the model. The same test cannot recover the input order from the earlier hardware session. For DEV-08 the test places the two observed extremes at the start of every group in an artificial sequence. It checks all 5,120 conversions during a locked capture and all 5,120 during a modeled movement. It checks 18 preflight refusals, ten failures during the locked capture and 14 stops during a modeled run, including bad first and last groups. All motion in these tests is simulated.

| Slot | Bytes | CRC32 | SHA-256 |
| --- | ---: | --- | --- |
| A | 55,108 | `1430E6AC` | `a23d219bdd4a8d2070dfa9e896c184e85e1aab0c11f52ae6b2e8c86ca228dce8` |
| B | 55,108 | `F101197D` | `40563ea33e96beb3341acd8e67f7830ed28f4a9005c72f7cd709e17bf2e3f896` |

The local `build/openq5-f103/dev08/OpenQ5-F103-DEV-08.zip` contains 81,684 bytes. Its SHA-256 is `ab3d99152ee42f3be9b478b587fcba8a9d4910313cf01ee37d7debaac0c02de6`. The [package checks](../reconstruction/controller_package.py) reproduced both images twice. They tested the upgrade from DEV-07 A, rejection of all three new bench commands during trial, a lost confirmation reply, a return to DEV-07 and recovery from failed ADC or LCD tests. The PC bench tests checked 61 failure cases across DEV-03, DEV-07 and DEV-08. The ZIP is excluded from Git.

## DEV-08 hardware result

The [USB1 updater](F103-usb.md#native-application-update) verified the 55,108-byte image in RAM and wrote it to slot B. The PC confirmed DEV-08 after a trial and another start through the selector. The CRC was `F101197D`, sequence 10. The full session after preflight took 294.05 seconds. The monitor acknowledged all 432 data records on the first attempt. The previous DEV-07 in A was preserved.

The Q5 ran three `BENCH SENSE` checks with heater and motor outputs locked. Each check used 2,560 pairs of conversions. All checks had zero heater targets and power, open switches and no reported serial errors.

| Run | Complete groups | First pairs rejected by the old rule | Longest ADC and panel check | Largest filtered difference |
| --- | ---: | ---: | ---: | ---: |
| 1 | 160 | 31 | 2,860 µs | 2.7 °C |
| 2 | 160 | 15 | 2,860 µs | 2.3 °C |
| 3 | 160 | 22 | 2,860 µs | 1.8 °C |

The old single-pair rule would have rejected 68 of the 480 first pairs. All 480 groups passed. The measured margin for the ADC and touch check was at least 1,140 µs. This interval excludes the remaining pin checks and any pulse. It does not show how motor current affects the sensor readings.

A separate `BENCH WATCH` test reported `DONE TIMER 0 LOCKED RESET`. The PC read the same confirmed application, the output locks and the watchdog flag after restart. At the final check the nozzle read 21.7 °C and the bed read 20.6 °C. All four inputs were open. The serial error and drop counters were zero.

### First direction check

The owner checked the clearances and requested a total of 10 mm. With at least 4 mm of visible space above each carriage, the initial direction check was limited to the existing 2 mm. After a new local hold and release the Q5 reported `WINDOWS 160 SINGLE 20 MAXUS 2867 D10 22 GUARD OK` and `DONE STEPS 160 LOCKED RESET`. The owner saw all three carriages move down and stop. This confirms the sense of the direction pins for the three towers on this Q5. It does not measure distance or establish a reference position.

The watchdog restarted DEV-08 with all switches open. The final readings were 21.5 °C and 20.8 °C, with both targets and power reports at zero and no reported serial errors.

A second supervised 2 mm request had its own preflight, local hold and release. It reported `WINDOWS 160 SINGLE 22 MAXUS 2868 D10 21 GUARD OK` and another 160 pulses per tower. The confirmed firmware restarted and reported all switches open. The next local request ended with `Error:Bench blocked CANCELLED` before `START`. The owner ended the sequence. No further movement request was sent.

**Final state.** Two completed moves gave 320 requested pulses per tower. At the saved 80 steps/mm this is a nominal 4 mm. Actual displacement was not measured. The next status check reported `STOPPED HEAT:LOCKED MOTION:LOCKED WRITES:OFF` twice, 21.4 °C at the nozzle, 20.4 °C at the bed, zero targets and power, four open inputs and no serial errors. The stop was left in place.

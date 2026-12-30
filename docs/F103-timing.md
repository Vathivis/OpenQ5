# F103 grid preview and timer checks

[DEV-06](#dev-06-live-reports-and-circles) adds live counter checks and a timed circle.

DEV-05 adds two ways to test the [standalone controller](F103-controller.md). Both keep the motors and heaters locked. The first runs a survey with a temporary grid. The second runs the step planner against a hardware timer. Neither can start a print, home the printer, operate a heater or write settings.

## Try a grid

From the home screen tap **PROFILE**, then **TRY GRID**. Use **−** and **+** to set the number of points across the bed. The range is 5 to 13. Select **AUTO** for uniform spacing or **89 MM** for the second ring. The outer ring stays at 95 mm. Check the positions on the screen. Tap **SIMULATE** to run one survey with a virtual probe.

The equivalent serial request is `SIM PROFILE grid=13 rim=89`. Omit `rim` for uniform spacing. The same [parser](../firmware/f103/profile.c) checks the keys in a request and in [Q5.CFG](F103-controller.md#set-the-grid). A space separates the serial fields. The temporary profile stays in RAM. It does not change `M503`, the file on the card or the settings in EEPROM. **GRID TEST** and `SIM GRID` still use the card profile.

Use `SIM?` for progress. A completed 13 by 13 test has 169 virtual contacts. `SIM CANCEL` discards the active test. A completed survey does not correct a real bed.

## Measure the timer

The [timer application](../firmware/f103/timing.c) checks the saved geometry and heater settings and requires three fresh pairs of cold temperature readings. Both estimates must be between 12 and 32 °C and within 5 °C of each other. All three top switches and the probe input must be open. It refuses to start during an update trial or a preview.

The two requests use a **virtual** starting position of X0 Y0 Z10. There is no assignment to the real machine position. The application rejects an extruder event. It reads the physical temperature channels during the check and keeps both heater targets at zero.

| Request | Action |
| --- | --- |
| `TIMING PATH` | Calculate X18 Y−5 Z9 at F1800 and count each timed event in RAM. |
| `TIMING FAST` | Calculate Z50 at F12000 and exercise the queue at its rate limit. |
| `TIMING?` | Show the test name, state, event counts, time, lateness, handler time, step counts, refills, sensor samples and fault. |
| `TIMING CANCEL` | Stop the active test and discard the endpoint. |
| `M112` or `M81` | Stop the timer and the controller. A reset is necessary to leave this state. |

The foreground fills a [256-event queue](../firmware/f103/pulse_queue.c) from one line of G-code. It replenishes the queue in groups of up to 16. The [clock](../firmware/f103/pulse_clock.c) sets successive compare values from the scheduled time of each event. This prevents a late interrupt from shifting the entire path. It divides long waits into intervals of at most 30,000 µs and keeps the total duration. It requires a following event unless the current event ends the move.

TIM2 uses the 8 MHz internal clock, a divide by eight prescaler and a 16-bit counter. The firmware enables the interrupt for compare channel 1. It keeps all channel outputs disabled. The interrupt has priority over the serial receive interrupt. The register descriptions are in [ST RM0008, general-purpose timers](https://www.st.com/resource/en/reference_manual/rm0008-stm32f103xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=365). [ST's device header](https://github.com/STMicroelectronics/cmsis-device-f1/blob/master/Include/stm32f103xe.h#L103) specifies the interrupt numbers.

The separate SysTick counter checks the elapsed time. The two counters use the same oscillator. These checks cannot measure absolute oscillator accuracy. The controller stops on a missed deadline of more than 50 µs, a stale sample older than 125 ms, a changed input, an empty queue, or a failed check of the next event. A run can also stop before the first interrupt if the initial plan takes too long. `LATE` is the maximum observed delay at entry. `ISR` records time within the handler between its clock reads. It excludes entry and exit overhead. A complete run verifies software counts and internal timing only. Motor pulse widths, direction and physical travel still need independent checks.

## Check the PC client

Use the port that belongs to the Q5. The client checks the confirmed image, both output locks and the measured temperature reports. It does not resume a timer that was already running. A grid request with options compares the original and final card profiles.

```powershell
uv run --python 3.15t reconstruction/controller_client.py status --port COM7
uv run --python 3.15t reconstruction/controller_client.py grid --grid 13 --rim 89 --port COM7
uv run --python 3.15t reconstruction/controller_client.py path --port COM7
uv run --python 3.15t reconstruction/controller_client.py fast --port COM7
```

## Offline tests and build

These commands do not open a serial port.

```powershell
uv run --python 3.15t reconstruction/native_suite.py --board --controller --timed
uv run --python 3.15t reconstruction/controller_package.py --timed
```

The [board tests](../reconstruction/timing_test.py) check both LCD models and the actual interrupt vector. They compare every deadline and step count with an independent calculation. The emulator supplies the interrupt times. Its latency and handler times are test inputs. The [PC test](../reconstruction/timing_client_test.py) splits the replies across several reads, exercises both paths and the 169-contact survey, and rejects malformed or incomplete results.

| Example with the test settings | Events | Planned time (µs) | X / Y / Z / E counts |
| --- | ---: | ---: | --- |
| PATH | 782 | 723,927 | 775 / 660 / 389 / 0 |
| FAST | 3,200 | 848,440 | 3,200 / 3,200 / 3,200 / 0 |

The tests also cover 15 timer shutdown cases. They include a full missed timer wrap, a serial error, startup cancellation, a stalled foreground loop, a missed sensor deadline, switch changes and a return to the USB monitor. The grid tests check all 169 point locations on both LCD models and reject ten bad profiles.

The [package test](../reconstruction/controller_package.py) rebuilds DEV-04, checks the USB1 monitor, compares two DEV-05 builds and reopens the ZIP. Add `--with-previous` to use the local DEV-03 backup for the starting slot A in the emulator. Both simulated update directions, a lost confirmation reply and return to DEV-04 passed. A failed display or ADC check left DEV-04 selected. These are simulated recovery results.

| Slot | Application address | Bytes | CRC-32 | SHA-256 |
| --- | --- | ---: | --- | --- |
| A | `0x08012200` | 48,792 | `A672C938` | `903ae7736199d2d64b9cfaf1654018b4095ea681e914044ad77711be50074261` |
| B | `0x08046200` | 48,792 | `1694015F` | `8648121603596b191acaf6ee75150b611f35f9afbb8232dbdee8c2f6532fc74b` |

The local file `build/openq5-f103/timed/OpenQ5-F103-DEV-05.zip` contains 72,244 bytes. Its SHA-256 is `f52a2df4c19f615d6e6b7db3b220715878d5d1089ba3cd7c5ba81a9c11473af9`. The [USB1 client](F103-usb.md) uses `--release dev-05`. The ZIP cannot install the monitor or update a stock board through the SD slot.

## Q5 hardware result

On 30 December 2026 the printer ran DEV-04 in B, sequence 6. The PC checked its identity, confirmed state, saved simulation result, physical inputs, sensor readings and lock reports. The USB1 monitor accepted 48,792 bytes into RAM and returned `A672C938`. The PC checked the selected application again before the first flash write. The monitor then returned the same CRC for the staged A image.

DEV-05 started as a trial. The Q5 reported the expected application ID, both output locks and working ADC and panel checks. The PC confirmed A, sequence 7, returned to the USB1 selector and ran the selected application. The new session and both checks passed. The transfer and checks took 606.66 seconds. DEV-04 remained in B. This was a software restart through USB1. Loss of power and recovery from a failed trial still require separate evidence.

The two on-board checks used TIM2 and measured cold temperature inputs. They counted events in RAM. The PC queried the board during each run.

| Test | Final events / interrupts | X / Y / Z / E | Elapsed (µs) | Max late (µs) | Max handler (µs) | Refills / sensor pairs |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| PATH | 782 / 782 | 775 / 660 / 389 / 0 | 724,017 | 14 | 97 | 33 / 10 |
| FAST | 3,200 / 3,200 | 3,200 / 3,200 / 3,200 / 0 | 848,530 | 14 | 97 | 184 / 11 |

Both results had fault 0. Both elapsed times were 90 µs above the scheduled duration, including time inside the last handler. The longest observed handler occupied almost half of a 200 µs interval. These values only cover two paths on this board with the actuator pins locked.

**Use only completed DEV-05 reports for exact totals.** In one live FAST reply the first line of counts showed 45 events and the next showed 51 steps on each tower. In another reply it reported 1,162 events, 1,163 interrupts and 1,185 / 1,185 / 1,186 steps. The handler continued to update the fields while the foreground sent each line. The final replies were stable.

The temporary 13 by 13 profile with the 89 mm second ring completed in 42.7 s over USB. It used two model commands, eight input bytes, 338,120 events, 518,969 ms of simulated time and 169 virtual contacts. The X / Y / Z / E counts were 275,068 / 268,486 / 223,010 / 0. Fault and detail were zero. Before and after this test, `M503` returned `Q5 grid=10 rim=0 source=DEFAULT`. The final measured temperatures were 21.2 °C and 20.6 °C. Both power reports and both targets stayed at zero. The UART reported no errors or dropped bytes. No file was selected and no hardware output test ran. The additional touchscreen controls still need a user check.

## DEV-06 live reports and circles

DEV-06 keeps the heaters and drives locked. It adds [XY arcs](F103-native-input.md#circular-moves-in-the-development-model) and [speed and flow changes](F103-native-executor.md#speed-and-flow) to the SD preview. Its third timer check, `TIMING ARC`, uses a fixed 4 mm radius, a 150 percent speed setting and no extrusion. The firmware rejects parameters after the command.

The [timer report](../firmware/f103/timing.c) copies the counters with interrupts masked. It restores interrupts before it formats or sends text. The [board test](../reconstruction/development_test.py) stops transmission at three line boundaries and runs six real ARM interrupt handlers at each boundary. In DEV-05 the test reproduced 45 events and 51 steps. In DEV-06 the first report kept its original values and the next report contained the six additional events.

The [PC client](../reconstruction/controller_client.py) rejects inconsistent counts in live DEV-06 checks. The fixed examples each use one interrupt per event. The vertical example needs one step per tower at every event. The client also checks the final counts, time, sensor updates and serial errors. Use the same port as for DEV-05.

```powershell
uv run --python 3.15t reconstruction/controller_client.py arc --port COM7
```

The [offline client test](../reconstruction/timing_client_test.py) includes a slow sensor check. Near the end of the circle the intervals reach 3,821 µs. A model that runs the foreground only once per 12 interrupts can miss the 125 ms sensor limit. The timer rejected event 1,099 when the last sample was 128,738 µs old. With regular foreground time the model finished all 1,110 events in 1,190,464 µs of planned time. The X / Y / Z / E counts were 768 / 706 / 740 / 0. No sensor limit changed.

### Reproduce DEV-06

```powershell
uv run --python 3.15t reconstruction/native_suite.py --board --controller --timed --development
uv run --python 3.15t reconstruction/controller_package.py --revision 6 --with-previous
```

The second command requires the local DEV-04 package as a model of the inactive slot. Omit `--with-previous` to use the rebuilt DEV-05 pair for both initial slots. The test rebuilds DEV-06 twice and verifies each slot. It checks the update, restart, return to DEV-05 and rejection of trials with missing ADC or display feedback. These are emulator results.

| Slot | Bytes | CRC32 | SHA-256 |
| --- | ---: | --- | --- |
| A | 50,936 | `3AD0A36B` | `d45d3e7b8ef452820ef2d43724ba36c23984a6f95448132997c54202a5596c35` |
| B | 50,936 | `4DA92550` | `a9d6a2421d57f001e691a6cd03b8472731f98ad10578b8599b05992aed72038c` |

The local USB1 archive `build/openq5-f103/dev06/OpenQ5-F103-DEV-06.zip` contains 75,631 bytes. Its SHA-256 is `47293a8967c7949a843793b1bb44833e00a4412fa0a7d3e0385f5b411b97ebe3`. Use `--release dev-06` with the [USB1 client](F103-usb.md).

## DEV-06 board result

On 30 December 2026 the Q5 reported DEV-05 in A, sequence 7, with open switches, a released touchscreen, no active test and zero temperature targets and power. The monitor checked 50,936 bytes in RAM in 303.89 s. It reported the same CRC, `4DA92550`, after writing B. The trial reported DEV-06, both locks, ADC OK and panel OK. After confirmation the PC returned to the USB1 selector and started its default. B, sequence 8, passed the identity and board checks again. The whole update took 635.43 s. A remained available. This test did not interrupt power.

| Check | Result | Events / interrupts | X / Y / Z / E | Measured time (µs) | Max late / handler (µs) | Refills / samples |
| --- | --- | ---: | --- | ---: | ---: | ---: |
| PATH | Complete | 782 / 782 | 775 / 660 / 389 / 0 | 724,007 | 13 / 83 | 33 / 10 |
| FAST | Complete | 3,200 / 3,200 | 3,200 / 3,200 / 3,200 / 0 | 848,520 | 14 / 83 | 184 / 11 |
| ARC, first run | Sensor stop | 1,101 / 1,101 | 763 / 702 / 731 / 0 | 1,156,164 | 14 / 83 | 54 / 13 |
| ARC, no intermediate queries | Complete | 1,110 / 1,110 | 768 / 706 / 740 / 0 | 1,190,543–1,190,544 | 14 / 83 | 54 / 14 |

The two straight paths had the same counts as DEV-05. Peak measured time inside the handler decreased from 97 to 83 µs. During FAST the live reports at 33, 1,096 and 2,482 events each had the same number of steps for all three towers. All reported E counts were zero.

**The circle exposed a sensor deadline problem.** In five runs with a 250 ms pause between status requests, two stopped with `SENSOR` and queue fault 4 after 1,101 and 1,099 events. All three runs without intermediate queries and four runs with a 90 ms pause completed. The final readings were 21.5 °C and 20.4 °C. Both power reports and targets were zero. There were no serial errors or dropped bytes. These runs only counted events in RAM.

The stop occurred while the foreground was taking a new sample. In this fixed path there is no extrusion. The TIM2 check sets queue fault 4 when the last sample is older than 125 ms. The foreground can also fail the sample time check when the new ADC values arrive. These results identify a missed deadline. DEV-06 did not measure the duration of each individual task. A good result at one polling rate does not prove that the timing is reliable.

## DEV-07 board result

The Q5 used slot A, sequence 9, CRC `BDD48B7C`. The [USB update](F103-usb.md#native-application-update) left DEV-06 in B. All tests below ran in memory. TIM2 counted events. It did not drive a connector. Every live status report passed the counter checks. No serial error or dropped byte was reported.

| Test | PC delay between queries | Complete | Events per run | X / Y / Z / E | Longest sample interval | Longest ADC scan |
| --- | ---: | ---: | ---: | --- | ---: | ---: |
| PATH | 250 ms | 1/1 | 782 | 775 / 660 / 389 / 0 | 108,180 µs | 11,325 µs |
| FAST | 250 ms | 1/1 | 3,200 | 3,200 / 3,200 / 3,200 / 0 | 110,657 µs | 14,596 µs |
| ARC | 250 ms | 5/5 | 1,110 | 768 / 706 / 740 / 0 | 108,510 µs | 11,224 µs |
| ARC | 90 ms | 4/4 | 1,110 | 768 / 706 / 740 / 0 | 108,147 µs | 11,234 µs |

The 250 ms case previously stopped in two of five DEV-06 runs. Each DEV-07 circle had 14 sample pairs. The controller took one of those pairs during serial processing in each run. The timer measured 1,190,544 to 1,190,545 µs per circle. Maximum lateness was 14 µs and the longest handler took 83 µs. The smallest measured margin to the unchanged 125 ms sample limit was 14,343 µs during FAST. These measurements cover the two stated polling delays and three fixed paths. Other loads, step outputs and long moves still need separate tests.

## DEV-13 and DEV-14 event order

The [timer test](../reconstruction/timing_trace_test.py) reads the step mask, direction, time and event count at the ARM timer acknowledgement. It compares every event against a separate calculation. Each row applies to one slot of one revision. Both slots of both revisions passed, for a total of 20,368 events in these runs.

| Path | Events | Net X, Y, Z steps | Timer compare wraps |
| --- | ---: | --- | ---: |
| PATH | 782 | −775, +660, −389 | 11 |
| FAST | 3,200 | +3,200, +3,200, +3,200 | 12 |
| ARC | 1,110 | 0, 0, 0 | 18 |

Two extra cases explain status reports that can appear inconsistent.

- When the switch input changes between the two polls of the first PATH event, the model has already counted one X and one Y step. The controller rejects the acknowledgement. It reports one interrupt, zero completed events and queue fault 3. The queue stays at its first entry and the timer stays off.
- After all 782 PATH acknowledgements, the foreground still checks the age of the last sample. At 125 ms it reports `COMPLETE`. At 126 ms it reports `INTERRUPT` with queue fault 0. The sample and completion timestamps are each converted to whole milliseconds before subtraction.

The interrupt timing and inputs are synthetic. These tests do not generate motor pulses or measure electrical timing.

```powershell
uv run --offline --python 3.15t reconstruction/timing_trace_test.py
```

## DEV-14 timer measurements on the Q5

The Q5 ran the [8 MHz application](F103-clocks.md) from slot A, sequence 15. The PC waited 250 ms between status requests during each example. TIM2 counted events in RAM. Its channel output remained off. The step counts below are totals in both directions. The event order test above also gives the signed totals.

| Test | Events and interrupts | Model steps X / Y / Z | Timer elapsed (µs) | Samples | Longest sample gap (µs) | Longest ADC scan (µs) |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| PATH | 782 | 775 / 660 / 389 | 724,007 | 10 | 106,699 | 11,290 |
| FAST | 3,200 | 3,200 / 3,200 / 3,200 | 848,520 | 11 | 109,835 | 14,653 |
| ARC | 1,110 | 768 / 706 / 740 | 1,190,544 | 14 | 106,959 | 11,032 |

The three runs completed 5,092 events with zero extruder events and zero reported faults. Each run reported a maximum interrupt delay of 14 µs and a maximum handler time of 82 µs. The longest sample gap was 15,165 µs below the 125,000 µs limit. The switch counts did not change. The Q5 reported no serial errors or dropped bytes. Heater targets and power readings stayed at zero.

These are single runs of the three fixed examples. The Q5 used its own clock to time them. They do not measure oscillator error, motor pulse widths, missed mechanical steps or timing during an actual print.

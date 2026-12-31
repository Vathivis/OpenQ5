# OpenQ5 F103 critical paths

**[DEV-21 completed the full grid on the Q5](F103-bed-grid.md#full-grid-on-the-q5).** The longest sensor check took 398 µs with outputs locked and 401 µs during the survey. The controller reported no timing warnings across 284,004 groups. The [fast center check](F103-bed-grid.md#fast-center-check) differed from the [DEV-17 second contact](F103-bed-grid.md#two-stage-center-result) by one commanded step.

This review covers 32 checks on the new OpenQ5 application and its PC tools. Each check used a recorded source revision or a proposed change, a separate review and a test or source comparison. The table gives the result after that comparison. The offline tests use synthetic switches, ADC readings, SD sectors and serial links. Where a test runs a linked ARM slot, it uses an emulated STM32. The PC job preview uses the same interpreter compiled to WebAssembly.

## What changed or stayed the same

| Path | Result | Reproduce or inspect |
| --- | --- | --- |
| DEV-23 external clock | The ARM tests checked HSE ×9, clock and ADC failures, divider changes and the return to idle. The PC initially hid the reason for an abort if the clock report was absent. It now shows the guard and final lock report. A successful test still requires the exact clock settings and a watchdog restart. | [Clock settings](F103-clocks.md#dev-23-at-72-mhz), [board tests](../reconstruction/clock72_board_test.py) and [PC checks](../reconstruction/clock72_client_test.py) |
| DEV-22 ADC DMA | The linked slots used channel 11 for the tool and 10 for the bed. The tests confirmed the two complete sequences and the return to polling. A missing transfer, stale flag, bad count, rail reading or channel error stopped the check. The active fault tests stopped before pulse group 65. | [Driver](../firmware/f103/adc_dma.c), [DMA test](../reconstruction/dma_board_test.py) and [linked survey tests](../reconstruction/rings_board_test.py) |
| DEV-21 panel and USB timing | The controller accepted the final release check at 59,999,999 µs and refused it at 60,000,000 µs. A heartbeat age of 500,000 µs blocked acceptance. A receive error during the last touch read prevented the start. The PC waited for a late confirmation and still rejected the wrong slot. | [Panel](../reconstruction/panel_window_test.py), [PC deadlines](../reconstruction/relaxed_client_test.py) and [USB timing](../reconstruction/usb_test.py) |
| DEV-20 step spacing and checks | A delayed calculation shortened the next step interval on a ramp or a slow approach. Timing from the previous step edge fixed it. The linked test measured 15.150 ms after the delay, up from 12.825 ms. The grid already used the shared delay limit. The ARM test accepted 2,500 µs late and stopped at 2,501 µs. | [Linked application](../reconstruction/relaxed_board_test.py), [planner](../reconstruction/relaxed_home_test.py) and [PC checks](../reconstruction/relaxed_client_test.py) |
| DEV-19 grid recovery and cold inputs | The independent ARM check reached all three nominal contacts from point 94. An unconfirmed contact could not extend travel. A missing X signal stopped at 25,369 steps. A 5.9 °C difference passed on DEV-19 and stopped DEV-18. Each sensor still has its own limits. At a 625 µs homing interval, the planner accepted 1,250 µs and rejected 1,251 µs. | [Homing limits](../firmware/f103/homing.c), [ARM checks](../reconstruction/edge_board_test.py) and [PC checks](../reconstruction/edge_client_test.py) |
| DEV-18 clock and transfers | The first draft cleared the display clock instead of SDIO. The independent ARM check reproduced the error. The code now clears SDIO bit 10 and keeps FSMC bit 8. The 8 mm transfer keeps its planned acceleration. The predicted pulse error at a phase change did not occur. | [Clock setup](../firmware/f103/bench_clock.c) and [linked tests](../reconstruction/fast_board_test.py) |
| DEV-18 switch timing and offsets | A 6 ms interruption of the first contact stopped the draft. The revised code checks each stopped tower at 5 ms intervals while the others continue. All three slow to a stop after 160 common steps. The extra 26 and 18 steps use 15 ms intervals. The linked test checked the individual step masks and the fast interval report. | [Contact handling](../firmware/f103/homing.c), [driver](../firmware/f103/reference.c) and [PC checks](../reconstruction/fast_client_test.py) |
| Two-stage probing | DEV-17 uses only the slow height. The 100 backoffs add 16,000 steps in each direction. The 4,000-step figure in the first review would cover only 25 backoffs. Separate ARM tests checked late closure, release and contact differences of 20 and 21 steps. | [Shared stroke](../firmware/f103/center.c) and [ARM grid](../reconstruction/native_repeat_grid_test.py) |
| DEV-17 results on the PC | The PC checked both center heights and accepted only the ten ordered rows after a complete return and restart. The model rejected 16 damaged center replies and 36 damaged grid replies. The ceiling for the grid report is 2,042 seconds from START. Actual duration depends on movement and controller timing. | [Receiver](../reconstruction/bench_client.py), [report tests](../reconstruction/repeat_client_test.py) and [limits](F103-bed-grid.md#when-a-result-is-valid) |
| Grid contact and next step | The planner checks 18 size and rim combinations. A closure before a downward edge stops that edge. Three consecutive scheduled samples must confirm it. A closure on the last lateral group still blocks that group. | [Planner](../firmware/f103/level.c) and [ARM survey tests](../reconstruction/native_prepared_level_test.py) |
| Grid return and output lock | The linked slot A test allowed the step at 6,000 µs and refused it at 6,001 µs. A stop on the last lift withheld the grid. The final check covers each height limit and the aggregate descent, without independent position feedback. | [Board sequence](F103-bed-grid.md#when-a-result-is-valid) and [cycle tests](../reconstruction/native_grid_cycle_test.py) |
| PC grid report | A lost travel line could put the first height row into the diagnostic output before rejection. The receiver now validates the line types and waits for the final identity check. All 26 single-line omissions and duplications failed without publishing heights. Both slots agreed with the 25 exported coordinates. | [Receiver](../reconstruction/bench_client.py), [CSV export](../reconstruction/grid_results.py) and [serial tests](../reconstruction/grid_client_test.py) |
| First center contact | A closure at the last input check inhibited the downward pulse. The controller required three stable samples at contact and a complete return. A probe held at startup left the release count one higher than the contact count and blocked the test. | [Center limits](F103-center.md) and [ARM checks](../reconstruction/center_board_test.py) |
| PC result after restart | The PC initially displayed a measured height before its last identification check. A late lock or identity failure could follow the result. The revised client waits for the final checks. It also rejects a warm restart. | [Client](../reconstruction/bench_client.py) and [serial replay](../reconstruction/center_client_test.py) |
| Clock selection | Both slots of DEV-12 through DEV-14 use an 8 MHz CPU and 1 MHz counters. Stock normally selects a 72 MHz CPU and configures its timers separately. | [Clock comparison](F103-clocks.md) and [monitor handoff](../reconstruction/clock_profile_test.py) |
| Second homing contact | Two towers can stop on the same input sample while the third continues. The successful test aligned X, Y and Z by 186, 178 and 160 steps, then sent 640 steps to each tower. | [Handoff tests](../reconstruction/reference_boundary_test.py) |
| Unstable second contact | X and Y can produce the same 3,248-window stop. The board stopped before alignment. The next supervised run completed all 4,988 groups with the same checks. | [Hardware counts](F103-two-pass.md#two-pass-homing-on-the-q5) and [ARM replay](../reconstruction/repeat_contact_test.py) |
| Sensor and stop order | A serial stop just after the check can allow one more pulse group. A rail reading or timeout during the last pair of a sample window stopped the run before the next watchdog refresh. No shorter physical stop time is claimed. | [Cold windows](../reconstruction/cold_window_test.py) and [stop order](F103-two-pass.md) |
| Probe input | A second press during the final identity check could hide behind an old result. The PC now checks the counters again and finishes with a direct read of all four pins. Both ARM slots rejected late probe and tower changes. | [Probe inputs](F103-probe-input.md) and [ARM tests](../reconstruction/probe_client_test.py) |
| Repeat USB install | A repeat install after confirmation replaced DEV-12 in the emulator. The DEV-14 installer now requires confirmed DEV-12. A retry from DEV-14 stops after one status query, with both slots unchanged. | [Upgrade and recovery](F103-two-pass.md#dev-14-update-and-recovery) and [package test](../reconstruction/controller_package.py) |
| USB confirmation | After a lost reply the PC checks the running slot, sequence, size, CRC, identity and output locks. It can recover a completed confirmation without repeating the write. A timeout alone cannot confirm a slot. | [Eight interruption cases](../reconstruction/usb_confirmation_test.py) and [USB procedure](F103-usb.md) |
| Extruder origin | The DEV-14 file model accepts an E-only `G92` before homing. The next XYZ move still needs homing. A coordinate reset cannot enable extrusion. | [Origin tests](../reconstruction/native_extruder_origin_test.py) |
| Grid on or off | The model rejects a change that would leave the logical position below the bed. The test at X89 rejects Z0.0999 and accepts Z0.1000 with a 0.1000 mm offset. | [Height check](F103-job-preview.md#check-the-height-when-switching-a-grid) |
| Rim rounding | A straight line between valid endpoints can have an intermediate rounded sample outside the circle. DEV-14 selects a valid adjacent sample and still rejects an outside endpoint. | [128 chords](../reconstruction/native_rim_test.py) |
| Corrected tower height | DEV-14 checks logical limits first and tower heights after applying the correction. A physical switch input in the model still stops a queued move. | [Ceiling and switch tests](../reconstruction/native_rim_test.py) |
| Changes to heater targets | A command between samples no longer clears an active fault timer by itself. A continuous high reading in the test stopped at 5.0 s instead of 9.9 s. | [Temperature model](F103-native-temperature.md#dev-14-target-changes) |
| Cooling and extrusion | `M109 S` can skip cooling. `M109 R` waits for it. In the 215 to 200 °C file the first case stopped before any E step. The second allowed 36 simulated E steps. | [Retarget tests](../reconstruction/native_retarget_test.py) and [file checks](F103-job-preview.md#check-a-lower-nozzle-target) |
| Panel confirmation | A DEV-13 release at 30.004500 s passed the time check. DEV-14 checks the last touch sample and the heartbeat together. A release at 30.000000 s times out. | [Boundary tests](../reconstruction/panel_window_test.py) |
| Timer and queue | Compared 20,368 acknowledgements with independent signed step and time calculations on both slots of DEV-13 and DEV-14. A late switch stopped the timer without replay. | [Timer details](F103-timing.md#dev-13-and-dev-14-event-order) |
| Position during a survey | DEV-14 checks for an expired reference at `G33` and during probe removal. Cancel at the end of a new survey kept all 25 old heights. A successful replacement supplied all 36 new heights. | [Timeout tests](../reconstruction/native_g33_test.py) and [grid selection](../reconstruction/grid_publication_test.py) |
| Final pause in a file | With no final newline, the DEV-14 model waits for one resume after shutting down its simulated outputs. The controller closes the file exactly once on completion, cancellation or error. | [Final pauses](F103-job-preview.md#check-a-pause-on-the-last-line) and [file session tests](../reconstruction/preview_job_test.py) |
| SD check before reset | The panel can omit a filename it cannot print. DEV-14 checks both FAT names first. It also rejects an incomplete root scan with a damaged cluster link. | [Card cases](F103-two-pass.md#dev-14-card-check-before-reset) and [ARM tests](../reconstruction/card_reset_test.py) |

## Run the checks

Use Node.js and uv with free-threaded Python 3.15. Run these commands from the repository root with the pinned packages already cached. The scripts rebuild local test files. They need no printer or original firmware archive.

```powershell
uv run --offline --python 3.15t reconstruction/native_suite.py --contact --two-pass --dev14 --dev15 --dev17
uv run --offline --python 3.15t reconstruction/preview_job_test.py
uv run --offline --python 3.15t reconstruction/usb_confirmation_test.py
uv run --offline --python 3.15t reconstruction/grid_editor_test.py
uv run --offline --python 3.15t reconstruction/clock_profile_test.py
uv run --offline --python 3.15t reconstruction/probe_client_test.py
uv run --offline --python 3.15t reconstruction/repeat_contact_test.py
uv run --offline --python 3.15t reconstruction/fast_route_test.py
uv run --offline --python 3.15t reconstruction/fast_client_test.py
uv run --offline --python 3.15t reconstruction/fast_upgrade_test.py
uv run --offline --python 3.15t reconstruction/fast_board_test.py
uv run --offline --python 3.15t reconstruction/probe_check.py --dev19
uv run --offline --python 3.15t reconstruction/edge_board_test.py
uv run --offline --python 3.15t reconstruction/probe_check.py --dev23
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 23
uv run --offline --python 3.15t reconstruction/probe_check.py --dev22
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 22
uv run --offline --python 3.15t reconstruction/probe_check.py --dev21
uv run --offline --python 3.15t reconstruction/probe_check.py --dev20
uv run --offline --python 3.15t reconstruction/relaxed_board_test.py
```

The [grid editor](F103-grid-editor.md) and [job preview](F103-job-preview.md) are available for offline use. The PC preview uses DEV-14 behavior by default. Select `--revision 13` for the earlier file checks.

## Where the evidence ends

- DEV-14 completed one supervised two-pass home and a planned descent. The two DEV-15 center readings cover only one point. They do not establish nozzle clearance, automatic compensation, thermal control or readiness to print.
- A simulated reset between flash operations does not establish recovery during an electrical failure. The [recovery notes](F103-recovery.md) cover the board evidence. The tests do not establish which filenames the original SD loader accepts.
- The [stock reconstruction](F103-partials.md) remains at 942 verified functions out of 962. The 16 replacement services and the native controller have separate tests. They do not prove the missing stock bodies. OpenQ5 2.6 remains a future release.

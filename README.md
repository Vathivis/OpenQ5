# OpenQ5

OpenQ5 reconstructs the FLSUN Q5 firmware as editable source code. We start with the Robin Nano V1.2 (STM32F103) application from Q5 2.5. We compare each rewritten function with the original code in an emulator. The long-term goal is to build the complete application from source, including the touchscreen.

**The first planned OpenQ5 release is 2.6.** There is no release yet. GRID9, GRID10, TEST9 and CFG are development builds. Their display strings are historical test IDs. Keep experimental images off the printer.

**[DEV-29C adds a stationary USB cleaning cycle](docs/F103-clean.md).** The `clean` action heats the nozzle to 215 °C without a panel prompt. It holds for 30 seconds and switches off. Touch the screen to stop. Motion and feed still require local approval.

**[DEV-29 completed the 10 mm feed command at 215 °C on the Q5](docs/F103-feed.md#dev-29-hardware-result).** The controller sent 3,670 pulses in 15.816 seconds at 214.5–215.0 °C. The operator saw the filament move forward. The actual distance remains unmeasured. Both heaters reported zero power after restart.

**[The PC transfers USB data about 8.5 times faster in RAM](docs/F103-usb.md#faster-usb-transfers-on-the-q5).** The same 64 KiB interval took 17.5 seconds instead of 148.0 seconds on the Q5. The [DEV-29 update](docs/F103-usb.md#dev-29-on-the-q5) took 58.9 seconds to write that interval to flash. A fresh connection and a watchdog restart confirmed A29 after a status reply failed to parse.

**[DEV-28 completed cold and warm feeds on the Q5](docs/F103-feed.md#dev-28-cold-and-warm-feeds).** The operator confirmed both live temperatures on the screen. The nozzle heated directly to 215 °C from 20.4 °C and 116.9 °C. Each request sent 367 steps in 1.581 seconds. The operator saw PLA at the nozzle. Those tests did not establish direction or distance.

**[DEV-27 completed the first stationary extruder command on the Q5](docs/F103-feed.md#first-stationary-feed).** The controller sent 367 pulses in 1.577 seconds at 214.9–215.2 °C. The operator heard the motor. Filament travel is still unconfirmed. Both the nozzle target and the sensor must reach at least [175 °C](docs/F103-job-preview.md#dev-27-extrusion-limit).

**[DEV-26 passed the fan and 215 °C nozzle tests on the Q5](docs/F103-hotend.md#dev-26-on-the-q5).** The operator confirmed both fans. The nozzle sensor averaged 214.05 °C during a 30-second hold. The heater switched off and the controller restarted with the outputs locked. The test did not feed filament or move the head. [First print readiness](docs/F103-readiness.md#first-print-on-the-native-controller) tracks the remaining physical tests.

**[DEV-25 completed the 65 °C survey on the Q5](docs/F103-heated-survey.md#heated-survey).** The bed averaged 65.11 °C during motion. The PC [compared all 208 points](docs/F103-heated-survey.md#cold-and-heated-measurements) with the cold run. The four inner points rose by 0.266 mm on average. The full range decreased from 0.8375 to 0.7875 mm. Both runs had the same lowest point. The controller returned, locked the outputs and restarted. The [comparison tool](reconstruction/compare_surveys.py) leaves the saved calibration unchanged.

**[The Q5 completed the 208-point survey](docs/F103-bed-grid.md#first-complete-208-point-survey).** DEV-24 measured 100 inner positions and 36 positions on each of three outer rings. The PC verified all 208 second contacts. Heights ranged from 18.5500 to 19.3875 mm. The Q5 returned and restarted with the outputs locked. The survey left the saved calibration unchanged.

**[DEV-24 changes the approval screen](docs/F103-bed-grid.md#dev-24-panel-controls).** Only **Cancel** cancels a pending test by touch. You can try another hold on the same screen after a short tap or a missed button. The one-minute timer continues. During movement, touch anywhere to stop. The Q5 [confirmed DEV-24 in slot B](docs/F103-bed-grid.md#dev-24-on-the-q5) and kept DEV-23 in A.

**[DEV-23 passed the 72 MHz check on the Q5](docs/F103-clocks.md#dev-23-hardware-result).** All 160 fast sensor checks passed with the motors and heaters locked. The longest took 243 µs, down from 274 µs at 64 MHz with DMA. The watchdog restarted the controller at 8 MHz.

**[DEV-22 adds ADC transfers by DMA](docs/F103-clocks.md#dev-22-adc-transfers) and a [208-point cold survey](docs/F103-bed-grid.md#dev-22-three-ring-survey).** The [locked DMA test](docs/F103-clocks.md#dma-results-on-the-q5) reduced the longest fast sensor check from 398 to 274 µs at 64 MHz. The new pattern adds 36 points on each of three rings to 100 inner points. [View the plan](tools/q5-survey.html) locally. The 100-point test remains available. The ARM model completed both routes.

**[DEV-21 completed the 10 × 10 survey on the Q5](docs/F103-bed-grid.md#full-grid-on-the-q5).** The controller took two contacts at each of 100 points and returned the slow readings. The request took 7 minutes 19 seconds including panel approval and restart. The PC verified the CSV. The heights spanned 0.8125 mm. The printer kept its saved map and probe offset. Open a CSV locally in the [survey viewer](tools/q5-survey.html).

**[The fast center check](docs/F103-bed-grid.md#fast-center-check) measured 19.3500 mm on the second contact.** The result was one step above the [DEV-17 reading](docs/F103-bed-grid.md#two-stage-center-result). The mean of the four innermost grid readings was 19.334375 mm. These measurements do not establish the nozzle gap.

**[The fast home from the rear edge](docs/F103-bed-grid.md#fast-home-from-the-rear-edge) passed.** The pulse rate during the first approach was equivalent to 18.334 mm/s at a 20 mm/s target. [Panel approval](docs/F103-bed-grid.md#dev-21-panel-window) now allows one minute. See the [41 critical path reviews](docs/F103-critical-review.md) and [offline survey checks](docs/F103-bed-grid.md#fast-checks).

**[Open the offline grid editor](tools/q5-grid.html)** to set 5 × 5 through 13 × 13 survey points, see the scan path and save `Q5.CFG`. Download the HTML file and open it locally. The [guide](docs/F103-grid-editor.md) covers the card profile and a temporary USB simulation. [DEV-14 calculated 81 virtual contacts](docs/F103-grid-editor.md#dev-14-temporary-grid-on-the-q5) from the example profile on the Q5. The card profile stayed at its 10 × 10 default.

**[Check a G-code file on your PC](docs/F103-job-preview.md)** without a printer connection. The default DEV-28 interpreter checks the [175 °C extrusion limit](docs/F103-job-preview.md#dev-27-extrusion-limit). Select `--revision 27`, `--revision 26`, `--revision 14` or `--revision 13` to compare earlier behavior. The preview reports the first error or pause, the source line and the simulated steps. You can also apply a virtual survey from `Q5.CFG`.

**[DEV-14 completed two-pass homing on the Q5](docs/F103-two-pass.md#two-pass-homing-on-the-q5).** An earlier run stopped on an unstable contact. The next run applied the saved offsets and completed the planned 8 mm descent. All three carriages stayed in place after release. The restart clears the position. The [manual probe check](docs/F103-probe-input.md#q5-hardware-result) recorded two contacts and releases. The physical center results are separate from the full bed survey.

**[DEV-12 homing on the Q5](docs/F103-full-home.md#dev-12-hardware-result).** All three carriages reached their own switches in one continuous approach. The Q5 then sent 800 steps down to each tower, a nominal 10 mm. The owner saw the carriages move down together and stay in place after the motors released. The test clears the position at restart. It does not establish a calibrated origin for printing.

**[Earlier DEV-11 full travel test](docs/F103-full-home.md#first-continuous-approach).** The carriages reached all three upper switches. Y closed between two input reads and stopped the run before descent. The [ARM replay](docs/F103-full-home.md#reproduce-the-stop) reproduced the stop and verified the DEV-12 fix.

**[Earlier DEV-10 independent tower stops](docs/F103-park.md).** Each tower stops at its own upper switch. Once all three switches close, the carriages move down together by 800 steps each. That is 10 mm at the saved step setting. Both USB slots passed with simulated switches. The [first DEV-10 run](docs/F103-park.md#first-independent-approach) stopped at the 4 mm limit for Z before contact. This is a supervised check for a specific starting position. The drives switch off at the end and the controller clears the position.

**[Earlier DEV-09 homing test](docs/F103-reference.md).** The linked F103 code can stop each tower at its own upper switch, move down, check the contact again and apply the three saved offsets. Both slots passed with simulated switches. On the [first hardware approach](docs/F103-reference.md#first-approach), the controller stopped at the 1 mm limit for the difference between tower movements. The test ends with the drives disabled and the position unknown. The [PC checks](docs/F103-reference.md#pc-checks-for-a-supervised-test) limit installation to a reviewed pair. A motion test requires a separate hold and release at the printer.

**[SD preview with grid correction](docs/F103-reference.md#use-a-completed-grid-in-a-file-preview).** In the offline model, a completed survey now stays in RAM when you select a file. You can apply the 13×13 grid with an 89 mm second ring to straight moves and arcs. The SD preview uses the step queue and reports the line and byte offset of a rejected command.

**[Earlier DEV-08 test](docs/F103-sensing.md#dev-08-hardware-result).** All 480 cold sensor checks passed with the motors off. The owner then saw all three carriages move down and stop during the [first direction check](docs/F103-sensing.md#first-direction-check). Two moves completed. The next request was cancelled before motion. The Q5 reported STOPPED with the heaters and drives locked. Travel distance and homing still need verification. This is a test build with no printing command.

**[Earlier DEV-07 test](docs/F103-direction.md#dev-07-hardware-result).** A USB update installed DEV-07 in A and kept DEV-06 in B. [All nine timed circles](docs/F103-timing.md#dev-07-board-result) finished with the outputs off. The controller now reads the sensors during USB transfers. The 125 ms limit is unchanged. The supervised direction check stopped before the first pulse. It cannot heat, home or print.

**[Earlier DEV-06 test](docs/F103-timing.md#dev-06-board-result).** A USB update installed DEV-06 in B and kept DEV-05 in A. The live step counts agreed and the longest measured timer handler fell from 97 to 83 µs. Both straight paths passed. Two of five circles with 250 ms between status requests stopped at the sensor deadline. The [SD preview](docs/F103-controller.md) now supports XY arcs and changes to speed and flow. DEV-06 cannot operate the motors or heaters.

**[Earlier DEV-05 test](docs/F103-timing.md#q5-hardware-result).** A USB update installed DEV-05 in A and kept DEV-04 in B. The F103 timed all 782 and 3,200 events in two paths. Maximum measured lateness was 14 µs. Use final totals for this build. The live USB counters can change between lines. The Q5 also simulated all 169 contacts with the 89 mm second ring. The original card profile stayed in effect. Try a [temporary grid](docs/F103-timing.md#try-a-grid) or set [Q5.CFG](docs/F103-controller.md#set-the-grid) on the card. Both heaters and all motors stay locked. There is no physical leveling or print command.

**[Earlier DEV-04 test](docs/F103-controller.md#q5-hardware-result).** A USB update installed DEV-04 in slot B and kept DEV-03 in A. The controller ran a 24-command demo and simulated 100 probe contacts. Both matched the ARM model. Motor and heater outputs stayed locked. See [the simulator guide](docs/F103-controller.md) for read-only SD previews.

**[Earlier DEV-03 hardware checks](docs/F103-native.md#dev-03-hardware-result).** A USB update installed DEV-03 in slot A and kept DEV-02 in B. The controller used the saved machine settings to calculate the default 100-point grid and verified its watchdog reset. It starts with heaters and motors off. [Three short output tests](docs/F103-bench.md) require a person at the controls and a live PC connection. [All three checks](docs/F103-bench.md#first-supervised-checks-on-this-q5) ended with the outputs off and the application running again. The direction of each carriage and the response of the bed heater still need verification. There is no print, homing, extrusion or settings write command. The [native interpreter](docs/F103-native-executor.md) completed a 24-command synthetic job from a fragmented FAT32 file in the ARM emulator. It has no connection to the physical drives or heaters.

**F103 DIAG-02 Tools booted on the Q5 V1.2.** [DIAG-02 Tools](docs/F103-diagnostic.md#using-the-menu) rotates the display and adds six touch pages, uptime and a `REPORT?` serial command. It reads temperature history, switches and hardware information. It can sample `Q5.CFG` on request. The touch map stays in RAM. Heating, motion, printing and persistent writes remain disabled. The [first hardware check](docs/F103-diagnostic.md#first-hardware-observations) confirmed the upright display, touch and serial reports. Both temperature estimates were about 9 °C above room air. The [DEV-01 comparison](docs/F103-native.md#first-hardware-result) isolated the effect of ADC calibration. The [SD update and recovery record](docs/F103-recovery.md) identifies each package and the remaining electrical and rollback checks.

**[The first USB update passed on the Q5](docs/F103-usb.md#first-hardware-test).** After a one-time SD installation, the PC transferred the same diagnostic into slot B over USB. The Q5 confirmed B and restarted it as the default. The first confirmation timed out and required a separate retry. The client now includes the timing fix. A cold boot and rollback after a failed trial still need hardware tests.

**[Run the independent emulator test](docs/F103-independent.md).** The ARM program starts from its own vectors, reads settings from a simulated card and draws Home. The [touchscreen test](docs/F103-independent.md#choose-a-file-on-the-touchscreen) opens Files, checks the name, reads the job and shows the result. It also checks pause and resume from the serial port. These tests keep heat and motion off. They use no vendor image or supplied firmware returns.

The [independent print simulation](docs/F103-independent.md#run-a-job-with-simulated-outputs) runs a short SD job from reset with two simulated heaters and an extruder. It checks pause, resume, the temperature limit, end of file and emergency stops in one executable. The program supplies all firmware replies. The test supplies peripheral signals and observes register writes. The print application runs only in the emulator.

**Open verification issues** — In the [serial stop tests](docs/RECONSTRUCTION.md#serial-stop-observation), both the mapped 2.5 program and the C build replied `Unknown command:M112` and retained both simulated heater targets. In the [display tests](docs/RECONSTRUCTION.md#home-screen-temperature), a screen update changed the temperature used for the extrusion check. At a constant sensor input, the reading increased from 174.88 °C to 176.88 °C. Both builds then issued 36 simulated extruder steps. These tests use supplied service replies. No printer was connected.

The [identifier screen](docs/RECONSTRUCTION.md#identifier-screen-and-motion-state) also changed two motion queue fields while the simulated printer was idle. In the [recovery test](docs/RECONSTRUCTION.md#file-selection-and-print-controls), a stopped job returned after reset when the service only closed the file. The original service is missing. In the [restart tests](docs/RECONSTRUCTION.md#recovery-after-an-error), a saved job could request full heater power while paused or after the file search failed.

In the [power-off test](docs/RECONSTRUCTION.md#power-and-filament-inputs), both builds kept the heater targets and requested full power after `M81` at a simulated 25 °C. The test supplied an inactive print service. The effect of a physical power module is unknown.

The [guarded emulator build](docs/F103-emulator.md) checks six missing sensor types before startup. Tests found that an earlier build could request heater power before it stopped at the first missing temperature reading. The same test build adds recovery checks and an isolated identifier display.

The [simulated stop tests](docs/F103-emulator.md#stop-with-active-outputs) start with both simulated heater outputs on. The OpenQ5 replacement can stop a waiting command or an active move. It reports an unknown position after a stop and requires a reset. The original service is still missing. The tests do not establish that the board will stop safely.

The [combined C build](docs/RECONSTRUCTION.md#combined-openq5-services) reads a configuration file from an emulated SD card. In the [grid tests](docs/RECONSTRUCTION.md#grid-settings-on-the-card), changing the grid size changed the `G32` contact count with method 1. The delta `G33` path made 21 contacts in every case. The radius changed the spacing. The [settings review](docs/F103-settings.md) explains the separate manual point count and lists the keys the reader still ignores.

## Reconstruction progress

**All 16 missing service operations now have C implementations in OpenQ5.** The [combined simulator](docs/F103-independent.md#run-all-16-replacements-together) ran all 16 from reset on each of three FAT formats. It ran nine jobs through serial and touchscreen controls. The original service bodies remain unavailable. The verified stock count stays at **942 of 962**.

The [component tests](docs/F103-replacements.md#build-the-operations-separately) also link each operation separately. They test four groups and a combined ARM program without application startup or supplied service replies.

The [board checklist](docs/F103-readiness.md#native-controller-readiness) separates checks on the real Q5 from simulated behavior. The [F103 readiness assessment](docs/F103-readiness.md#why-the-count-stopped-at-942) explains why 20 functions remain partial. It compares two 2.5 builds, identifies the missing services and sets out the tests for a standalone program.

The [paired caller test](docs/F103-replacements.md#compare-the-11-q5-callers-with-the-c-services) uses the same OpenQ5 services with the original Q5 callers and their C rewrites. It checks all 27 direct calls from 11 functions. The two calls in `drain_commands` require a separate test frame.

The [OpenQ5 startup replacement](docs/F103-independent.md#third-constructor) registers the empty card volume and sets the file history cursor before serial setup. The independent panel checks that the file name and data still agree after a card change at startup. The separate heated simulator checks both limits again after reset. These are tested replacements. They do not increase the count of verified stock rewrites.

See the [review of the 20 partial F103 functions](docs/F103-partials.md) for the evidence, tests and remaining gaps. The [service table](docs/F103-services.csv) groups 27 direct calls by their 16 destinations and lists one indirect constructor call.

The [three QQ-S comparisons](docs/F103-readiness.md#what-the-three-qq-s-files-add) locate all 20 entries on the other board. All 27 direct calls and the third constructor still point outside the available code. The comparison checks the print-job address passed at each call and records the differences between builds.

The [block report](docs/F103-partial-blocks.csv) lists the original code reached in the direct tests. The tests reached 3,593 of 3,622 mapped block starts in these 20 functions. The 29 untested starts are in the QR encoder. Reaching a block does not verify the effects of a missing service.

<!-- openq5:progress -->
| Board and function list | Candidate functions | Recovered names | Tested C rewrites |
| --- | ---: | ---: | ---: |
| [F103](docs/F103.csv) | 962 | 962 | 942 |
| [F407](docs/F407.csv) | 1,553 | 22 | 0 |

Each column includes the entries in the next column. A name describes the inferred purpose. A rewrite must compile for ARM and pass direct comparisons with the original function. The counts do not measure how much work remains.

The F103 function index identifies **330,150 bytes** of instructions. Named functions cover 330,150 of these bytes. Functions with C rewrites cover 292,598. Each shared block counts once. These numbers describe the original code, not test coverage.

The [SD settings parser](docs/RECONSTRUCTION.md#sd-settings-parser) adds 5,332 instruction bytes in 3 separate blocks of code. Their tests run independently. The missing entry keeps them outside the function count.

The [data map](docs/F103-data.csv) covers the other 89,702 bytes in the mapped application. It separates structures, possible text and unclassified ranges. See [data checks](docs/RECONSTRUCTION.md#application-data) for the limits.

| F103 verification stage | Functions |
| --- | ---: |
| Identified by name | 962 |
| C implementation in the shared build, including partial entries | 962 |
| Partial implementations | 20 |
| Complete rewrites with passing independent stock comparisons | 942 |
| Called directly from stock code in the command tests | 4 |
| Complete C functions reached in the command tests without stock flash | 110 |
| Complete C functions reached from reset with simulated services | 628 |
| Partial C functions reached from reset with simulated services | 17 |
| Verified in a complete standalone application | 0 |

The complete count includes 51 [default interrupt handlers](src/f103/default_irq.c). Each has its own vector and test. Five return immediately. The other 46 stay in a loop.

The [G-code tests](reconstruction/command_check.py) run the original application, a version with calls redirected to **4 rewrites**, and the linked C code alone. They compare 132 commands, 10,156 motion segments, 512 queue records and 50 simulated probe contacts across both tower calculation modes.

The [connected board tests](docs/RECONSTRUCTION.md#connected-reset-and-serial-commands) run 2,633 serial commands across 780 starts. They compare RAM, EEPROM, serial output and simulated peripheral operations. The tests supply missing service responses. The command and reset tests reach some of the same entries. Do not add the two counts.

The [service list](docs/F103-services.csv) shows the 27 direct calls out of the application and one indirect constructor call. Each row has a test of the caller with supplied replies. Several sites can call the same missing service.

Run the [independent tests](docs/RECONSTRUCTION.md#test-without-a-firmware-archive) with `uv run --python 3.15.3 reconstruction/run.py --self-test`. It needs no original firmware. The [reset check](reconstruction/boot_check.py) covers all 76 vector words and startup through the first two constructors. The third constructor remains unresolved. The [display test](reconstruction/display_panel_linked.py) checks startup and navigation with simulated resources. The command tests start separately with simulated printer settings.

| F103 source | Rewrites | Comparisons |
| --- | ---: | ---: |
| [angles](src/f103/angles.c) | 3 | 3,007 |
| [application](src/f103/application.c) | 3 | 3,056 |
| [arc_length](src/f103/arc_length.c) | 4 | 12,360 |
| [arc_move](src/f103/arc_move.c) | 1 | 982 |
| [arc_segments](src/f103/arc_segments.c) | 1 | 232 |
| [cartesian_queue](src/f103/cartesian_queue.c) | 2 | 1,949 |
| [clocks](src/f103/clocks.c) | 6 | 311 |
| [command](src/f103/command.c) | 4 | 1,025 |
| [command_input](src/f103/command_input.c) | 1 | 1,735 |
| [command_notify](src/f103/command_notify.c) | 2 | 2 |
| [command_support](src/f103/command_support.c) | 3 | 194 |
| [config](src/f103/config.c) | 8 | 929 |
| [correction](src/f103/correction.c) | 6 | 2,100 |
| [default_irq](src/f103/default_irq.c) | 51 | 306 |
| [delta_endstops](src/f103/delta_endstops.c) | 1 | 3,682 |
| [delta_queue](src/f103/delta_queue.c) | 1 | 747 |
| [dispatch](src/f103/dispatch.c) | 1 | 719 |
| [dispatch_g](src/f103/dispatch_g.c) | 1 | 1,662 |
| [display_actions](src/f103/display_actions.c) | 4 | 2,146 |
| [display_assets](src/f103/display_assets.c) | 6 | 2,761 |
| [display_bitmap](src/f103/display_bitmap.c) | 2 | 1,075 |
| [display_bitmap_record](src/f103/display_bitmap_record.c) | 4 | 1,077 |
| [display_button](src/f103/display_button.c) | 4 | 1,332 |
| [display_calibration](src/f103/display_calibration.c) | 2 | 581 |
| [display_catalog](src/f103/display_catalog.c) | 1 | 288 |
| [display_choices](src/f103/display_choices.c) | 18 | 1,566 |
| [display_compare](src/f103/display_compare.c) | 2 | 3,205 |
| [display_cursor](src/f103/display_cursor.c) | 2 | 2,904 |
| [display_diagnostics](src/f103/display_diagnostics.c) | 3 | 982 |
| [display_dialog](src/f103/display_dialog.c) | 4 | 454 |
| [display_dirty](src/f103/display_dirty.c) | 11 | 1,334 |
| [display_draw](src/f103/display_draw.c) | 23 | 4,434 |
| [display_driver](src/f103/display_driver.c) | 1 | 2 |
| [display_effects](src/f103/display_effects.c) | 15 | 1,296 |
| [display_encoding](src/f103/display_encoding.c) | 11 | 4,489 |
| [display_extrude](src/f103/display_extrude.c) | 4 | 3,964 |
| [display_filament](src/f103/display_filament.c) | 3 | 3,828 |
| [display_filament_dialog](src/f103/display_filament_dialog.c) | 2 | 4,414 |
| [display_fixed](src/f103/display_fixed.c) | 4 | 1,268 |
| [display_focus](src/f103/display_focus.c) | 5 | 783 |
| [display_geometry](src/f103/display_geometry.c) | 4 | 1,737 |
| [display_grid](src/f103/display_grid.c) | 10 | 1,374 |
| [display_heat](src/f103/display_heat.c) | 3 | 3,916 |
| [display_height](src/f103/display_height.c) | 4 | 3,585 |
| [display_home](src/f103/display_home.c) | 7 | 2,260 |
| [display_job](src/f103/display_job.c) | 7 | 2,424 |
| [display_jog](src/f103/display_jog.c) | 4 | 3,902 |
| [display_layout](src/f103/display_layout.c) | 8 | 1,526 |
| [display_level](src/f103/display_level.c) | 2 | 1,841 |
| [display_level_point](src/f103/display_level_point.c) | 2 | 2,561 |
| [display_level_record](src/f103/display_level_record.c) | 1 | 1,702 |
| [display_level_step](src/f103/display_level_step.c) | 2 | 976 |
| [display_lifecycle](src/f103/display_lifecycle.c) | 11 | 3,477 |
| [display_link](src/f103/display_link.c) | 5 | 2,815 |
| [display_navigation](src/f103/display_navigation.c) | 36 | 1,532 |
| [display_paint](src/f103/display_paint.c) | 11 | 1,490 |
| [display_pointer](src/f103/display_pointer.c) | 7 | 936 |
| [display_points](src/f103/display_points.c) | 4 | 1,812 |
| [display_preset](src/f103/display_preset.c) | 4 | 972 |
| [display_print](src/f103/display_print.c) | 9 | 3,599 |
| [display_print_page](src/f103/display_print_page.c) | 2 | 907 |
| [display_progress](src/f103/display_progress.c) | 8 | 2,627 |
| [display_progress_event](src/f103/display_progress_event.c) | 1 | 1,933 |
| [display_proportional](src/f103/display_proportional.c) | 9 | 1,314 |
| [display_qr_data](src/f103/display_qr_data.c) | 1 | 5,072 |
| [display_qr_grid](src/f103/display_qr_grid.c) | 6 | 2,821 |
| [display_rates](src/f103/display_rates.c) | 6 | 3,746 |
| [display_rectangles](src/f103/display_rectangles.c) | 2 | 960 |
| [display_refresh](src/f103/display_refresh.c) | 4 | 3,348 |
| [display_rgb565](src/f103/display_rgb565.c) | 3 | 2,845 |
| [display_start](src/f103/display_start.c) | 7 | 169 |
| [display_storage](src/f103/display_storage.c) | 9 | 1,155 |
| [display_targets](src/f103/display_targets.c) | 5 | 1,051 |
| [display_text](src/f103/display_text.c) | 15 | 1,668 |
| [display_titles](src/f103/display_titles.c) | 9 | 2,189 |
| [display_touch](src/f103/display_touch.c) | 8 | 583 |
| [display_visible](src/f103/display_visible.c) | 8 | 2,311 |
| [display_widget_message](src/f103/display_widget_message.c) | 2 | 1,734 |
| [display_widgets](src/f103/display_widgets.c) | 20 | 581 |
| [display_windows](src/f103/display_windows.c) | 18 | 3,804 |
| [dma](src/f103/dma.c) | 5 | 252 |
| [double](src/f103/double.c) | 2 | 3,208 |
| [epr](src/f103/epr.c) | 6 | 5,460 |
| [extruder](src/f103/extruder.c) | 3 | 440 |
| [float_remainder](src/f103/float_remainder.c) | 1 | 5,260 |
| [float_scale](src/f103/float_scale.c) | 5 | 9,757 |
| [format](src/f103/format.c) | 2 | 2,286 |
| [format_digits](src/f103/format_digits.c) | 1 | 3,989 |
| [format_float](src/f103/format_float.c) | 1 | 3,591 |
| [format_output](src/f103/format_output.c) | 4 | 3,701 |
| [g32](src/f103/g32.c) | 1 | 612 |
| [gpio](src/f103/gpio.c) | 6 | 7,081 |
| [interrupts](src/f103/interrupts.c) | 20 | 14,897 |
| [kinematics](src/f103/kinematics.c) | 3 | 3,909 |
| [lcd_bus](src/f103/lcd_bus.c) | 6 | 2,255 |
| [lcd_setup](src/f103/lcd_setup.c) | 4 | 299 |
| [limits](src/f103/limits.c) | 12 | 2,918 |
| [linear_move](src/f103/linear_move.c) | 2 | 2,390 |
| [numbers](src/f103/numbers.c) | 17 | 4,455 |
| [numeric_arithmetic](src/f103/numeric_arithmetic.c) | 2 | 9,250 |
| [numeric_convert](src/f103/numeric_convert.c) | 6 | 13,019 |
| [numeric_decimal](src/f103/numeric_decimal.c) | 4 | 5,418 |
| [numeric_digits](src/f103/numeric_digits.c) | 3 | 2,549 |
| [numeric_integer](src/f103/numeric_integer.c) | 3 | 4,572 |
| [numeric_locale](src/f103/numeric_locale.c) | 8 | 4,182 |
| [numeric_scale](src/f103/numeric_scale.c) | 4 | 8,839 |
| [nv](src/f103/nv.c) | 4 | 861 |
| [platform](src/f103/platform.c) | 4 | 90 |
| [position](src/f103/position.c) | 6 | 488 |
| [probe](src/f103/probe.c) | 3 | 1,062 |
| [probe_move](src/f103/probe_move.c) | 1 | 2,222 |
| [probe_plane](src/f103/probe_plane.c) | 1 | 442 |
| [probe_result](src/f103/probe_result.c) | 1 | 2,256 |
| [probe_travel](src/f103/probe_travel.c) | 2 | 458 |
| [pwm](src/f103/pwm.c) | 6 | 2,856 |
| [queue_planner](src/f103/queue_planner.c) | 3 | 3,856 |
| [report](src/f103/report.c) | 24 | 1,155 |
| [runtime](src/f103/runtime.c) | 8 | 1,904 |
| [scatter](src/f103/scatter.c) | 5 | 2,294 |
| [sd_allocate](src/f103/sd_allocate.c) | 2 | 446 |
| [sd_browser_clear](src/f103/sd_browser_clear.c) | 1 | 645 |
| [sd_browser_page](src/f103/sd_browser_page.c) | 1 | 1,300 |
| [sd_browser_start](src/f103/sd_browser_start.c) | 1 | 404 |
| [sd_card](src/f103/sd_card.c) | 2 | 2,585 |
| [sd_config_defaults](src/f103/sd_config_defaults.c) | 1 | 684 |
| [sd_config_report](src/f103/sd_config_report.c) | 2 | 584 |
| [sd_conversion_tail](src/f103/sd_conversion_tail.c) | 2 | 3,628 |
| [sd_directory](src/f103/sd_directory.c) | 2 | 190 |
| [sd_disk](src/f103/sd_disk.c) | 5 | 156 |
| [sd_fat](src/f103/sd_fat.c) | 6 | 5,258 |
| [sd_file](src/f103/sd_file.c) | 4 | 16,395 |
| [sd_home_axes](src/f103/sd_home_axes.c) | 1 | 540 |
| [sd_home_cartesian](src/f103/sd_home_cartesian.c) | 1 | 1,916 |
| [sd_home_delta](src/f103/sd_home_delta.c) | 1 | 948 |
| [sd_home_xyz](src/f103/sd_home_xyz.c) | 3 | 2,058 |
| [sd_init](src/f103/sd_init.c) | 1 | 301 |
| [sd_list](src/f103/sd_list.c) | 3 | 2,897 |
| [sd_loop_queue](src/f103/sd_loop_queue.c) | 3 | 3,374 |
| [sd_mkdir](src/f103/sd_mkdir.c) | 1 | 621 |
| [sd_name](src/f103/sd_name.c) | 3 | 1,197 |
| [sd_open](src/f103/sd_open.c) | 1 | 10,993 |
| [sd_position](src/f103/sd_position.c) | 1 | 1,482 |
| [sd_power](src/f103/sd_power.c) | 1 | 116 |
| [sd_print_inputs](src/f103/sd_print_inputs.c) | 1 | 1,127 |
| [sd_read](src/f103/sd_read.c) | 1 | 973 |
| [sd_remove](src/f103/sd_remove.c) | 1 | 1,066 |
| [sd_rename](src/f103/sd_rename.c) | 1 | 413 |
| [sd_reopen](src/f103/sd_reopen.c) | 1 | 669 |
| [sd_resume_file](src/f103/sd_resume_file.c) | 1 | 1,067 |
| [sd_runtime](src/f103/sd_runtime.c) | 2 | 6,700 |
| [sd_save_position](src/f103/sd_save_position.c) | 1 | 1,577 |
| [sd_scan](src/f103/sd_scan.c) | 1 | 1,161 |
| [sd_spi_setup](src/f103/sd_spi_setup.c) | 3 | 579 |
| [sd_stream](src/f103/sd_stream.c) | 2 | 5,698 |
| [sd_write](src/f103/sd_write.c) | 1 | 763 |
| [serial](src/f103/serial.c) | 22 | 13,001 |
| [settings](src/f103/settings.c) | 6 | 218 |
| [settings_report](src/f103/settings_report.c) | 1 | 16 |
| [single](src/f103/single.c) | 2 | 6,984 |
| [single_angles](src/f103/single_angles.c) | 4 | 10,034 |
| [single_runtime](src/f103/single_runtime.c) | 4 | 5,757 |
| [spi](src/f103/spi.c) | 9 | 416 |
| [startup](src/f103/startup.c) | 5 | 224 |
| [step_delta](src/f103/step_delta.c) | 1 | 4,348 |
| [step_linear](src/f103/step_linear.c) | 1 | 5,849 |
| [step_pins](src/f103/step_pins.c) | 2 | 1,168 |
| [stepper_timer](src/f103/stepper_timer.c) | 1 | 560 |
| [stop](src/f103/stop.c) | 2 | 1,064 |
| [survey](src/f103/survey.c) | 2 | 78 |
| [systick_service](src/f103/systick_service.c) | 1 | 1,060 |
| [termination](src/f103/termination.c) | 3 | 22 |
| [thermal_adc](src/f103/thermal_adc.c) | 12 | 984 |
| [thermal_channels](src/f103/thermal_channels.c) | 5 | 1,847 |
| [thermal_control](src/f103/thermal_control.c) | 1 | 2,119 |
| [thermal_extruders](src/f103/thermal_extruders.c) | 7 | 8,189 |
| [thermal_notify](src/f103/thermal_notify.c) | 1 | 12 |
| [thermal_periodic](src/f103/thermal_periodic.c) | 6 | 1,707 |
| [thermal_pwm](src/f103/thermal_pwm.c) | 1 | 2,297 |
| [thermal_report](src/f103/thermal_report.c) | 3 | 868 |
| [thermal_targets](src/f103/thermal_targets.c) | 4 | 2,282 |
| [thermal_tune](src/f103/thermal_tune.c) | 1 | 118 |
| [thermal_usage](src/f103/thermal_usage.c) | 2 | 576 |
| [timer_setup](src/f103/timer_setup.c) | 5 | 967 |
| [timers](src/f103/timers.c) | 18 | 95,288 |
| [tool_control](src/f103/tool_control.c) | 4 | 1,098 |
| [transfer_buffer](src/f103/transfer_buffer.c) | 1 | 1,867 |
| [transfer_helpers](src/f103/transfer_helpers.c) | 4 | 4,980 |
| [transfer_packet](src/f103/transfer_packet.c) | 3 | 495 |
| [transfer_poll](src/f103/transfer_poll.c) | 3 | 1,637 |
| [transfer_receive](src/f103/transfer_receive.c) | 1 | 2,041 |
| [transfer_serial](src/f103/transfer_serial.c) | 6 | 2,855 |
| [transfer_startup](src/f103/transfer_startup.c) | 2 | 236 |
| [transfer_status](src/f103/transfer_status.c) | 1 | 1,400 |
| [transfer_update](src/f103/transfer_update.c) | 1 | 250 |
| [travel](src/f103/travel.c) | 6 | 2,536 |
| **Total** | **942** | **576,928** |

The totals exclude the following partial implementations.

- [`q5_config_init`](src/f103/sd_config_init.c) (798 comparisons). The OpenQ5 C reader adds 111 fields to the 31 visible checks. The original entry and other keys are missing.
- [`q5_printer_setup`](src/f103/printer_setup.c) (567 comparisons). Startup, M21 and action 1017 share a destination. OpenQ5 mounts a card. The original service is missing.
- [`q5_main_loop`](src/f103/sd_main_loop.c) (4,160 comparisons). OpenQ5 polls and records in C. The original control policy, stored format and close behavior are missing.
- [`q5_drain_commands`](src/f103/sd_drain.c) (1,647 comparisons). The two recording calls match the main loop. The original effects and a normal caller are unknown.
- [`q5_dispatch_m`](src/f103/dispatch_m.c) (9,372 comparisons). OpenQ5 implements ten SD requests. Tests of the original callers require supplied replies.
- [`q5_fatal_stop`](src/f103/stop.c) (199 comparisons). OpenQ5 clears heater targets before closing an active file. Original service effects are unknown.
- [`q5_qr_encode`](src/f103/display_qr.c) (1,374 comparisons). Version 2 placement changes motion fields on the idle screen. Tests for versions 5 through 13 stop before placement.
- [`q5_startup_constructors`](src/f103/startup.c) (48 comparisons). The wrapper returns the original record pointer. Tests supply the third constructor effects before serial setup.
- [`q5_ui_action`](src/f103/display_dispatch.c) (10,072 comparisons). Actions 1016 and 1017 share targets with M22 and M21. The original release and mount effects are unknown.
- [`q5_pin_mode`](src/f103/gpio.c), [`q5_output_mode`](src/f103/gpio.c) (3,724 comparisons). C rejects pin 89 before a stock clock write. Unknown modes reuse two stack bytes in stock.
- [`q5_pin_write`](src/f103/gpio.c), [`q5_pin_read`](src/f103/gpio.c), [`q5_write_output`](src/f103/gpio.c), [`q5_read_input`](src/f103/gpio.c) (5,372 comparisons). C rejects pin 89. The original low-address bus response is unknown.
- [`q5_receive_commands`](src/f103/command_input.c) (3,304 comparisons). A failed reopen or second short read calls the same missing poll as the main loop. OpenQ5 handles queued actions.
- [`q5_browser_event`](src/f103/sd_browser_event.c) (4,402 comparisons). An alternate C scanner supports both directions and short pages. The original scanner is missing.
- [`q5_browser_page`](src/f103/sd_browser_page.c) (1,392 comparisons). The alternate C scanner reads FAT directories. The original filter and scan body are missing.
- [`q5_dialog_event`](src/f103/display_actions.c) (1,833 comparisons). A C provider opens and starts a selected job. The comparison still supplies selection and recovery replies.
- [`q5_read_temperature`](src/f103/thermal_sensor.c) (5,275 comparisons). Six types reference absent tables. Conditional loads are tested in isolation. C stops before the first read.
<!-- /openq5:progress -->

The [firmware index](docs/ATLAS.md) also contains functions that still need analysis. Seven earlier [C models](recovered/q5.c) reproduce selected calculations. The [model tests](recovered_test.py) check them against the original ARM code. We count a complete rewrite only once, even if a model also covers part of it.

## Build and verify the reconstruction

Run these commands from the repository root with [uv](https://docs.astral.sh/uv/). The first command builds the ARM library from source alone. The second runs the comparisons and checks the tracker. Supply your own matching Q5.zip in the example directory.

On Windows x64 with free-threaded Python, first [prepare the local Unicorn package](docs/RECONSTRUCTION.md#free-threaded-python-on-windows).

```powershell
uv run --python 3.15.3 reconstruction/run.py --build-only
uv run --python 3.15.3 reconstruction/run.py C:\firmware
```

The output is `build/reconstruction/libopenq5.a`. It cannot boot a printer. Read [how to reconstruct and test a function](docs/RECONSTRUCTION.md) for the comparison rules, test limits and tracker update command.

## Earlier patch experiments

<details>
<summary>Show the SD card configuration, patch builders and test instructions</summary>

## Configure the F103 leveling survey

For the current native application, use the [grid editor and guide](docs/F103-grid-editor.md). The following limits apply only to the earlier patch.

The experimental **2.8 CFG** patch reads [Q5.CFG](Q5.CFG) from the root of SD drive 1 before a G33 survey. The example uses 81 measurements with the last two rings at 89 and 95 mm.

```ini
grid=9
rim=89
```

Set `grid` to an integer from 5 through 10. Remove the `rim` line for equal radial spacing. Changes apply when a new survey succeeds. The existing map keeps its geometry while printing.

Run these commands from the repository root with [uv](https://docs.astral.sh/uv/). Replace `C:\firmware` with the folder that contains the original archive.

```powershell
uv run --python 3.15.3 community.py C:\firmware
uv run --python 3.15.3 community.py --preview --config Q5.CFG
```

The first command builds and tests the patch. After you edit the config, the second command runs the new survey in the emulator without recompiling. Open `build/community/probes.svg` for the plot or `build/community/probes.csv` for the move order. Neither command accesses your printer or card.

**Keep the candidate off the printer.** It matches the earlier GRID10 length of 472,992 bytes. The installed updater, SD card detection, memory use during interrupts and probe clearance still need hardware checks. See the [configuration and rollback guide](docs/COMMUNITY.md).

The patch limits the downward probe search. A fatal probe error skips the recovery move from old coordinates, requests motor shutdown, sets the heater targets to zero and retains the fault. The [fault tests](docs/VERIFICATION.md#fault-handling-and-heater-outputs) trace the temperature service and timer writes. These checks use simulated inputs and outputs.

## Check a build before a hardware test

Run the full offline suite from the repository root. The second command checks the saved results against the current source, configuration, firmware and reports.

```powershell
uv run --python 3.15.3 preflight.py C:\firmware
uv run --python 3.15.3 preflight.py --check
```

Read [the verification report](docs/VERIFICATION.md) for the limits of these tests and the optional Ghidra and print checks. The suite writes the current step, result and file hashes to `build/community/preflight.json`. It does not create an update file for the printer. Run one build at a time in each directory.

## Investigate a function or make a patch

- [Firmware index](docs/ATLAS.md) covers both stock images, G and M command dispatch, branches, calls and references.
- [Startup and memory](docs/MEMORY.md) explains how to reconstruct the initial RAM values.
- [Local decompilation and patch workflow](docs/PATCHING.md) explains how to produce Ghidra projects and indexed C listings and validate a change.
- [Stock 5×5 correction](docs/LEGACY.md) compares a readable model with the stock F103 code.
- [Recovered C functions](recovered/q5.c) model endstop calibration, plane rotation, the original mesh and delta motion. [The comparison tests](recovered_test.py) run the stock ARM functions with the same inputs.
- [SD file tests](docs/SD.md) show which file and volume routines run in the emulator.

## Build status

| Version | Scope | Evidence |
| --- | --- | --- |
| 2.5 | Input from Q5.zip | The builder checks each image by SHA-256. |
| 2.6 GRID9 | 9×9 map on F103 and F407 | Both images reproduce byte for byte. One F103 printer reported the new ID, enabled correction and 81 map values. |
| 2.6 GRID10 | 100 readings on the F103 circular bed | A saved USB log from one printer contains the GRID10 ID, enabled correction and 100 readings. |
| 2.7 TEST9 | F103 only | The motion, correction and button calls pass offline tests. No physical test of this build has been done. |
| 2.8 CFG | F103 only, 25 to 100 physical targets | All 12 layouts pass offline tests in both arithmetic modes. No hardware validation. |

## Build the 2.6 GRID10 experiment

Run `uv run --python 3.15.3 grid10.py C:\firmware` with the directory containing the matching Q5.zip. The script rebuilds the F103 GRID9 baseline, tests the new F103 image and writes `build/GRID10/Robin_nano.bin` after the checks pass. It does not write to the printer or card. The separate GRID9 and TEST9 builds remain unchanged.

See [GRID10 coverage and tests](docs/GRID10.md) for the probe positions, calibration procedure, storage format, limits and performance.

## Run the offline tests

Use [uv](https://docs.astral.sh/uv/) with Python 3.15.3. Put your own matching `Q5.zip` in a separate directory. Run this command from the project root and replace the example directory with that directory.

```powershell
uv run --python 3.15.3 verify.py C:\firmware
```

The script pins its dependencies. Use `--offline` after the packages and Python are in the local cache. The verified host is Windows x64. The test rebuilds both 2.6 images, checks their hashes and runs the ARM tests. It then builds the F103 experiment, runs the native arithmetic checks and generates [the benchmark](docs/BENCHMARK.md) in `build/benchmark.md`.

The test writes local artifacts only. It does not open a serial port or write an SD card. The experimental image is `build/F103-dev.candidate`. Keep it off the printer until the hardware checks in [the research notes](docs/RESEARCH.md) are complete. The separate `bundle.py` tool packages only the 2.6 baseline.

## Compare G-code against the 2.5 firmware

[The motion replay guide](docs/REPLAY.md) describes the supported commands and pass criteria. The main test includes both a nonuniform map test and a flat control. To replay a file after the build, run the following command.

```powershell
uv run --python 3.15.3 gcode_replay.py C:\firmware fixtures/moves.gcode --trace
```

This runs the firmware's own ASCII parser and delta queue in emulation. The test stops at the first mismatch. A single tower step counts as a failure when the inputs match. Generated traces stay in the ignored build directory.

## Inspect two saved maps

After a verified build, use two saved text reports with one complete G33 list each. Supply a 5×5 report followed by a fresh automatic 9×9 report. The last two arguments are X and Y in mm.

```powershell
uv run --python 3.15.3 replay.py C:\firmware private\old.txt private\new.txt -52 -44
```

The script reconstructs the step values and checks the firmware output at every node. It checks all four calculated corners and compares the two correction routines at Z = 0.2 mm. The output is a commanded correction. A physical nozzle gap also depends on the surface, calibration and motion.

## Source layout

- [mesh.c](mesh.c) contains the 2.6 map format, validation, interpolation, listing and adjustments.
- [hooks.S](hooks.S) and [hooks407.S](hooks407.S) connect those functions to each original image.
- [motion.c](motion.c) and [progress.c](progress.c) contain the new C code. [sites.S](sites.S) adapts the F103 registers and branches.
- [mesh_build.py](mesh_build.py) and [optimize.py](optimize.py) check the inputs and place code at verified addresses.
- [mesh_test.py](mesh_test.py), [verify.py](verify.py) and [test_math.c](test_math.c) check the results.

</details>

## Sharing the project

Keep the original packages, generated firmware, disassembly, machine logs and personal calibration maps out of Git. The repository contains source, tests and measurements. Before publication, review source provenance and confirm what can be distributed.

## License and disclaimer

The [MIT License](LICENSE) covers the original code, patches, tools, and documentation created for OpenQ5. The original FLSUN firmware and third-party components remain the property of their respective copyright holders and are subject to their own license terms.

OpenQ5 is an independent community project with no affiliation with FLSUN. Use modified firmware at your own risk.

# Can OpenQ5 run on its own?

**All 962 known F103 entries compile from source.** The [independent cold test](F103-independent.md) starts at reset, reads the card, draws Home and answers status commands. The inspection build also reads a job with heat and motion off. A separate [print simulation](F103-independent.md#run-a-job-with-simulated-outputs) runs the serial controls, SD reader, heater control and one extruder move together without supplied firmware replies. There is no release image for the printer application.

The [F103 diagnostic](F103-diagnostic.md) has its own board memory layout, vectors and status display. The [first USB hardware test](F103-usb.md#first-hardware-test) verified a diagnostic update on the Q5. The [native application](F103-native.md) also uses that monitor and integrates the reconstructed FAT reader. Neither test establishes that the complete printer application can run safely or changes the stock verification count.

## Native controller readiness

The [native source](../firmware/f103) links at the addresses used by the Q5. It has its own startup, interrupt handlers, display resources and working memory. It uses the installed [USB1 monitor](F103-usb.md) and selected code from the reconstruction. It does not contain a complete copy of the comparison program.

| Function | What has run on the Q5 | What still needs proof |
| --- | --- | --- |
| Startup and USB | The [DEV-28 update](F103-feed.md#dev-28-cold-and-warm-feeds) confirmed B28 and retained DEV-27 in A. The 72 MHz check and watchdog restart passed. The [faster PC client](F103-usb.md#faster-usb-transfers-on-the-q5) completed a RAM check in 29 s. | The new transfer rate during flash writes, failed trials and power loss during an update remain untested on the Q5. |
| Display and switches | The owner checked the screen orientation, two touch targets, the three [upper switches](F103-native.md#dev-02-hardware-result) and the [manual probe input](F103-probe-input.md#q5-hardware-result). The operator saw both [live temperature readings](F103-feed.md#dev-28-live-temperatures) and saw the nozzle value change. The [DEV-24 prompt](F103-bed-grid.md#dev-24-panel-controls) accepted a hold and release for a full survey. | Check stray touches and explicit cancellation on the Q5. Both have passed in the emulator. |
| Machine settings | The controller read the saved checksum, geometry, driver settings, probe offset and heater gains. | The settings are evidence from one printer. Physical geometry, loaded travel and the probe offset need independent checks. |
| SD and configuration | The controller mounted a FAT32 card and counted its files. The [temporary profile](F103-timing.md#q5-hardware-result) simulated 169 contacts with the 89 mm second ring. The [DEV-14 USB profile](F103-grid-editor.md#dev-14-temporary-grid-on-the-q5) matched the emulator at 81 virtual contacts. The card profile stayed unchanged. | Test an actual `Q5.CFG` on the card and the read-only file preview on the printer. Check the physical survey separately. |
| Command processing | The [demo](F103-controller.md#q5-hardware-result) parsed a job and modeled home, heat, feed, pause, resume and completion in RAM. | Complete the missing command forms and connect the interpreter to verified control drivers. Keep unsupported commands blocked. |
| Motion | TIM2 completed [5,092 events on DEV-14](F103-timing.md#dev-14-timer-measurements-on-the-q5) with outputs locked. The [first two-pass home](F103-two-pass.md#two-pass-homing-on-the-q5) passed on the second attempt. [DEV-21 homed from the rear edge](F103-bed-grid.md#fast-home-from-the-rear-edge) and completed the descent. The pulse rate during the fast approach was equivalent to 18.334 mm/s. | Measure actual travel and repeatability. Verify loaded lateral moves and sustained timing. The position is unknown once the test releases the motors. |
| Temperature | The [heated survey](F103-heated-survey.md#stationary-bed-check) averaged 65.11 °C at the bed. The [stationary nozzle test](F103-hotend.md#stationary-nozzle-test) averaged 214.05 °C at a 215 °C target. The operator confirmed both fans. | Check hot readings independently. Verify simultaneous heating, sustained heating under load and fault shutdown with the connected drivers. |
| Extruder | The Q5 completed [one DEV-27 feed](F103-feed.md#first-stationary-feed) and [two DEV-28 feeds](F103-feed.md#dev-28-cold-and-warm-feeds) at a target of 215 °C. Each request sent 367 steps. The operator saw PLA at the nozzle. Both [DEV-29 slots](F103-feed.md#dev-29-10-mm-feed) completed 3,670 commands in the emulator. | [Check direction at the inlet](F103-feed.md#check-the-filament-direction) and measure travel. The three hardware tests total a nominal 3 mm. Actual feed and flow are unmeasured. |
| Leveling | The [cold](F103-bed-grid.md#first-complete-208-point-survey) and [heated](F103-heated-survey.md#heated-survey) surveys returned the same 208 coordinates. The [linked board model](F103-reference.md#use-a-completed-grid-in-a-file-preview) applied a separate grid in a file preview. | Verify repeatability, nozzle clearance and compensation on the actual printer. Neither survey changed the saved calibration. |
| Complete operation | The interpreter and stand-alone board code can run without a stock application file. | Verify stop behavior across the linked drivers, sustained scheduling, the user controls and recovery. No complete printer release is available. |

A test in one row cannot close a different row. In particular, a successful USB update says nothing about the mechanics. Version 2.6 remains reserved for the community release.

## First print on the native controller

**DEV-29 cannot print.** The Q5 has completed a two-pass home, a heated bed survey, a [stationary fan and nozzle test](F103-hotend.md#dev-26-on-the-q5) and a [stationary extruder command](F103-feed.md#first-stationary-feed). The [file interpreter](F103-native-executor.md) can calculate four-axis movement and heater requests. Its file preview has no physical output driver.

A proposed first test is a single 20 mm square outline centered on the bed. The initial test can use a fixed path and a measured center height. It does not need the complete stock application or a general SD print menu.

1. DEV-27 through DEV-29 enforce the [175 °C extrusion limit](F103-job-preview.md#dev-27-extrusion-limit). The [fixed feed test](F103-feed.md) also checks the saved limits and the latest ADC window. The linked ARM tests use simulated sensors and motor signals.
2. Measure the physical feed direction and filament movement at 215 °C. Use the [10 mm test](F103-feed.md#dev-29-10-mm-feed) and record both distances from the same reference. The [DEV-28 cold and warm tests](F103-feed.md#dev-28-cold-and-warm-feeds) confirmed the commands and the live panel readings. PLA at the nozzle does not establish a calibrated feed of 367 steps/mm.
3. Establish the nozzle height at the center under the intended thermal conditions. Measure the physical clearance. The [four inner probe readings](F103-heated-survey.md#cold-and-heated-measurements) and the saved probe offset cannot supply that clearance by themselves.
4. Verify the same square above the bed with extrusion off. Check the combined outputs and stop path before a supervised first layer. Keep the 208-point measurements separate from the nozzle height. Verify compensation before extending the test across the bed.

### PC check of the proposed square

The [DEV-14 PC model](F103-job-preview.md) completed a 17-command path at Z30 with zero extruder steps. It refused the first feed request of a cold run and produced zero extruder steps. A separate 20-command simulation used a 65 °C bed, a 200 °C nozzle and Z0.20. Four 20 mm sides at 10 mm/s each requested 0.700 mm of filament. The model consumed all 233 bytes and counted 1,027 extruder steps. The [planner](../firmware/f103/travel.c) uses the complete steps in the accumulated E coordinate. The next 0.700 mm request in a separate feed test brought the total to 1,284 steps.

The [DEV-26 PC and ARM comparison](F103-job-preview.md#dev-26-square-test) checked the proposed 215 °C nozzle target with a 65 °C bed. The dry path took 19.566 seconds in the model. The heated path completed all 21 commands and requested 1,027 extruder steps. A cold request produced zero extruder steps. A stop after the first heated side ended the job at 256 steps.

The [DEV-28 direction checks](F103-job-preview.md#dev-28-feed-direction) counted 1,027 forward events on the complete square. In two separate files the simulated controller requested 367 forward steps followed by 367 reverse steps. The net movement requested was zero in both.

These are simulated values. No physical nozzle temperature, feed, first layer or 208-point compensation was tested in the preview.

### Extruder permission in DEV-26

A second PC and ARM check used `G28`, relative extrusion and `G1 E1 F30` on a virtual card. After `M109 S215`, the interpreter requested 367 extruder steps. The tower counts stayed at the homing totals. The same move produced zero extruder steps when cold, after `M104 S215` without a wait, after switch-off, after `M112` or after `M84`.

The DEV-26 [native model](../firmware/f103/temperature.c) checks a minimum of 170 °C at both the target and the sensor. On both emulated slots, a 170 °C target stopped the file. Targets of 171, 174 and 175 °C allowed the move. The [supplied Q5 profile](../reconstruction/thermal_board_profile.py) specifies 175 °C. DEV-26 has no physical feed command. [DEV-27](F103-feed.md) uses the higher minimum and adds a separate supervised feed.

## Why the count stopped at 942

The [function list](F103.csv) counts an entry as a complete rewrite when the C version passes the direct comparisons and has no known gap under those rules. The 942 include 51 default interrupt handlers. A handler that returns immediately counts once, as does the whole M command dispatcher. The fraction cannot predict when the printer will run.

| Question | Evidence | What remains open |
| --- | --- | --- |
| Can we build the code without a vendor file? | Yes. The [emulator builds](F103-emulator.md) link 962 named entries without undefined symbols. | The linker uses test addresses. A linked service can still be a test adapter. |
| Can we start without supplied firmware replies? | Yes. The independent program ran from three initial RAM patterns and reached 348 distinct entries. Its card reader, display and reporting paths ran together. | The third constructor is an OpenQ5 replacement. Home has generated graphics. The physical board and full interface remain untested. |
| Can it reach the main loop? | Yes. At checkpoint `aa5b818`, 780 simulated starts across 97 scenarios reached 645 distinct entries, including 17 of the 20 partials. The separate run without the vendor file repeated all 2,633 commands. | Some tests supply firmware replies, RAM values or application data. No one run covers all these entries. |
| What did the 20 partial entries pass? | They have 53,539 direct comparisons. Tests reached 3,593 of 3,622 [mapped block starts](F103-partial-blocks.csv). All 29 remaining starts belong to one encoder. | A visit does not check every path or side effect. Even complete coverage of the caller cannot reveal a missing service. |
| Which missing calls have replacements? | Each [combined simulator start](F103-independent.md#run-all-16-replacements-together) reached all [16 C operations](F103-replacements.md). The broader tests reach 25 direct sites from reset. Two recording calls need a separate drain frame. The [service report](F103-services.csv) counts the indirect constructor separately. | Eleven partial functions depend on missing service bodies. The other nine cover the third constructor, QR encoding, temperature conversion and six pin functions. |
| Can it operate the board? | No complete standalone run has passed. | We still need the application resources, a board memory layout, interrupt and timing checks, and physical validation. |

## What the second 2.5 build adds

The [comparison](F103-alternate.csv) covers the standard F103 file (472,082 bytes) and the alternate (472,204 bytes). In the 20 functions, 13,522 instruction pairs and seven switch tables passed the relocation checks. All 27 direct calls leave the available code for the same 16 destinations. The four-slot constructor table moved by 124 bytes. Its third slot still points outside the available code. The three parser fragments contain another 1,779 matching instruction pairs and the same seven exits.

This is a static check of the specified code. It permits relocated addresses. Data at a new address can differ. The alternate cannot supply the missing implementations. The [comparison script](../reconstruction/alternate_reference.py) checks file identity and compares only mapped application code. It does not change the baseline or add to the stock count.

To repeat the check, keep both references outside Git. Supply the directory containing the standard `Q5.zip` and the path to the alternate file. Omit `--thermal` for the static comparison alone.

```powershell
uv run --python 3.15.3 reconstruction/alternate_reference.py C:\firmware C:\firmware\GitHub-Robin_nano.bin --thermal
```

## What the three QQ-S files add

The [entry comparison](F103-qqs.csv) follows all 20 callers in the alternate Q5 and in QQ-S Robin Mini 2.3 LP, 2.3 new UI LP and 2.5. The [site comparison](F103-qqs-services.csv) links these results to the standard Q5 offsets. The original Q5 2.5 file remains the reference for the rewrite count.

**None of the three files supplies a missing service body.** At each of the 27 direct calls, the first argument comes from the print job. The address is `0x200090e0` on Q5 and `0x20008f7c`, `0x20008f90` and `0x200090d0` on the three QQ-S builds. All four programs use the same 16 external destinations. All four constructor tables also have the same third destination. These results confirm the callers and leave the count at 942.

| Check | Result and limit |
| --- | --- |
| Startup | The loop uses four offsets relative to their slots. The timer, motion and serial initializers have 34, 13 and 22 mapped instructions. Their RAM addresses can move. Slot 3 resolves to `0x00130` in every file. Its effects are unknown. |
| M commands | M20 to M25, M27, M28, M30 and M32 have the same relative call sites and destinations. M20 uses the default drive `1:`. M23 tests for `1:` and can add `1:/`. The requests do not establish which files the service accepts. |
| Printer setup | Six byte loads and two word loads use settings fields four bytes later in each QQ-S build. All four setup calls share the M21 and action 1017 destination. After return the code calls the timer routine and sets up pins 47 and 48. A return does not prove that the card mounted. |
| Fatal stop | The caller stores the error message, then checks the active byte at job offset `0x46c`. Only the active path calls `0x006d2`. The later stop call uses mode 1. The missing call can change the file or heater state. |
| Other callers | The direct poll, upload, configuration, directory and dialog calls still leave the visible application. On both 2.3 files the last receiver switch table and all 81 destinations move four bytes earlier relative to the entry. All seven switch tables passed the checks. |
| QR and thermal | The normalized instructions agree for the encoder and the seven thermal and pin entries. That cannot settle the QR storage overlap, missing sensor data or hardware response. |

The [script](../reconstruction/qqs_reference.py) seeks to file offset `0x8000` before reading. It checks the size and SHA-256 of each visible region. It follows control flow from each listed entry, checks local branch and switch destinations, and traces the first argument back to its literal on the mapped paths. At each direct call it compares the two previous instructions, the call and its continuation. The check assumes called functions preserve registers r4 to r11. It never follows a call into the missing region.

The last three CSV columns compare instruction widths, operations and operands with the alternate Q5. They allow moved RAM and flash literals, PC-relative addresses and other visible function addresses. A match does not prove equal data, identical callees or the same printer behavior. A difference can be as small as a changed field offset.

Keep `GitHub-Robin_nano.bin` in the reference folder. Put `QQS-2.3-LP.bin`, `QQS-2.3-newUI-LP.bin` and `QQS-2.5.bin` in its `QQ-S-comparison-only` subfolder. Run from the repository root.

```powershell
uv run --python 3.15t reconstruction/qqs_reference.py C:\firmware
```

## Decisions for the 20 functions

The [function review](F103-partials.md) lists the evidence, offsets and tests. The middle column below describes what the available code establishes. A supplied reply lets the test inspect the caller after a missing operation. The last column gives the separate OpenQ5 decision and remaining work.

### Twelve functions depend on missing code

Exact recovery needs another permitted source for the service bodies or an authoritative description of their effects. A printer observation can check a selected outcome. It cannot reveal every write or error path. We can complete the OpenQ5 behavior independently.

| Owner and function | Original evidence | OpenQ5 decision and remaining work |
| --- | --- | --- |
| Main · `startup_constructors` | Four calls, three known initializers and a preserved return pointer. Recovery replaces the supplied history cursor before use. | The [OpenQ5 initializer](F103-independent.md#third-constructor) sets the history cursor and volume pointer. Tests check both memory regions and the first history wrap. Original writes and peripheral effects are unknown. |
| SD · `config_init` | Defaults, retained settings, the return path and 31 checks in three parser fragments. | The [C reader](F103-settings.md) stages changes. [Tests](../reconstruction/settings_fault_test.py) check failed reads, comments, a UTF-8 marker and storage limits. The original framing, key order, error policy, 23 ignored names and orientation behavior remain open. |
| Main · `printer_setup` | The mount call shares a target with M21 and action 1017. Both supplied card states reach timer setup. | The [independent mount](../reconstruction/inspection_mount_test.py) refreshes the directory after a card change and refuses bad sectors or a timeout. The original mount and failure state are unknown. |
| SD · `main_loop` | Poll, record and M29 call sites, command slots and consumption order. | The C writer [handles stop during recording](../reconstruction/stop_upload_test.py). The [print panel](../reconstruction/simulated_panel_test.py) discards a refused stream through M29 and still handles M112. The original recording format and close policy are unknown. |
| Main · `fatal_stop` | Only an active file adds the call before the motion and motor stop. Inactive and paused jobs can keep the earlier targets. | [Four tool and bed layouts](../reconstruction/card_controls_test.py) clear requests and reset the mapped outputs before file close. The guarded simulator also stops without a file and inhibits the lift. The original service effects, physical pin levels and safe restart remain unverified. |
| SD · `drain_commands` | Two calls share the main writer destinations. No ordinary caller was found in the mapped code. | Keep the shared C writer and separate frame tests. Establish a real caller before counting these two sites as reached from reset. |
| Main · `dispatch_m` | Ten SD requests, paths and continuations. M23 can copy a refused selection. | The [serial workflow](../reconstruction/card_workflow_test.py) checks all ten commands. [Failed selections](../reconstruction/display_failed_selection.py) clear a discarded idle name and retain a busy or recovery path. The original selection and storage policy is missing. |
| SD · `receive_commands` | Reopen, seek and active flag checks after a failed read. | The C poll handles retries. The [guarded simulator](../reconstruction/simulated_board_test.py) stops on a failed transfer and keeps recovery data on an interrupted close. The original poll timing and effects are unknown. |
| SD · `browser_event` | Both page directions call one missing scanner. Short final pages are covered. | The [independent panel](F103-independent.md#touch-and-directory-errors) clears stale rows and closes the reader on a scan error. Original ordering and failure rules are missing. |
| SD · `browser_page` | Initial scan, depth and selection use the same service. | The C scanner filters names and distinguishes an empty directory from an I/O failure in the panel. Exact stock enumeration is unavailable. |
| Display · `ui_action` | Poll arguments and actions 1016 and 1017 match release and mount requests. | Share C card operations with serial control. Verify release and remount while an upload or recovery is pending. Original handle and error effects are unknown. |
| Display · `dialog_event` | Two selection results affect control flow. Start shares the M24 target. | Keep explicit confirmation and file checks before heat. Test failed OK, Cancel, remount and restart. Original selection, activation and persistence rules are missing. |

### One display function has unsafe shared storage

| Owner and function | Original evidence | OpenQ5 decision and remaining work |
| --- | --- | --- |
| Display · `qr_encode` | Tests reached 167 of 196 block starts. Version 2 placement changed motion state. Complete placement and return for versions 5 to 13 are unverified. | Use the [isolated encoder](F103-emulator.md#identifier-display) for the actual 20-byte status field. Of 672 nonempty cases, all word blocks and 425 complete version 1 grids matched. The other 247 original comparisons stopped before pattern generation. Separate tests decode the simulated screen. Keep larger formats unsupported until a real caller requires them. |

### Seven functions have deliberate limits

Both files contain 89 pin descriptors. Pin 89 would read the following font data. Both files also contain the same 14 sensor table lengths, including three empty rows. The [separate thermal comparison](../reconstruction/thermal_reference_boundaries.py) matched 216 stops before missing sensor reads, 88 returns after clock operations and 48 stops before pin transfers in each build. These checks do not assign a bus response or add C comparison credit.

| Owner and function | Original evidence | OpenQ5 decision and remaining work |
| --- | --- | --- |
| Thermal · `read_temperature` | Types 5, 6, 7, 50, 51 and 52 select the three missing tables. The ordinary curves and the requests for missing data are known. | The C reader stops. The guarded link rejects these six types before use. Verify that every enabled heater has a working conversion, a valid input route and a calibrated sensor. A fixed or stale value must not qualify. |
| Thermal · `pin_mode` | Valid setup matches. Pin 89 causes a clock write. An unknown mode can use two old stack bytes. | Keep the C refusal of missing pins and unknown modes. Confirm the valid mapping against a board diagram. |
| Thermal · `output_mode` | The second entry has its own clock and stack observations. | Retain the same rejection here and check both callers. Do not copy indeterminate stack values. |
| Thermal · `pin_write` | A value of 1 selects set. Others select clear. Pin 89 requests a zero-mask store to an invalid port. | Suppress the store. A valid output needs a documented port and mask. The invalid bus outcome is unknown. |
| Thermal · `pin_read` | For pin 89 a completed read would return zero. The test stops before the load. | Return zero without the load. The [simulated M226](F103-emulator.md#check-serial-pin-requests) rejects missing pins before the wait and applies setup to P. |
| Thermal · `write_output` | The other output entry also requests an invalid store on pin 89. | Keep the no-op. The simulated M42 refuses missing pins and the alias of protected pin 70 before the driver. There is no verified bus response. |
| Thermal · `read_input` | The M42 path has a zero mask. A supplied load gives zero. | Keep the zero result without the load. The simulated M42 reports invalid pins. The physical result of that access is unknown. |

There is no reason to try an invalid hardware access. A schematic, sensor specifications and later controlled measurements can validate supported configurations. They cannot establish the contents of a missing file or justify copying unpredictable behavior.

## How to measure a working application

Keep the stock count and record these milestones separately. A replacement passes only its own stated tests. A full application pass requires all necessary operations to work together in one build.

1. **Start without firmware assistance.** This passed on the [cold link](F103-independent.md). The [print panel](F103-independent.md#run-all-16-replacements-together) also ran nine simulated jobs with local labels, pause, resume, stop and completion controls. Most other pages still need independent resources. A separate [comparison of the 11 callers](F103-replacements.md#compare-the-11-q5-callers-with-the-c-services) uses a local Q5 application to check the original requests and continuations.
2. **Make startup and stopping safe in the emulator.** Keep motion and heat inhibited in the initial independent build. Reject an invalid machine profile, automatic hardware tests and unusable active sensors. Test M112, M81 and fatal errors during idle, waits, tuning, file I/O and recovery. Check actual output transitions, queued motion and a subsequent restart. Ensure drawing the screen cannot alter control temperatures or motion state.
3. **Run one simulated job end to end.** Check selection, pause, resume, stop, completion and cold restart with both serial and touch inputs in the same application. Include a full card, failed writes, removal, replacement and cancellation. Do not restore heat on an uncertain file identity.
4. **Prove the board assumptions.** Check the memory map, stack margin, interrupt routing and priorities, clock and ADC timing, pin map, panel and nonvolatile storage. A separate hardware plan and explicit permission are required for any physical test. The [native checks](#native-controller-readiness) cover a cold start, locked path timing and three short supervised checks. Version 2.6 remains reserved.

### Why these checks matter

The [linker](../reconstruction/build.py) places test code at `0x08100000`. The regular comparison still selects the original vector base of `0x08007000` and uses scheduled handlers. The independent links select their [own table](../src/f103/vectors.c). The emulator reads the active vector for each interrupt. Some other display tests still provide [generated data](../reconstruction/display_resources_linked.py) at resource addresses. These pages need their own resources before they can join the independent link.

The [serial stop](RECONSTRUCTION.md#serial-stop-observation), [power-off](RECONSTRUCTION.md#power-and-filament-inputs), [screen update](RECONSTRUCTION.md#home-screen-temperature) and [restart](RECONSTRUCTION.md#recovery-after-an-error) tests are release blockers. For example, a simulated screen update raised a control reading from 174.88 °C to 176.88 °C and led to 36 extruder pulses. A message saying the heaters are disabled is insufficient. Verify the requests, latched outputs and subsequent interrupts. None of these tests used a printer.

# Q5 F103 verification before a hardware test

**Keep this candidate off the printer.** The offline checks exercise the application from the matching Q5 archive. The printer, card, bootloader, switches, motors and heaters were not connected. No check in this repository authorizes a flash.

## Reproduce the checks

Use Windows x64, Python 3.15.3 and [uv](https://docs.astral.sh/uv/). Start at the repository root. Supply a directory that contains the original `Q5.zip`. Run only one build at a time in each directory. The old builders share a linker script and object files.

```powershell
uv run --python 3.15.3 preflight.py C:\firmware
uv run --python 3.15.3 preflight.py --check
```

The first command rebuilds both baselines and the F103 experiments. It runs the ARM tests, including the timer interrupt. Allow several minutes. Use `--offline` after the packages and Python are in the local cache. The second command checks the saved result and file hashes. It does not rerun the tests. A new run changes the status to `running`. A failure leaves the step name and its log in `build/community/`. Only a completed run can record `offline_pass`.

For the independent emulator, add `--ghidra C:\tools\ghidra_12.0.4_PUBLIC`. Use a JDK 21 installation. For the archived print comparison, add the matching five-arc file and its GRID10 serial log together. These private inputs are optional. The comparison expects this particular test geometry.

```powershell
uv run --python 3.15.3 preflight.py C:\firmware --ghidra C:\tools\ghidra_12.0.4_PUBLIC --gcode private\five-arcs.gcode --map private\GRID10.txt
uv run --python 3.15.3 preflight.py --check --gcode private\five-arcs.gcode --map private\GRID10.txt
```

For a different config, pass `--config <path>` to both commands. The record in `build/community/preflight.json` includes the checks that ran and the file hashes. The tool rejects a changed source, config, candidate or report. It does not distribute stock images, produce a community update filename, write an SD card or open a serial port.

## Image under test

| Item | Result |
| --- | --- |
| Stock F103 SHA-256 | `a0c1e2858707c84b01eae83b5e3d8a78096fc50ae96ce39f51268cda07c162fc` |
| F103 2.8 CFG SHA-256 | `f644340cdb52a9a5195d9d9d859ae58f097d77131fb51a7e9b456aa096b81a4c` |
| Application | 472,992 bytes. Start `0x08007000`, exclusive end `0x0807A7A0`. |
| Physical changes | 2,931 changed bytes in the original file and 910 appended bytes. 17 pages contain changes. The final page is the same one as in the stock image. |
| Example [Q5.CFG](../Q5.CFG) | `grid=9` and `rim=89`. The preview contains 81 positions. |
| Control images | F103 and F407 GRID9 and F103 GRID10 reproduce the expected image hashes. Only the F103 has a 2.8 candidate. |

This image has the same length as the previous GRID10 build. Two additional G32 setup blocks now share the bounded search routine. The space after their return branches holds the start checks and two strings. This leaves 96 bytes free on the final page. The builder checks the size against the rebuilt GRID10 reference. A matching length alone does not establish updater compatibility.

An independent build started with the 49 source and fixture files in the test record, the example config and the matching external archive. It reproduced the same image and manifest. The preview accepted all 12 layouts. It rejected an unsupported grid, a duplicate key, an unsupported rim and a byte order mark. Each rejected input left the last successful preview intact.

[audit.py](../audit.py) rebuilds the expected image bytes from the linked ELF and an independent list of allowed ranges. It checks the vector table, transfers to and from the changed code, eight indirect calls, all 105 G and M cases and the startup RAM. It rejects nine changed or truncated images. Two even words in an apparent graphics area have values in the changed address range. They are not Thumb entry pointers. The static index cannot rule out every computed reference.

## Probe and motor tests

The most important difference from the original application is the response to a missing probe signal. [probe_check.py](../probe_check.py) runs the original and modified commands with the same simulated input.

| Starting condition | Original application | Community candidate |
| --- | --- | --- |
| Start at Z 23 mm, probe height 18 mm, no signal | The original request is twice the 210 mm travel. The timer sends 33,599 or 33,600 downward pulses. | The target is Z 15.95 mm. The timer sends 564 downward pulses, then the firmware reports a failure. No new map is saved. |
| Same start, input changes after 399 pulses | Both modes stop after 400 pulses. The integer result is one step below the floating-point result. | Both modes stop after 400 pulses. Both give the same reading. The integer result changes by one step, 0.0125 mm. |
| Invalid start, disabled probe, incompatible axes or invalid height | The stock sequence depends on the command. | The new search routine leaves the failed-probe indication and does not request the downward move. |

The new floor is the configured probe height in whole steps minus 164 steps. This allows the 160-step correction range and four more steps for rounding and sampling. The maximum accepted **search stroke** is 600 steps, or 7.5 mm. The routine rejects an invalid stroke. It does not limit homing, the initial approach, a manual move or a return stroke. **An incorrect Z reference or a probe with less travel can still cause contact damage.** This software limit does not establish a safe physical stop.

[stepper.py](../stepper.py) runs the original timer and switch code. The test pauses the main command at each queue publication and at the wait for a vertical move. A second emulated CPU uses the same static RAM and a separate stack. The test delivers timer updates one at a time. It checks both the requested direction and the signed pulse count for each tower in each published group. It supplies the probe pin level. The firmware must count the remaining steps and stop the motion itself.

| Check | Result |
| --- | --- |
| 12 layouts in each of two arithmetic modes | 24 surveys, 1,420 probe contacts, 135,920 planned segments |
| Stock timer | 6,281,277 interrupt entries, 9,852 queue groups and 11,543,988 tower pulses |
| Switch filtering | A one-sample pulse does not stop the search. With a sustained input, one additional step occurs before the second sample confirms contact. |
| Switch faults | An already active input, a missing input and a stuck input all stop the survey without a new map. |
| Downward search coverage | 52 limit cases and 48 command cases. All nine downward call sites ran, including G30, three G32 patterns and G33. |
| Tilt | Four rotated plane tests. The largest distance from the center was 95.1 mm for a nominal 95 mm ring. |
| Stack observations | The main G33 test wrote 1,240 bytes. The separately invoked timer handler wrote up to 100 bytes. These values exclude interrupt entry, nesting and actual device drivers. |

The switch timing tests use a fixed signal change independent of the requested target. The full survey tests use a synthetic surface. They set the input transition to produce known heights. The two tests answer different questions. Neither establishes the mechanical accuracy of the printer.

### F103 code locations

These are physical offsets in the application. The interrupt identification follows [ST's device header](https://github.com/STMicroelectronics/cmsis-device-f1/blob/master/Include/stm32f103xe.h). The address and page assumptions are in [the memory notes](MEMORY.md).

| Offset | Observed operation |
| --- | --- |
| `0x2a392` | IRQ 28, TIM2. Check pending and enabled bits, clear the interrupt and call the step service. |
| `0xf050` | Select the delta queue when `0x2000a622` is 1. Set the next timer interval. |
| `0x209b0` | Consume a delta queue entry. The queue holds eight 408-byte records. |
| `0x20ea0`, `0x20fb0`, `0x21066` | Set the three tower step outputs. The test checks the corresponding clears. |
| `0x14c3c` | Combine this switch sample with the previous one. Bit 7 of `0x20002100` is the filtered probe state. |
| `0x38e18` | Check endstops. On probe contact, store remaining steps at `0x20002080` and end the segment. |
| `0x31b94`, `0x34120` | Plane and single probe routines. The patch changes the downward request at eight plane sites and one shared site that includes G29, G30 and G33. |

## Fault handling and heater outputs

[stop_check.py](../stop_check.py) runs 28 cases. It compares G29, G30, G32, G33 and the M999 S1 fault test on both images with integer and single-precision tower calculations. The other cases check G33 with an already active switch, a stuck switch, a disabled probe and a successful survey. The test starts with nonzero heater targets. All movements, sensor samples and output registers are simulated.

| Observation | Original application | Community candidate |
| --- | --- | --- |
| Failed G33 after a previous G1 to X12 Y15 Z23 | The error handler adds 10 mm to the previous command Z and requests X12 Y15 Z33. The nozzle is at a different XY position when the probe fails. | No recovery move. The position in the planner remains unchanged during the error response. |
| Heater targets after a fatal fault | The serial message says that the heaters are disabled. The targets remain at 210 °C and 60 °C. | Both targets become zero. The same full stop requests motor disable. |
| Heater output with simulated readings of 26.40 °C and 36.33 °C | Both channels still request full power after the control update. | Both duty bytes become zero. The next 512 timer entries write both output clears and no output sets. |
| G30, G32 and G33 failure | The error code is set and then immediately cleared. | The error remains set. The two tested input paths reject movement and heating requests. They accept M999. Clearing the error does not restore the targets. |
| Successful standalone G33 or rejected setup | No comparison for these controls. | The original targets stay in place. A disabled probe prevents the first G33 move. The factory menu includes other commands, including M104 S0. |

An earlier experiment with the search limit alone left the original recovery code intact. With a zeroed previous command position, a failure at Z 15.95 produced a request for Z 10 at the center. This was a synthetic starting state. The repeated test with an actual G1 in the emulator demonstrates why the two positions matter. Neither result describes a physical incident.

The original error handler checks the current Z at `0x20001ff8`. The relative move at `0x1c8a8` adds its arguments to the last command position at `0x20001ffc`. The patch at `0x29b58` goes to the existing wait at `0x29b80`. It keeps the original check for an active SD job. The patch at `0x29b84` passes zero to `0x159a8`. This selects the full stop path and calls the temperature setters at `0x2fbf4` and `0x2ff18`. The stock M999 S test command also enters this path.

The heater targets, duty bytes and output writes change at different times. The test supplies two constant ADC sample values. The unmodified TIM4 handler at `0x2a3d6` calls `0xf0cc`. It combines 64 samples, requests service every 390 updates and drives software PWM. The test runs the section of the periodic service at `0x1081a` that calls `0x2ed10`. It checks the type 1 sensor conversion and both duty bytes at `0x2000ce08`. It records the GPIOC bit 3 and GPIOA bit 0 set and reset register writes after each interrupt. The addresses and IRQ number follow [ST's device header](https://github.com/STMicroelectronics/cmsis-device-f1/blob/master/Include/stm32f103xe.h).

The test enters both command queue checks at `0x2838c` and `0x28d7a` with parsed requests. It stops before the enqueue or rejection code. The flag at `0x200024b8` cannot recall a command that the printer has already accepted. Direct internal dispatch, an active SD print and every menu action after a fault are outside this check. Clearing a fault cannot establish a valid physical position. The test does not measure real time to shutdown, electrical isolation, motor holding force or the effects of a stalled controller.

### Failure at the last position

An additional local test used the archived GRID10 map in the simulated EEPROM. It repeated all 12 layouts in both arithmetic modes. The switch input changed after 399 pulses at every point except the last. At the final position, the test withheld the signal. Each case must meet all these conditions.

- Visit the entire sequence in order. Send 400 downward pulses at each successful point and 564 at the last point.
- Report the failure, set both targets to zero and clear both heater outputs after service. Do not request a recovery move.
- Leave the entire EEPROM unchanged. After the simulated reset command, list the same 100 GRID10 readings.

All 24 cases passed. The separate test counted 1,420 searches and 1,134,572 TIM2 entries for the vertical strokes. It models the XY queue consumer. These counts are separate from the complete survey and motor tests above. This local check requires the archived log and is outside the standard suite.

## Storage, UI and recovered source

- [Touchscreen](../touch.py) runs the stock button and dialog callbacks, the SPI macro read and the G333 command generator. A bad config at confirmation starts no macro. Probe errors and a later config or card read failure cancel the remaining menu text. The test checks that no later settings write follows. Commands already completed can have changed settings. The test simulates the graphics, peripheral responses and queue service.
- [SD tests](SD.md) cover FAT16 and FAT32, drive registration, a fragmented directory, occupied file slots and read errors. Ghidra and Unicorn independently check 12 file cases and 107 arithmetic or guard cases. The normal boot path to the card registration still needs verification on the installed board.
- [EEPROM tests](../eeprom.py) use the original byte routines. They check four starting records, 396 interrupted states, four completed saves and 400 single-byte losses. An interrupted write can require a new survey. The test does not guarantee recovery of the previous calibration after power loss.
- [Settings review](../nv_layout.py) identifies 674 read and write sites. It recovers 630 constant offsets and exercises the other 44 in the tested scenarios. Settings reset, migration, stock leveling and manual settings writes are included. Keep a separate backup of settings and the saved map.
- [Recovered C](../recovered/q5.c) runs independently of the patch. It matches the original ARM results for 127 endstop cases, 40 planes, 126 stock probe calls, 24 extrapolated corners, 2,400 Z corrections and 2,200 tower calculations. The rest of the application still depends on the original image. The [Ghidra index](PATCHING.md) provides local pseudocode for further work.

## Archived first layer

[path_check.py](../path_check.py) reads a saved 100-point GRID10 map and the five-arc G-code. For that same map, GRID10 and CFG match on 9,888 movement segments in each arithmetic mode. The comparison includes 126 selected commands. It omits 15 lines such as heater, fan, display and unsupported settings commands. This is a motion replay.

| Grid | Distance to the observed corner | Mean along the five arcs | Largest sampled distance |
| --- | ---: | ---: | ---: |
| 10, uniform | 11.174 mm | 8.044 mm | 11.863 mm |
| 9, rim 89 | 0.714 mm | 6.329 mm | 12.082 mm |
| 10, rim 89 | 11.174 mm | 5.734 mm | 11.152 mm |

The 9×9 example puts a point close to X −89.585, Y −0.410. The largest sampled distance on another part of the arcs increases. No new bed measurements exist for either alternative. Distance to a probe cannot predict nozzle clearance or adhesion.

[cadence.py](../cadence.py) changes the refresh interval only in the emulator. With the original interval of 15, 1,915 of 9,611 first-layer segments differ from a fresh lookup. The largest difference is 0.025 mm. At the observed corner the applied value is −3 steps and the fresh value is −4. An interval of five reduces the largest difference to 0.0125 mm. An interval of one removes the difference and increases dense lookups from 657 to 9,660. The firmware keeps the original interval until timing is measured.

## Open hardware checks

The results above cover offline tests. The following items remain open.

| Stage | Evidence still needed |
| --- | --- |
| Before a hardware trial | Match the controller and exact installed updater to the test board. Verify the recovery path. Preserve the original image, working GRID10 firmware, settings, Z offset and calibration independently. |
| Before motion | Check startup, the idle outputs, real SD detection and the read-only `M115 S1` response. Confirm the removable switch polarity, the trigger height and the available probe travel. Do not reproduce an absent switch by driving the nozzle into the bed. |
| Controlled hardware checks | Check homing, radius and clip clearance, timer timing, stack use during I/O and interrupts, driver enable signals, and physical heater shutdown. Memory values and simulated pin writes alone cannot verify electrical behavior. |
| After calibration | Verify the list, active correction, stored readings after restart and Z offset. Repeat the same first-layer geometry and thermal conditions for comparison. |

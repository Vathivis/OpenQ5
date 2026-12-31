# DEV-15 cold center probe

The first physical measurement for leveling is one contact at the center of the bed. The [full bed survey](F103-bed-grid.md) is a separate test. The [manual probe test](F103-probe-input.md#q5-hardware-result) established which input changes. The [two-pass home](F103-two-pass.md#two-pass-homing-on-the-q5) established the tower reference. Neither test measured a bed contact.

**DEV-15 is a development build for one test printer.** It does not write an offset or a map. It cannot print. The existing `SIM` survey still uses virtual contacts.

## What the test measures

The controller homes twice, applies the saved tower trims and moves down to 10 mm below its reference. It checks the number of pulses sent to each tower against the planned end position. The motors stay enabled. From this point, all three towers take the same number of steps down and back up. No horizontal move is requested.

| Quantity | Steps at 80 per mm | Millimetres |
| --- | ---: | ---: |
| Height used by the planner | 17,482 | 218.5250 |
| Start of the center stroke | 16,682 | 208.5250 |
| Highest accepted contact | 1,640 | 20.5000 |
| Saved nominal contact | 1,480 | 18.5000 |
| Lowest permitted search position | 1,440 | 18.0000 |
| Longest descent from the start | 15,242 | 190.5250 |

The saved Z length is 218.529 mm. The planner uses whole steps. A contact after 15,202 steps gives a calculated Z of (16,682 − 15,202) / 80 = 18.5000 mm. This is the commanded position at switch closure. It includes errors in the home reference, geometry, probe mount and actual movement. The printer has no feedback on missed steps. One contact cannot establish the nozzle gap or probe repeatability.

## Conditions for a run

- Use the original detachable Q5 probe. Fit it with printer power off and USB disconnected. Check that the switch is free and the lead cannot catch the arms. Keep the bed clear and leave the switch released at startup.
- Check the confirmed application, cold readings, card, output locks and watchdog. After the watchdog restart, press the probe switch by hand once and release it. The controller checks for matching contact and release counts. This check cannot detect disconnection after the test. Starting with the probe held leaves an extra release in the history. Restart with the switch open in that case.
- The [PC client](../reconstruction/bench_client.py) checks the two EEPROM status lines and compares the 14 saved settings rows with the test printer profile. The controller checks wiring, geometry, Z length, offsets, switch states and driver levels. It checks the inputs again after the local hold and release.
- The operator must remain at the printer. Keep hands clear and the power switch in reach. Cut power if the probe presses into the bed without stopping or the motion is wrong. The panel and the USB heartbeat provide separate ways to stop the test. Never use a past confirmation to start another attempt.

## Contact and return

The [contact code](../firmware/f103/center.c) stops issuing downward steps at the first observed closure. The [pulse routine](../firmware/f103/reference.c) samples again before it writes the step pins. A signal that changes after the last sample can coincide with a step already in progress. A brief closure holds the carriage still. Three consecutive closed samples must occur within eight scheduled observations.

The return uses the same pulse count as the descent. A closed input at 160 upward steps, a new contact after three open samples or any active upper switch on the center stroke stops the test. The PC checks the phase order, pulse totals, contact range, ADC and timing report, watchdog restart, open inputs and output locks. A stop can release the motors near the bed. The controller makes no automatic recovery move. The position is unknown after reset.

## Offline checks

Run these commands from the repository root with the pinned packages cached. They use local source and test data. They do not connect to a printer.

```powershell
uv run --offline --python 3.15t reconstruction/native_suite.py --dev15
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 15
```

The [board test](../reconstruction/center_board_test.py) runs the linked program in an emulator. It counts every step in the nominal cycle. Four fault tests set the simulated descent counter near contact to skip the long open part of the stroke. Their reports show the number skipped. The [state tests](../reconstruction/native_center_test.py) check the boundaries separately. The [PC tests](../reconstruction/center_client_test.py) use a simulated serial link and clock.

The [USB package test](../reconstruction/controller_package.py) starts from DEV-14 in slot A at sequence 15 with DEV-12 in B at sequence 14. It verifies both slot orders, trial restrictions, failure recovery and a lost confirmation. A repeat DEV-15 installation is refused before monitor entry. Firmware files stay local.

## Results in the emulator

For the nominal contact, the controller sent 15,202 groups down and 15,202 up. The full command had 31,606 pulse groups, 31,625 sampling windows and 987 watchdog refreshes. The simulated duration was 183.541 seconds. The LCD, probes, motor outputs and clock in this test are models. No height was measured on the printer.

Nine preflight checks and nine faults during motion passed. The faults include a probe that closes just before a pulse, an open input at the lower limit, switch bounce, a stuck probe, recontact, a tower closure, a sensor failure and a serial stop. The original home command still stops after its 640-step final move.

The physical installer checks for the exact confirmed DEV-14 A15 start. The general USB client also supports the opposite slot order. The installer rejected DEV-14 in B15, A14 and A16 before requesting the monitor. The simulated installation from A15 selected DEV-15 in B16. The PC accepted the saved settings, cold readings and locked outputs after restart.

## DEV-15 on the Q5

On 31 December 2026, the Q5 reported confirmed DEV-14 in slot A at sequence 15. All switches were open. The PC checked the 14 saved settings rows, the SD card and the output locks. It transferred 63,268 bytes to RAM and then to slot B. The trial passed. The board started confirmed DEV-15 in B at sequence 16 with CRC `7186B944`. DEV-14 remained in slot A.

The locked sensor check completed 160 windows. The longest took 2,862 microseconds. In 19 windows, the first pair alone would have failed the temperature or difference check. All individual conversions stayed within their raw limits. All 16-pair averages passed. The largest difference between the two averaged temperatures was 2.1 °C. The independent watchdog restarted the same image. All four inputs were open. The final status showed 21.2 °C at the nozzle, 20.8 °C at the bed and zero serial errors or dropped bytes. Both heater targets and power readings were zero. The card profile was the default 10 × 10 with rim 0.

The update and these checks did not move the carriages or heat the printer. The two manual probe contacts recorded in DEV-14 were cleared on restart. A new manual contact is required after each restart.

## Physical center results

The first panel request timed out before motion. The controller locked the outputs. After a restart, the sensor and watchdog checks passed again. Two separate cold runs on 31 December 2026 each started with a fresh press and release of the removable probe, local confirmation and a two-pass home. DEV-15 makes **one** bed contact per run.

| Run | Groups down and back up, each way | Contact Z | Difference from 18.5000 mm | All groups | Sensor windows | Longest window |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 15,135 | 19.3375 mm | +0.8375 mm | 32,518 | 32,537 | 2,873 µs |
| 2 | 15,136 | 19.3250 mm | +0.8250 mm | 32,621 | 32,640 | 2,875 µs |

The first result comes from controller reports. The operator saw the second contact and the start of the return. For both runs the controller reported equal descent and return counts, a successful sensor check, locked outputs and a watchdog restart into the same slot. The PC then read all switches open, zero serial errors or dropped bytes and an unknown position. Heating stayed off.

The readings differ by 0.0125 mm, one commanded step. Two runs at the same point do not establish accuracy across the bed. The saved height is a configuration value. The difference from that value is **not** a measured nozzle gap. No correction was applied.

The [DEV-17 center test](F103-bed-grid.md#two-stage-center-result) used a fast contact, a 2 mm backoff and a slow contact within one run. Only the slow contact supplied the height.

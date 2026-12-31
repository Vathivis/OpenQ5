# DEV-14 leveling probe input

The [PC check](../reconstruction/probe_client.py) reads the probe and the three tower inputs while the output locks are active. It needs one press and release of the detachable probe. It does not move the nozzle toward the bed.

**[The Q5 recorded two manual presses and releases](#q5-hardware-result).** An open input with the probe disconnected looks the same as a released switch. A high level alone does not establish that the probe works.

On the test Q5, a separate DEV-14 status check returned `PROBE HIGH:0` and `PROBE XYZ 0.000 0.000 18.500`. The probe was open with zero contacts and releases. The 18.500 mm value comes from the saved profile. The check did not measure the switch position.

## What to check

This is a separate check from [two-pass homing](F103-two-pass.md). Homing requires the probe to be off the print head. Use the probe check only when the printer is idle and cold, the probe is connected for a manual switch test, and all four switches are released. Do not connect or disconnect wiring with power on.

The [FLSUN Q5 configuration](https://github.com/Flsun3d/Flsun_Speeder_Pad/blob/bb4bb2dcf55ee68572bbdf0c14a005d1be01e9a8/firmware/Q5-klipper/printer.cfg#L55-L61) specifies active-low PA11. The [board input code](../diagnostic/f103/monitor.c) reads the pins directly. The [switch counters](../firmware/f103/commands.c) record changes after two matching background samples. The nominal sample interval is 40 ms.

| Observation | Raw PA11 | New contacts | New releases |
| --- | --- | ---: | ---: |
| Start | High | 0 | 0 |
| Press | Low | 1 | 0 |
| Release | High | 1 | 1 |

Use the correct serial port for the test Q5. The client checks the USB adapter, the selected application and the output locks. It reads both temperatures and requires zero targets and power readings. It uses no bench action, card command or settings command.

```powershell
uv run --offline --python 3.15t reconstruction/probe_client.py --port COM7
```

Wait for the prompt. Press the switch once, hold it until the release message and then release it. The PC allows 60 seconds for the observation. It compares the counters for all four inputs with the initial readings, checks the application and temperatures again, then ends with the switch history followed by the raw pins. An extra counted contact, a recorded change on a tower or an active input at the final check prevents success.

## What the result means

A pass records one new filtered contact and release with PA11 sampled low and high. The tower counts stayed the same during the observations. These samples cannot exclude short pulses or establish the probe height, mounting, repeatability or behavior during travel. The result does not enable automatic probing.

The [offline tests](../reconstruction/probe_client_test.py) run both DEV-14 ARM slots with a prior contact and a brief signal change. They also introduce a second press or a tower change during the closing checks and a low PA11 before the counter has changed. Only the quiet finish passes. The simulated board checks for no motor enables, step pulses, heating, watchdog starts, flash operations, card access or settings reads.

```powershell
uv run --offline --python 3.15t reconstruction/probe_client_test.py
```

The [DEV-15 center check](F103-center.md) requires a fresh contact and release after a watchdog restart. Leave the switch released at startup. The read-only probe client also accepts `--release dev-15`.

## Q5 hardware result

On 31 December 2026 the owner connected the removable switch with the Q5 powered off. After startup, DEV-14 in slot A reported all four inputs open. The first 60-second observation ended before the first press. A later query found one contact and one release. This was a change in the filtered counters. The timed client did not see the low pin directly.

For the second press the owner held the switch while the PC read it. The PC checked the same image, output locks, temperatures, switch history and raw inputs in separate USB sessions.

| Observation | PA11 | Probe contacts | Probe releases | Tower contacts / releases |
| --- | --- | ---: | ---: | ---: |
| Initial check | High, open | 0 | 0 | 0 / 0 |
| After first press and release | High, open | 1 | 1 | 0 / 0 |
| Second press held | Low, active | 2 | 1 | 0 / 0 |
| Second release | High, open | 2 | 2 | 0 / 0 |

The final read showed a 21.4 °C nozzle and a 21.1 °C bed. The heater and motion locks stayed active. Both targets and power readings were zero. There were no reported serial errors or dropped bytes. A final history check followed by a raw input read confirmed two complete cycles and all switches open. These checks used no motion, heat or settings command.

This establishes the electrical response to a hand press on the test printer. It does not measure the saved 18.500 mm height or establish how the switch behaves against the bed.

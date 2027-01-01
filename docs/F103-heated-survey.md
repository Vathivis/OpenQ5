# DEV-25 heated bed survey

DEV-25 adds two supervised tests for the stock F103 Q5. Both start cold. Only the bed can heat. The nozzle heater, spare heater and extruder stay off. Neither test starts a print, changes calibration or writes to the SD card or EEPROM. The [cold surveys](F103-bed-grid.md) keep their separate commands and temperature checks.

The setpoint is **65 °C at the bed thermistor**. The glass surface and the removable probe can have different temperatures. The probe height includes the geometry of the machine. A change in that height can have several causes, including expansion of the frame, bed and probe mount.

## Two separate panel requests

Both requests require a confirmed image, a locked watchdog test, an idle printer, released switches, a working panel and a live PC connection. The operator must hold the yellow button until it turns green and release it within one minute. **Cancel** ends a pending request. A touch anywhere after approval stops the test. Stay with the Q5 for the full test. Keep clear of the arms and the hot bed. Switch off if the heater does not stop or motion is wrong.

| PC action | Panel | Fixed sequence |
| --- | --- | --- |
| `checkbed` | BED CHECK / NO MOTION | Check the bed response without enabling a motor. Request 30 °C for up to 10 seconds from the start of the test. Keep power off for the rest of the 20-second observation. |
| `hotrings` | BED 65 C / 208 POINTS | Check for a probe press and release since restart. Heat with the motors off. Hold the temperature in range for three minutes. Home twice, measure the [same 208 positions](F103-bed-grid.md#dev-22-three-ring-survey), return, switch off and restart. |

Check the physical response and sensor channel before the full survey. The firmware does not store a test certificate. Each request ends with the outputs off. There is no automatic retry. Motion can start up to 15 minutes after approval of the heated survey. The probe must stay attached and the cable must reach the 95 mm ring.

## Regulation and stops

- The bed control loop uses the [two-channel temperature controller](F103-native-temperature.md). Only the supervised bench can switch PA0. The PC cannot set a target, duty, pin number or timing interval.
- Each fresh DMA window supplies 16 new nozzle and bed readings. The controller checks the windows for sensor limits and uses the mean over about 100 ms for regulation. It requires three accepted pairs before it requests heat. The next accepted pair can switch on the bed.
- The controller checks the bed response after 20 seconds. The bed must rise by at least 2 °C. The nozzle must not rise by 3 °C during that interval. During warmup the bed must continue to gain 2 °C within each 60-second rise check. The general controller also monitors passive nozzle heating.
- The on/off controller uses a 0.3 °C hysteresis on each side of the target. The soak starts after stable readings within 1 °C. An excursion outside 63–67 °C restarts the soak. During motion, the same excursion stops the test. Continuous demand for 30 seconds after stabilization also stops it. A 16-pair bed reading at 70 °C or above stops the heated survey.
- A missed temperature update over 125 ms, a serial error, a missing heartbeat for 500 ms, a panel stop, an ADC fault, an output mismatch or a failed motion check ends the test. The firmware clears PA0 before common shutdown. The PC checks the watchdog restart and zero power reports before it releases the heights. GPIO checks cannot establish the voltage at a heater connector.
- At 72 MHz the 24-bit timer wraps after 1.864 seconds. DEV-25 uses 3200 watchdog counts at LSI/16. For the [specified 30–60 kHz LSI range](https://www.st.com/resource/en/datasheet/stm32f103ze.pdf#page=63) the interval is about 0.853–1.707 seconds. The previous 3600 counts could exceed one timer wrap. The independent watchdog does not depend on USB traffic.

## Compare two PC exports

Use the same probe, mounting position, geometry, switches and survey pattern for both runs. The comparison checks the CSV schema, XY coordinates, visit order, contact steps and derived fields for every point. It refuses to overwrite an existing output.

```powershell
uv run --offline --python 3.15t python -B reconstruction/compare_surveys.py cold.csv hot.csv --output changes.csv --xy -89.585 -0.410
```

- `raw_delta_mm` is the hot contact height minus the cold contact height.
- `shape_delta_mm` subtracts the change in the mean of the four innermost points. Their zero-based grid indices are 44, 45, 54 and 55.
- Positive values mean higher contact. One commanded step is 0.0125 mm. A relative value can contain a fraction of a step because it uses a four-point mean.
- The nearest point is an actual sample. The distance in the summary indicates how far it is from the requested XY position. A single pair of runs does not measure repeatability.

## Offline evidence

```powershell
uv run --offline --python 3.15t reconstruction/probe_check.py --dev25
uv run --offline --python 3.15t python -B reconstruction/compare_surveys_test.py
uv run --offline --python 3.15t reconstruction/controller_package.py --revision 25
```

The [ARM regulator tests](../reconstruction/bed_control_test.py) use a synthetic thermal model. A 180-second soak and an 840-second hold gave 64.6–65.4 °C in that model. The [linked board tests](../reconstruction/bed_board_test.py) exercise the stationary response and active faults. A separate case supplies the end of a simulated soak, executes eight movement groups with the bed output active and raises an ADC fault. The model checks both heater and motor shutdown before the report.

The [route tests](../reconstruction/rings_route_test.py) supply the complete parked grid for the [linked report tests](../reconstruction/rings_board_test.py). The board report uses simulated thermal statistics in that test. The [PC tests](../reconstruction/bed_client_test.py) reject missing telemetry, wrong travel, invalid control intervals and incomplete results. None of these tests measures the actual heater power or glass temperature.

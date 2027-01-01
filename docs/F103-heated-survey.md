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

## DEV-25 on the Q5

On 1 January 2027 the USB updater checked the 76,692-byte image in RAM and wrote it to slot A. The Q5 confirmed sequence 25 with CRC `B6705A03`. Slot B retained DEV-24. The 72 MHz check completed 160 sensor windows with a maximum of 246 µs. The watchdog restarted the controller with zero heater targets and power readings. The idle bed reading was 15.0 °C. The operator reported 17.2 °C ambient. This difference is not a calibration correction.

### Stationary bed check

The Q5 accepted one `BENCH CHECKBED` request. The bed controller measured 15.6 °C at the start. It requested power for 9.618 seconds. The bed reading peaked at 20.7 °C during the 20.038-second check and ended at 20.4 °C. The nozzle readings in the one-second reports stayed between 16.7 and 17.4 °C. The controller reported zero motion groups and locked the outputs. Eight readings after the watchdog restart ranged from 20.0 to 21.1 °C at the bed. The target and power reports were zero.

### Heated survey

The PC sent one `BENCH HOTRINGS` request. The bed started at 20.3 °C. Warmup and the hold took 384.699 seconds. Homing, probing and the return took 768.406 seconds. The full request took 1,170.21 seconds including panel approval and restart. During motion the control loop recorded **7,371 bed readings from 64.5 to 65.8 °C, with a mean of 65.11 °C**. The longest interval was 111 ms. The five-second nozzle readings stayed between 17.0 and 22.0 °C over the full test.

The controller reported 102,021 probe steps in each direction, 191,217 horizontal pulse groups and 14,802 steps each way between the parked and survey heights. With homing, the total was 427,467 groups. No timing warnings occurred. The PC sent 20,948 heartbeats with a maximum gap of 88.21 ms. The controller locked the outputs, restarted in A and reported the switches open. The serial port reported no errors or dropped bytes. After the restart the bed read 64.4 °C. Eight follow-up checks over 56.2 seconds showed zero heater targets and power. The bed cooled from 62.7 to 58.9 °C during these checks.

### Cold and heated measurements

The PC checked the 22 height rows from each USB report against the two CSV files and paired all 208 positions in the same visit order. The [cold run](F103-bed-grid.md#first-complete-208-point-survey) started at 13.5 °C on the bed sensor. The cold firmware did not collect a temperature average during motion. Both runs used endstop trims of 26, 18 and 0 steps. Visit numbers here start at 1. The CSV `order` field starts at 0.

| Measurement | Cold (mm) | Heated (mm) | Change (mm) |
| --- | ---: | ---: | ---: |
| Mean of the four innermost points | 19.334375 | 19.600000 | +0.265625 |
| Highest minus lowest contact | 0.8375 | 0.7875 | −0.0500 |
| Visit 143 relative to center, X −89, Y 0 | −0.234375 | −0.275000 | −0.040625 |
| Visit 191 relative to center, X +27.2375, Y −91 | −0.784375 | −0.750000 | +0.034375 |

Every contact was higher in the heated run. The raw changes ranged from +0.1875 to +0.3000 mm. At visit 143 the contact rose by 0.2250 mm. The center rose by 0.265625 mm, so the left edge was 0.040625 mm lower **relative to the center**. Visits 142 and 144 also fell relative to the center, by 0.053125 and 0.040625 mm. The largest relative drop was 0.078125 mm near the rear at visits 170 and 208. All 20 positions with a relative change of at least 0.05 mm in magnitude were on the outer rings.

Visit 191 was the lowest contact in both runs. The measured range decreased by four probe steps. This pair of runs cannot separate bed expansion, probe and frame effects, or homing variation. The test did not change the stored map or the probe offset.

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

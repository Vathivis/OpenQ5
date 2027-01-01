# Native temperature controller

The portable controller runs in offline ARM tests and the file preview from DEV-04 onward. It is absent from DEV-03. [DEV-25](F103-heated-survey.md) uses a separate bench instance for two supervised bed tests. The model has no direct GPIO access. [DEV-26](F103-hotend.md) adds separate nozzle and fan tests. [DEV-27](F103-feed.md) adds a stationary extruder test. In each case the bench checks the output requests before it drives the pins. The [early cold pulses](F103-bench.md#cold-heater-response) did not establish the bed response, hot sensor accuracy, heater power, cooling rate or thermal cutoff.

## Configuration

The [reader](../firmware/f103/heat_profile.c) checks the version 16 checksum before it reads the tool and bed control modes, PID gains and power limits. The modes start at offsets 216 and 106 respectively. These offsets follow the [reconstructed settings loader](../src/f103/config.c). The decoder converts binary32 values to thousandths. Both limits stay at zero if either channel fails validation. On 30 December 2026 the [DEV-04 application](F103-controller.md#q5-hardware-result) read these records on the Q5. Both limits were 255. The nozzle used mode 1 and gains 24.000, 0.880 and 80.000. The bed used mode 0 and stored gains 196.000, 33.020 and 290.000. Mode 0 does not apply the PID gains. This was a read-only check.

The controller implements on/off and PID modes. It rejects the other modes. The [reconstructed controller](../src/f103/thermal_control.c) uses a 100 ms integral and a derivative over three sample periods. The native implementation uses fixed point, independent channel timers and a shared shutdown. It limits integral growth and resets the stored error on a new target. For a test example, the nozzle uses coefficients 14.529, 0.557 and 94.802 from the [FLSUN Q5 Klipper profile](https://github.com/Flsun3d/Flsun_Speeder_Pad/blob/bb4bb2dcf55ee68572bbdf0c14a005d1be01e9a8/firmware/Q5-klipper/printer.cfg#L74-L96). The bed test uses the [reconstructed on/off default](../src/f103/thermal_channels.c). The coefficients are inputs to a simulation.

## Shutdown rules under test

The [controller](../firmware/f103/temperature.c) returns a pair of requested duty values. They have no electrical effect. A fault sets both requests and both targets to zero. A new initialization and fresh samples are necessary before either request can rise again. Only the first fault and channel are retained.

- The nominal interval is 100 ms. Reject an interval outside 75–125 ms, a failed acquisition, a stop or a stale pair. Require three initial samples before accepting a positive target.
- For this model, accept measured values from 5 °C up to but excluding 250 °C for the tool and 110 °C for the bed. The target range is 30–240 °C for the tool and 30–100 °C for the bed. Zero always means off.
- During warmup require a rise of 2 °C within 20 seconds for the nozzle or 60 seconds for the bed, or arrival within 1 °C of the target. An increased target during warmup preserves the current deadline. Compare the gain checks in [Klipper](https://github.com/Klipper3d/klipper/blob/master/klippy/extras/verify_heater.py#L19-L28). The fault handling here is independent.
- Stop at an overshoot of 10 °C during active control or after five seconds more than 5 °C from a previously reached target. In the off or cooling state a rise of 10 °C from the lowest reading also stops the controller. A long ambient rise can trip this conservative test.
- Require three readings within 1 °C before reporting ready. From DEV-27, extrusion requires at least 175 °C at both the target and the sensor and a fresh ready state. Earlier file previews use 170 °C. No command in DEV-03 can request an extrusion.

## DEV-14 target changes

The preview clears the requested power, the ready flag and the stored PID error when a target changes. It uses the next sensor pair to decide if the previous fault timer can end. Commands between samples cannot restart a warmup or drift timer by themselves. A lower target can start passive cooling. A new warmup has its normal time limit. The minimum reading persists across off and passive cooling. The last passive sample must pass the rise check before the model can request power again.

For example, the model holds 60 °C, then reads 65.1 °C for 49 samples. The target changes to 64.1 °C and the next two readings are 69.2 °C. Both readings are still more than 5 °C above their target. DEV-13 stopped after 9.9 seconds of continuous error. DEV-14 stops after 5.0 seconds on either channel. A reading of 69.1 °C is exactly 5 °C high and clears the drift timer. A rise to 10 °C above an active target still stops the model immediately.

The [retarget tests](../reconstruction/native_retarget_test.py) check 77 starts and 7,263 simulated sensor pairs. They include timestamp wrap, changes between samples, cooling, renewed warmup, high and low drift, and a new target during a passive rise. Two abrupt temperature jumps now trip the passive rise test before the first active request. The active fault tests also run after a normal sample with power requested.

The [file preview](F103-job-preview.md#check-a-lower-nozzle-target) uses the same checks. A loss of the ready condition during a simulated extrusion must stop the move before the next extruder pulse. These changes apply to the model only. The physical heater controls remain separate.

## Verification

Run the [ARM test](../reconstruction/native_temperature_test.py) with the project interpreter.

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/native_temperature_test.py
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/native_retarget_test.py
```

The test accepted one settings record and rejected 31 invalid records. It checked 43 initializations and 3,615 paired samples, including counter wrap, output limits, sensor failures, missed samples, stalled heating, drift, overheating and an external stop. The test also checks the three-sample derivative, integral and on/off hysteresis against known duty values.

A synthetic two-channel model integrated the requested power, heat loss and sensor delay for 240 seconds followed by 20 seconds of cooling. The nozzle reached the ready condition after 95.2 simulated seconds and the bed after 70.0. Their respective peak readings were 201.16 °C and 61.04 °C for 200 °C and 60 °C targets. These figures describe the test model only. The real Q5 has run this calculation with synthetic feedback only. An electrical shutdown, measured timing, independent watchdog supervision and validation against real sensors remain separate requirements.

## Saved settings in the ARM model

The [saved settings test](../reconstruction/native_saved_heat_test.py) creates a synthetic version 16 record with the gains that DEV-04 reported from this Q5. It passes those values through the C decoder. Each run uses the nozzle and the bed together for six simulated minutes. The test checks the power and readiness conditions at 100 ms intervals.

At a 200 °C nozzle target, the saved profile reached the extrusion condition after 88.3 simulated seconds. The nozzle model then stayed between 199.0 and 200.1 °C. With the earlier sample gains, the same model reached 201.2 °C and temporarily lost the required 1 °C band. The [queue test](../reconstruction/native_pulse_queue_test.py) checks that the controller discards a pending extrusion in that case.

The eight pairs of targets used 28,800 sensor samples per channel. From 180 to 240 °C the modeled nozzle held the condition after initial warmup. At a 170 °C target, readings of 169.9 °C blocked extrusion for seven samples. No limit was reduced. The model cannot establish the real heater response or a safe operating temperature.

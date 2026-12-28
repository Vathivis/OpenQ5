# F103 partial functions

This review covers the 20 remaining entries in [the F103 function index](F103.csv). The [service table](F103-services.csv) separates original call sites, simulated responses and execution of C replacements. All offsets are file offsets in the 2.5 F103 application. All tests are offline.

A caller can match the original instructions on both sides of a service call while the behavior of the service is unknown. A replacement can make the application usable in the emulator. Neither result qualifies the whole function as a verified stock rewrite. An intentional difference also stays visible here.

## Startup and print control

The [startup comparisons](../reconstruction/startup_services.py) enter each function at its normal entry. They keep its stack frame intact, supply an explicit result at the missing call and check the return, global RAM and device transactions. The test changes volatile registers at each reply. The stock machine never fetches the unavailable instruction stream.

| Entry | Verified behavior | Missing evidence and disposition |
| --- | --- | --- |
| `startup_constructors` at `0x72f90` | Four relative table slots at `0x730f0` through `0x730fc` select the timer objects, motion objects, an unknown constructor and serial initialization. The function saves and returns the next record pointer. All 32 return cases preserve the input, including a simulated write that serial initialization later clears. | The third slot at `0x730f8` leaves the mapped code. The table gives no evidence of what this constructor initializes. The C service acknowledges it. Its writes and device effects are unavailable. |
| `config_init` at `0x3f30a` | The defaults and EEPROM handling precede `0x3f6f8`. Execution continues at `0x3f6fc`. The 48 return cases check tool offsets, restored language choice and SPI scripts. [Three recovered fragments](RECONSTRUCTION.md#sd-settings-parser) include 31 settings checks. | The file reader entry, its framing, the other keys and the transition between fragments are missing. The [OpenQ5 reader](../src/services/settings_reader.c) uses a separate file policy. |
| `printer_setup` at `0x16488` | The call at `0x16ad4` follows tool selection. It shares a destination with M21 and action 1017. All 64 return cases reach the three timer setups with both supplied card states. | The original register or mount operation and its error states are unavailable. See the [replacement](../src/services/card_job.c). |
| `main_loop` at `0x10354` | [The serial test](../reconstruction/sd_board_capture.py) observes the pending line, slot, echo and consumption. Polling at `0x10478` shares a target with the receiver. The record and M29 calls at `0x105fa` and `0x10602` match both drain calls. | The original job policy, recording format, errors and close effects are unavailable. [Replay](../reconstruction/sd_board_capture_replay.py) tests one explicit file format. The [C writer](../reconstruction/record_service_test.py) reproduces the test file and plays it after reset. |
| `fatal_stop` at `0x29b28` | [The test](../reconstruction/storage_replies.py) checks that the message is stored before the active-file call at `0x29b38`. The continuation can request a lift, waits for motion and calls the motor-only stop. [Heater targets can remain set](RECONSTRUCTION.md#serial-stop-observation). | Only the active-file branch makes this call. Its target differs from pause and release. Original heater, file, timer and recovery effects are unknown. The [OpenQ5 service](../reconstruction/fatal_service_test.py) clears the targets before it closes the file. The original message does not establish a heater shutdown. |

## Storage and command handling

| Entry | Verified behavior | Missing evidence and disposition |
| --- | --- | --- |
| `drain_commands` at `0x10964` | [A UART burst](../reconstruction/sd_board_capture_drain.py) checks the loop while motion drains. The record and close sites are `0x10ac4` and `0x10990`. | OpenQ5 shares its writer with the main loop. Both original services are missing. A separate call frame exercises this entry. No normal caller is known. |
| `dispatch_m` at `0x12acc` | [Ten SD requests](../reconstruction/sd_command_service.py) expose the command, state and optional path. The continuation of M23 copies a path even on refusal. [Active](../reconstruction/sd_provider_paths.py) and [paused](../reconstruction/sd_provider_paused.py) checks cover retries after a refused selection. | The original selection, reporting, storage and control policy is missing. OpenQ5 handles all ten requests. [It keeps the path](../reconstruction/sd_provider_missing.py) even when a failed reopen leaves a paused job with no handle. |
| `receive_commands` at `0x27924` | [Short read tests](../reconstruction/sd_receiver_retry.py) check reopen and seek. After the call at `0x28ed2` the loop rereads the active flag. | Retry timing, stop and pause effects of the shared poll service are unavailable. [OpenQ5 handles queued actions](../reconstruction/sd_provider_retry.py) at both polls. |
| `browser_event` at `0x46b9c` | [Page navigation](../reconstruction/sd_board_reverse.py) checks forward and backward calls at `0x46c02` and `0x4711c`, including a short last page. | Both depend on the missing scanner. The high-slot layout for a short reverse page is a tested replacement. |
| `browser_page` at `0x47888` | The first scan at `0x4794c` shares the navigation target. [Tests](../reconstruction/browser_provider_test.py) check folder depth, file selection and deleted rows. | The original file filter and enumeration rules are unknown. The [C scanner](../src/services/card_browser.c) has its own policy. |

## Display

| Entry | Verified behavior | Missing evidence and disposition |
| --- | --- | --- |
| `qr_encode` at `0x59d14` | [The identifier screen](RECONSTRUCTION.md#identifier-screen-and-motion-state) changes motion state even on an idle board. The [store trace](../reconstruction/display_qr_writes_linked.py) checks intermediate counts and memory writes on the status field. | Complete placement and return for versions 5 through 13 are unverified. Keep the existing stops. Any isolated replacement storage needs a separate test. |
| `ui_action` at `0x4f5e8` | [Three poll callers](../reconstruction/display_card_requests_linked.py) pass the inherited argument. [Actions 1016 and 1017](../reconstruction/storage_replies.py) call release at `0x4fc82` and mount at `0x4fc8e`. | The targets match M22 and M21. Their effects on open files, media and errors are missing. |
| `dialog_event` at `0x25960` | [Both selections](../reconstruction/display_job_requests_linked.py) at `0x25a40` and `0x25a68` test a return value. The start call at `0x25a50` shares the M24 target. [Recovery](../reconstruction/recovery_service_test.py) checks both seeks and a restart after Stop. | File selection and activation effects are supplied or implemented by OpenQ5. The original success and failure rules are unavailable. |

## Temperature and pins

[Sensor conversion](../src/f103/thermal_sensor.c) and [GPIO](../src/f103/gpio.c) retain the existing checks. The [audit of 234 call sites](../reconstruction/thermal_partial_audit.py) includes the common GPIO helper. The [isolated models](RECONSTRUCTION.md#evidence-for-the-display-temperature-and-pin-limits) check memory requests and conditional results. They cannot establish a hardware result.

| Entry | Verified behavior | Missing evidence and disposition |
| --- | --- | --- |
| `read_temperature` at `0x30154` | Types 5, 6, 7, 50, 51 and 52 select three absent tables. [Simulated reads](../reconstruction/thermal_sensor_gaps.py) give zero if both loads complete. | No valid lookup data for those six types. Stop before the missing read. Do not invent temperatures. |
| `pin_mode` at `0x0f344` | [Clock selection](../reconstruction/thermal_pin_gaps.py) and mode setup match for valid inputs. Pin 89 still causes a clock write. | Pin 89 has no descriptor. An unknown mode uses two prior stack bytes. The C check rejects both cases. |
| `output_mode` at `0x381c0` | The second entry also requests a clock write on pin 89. [Unknown modes](../reconstruction/thermal_mode_gaps.py) reuse two stack bytes. | Pin 89 and undefined modes have the same limits. The C check suppresses the request. |
| `pin_write` at `0x0f3c2` | A value of 1 selects set. Other values select clear. The [tool checks](../reconstruction/thermal_pin_tools.py) verify both requests. | Pin 89 lacks a valid port. The C check suppresses the write. A bus response cannot be inferred. |
| `pin_read` at `0x0f3e2` | The mask is zero on pin 89. A completed read would return zero. | Pin 89 has no valid input register. The C check returns zero without reading a port. |
| `write_output` at `0x3823c` | [Command tests](../reconstruction/thermal_pin_commands.py) confirm that this entry independently selects set or clear. | The invalid write for pin 89 has no verified bus response. The C check suppresses it. |
| `read_input` at `0x3825a` | The M42 caller uses the same final load and zero mask on pin 89. | The original result for pin 89 depends on the read completing. The C check returns zero without a load. |

# OpenQ5 implementations for the 16 missing F103 services

The Q5 application contains 27 direct calls to 16 destinations outside the mapped application. The same calls exist in the [alternate Q5 and three QQ-S builds](F103-qqs-services.csv). Each call identifies a request. None of those builds supplies the original routine in its mapped application.

The table describes **OpenQ5 replacement behavior**. The C implementations run inside the linked ARM program. The tests simulate the card, serial ports, motors, sensors and other devices. They do not supply a result at the service calls. The [stock comparison table](F103-services.csv) has separate columns for tests that do supply replies. Those tests check the caller only.

## Operations

Offsets in this table identify the original branch targets. They are not addresses for the new C functions. Most operations are in [card_job.c](../src/services/card_job.c). The [adapter](../src/services/application_services.c) separates an operation failure from an unhandled request. For example, a failed M30 sends an error and returns to the command loop.

| Offset | Operation | OpenQ5 behavior and tests |
| --- | --- | --- |
| `00158` | `openq5_mount_card` | Independent startup, M21 and action 1017 read an idle card again. A selected reader keeps its live lock. [Card replacement and invalid boot sector](../reconstruction/card_media_test.py). The comparison build reuses the profile volume during setup. |
| `00178` | `openq5_release_card` | M22 and action 1016 close the reader and release the volume. A stale read handle reports a failure and releases its locks. A recording keeps its writer. [Repeated release and stale generation](../reconstruction/card_media_test.py). |
| `00198` | `openq5_start_job` | M24, the file dialog and M32 require a valid reader. A new job resets its history cursor. Resume retains it. [Open, pause, resume and completion](../reconstruction/cold_job_test.py). |
| `0022c` | `openq5_pause_job` | Post pause and run the same poll used by the receiver. A pending stop takes priority. [Paused jobs and retries](../reconstruction/sd_provider_paused.py). |
| `006d2` | `openq5_abort_print` | Clear the heater targets before the file close. Reset the simulated outputs before storage access. Keep the recovery record. [Check both reader states and four tool and bed layouts](../reconstruction/card_controls_test.py). [Fatal stop with an active job](../reconstruction/fatal_service_test.py). |
| `007bc` | `openq5_job_poll` | Poll in the main loop and during read retries. A stop during an upload discards the remaining serial lines through M29. [Stop, failed close and overlapping reader](../reconstruction/stop_upload_test.py). |
| `010a0` | `openq5_write_record` | [Record one pending line](../src/services/card_record.c) with LF. A short write keeps the last complete line and blocks further writes. [Full cards](../reconstruction/sd_provider_short_write.py). |
| `012a0` | `openq5_list_files` | List a directory on either serial port. Fit long labels on the auxiliary port with a FAT alias. [File identity, prefix filtering and read failures](../reconstruction/display_file_list.py). |
| `012ca` | `openq5_select_job` | Open the requested file for M23 or either confirmation dialog. Reject pending stops before a recovery dialog can restore its targets. [Serial and dialog cases](../reconstruction/display_select_service.py). [A failed serial open clears the old name](../reconstruction/display_failed_selection.py). Recovery keeps its retry path. |
| `01324` | `openq5_report_progress` | M27 reports current and total bytes during a job or pause. An idle reader is not a running job. [Progress and command responses](../reconstruction/card_job_test.py). |
| `01364` | `openq5_begin_record` | [Open a writer](../src/services/card_record.c) for M28. Guarded builds consume a refused upload without dispatching its contents. [Overlapping requests](../reconstruction/rejected_upload_test.py). |
| `013b4` | `openq5_end_record` | [Close the writer](../src/services/card_record.c) at M29. A failed close keeps its handle for retry. A later successful close still reports a failed upload. [Injected write errors](../reconstruction/sd_provider_record_errors.py). |
| `013de` | `openq5_remove_file` | M30 refuses directories. A failed directory write invalidates the cached deletion. [Read back both files after a later upload](../reconstruction/sd_provider_ordinary_delete.py). This cannot undo writes already accepted by the card. |
| `01418` | `openq5_start_named` | M32 selects and starts a file before starting its timer. [Path and retry checks](../reconstruction/sd_provider_paths.py). |
| `01578` | `openq5_browse` | [Scan files and folders](../src/services/card_browser.c) on the first page, Next and Previous. [Retire hidden paths after a short redraw](../reconstruction/display_scan_service.py). [Partial pages](../reconstruction/sd_provider_short_folder.py) and [storage failures](../reconstruction/sd_provider_scan_fault.py). |
| `016fc` | `openq5_read_settings` | [Read the SD profile](../src/services/settings_reader.c) and check it before committing staged writes. [Read failures, comments and capacity](../reconstruction/settings_fault_test.py). The [remaining 23 settings](F103-settings.md) have no confirmed assignment. |

## Checks across operations

The [independent print panel](F103-independent.md#run-all-16-replacements-together) starts from reset without a vendor file. Each run reaches all 16 C operations. It records the actual function entries and checks the results. The program uses the abort operation during ordinary shutdown. A separate [fatal check](../reconstruction/thermal_provider_fatal.py) exercises the error path.

The [card workflow](../reconstruction/card_workflow_test.py) sends all ten card commands from a single reset on each generated FAT12, FAT16 and FAT32 card. It records a three-line file through M28 and M29. It releases the card, mounts it, lists the file and selects it. Pause holds byte 9 of 27. Resume runs the remaining lines. M32 restarts the file at byte zero. M30 deletes it after release and remount. A second remount shows that the file is absent. A new start by name fails.

The comparison build keeps an idle reader at the end of the file. The [guarded simulator](../reconstruction/simulated_board_test.py) waits for the last move, turns off the outputs and closes the file. If it detects a stop during output release, file closure or the Home update, it must skip both success messages, the completion marker and recovery deletion. The test injects a tool or bed sensor fault through the timer, or M112 through the serial interrupt. The final stop check is before the first success message. An interrupt after that decision can still arrive during the later writes.

The [coverage check](../reconstruction/service_coverage.py) requires all 16 named operations in the ARM link. It checks every request site in the combined tests, with separate totals for the two drain sites. A request can fail. The tests for each operation check the resulting state and outputs.

## What remains open

Eleven entries in the [20-function review](F103-partials.md) call these services directly. Their visible instructions can be compared with the original. The missing routines still prevent complete stock verification. The tests reach 25 direct sites from reset. The two recording sites in [drain_commands](../src/f103/sd_drain.c) require a [separate call frame](../reconstruction/sd_provider_drain.py). No ordinary caller has been confirmed.

The other nine entries are independent of these service destinations.

- The third constructor is an indirect call. The [startup replacement](../reconstruction/startup_service_test.py) initializes the history cursor and registers the volume in the independent builds. The original constructor and its other effects remain unknown.
- The QR encoder has 29 untested block starts. Complete placement and return for versions 5 through 13 remain open. The independent identifier renderer has separate tests.
- Six sensor types lack valid conversion tables. The guarded builds reject a selected missing table.
- Six GPIO functions lack a valid descriptor for pin 89. Two mode functions also have undetermined inputs for unsupported modes. OpenQ5 refuses those operations. A suppressed write or zero read does not prove the board's response.

The tests run offline. They do not establish physical heater shutdown, motor operation, media removal detection or readiness to flash a printer.

"""Collect C entry counters from connected runs with independent sector and panel checks."""
from collections import Counter

import board_link
import constructor_recovery
import constructor_state
import thermal_control_boundary
import thermal_pin_serial
import thermal_pin_wait
import thermal_resume_targets
import thermal_sensor_edit
import thermal_tune_boundary
import display_confirmed_scan_board
import display_saved_marker_board
import display_feed_board
import display_filament_board
import display_identifier_board
import display_identifier_span_board
import display_jog_board
import display_qr_routes_board
import display_settings_board
import display_shortcuts_board
import display_status_board
import display_targets_board
import display_tool_board
import display_wake_board
import sd_board_browser
import sd_board_cancel
import sd_board_capture
import sd_board_capture_drain
import sd_board_capture_paths
import sd_board_capture_replay
import sd_board_capture_reselect
import sd_board_close_fault
import sd_board_complete
import sd_board_contract
import sd_board_data_error
import sd_board_devices
import sd_board_empty
import sd_board_filter
import sd_board_job
import sd_board_multi
import sd_board_paths
import sd_board_restore
import sd_board_reverse
import sd_board_stop_error
import sd_board_irq
import sd_board_mount
import sd_board_partial
import sd_board_recover
import sd_board_resume
import sd_board_retry
import sd_board_retry_queue
import sd_board_root
import sd_board_root_retry
import sd_board_open_attempt
import sd_board_reject_split
import sd_board_caller_routes
import sd_board_scan_fault
import sd_board_select
import sd_board_short_write
import sd_board_short_folder
import sd_board_size
import sd_board_stale
import sd_board_stop_retry
import sd_board_stop_result
import sd_board_swap
import sd_board_touch
from machine import require

PANEL = (display_targets_board, display_identifier_board, display_wake_board, display_qr_routes_board,
	display_settings_board, display_shortcuts_board, display_tool_board, display_filament_board,
	display_feed_board, display_jog_board, display_identifier_span_board, display_status_board,
	display_confirmed_scan_board, display_saved_marker_board)
CARD = (sd_board_mount, sd_board_resume, sd_board_irq, sd_board_devices, sd_board_touch, sd_board_complete,
	sd_board_browser, sd_board_select, sd_board_retry, sd_board_cancel, sd_board_recover, sd_board_swap, sd_board_partial,
	sd_board_stop_retry, sd_board_size, sd_board_empty, sd_board_root, sd_board_stale, sd_board_contract,
	sd_board_paths, sd_board_reverse, sd_board_multi, sd_board_stop_error, sd_board_data_error, sd_board_job,
	sd_board_restore, sd_board_capture, sd_board_capture_drain, sd_board_capture_paths,
	sd_board_capture_replay, sd_board_capture_reselect, sd_board_retry_queue,
	sd_board_close_fault, sd_board_short_write, sd_board_filter, sd_board_short_folder,
	sd_board_root_retry, sd_board_scan_fault, sd_board_stop_result, constructor_state, thermal_resume_targets,
	sd_board_open_attempt, sd_board_reject_split, sd_board_caller_routes, constructor_recovery)

# These tests deliberately stop at different instructions or supply an
# otherwise unavailable bus response. Do not count them as matched runs.
BOUNDARIES = (thermal_pin_serial, thermal_pin_wait, thermal_tune_boundary, thermal_control_boundary,
	thermal_sensor_edit)


def measure(suite, sections, entries, raw, offsets):
	# Retain counter references only. Sessions may use hundreds of machines.
	log = {"runs": [], "commands": 0}
	token = board_link.RESET_COUNTS.set(log)
	try:
		if suite in PANEL:
			states = suite.verify_board(sections, entries, raw, offsets)
			result = dict(resets=len(log["runs"]), commands=log["commands"], states=states)
		else:
			result = suite.verify(sections, entries, raw, offsets)
	finally:
		board_link.RESET_COUNTS.reset(token)
	counters = log["runs"]
	starts = result["resets"] if "resets" in result else result["boots"]
	require(counters and len(counters) == starts, suite.__name__, len(counters), result)
	visits, interrupts = Counter(), Counter()
	for called, handled in counters:
		visits.update(called)
		interrupts.update(handled)
	return dict(starts=len(counters), commands=result.get("commands", result.get("serial", log["commands"])),
		visits=visits, interrupts=interrupts, checks=result)

# /// script
# requires-python = ">=3.11"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Build OpenQ5 from source and compare function behavior against a local Q5.zip."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(1, str(Path(__file__).resolve().parents[1]))

import atlas
import arm_runtime
import boot_check
import board_link
import board_card
import board_coverage
import board_matrix
import provider_test
import profile_provider_test
import browser_provider_test
import sd_provider_job
import direct_matrix
import partial_coverage
import display_busy_dialog_linked
import display_reply_registers_linked
import sd_partial_test_results
import thermal_config_colors
import thermal_config_commands
import thermal_config_language
import thermal_config_points
import thermal_config_address
import thermal_config_transition
import sd_provider_capture
import sd_provider_capture_paths
import application_service_test
import application_data
import settings_catalog
import sd_browser_media
import thermal_board_display_temperature
import thermal_board_display_wait
import thermal_board_display_interrupt
import thermal_board_eeprom_interrupt
import thermal_board_eeprom_fault
import thermal_board_card_interrupt
import thermal_board_profile
import thermal_board_sensor_limits
import thermal_board_preset
import thermal_board_manual
import thermal_board_print
import thermal_board_sensor_settings
import thermal_board_digital
import thermal_board_missing
import thermal_board_sensor_codes
import thermal_board_arcs
import thermal_board_arc_queue
import thermal_board_config
import thermal_board_axes
import thermal_board_scripts
import thermal_board_geometry
import thermal_board_endstops
import thermal_board_motors
import thermal_board_serial
import thermal_board_power
import thermal_board_offsets
import thermal_partial_audit
import thermal_sensor_gaps
import thermal_pin_gaps
import thermal_mode_gaps
import thermal_pin_commands
import thermal_pin_tools
import sd_partial_test_inputs
import display_poll_callers
import sd_command_service
import sd_record_service
import service_coverage
import storage_replies
import thermal_board_disable
import thermal_board_eeprom
import thermal_board_interrupted
import display_qr_field_linked
import display_qr_limits_linked
import display_qr_order_test
import display_identifier_span_linked
import display_resource_index_linked
import display_font_profiles_linked
import display_label_roles_linked
import display_format_inputs_linked
import display_qr_writes_linked
import display_card_requests_linked
import display_job_requests_linked
import board_devices
import display_reset_board
import sd_card_diagnostic
import thermal_board_test
import thermal_board_pid
import thermal_board_gains
import thermal_board_incoming
import thermal_board_idle
import sd_profile
import sd_independent
import sd_independent_resume
import display_flash_linked
import display_network_linked
import thermal_digital_fault_test
import thermal_pid_restart_test
import sd_uart_send
import sd_send_fault
import display_resources_linked
import thermal_missing_sensor_test
import sd_config_tail
import sd_cold_fault
import sd_uart_upload
import sd_upload_fault
import display_panel_linked
import display_menu_paths_test
import thermal_startup_motion_test
import thermal_startup_waits_test
import sd_restart_fault
import display_setup_test
import thermal_startup_defaults_test
import sd_job_close
import sd_cold_resume
import display_action_sources_test
import display_request_blocks_test
import display_overlay_test
import thermal_linked_faults_test
import thermal_startup_channels_test
from mesh_build import source, stock
from build import SERVICE_MAIN, compile_sources, link_test, OUT
from machine import Comparison, require
import progress
import ports
import limits
import bed
import kinematics
import linear_move_test
import travel
import command_check
import command_slots
import configuration
import reload
import display_bus
import display_shapes
import display_images
import display_letters
import display_samples
import display_mapping
import display_events
import display_leveling
import display_prompts
import display_confirm
import display_navigation_test
import display_grid_test
import display_choices_test
import display_titles_test
import display_storage_test
import display_dirty_test
import display_widgets_test
import display_lifecycle_test
import display_visible_test
import display_paint_test
import display_start_test
import lcd_setup_test
import display_fixed_test
import display_proportional_test
import display_encoding_test
import display_layout_test
import display_print_test
import display_dispatch_test
import display_refresh_test
import display_print_page_test
import display_assets_test
import display_home_test
import display_jog_test
import display_job_test
import display_extrude_test
import display_rates_test
import display_heat_test
import display_qr_grid_test
import display_qr_data_test
import display_qr_test
import display_link_test
import display_filament_test
import display_preset_test
import display_filament_dialog_test
import display_points_test
import display_height_test
import display_diagnostics_test
import display_targets_test
import display_calibration_test
import display_compare_test
import display_cursor_test
import display_rgb565_test
import display_effects_test
import sd_blocks
import sd_files
import sd_names
import sd_allocation
import sd_open
import sd_streams
import sd_list
import sd_directory_stride
import sd_directory_erase
import sd_remove
import sd_mkdir
import sd_rename
import sd_card
import sd_power
import sd_init
import sd_reads
import sd_writes
import sd_media
import sd_position
import sd_scan
import sd_reopen
import sd_browser_start
import sd_browser_page
import sd_browser_event
import sd_browser_clear
import sd_save_position
import sd_resume_file
import sd_spi_setup
import sd_loop_queue
import sd_print_inputs
import sd_main_loop
import sd_config_report
import sd_runtime
import sd_conversion_tail
import sd_config_defaults
import sd_config_init
import sd_home_delta
import numeric_locale
import numeric_integer
import numeric_digits
import numeric_arithmetic
import numeric_scale
import numeric_decimal
import numeric_convert
import format_output
import format_digits
import format_float
import format_fields
import command_input
import receiver
import transfer
import transfer_helpers
import transfer_buffer
import transfer_status
import transfer_serial
import transfer_packet
import transfer_update
import transfer_startup
import transfer_receive
import transfer_upload
import transfer_poll
import dispatch
import trigonometry
import reports
import uart
import settings
import nv_bus
import pwm
import thermal_channels_test
import thermal_adc_test
import thermal_pwm_test
import thermal_sensor_test
import thermal_report_test
import thermal_usage_test
import thermal_targets_test
import thermal_control_test
import thermal_single_test
import thermal_runtime_test
import thermal_tune_test
import thermal_extruders_test
import thermal_periodic_test
import thermal_epr_test
import thermal_settings_report_test
import thermal_tool_test
import thermal_timer_test
import thermal_tick_test
import thermal_step_pins_test
import thermal_endstop_test
import thermal_delta_test
import thermal_linear_test
import thermal_stepper_test
import thermal_scale_test
import thermal_remainder_test
import thermal_angle_test
import thermal_length_test
import thermal_arc_segment_test
import thermal_arc_move_test
import thermal_planner_test
import thermal_cartesian_test
import startup_test
import startup_services
import scatter_test
import platform_test
import application_test
import saved_move_test
import command_support_test
import probe_travel_test
import stop_test
import printer_setup_test
import probe_result_test
import probe_test
import survey_test
import dispatch_g_test
import dispatch_m_test
import thermal_delta_producer_test
import thermal_probe_move_test
import thermal_linked_motion_test
import thermal_plane_test
import thermal_g32_test
import sd_home_axes
import display_geometry_test
import display_focus_test
import sd_home_xyz
import sd_home_cartesian
import sd_startup_link
import sd_resume_link
import sd_startup_resume
import display_widget_message_test
import display_bitmap_record_test
import display_button_test
import display_progress_event_test
import display_level_record_test
import display_level_step_test
import display_level_point_test
import thermal_linked_probe_test
import thermal_motion_services_test
import thermal_linked_waits_test
import thermal_curve_range_test
import thermal_curve_control_test
import thermal_full_queue_test
import sd_receiver_retry
import sd_browser_link
import sd_print_link
import sd_drain
import display_qr_layout_test
import display_driver_test
import extra_entries_test
import default_irq_test
import timers


def check_comparator(pair):
	"""A single changed input byte must cause a return mismatch before results count."""
	pair.rewrite.write(settings.MIRROR, 1, 1)
	try:
		pair.call("settings_checksum", results=1)
	except AssertionError as mismatch:
		cause = mismatch.__cause__
		if cause is None or cause.args != ("Return value", (0,), (1,)):
			raise
	else:
		raise AssertionError("Missed the checksum control")
	pair.reset()


def replay(raw, sections, entries, imports, offsets, update=False):
	startup, flows = command_check.verify(raw, sections, entries, imports, offsets, update)
	print("PASS", len(startup), "settings startup cases", flush=True)
	for run in flows:
		print("PASS", run["mode"], run["commands"], "commands,", run["segments"], "segments,",
			run["queued"], "queue records,", run["contacts"], "probe contacts", flush=True)
	print("PASS command replay without stock flash", flush=True)
	return startup, flows


def boundary_checks(sections, entries, raw=None, offsets=None, jobs=1):
	checks = {}
	for name, detail in board_matrix.collect(board_coverage.BOUNDARIES, sections, entries, raw, offsets, False, jobs):
		print("PASS", name, "conditional observations", detail, flush=True)
		checks[name] = detail
	return checks


def connected_checks(sections, entries, raw=None, offsets=None, update=False, jobs=1):
	"""Count every C entry used by each independent reset scenario once per visit."""
	runs = {}
	visits, interrupts = Counter(), Counter()
	suites = (board_link, board_card, board_devices, display_reset_board, thermal_board_test,
		thermal_board_pid, thermal_board_gains, thermal_board_incoming, thermal_board_idle,
		thermal_board_disable, thermal_board_eeprom, thermal_board_interrupted,
		thermal_board_display_temperature, thermal_board_display_wait, thermal_board_display_interrupt,
		thermal_board_eeprom_interrupt, thermal_board_eeprom_fault, thermal_board_card_interrupt,
		thermal_board_profile, thermal_board_sensor_limits, thermal_board_preset, thermal_board_manual,
		thermal_board_print, thermal_board_sensor_settings, thermal_board_digital,
		thermal_board_missing, thermal_board_sensor_codes, thermal_board_arcs, thermal_board_arc_queue,
		thermal_board_config, thermal_board_axes, thermal_board_scripts,
		thermal_board_geometry, thermal_board_endstops, thermal_board_motors, thermal_board_serial,
		thermal_board_power, thermal_board_offsets,
		*board_coverage.PANEL, *board_coverage.CARD)
	for name, result in board_matrix.collect(suites, sections, entries, raw, offsets, update, jobs):
		print("PASS", name, result["starts"], "starts,", result["commands"], "commands,",
			len(result["visits"]), "C entries", flush=True)
		runs[name] = result
		visits.update(result["visits"])
		interrupts.update(result["interrupts"])
	return dict(starts=sum(r["starts"] for r in runs.values()), commands=sum(r["commands"] for r in runs.values()),
		visits=visits, interrupts=interrupts, runs=runs)


def main():
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("directory", type=Path, nargs="?", help="Directory holding the original Q5.zip")
	mode = parser.add_mutually_exclusive_group()
	mode.add_argument("--build-only", action="store_true", help="Compile and link without any original files")
	mode.add_argument("--self-test", action="store_true", help="Test the ARM build against saved results without Q5.zip")
	parser.add_argument("--update", action="store_true", help="Update the function tracker after all checks pass")
	parser.add_argument("--jobs", type=int, default=1, help="Independent simulations to run at once (default 1)")
	parser.add_argument("--all-characters", action="store_true", help="Test all 65,536 FAT uppercase inputs")
	parser.add_argument("--sd-retry-limits", action="store_true", help="Run the full card, DMA and transfer limits")
	parser.add_argument("--sensor-curves", action="store_true", help="Check every ADC sample and 16-bit raw word on each available curve")
	parser.add_argument("--arithmetic-limits", action="store_true", help="Run the longer floating-point arithmetic and input tests")
	parser.add_argument("--settings-reports", action="store_true", help="Check 128 additional EEPROM report configurations")
	parser.add_argument("--pid-cycles", action="store_true", help="Compare continuous timer interrupts during PID tuning")
	parser.add_argument("--partial-limits", action="store_true", help="Check panel stores and isolated GPIO and curve responses")
	args = parser.parse_args()
	if args.jobs < 1:
		parser.error("--jobs must be positive")
	independent = args.build_only or args.self_test
	if not independent and not args.directory:
		parser.error("Supply a directory with Q5.zip or use --build-only or --self-test")
	if independent and (args.update or args.all_characters or args.sd_retry_limits or args.sensor_curves
			or args.arithmetic_limits or args.settings_reports or args.pid_cycles or args.partial_limits):
		parser.error("Updating the tracker or running additional stock comparisons requires Q5.zip")
	archive, owners = compile_sources()
	print("Built", archive, len(owners), "functions", flush=True)
	sections, entries, imports = link_test(archive, owners, application=True)
	require(not imports, "Unresolved service declarations", imports)
	print("Linked", len(entries), "functions without service imports", flush=True)
	service_code, service_entries, external = link_test(archive, owners, application=True, provider=SERVICE_MAIN)
	require(not external and service_entries.keys() == entries.keys())
	print("Linked", len(service_entries), "functions with experimental C services", flush=True)
	if args.build_only:
		for output, _, linked in application_service_test.emulator_links(archive, owners).values():
			print("Linked", len(linked), "functions for the emulator in", output/"application_services.elf", flush=True)
		return
	print("PASS", arm_runtime.verify(sections), "ARM runtime comparisons", flush=True)
	if args.self_test:
		print("PASS", boot_check.verify(sections, entries), "independent reset cases", flush=True)
		print("PASS", display_panel_linked.self_test(sections, entries), "independent panel calls", flush=True)
		print("PASS", display_resources_linked.self_test(sections, entries), "independent resource calls", flush=True)
		for suite in (display_flash_linked, display_network_linked, display_qr_field_linked,
				display_qr_limits_linked, display_identifier_span_linked,
				display_resource_index_linked, display_font_profiles_linked, display_label_roles_linked,
				display_format_inputs_linked, display_qr_writes_linked, display_card_requests_linked,
				display_job_requests_linked, display_busy_dialog_linked, display_reply_registers_linked,
				sd_independent, sd_independent_resume, sd_browser_media):
			print("PASS", suite.self_test(sections, entries), suite.__name__, "independent calls", flush=True)
		print("PASS", provider_test.verify(archive, owners), "commands with a linked C service fixture", flush=True)
		print("PASS settings reader", profile_provider_test.verify(archive, owners), flush=True)
		print("PASS", browser_provider_test.verify(archive, owners), "linked browser requests", flush=True)
		print("PASS browser jobs", sd_provider_job.verify(archive, owners), flush=True)
		print("PASS serial capture", sd_provider_capture.verify(archive, owners), flush=True)
		print("PASS serial file paths", sd_provider_capture_paths.verify(archive, owners), flush=True)
		print("PASS application services",
			application_service_test.verify(archive, owners, service_code, service_entries, jobs=args.jobs), flush=True)
		boundary_checks(sections, entries, jobs=args.jobs)
		board = connected_checks(sections, entries, jobs=args.jobs)
		print("PASS", board["commands"], "serial commands from reset without stock flash", flush=True)
		offsets = {"q5_"+name: addr for addr, name in atlas.ANCHORS["F103"].items()}
		replay(None, sections, entries, imports, offsets)
		return
	raw = stock(args.directory, source[0])
	index = atlas.analyze(raw, "F103")
	caller_count = thermal_partial_audit.verify_index(index, raw)
	print("PASS", caller_count, "temperature and GPIO call sites", flush=True)
	if args.partial_limits:
		# These cases include conditional observations and intentional
		# differences. Keep their counters out of the verified totals.
		for suite in (thermal_sensor_gaps, thermal_mode_gaps):
			suite.verify_extended(Comparison(raw, index, sections, entries, imports))
		extended = Comparison(raw, index, sections, entries, imports)
		display_qr_writes_linked.verify(extended, full=True)
		require(display_qr_writes_linked.self_test(sections, entries, full=True) == extended.counts.total())
		print("PASS", extended.counts.total(), "panel calls with complete store traces", flush=True)
	pair = Comparison(raw, index, sections, entries, imports)
	print("PASS", boot_check.verify(sections, entries, raw, pair.offsets), "reset comparisons", flush=True)
	print("PASS", provider_test.verify(archive, owners, raw, pair.offsets), "commands with a linked C service fixture", flush=True)
	thermal_board_sensor_settings.check_profile(args.directory)
	thermal_board_config.check_profile(args.directory)
	thermal_board_axes.check_profile(args.directory)
	thermal_board_geometry.check_profile(args.directory)
	thermal_board_endstops.check_profile(args.directory)
	thermal_board_motors.check_profile(args.directory)
	thermal_board_serial.check_profile(args.directory)
	thermal_board_power.check_profile(args.directory)
	thermal_board_offsets.check_profile(args.directory)
	reader = profile_provider_test.verify(archive, owners, Comparison(raw, index, sections, entries, imports), args.directory)
	print("PASS settings reader", reader, flush=True)
	browser = browser_provider_test.verify(archive, owners)
	print("PASS", browser, "linked browser requests", flush=True)
	browser_jobs = sd_provider_job.verify(archive, owners)
	print("PASS browser jobs", browser_jobs, flush=True)
	capture = sd_provider_capture.verify(archive, owners)
	print("PASS serial capture", capture, flush=True)
	paths = sd_provider_capture_paths.verify(archive, owners)
	print("PASS serial file paths", paths, flush=True)
	services = application_service_test.verify(archive, owners, service_code, service_entries, args.directory, args.jobs)
	print("PASS application services", services, flush=True)
	identifier = application_service_test.reference_identifier(Comparison(raw, index, sections, entries, imports))
	print("PASS panel identifier", identifier, flush=True)
	boundaries = boundary_checks(sections, entries, raw, pair.offsets, args.jobs)
	board = connected_checks(sections, entries, raw, pair.offsets, args.update, args.jobs)
	print("PASS", board["starts"], "connected starts,", board["commands"], "commands,",
		len(board["visits"]), "C entries", flush=True)
	parts = sd_config_tail.verify(Comparison(raw, index, sections, entries, imports), index)
	print("PASS", parts, "settings fragment comparisons,", len(index["fragment_blocks"]), "blocks", flush=True)
	profile = sd_profile.verify(Comparison(raw, index, sections, entries, imports), args.directory)
	print("PASS", profile, "settings comparisons from FAT12, FAT16 and FAT32", flush=True)
	analysis = Comparison(raw, index, sections, entries, imports)
	data_report, roles = application_data.verify(analysis, index)
	print("PASS", roles.total(), "data bytes audited,", roles[application_data.OPEN], "unclassified", flush=True)
	catalog, keys = settings_catalog.verify(analysis, index, sd_profile.read_config(args.directory))
	print("PASS", keys["markers"], "embedded markers,", keys["searched"], "observed lookups", flush=True)
	check_comparator(pair)
	display_bus.check_comparator(pair)
	thermal_sensor_test.check_absent(pair)
	print("PASS missing sensor table boundaries", flush=True)
	ports.check_missing_pin(pair)
	print("PASS missing pin descriptor boundaries", flush=True)
	pin_checks = ports.mode_requests(pair)
	print("PASS", pin_checks, "GPIO mode request checks", flush=True)
	default_irq_test.verify(pair, index["vectors"])
	print("PASS", len(default_irq_test.SLOTS), "default IRQ entries", flush=True)
	if args.pid_cycles:
		extra = Comparison(raw, index, sections, entries, imports)
		thermal_pid_restart_test.verify_extended(extra)
		print("PASS", extra.counts.total(), "continuous PID checks", flush=True)
	if args.settings_reports:
		extra = Comparison(raw, index, sections, entries, imports)
		thermal_settings_report_test.verify_extended(extra)
		print("PASS", extra.counts.total(), "additional settings reports", flush=True)
	if args.arithmetic_limits:
		extra = Comparison(raw, index, sections, entries, imports)
		numeric_arithmetic.verify_limits(extra)
		numeric_decimal.verify_limits(extra)
		format_float.verify_limits(extra)
		format_fields.verify_limits(extra)
		print("PASS", extra.counts.total(), "binary64 arithmetic and text cases", flush=True)
		before = extra.counts.total()
		thermal_single_test.verify_extended(extra)
		thermal_runtime_test.verify_extended(extra)
		print("PASS", extra.counts.total()-before, "binary32 arithmetic and flag cases", flush=True)
	if args.sensor_curves:
		extra = Comparison(raw, index, sections, entries, imports)
		thermal_sensor_test.verify_curves(extra)
		print("PASS", extra.counts.total(), "temperature curve samples", flush=True)
		before = extra.counts.total()
		thermal_curve_range_test.verify_extended(extra)
		print("PASS", extra.counts.total()-before, "live and retained sensor inputs", flush=True)
	if args.all_characters:
		# Keep optional checks separate so the public counts stay reproducible.
		extra = Comparison(raw, index, sections, entries, imports)
		for code in range(65536):
			extra.call("fat_upper", code, results=1)
		print("PASS all", extra.counts.total(), "FAT uppercase inputs", flush=True)
	if args.sd_retry_limits:
		extra = Comparison(raw, index, sections, entries, imports)
		for suite in (sd_power, sd_reads, sd_writes, transfer_packet, sd_config_defaults, sd_startup_link):
			before = extra.counts.total()
			suite.verify_limits(extra)
			print("PASS", suite.__name__, extra.counts.total()-before, "limit cases", flush=True)
	suites = (nv_bus, settings, configuration, reload, timers, ports, pwm, uart, reports,
			thermal_adc_test, thermal_channels_test, thermal_pwm_test, thermal_sensor_test,
			thermal_report_test, thermal_usage_test, thermal_targets_test, thermal_control_test,
			thermal_single_test, thermal_runtime_test, thermal_tune_test, thermal_extruders_test,
			thermal_periodic_test, thermal_epr_test, thermal_settings_report_test, thermal_tool_test,
			thermal_timer_test, thermal_tick_test, thermal_step_pins_test, thermal_endstop_test,
			thermal_delta_test, thermal_linear_test, thermal_stepper_test,
			thermal_scale_test, thermal_remainder_test, thermal_angle_test, thermal_length_test,
			thermal_arc_segment_test, thermal_arc_move_test, startup_test, startup_services, scatter_test, platform_test,
			application_test, saved_move_test, command_support_test, probe_travel_test, stop_test,
			thermal_planner_test, thermal_cartesian_test, printer_setup_test, probe_result_test, probe_test, survey_test,
			thermal_delta_producer_test, thermal_probe_move_test, thermal_linked_motion_test, thermal_plane_test,
			thermal_g32_test, thermal_linked_probe_test, thermal_motion_services_test,
			thermal_linked_waits_test, thermal_curve_range_test, thermal_curve_control_test, thermal_full_queue_test,
			thermal_linked_faults_test, thermal_startup_channels_test, thermal_startup_defaults_test,
			thermal_startup_motion_test, thermal_startup_waits_test,
			thermal_missing_sensor_test, thermal_digital_fault_test, thermal_pid_restart_test,
			sd_home_axes, sd_home_xyz, sd_home_cartesian, sd_startup_link, sd_resume_link, sd_startup_resume,
			sd_receiver_retry, sd_browser_link, sd_print_link, sd_drain, extra_entries_test,
			sd_job_close, sd_cold_resume, sd_restart_fault,
			sd_cold_fault, sd_uart_upload, sd_upload_fault,
			sd_uart_send, sd_send_fault, sd_independent, sd_independent_resume, sd_card_diagnostic,
			sd_command_service, sd_record_service, storage_replies, sd_browser_media,
			display_geometry_test, display_focus_test, display_widget_message_test, display_bitmap_record_test,
			display_button_test, display_progress_event_test, display_level_record_test, display_level_step_test,
			display_level_point_test,
			numeric_locale, numeric_integer, numeric_digits,
			numeric_arithmetic, numeric_scale, numeric_decimal, numeric_convert, format_output, format_digits,
			format_float, format_fields, command_input, receiver, dispatch, dispatch_g_test, dispatch_m_test, transfer_helpers,
			transfer_buffer, transfer_status, transfer_serial,
			transfer_packet, transfer_update, transfer_startup, transfer_receive, transfer_upload,
			transfer_poll,
			limits, bed, trigonometry, kinematics, linear_move_test,
			travel, command_slots, transfer, sd_blocks, sd_files, sd_names, sd_allocation, sd_open,
			sd_streams, sd_list, sd_directory_stride, sd_directory_erase, sd_remove, sd_mkdir,
			sd_rename, sd_card, sd_power, sd_init,
			sd_reads, sd_writes, sd_media, sd_position, sd_scan, sd_reopen, sd_browser_start, sd_browser_page,
			sd_browser_event, sd_browser_clear, sd_save_position, sd_resume_file,
			sd_spi_setup, sd_loop_queue, sd_print_inputs, sd_main_loop, sd_config_report, sd_runtime, sd_conversion_tail,
			sd_config_defaults, sd_config_init, sd_home_delta,
			display_calibration_test, display_compare_test, display_cursor_test, display_rgb565_test, display_effects_test,
			display_bus, display_shapes, display_images, display_letters, display_samples, display_mapping,
			display_events, display_leveling, display_prompts, display_confirm,
			display_navigation_test, display_grid_test, display_choices_test, display_titles_test,
			display_storage_test, display_dirty_test, display_widgets_test, display_lifecycle_test,
			display_visible_test, display_paint_test, display_start_test,
			lcd_setup_test, display_fixed_test, display_proportional_test, display_encoding_test, display_layout_test,
			display_print_test, display_dispatch_test, display_refresh_test, display_print_page_test,
			display_assets_test, display_home_test, display_jog_test, display_job_test,
			display_extrude_test, display_rates_test, display_heat_test, display_qr_grid_test,
			display_qr_data_test, display_qr_test, display_link_test, display_filament_test,
			display_preset_test, display_filament_dialog_test, display_points_test, display_height_test,
			display_diagnostics_test, display_targets_test, display_qr_layout_test, display_driver_test,
			display_action_sources_test, display_poll_callers, display_request_blocks_test, display_overlay_test, display_setup_test,
			display_panel_linked, display_menu_paths_test, display_resources_linked,
			display_flash_linked, display_network_linked, display_qr_field_linked, display_qr_limits_linked,
			display_qr_order_test, display_identifier_span_linked, display_resource_index_linked,
			display_font_profiles_linked, display_label_roles_linked, display_format_inputs_linked,
			display_qr_writes_linked, display_card_requests_linked, display_job_requests_linked,
			sd_partial_test_inputs, thermal_sensor_gaps, thermal_pin_gaps,
			thermal_mode_gaps, thermal_pin_commands, thermal_pin_tools, thermal_config_transition,
			thermal_config_address, thermal_config_points, thermal_config_colors, thermal_config_commands,
			thermal_config_language, display_busy_dialog_linked, display_reply_registers_linked, sd_partial_test_results)
	traces = {}
	for name, counts, hits, trace in direct_matrix.collect(suites, raw, index, sections, entries, imports, args.jobs):
		if trace:
			traces[name] = trace
		pair.counts.update(counts)
		pair.original.boundary_hits.update(hits)
		print("PASS", name, counts.total(), "comparisons", flush=True)
	require(pair.counts.keys() == entries.keys(), "Untested functions", entries.keys() - pair.counts.keys())
	startup, flows = replay(raw, sections, entries, imports, pair.offsets, args.update)
	other = atlas.analyze(stock(args.directory, source[1]), "F407")
	files = progress.render([index, other], owners, pair.counts, flows, board)
	hits = pair.original.boundary_hits
	files[service_coverage.REPORT] = service_coverage.render(
		index, hits, board["runs"]["board_card"]["boundaries"], services["visits"], services["drain_visits"])
	files[application_data.REPORT] = data_report
	files[partial_coverage.REPORT] = partial_coverage.render(index, traces)
	progress.sync(files, args.update)
	(OUT/"settings.csv").write_text(catalog, encoding="utf-8", newline="\n")
	(OUT/"results.json").write_text(json.dumps(dict(input=index["sha256"], cases=pair.counts,
		startup_writes=startup, runs=flows, board=board, settings_fragments=parts, all_characters=args.all_characters,
		partial_blocks=traces, conditional_runs=boundaries, identifier_reference=identifier,
		profile_fragments=profile, pid_cycles=args.pid_cycles, service_replies=hits,
		pin_requests=pin_checks, settings_catalog=keys, application_data=roles, settings_reader=reader,
		browser_requests=browser, browser_jobs=browser_jobs,
		serial_capture=capture, serial_paths=paths,
		application_services=services, thermal_call_sites=caller_count, partial_limits=args.partial_limits,
		sd_retry_limits=args.sd_retry_limits, sensor_curves=args.sensor_curves,
		arithmetic_limits=args.arithmetic_limits, settings_reports=args.settings_reports, partial=progress.PARTIAL),
		sort_keys=True, indent="\t")+"\n", encoding="utf-8")
	complete = pair.counts.keys() - progress.PARTIAL.keys()
	print("Verified", len(complete), "functions in", sum(pair.counts[k] for k in complete), "comparisons")
	for name, reason in progress.PARTIAL.items():
		print("Partial", name, pair.counts[name], "comparisons.", reason)


if __name__ == "__main__":
	main()

# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "capstone==5.0.6"]
# ///
"""Recover a local Thumb control-flow index from the two supported stock images."""
import argparse
from collections import Counter, defaultdict, deque
import json
from pathlib import Path
import re
import struct

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
from mesh_build import base, f4base, sha, source, stock
import ram_fields

OUT = Path('build/atlas')
# Physical file offsets. Labels describe observations, not original source names.
ANCHORS = {
	'F103': {
		0x5ecc0: 'display_noop', 0x23454: 'output_pair', 0x23ca4: 'spi_erase_request',
		0x10964: 'drain_commands',
		0x17960: 'home_y', 0x176f4: 'home_x', 0x17bcc: 'home_z',
		0x59210: 'key_store', 0x563f4: 'widget_message', 0x5650e: 'widget_border',
		0x59a94: 'bitmap_paint', 0x59c90: 'bitmap_draw', 0x59ca2: 'bitmap_width',
		0x59ca8: 'bitmap_height', 0x49dcc: 'button_paint', 0x49eda: 'button_event',
		0x4a7dc: 'caption_event', 0x4a974: 'progress_event', 0x19958: 'level_visit',
		0x5ef38: 'window_arrange', 0x5fd38: 'window_shift_siblings', 0x5fd80: 'window_move',
		0x5fe44: 'window_resize', 0x5f01c: 'window_focus', 0x5f0b0: 'window_invalidate_child',
		0x5f0b4: 'window_to_front', 0x5ff18: 'window_for_each_child', 0x5ff8e: 'window_visit_children',
		0x72664: 'draw_rgb565', 0x72804: 'layer_format', 0x72810: 'layer_native',
		0x3fb94: 'touch_save', 0x5ff1c: 'abs_int', 0x5ffc4: 'compare_bytes',
		0x71bf4: 'image_pixel', 0x71c98: 'bevel_out_rect', 0x71d02: 'bevel_in_rect',
		0x71d9c: 'bevel_in', 0x71e3c: 'bevel_bounds', 0x71e52: 'bevel_out',
		0x72ac4: 'border_out_rect', 0x72af4: 'border_out', 0x72b28: 'border_in_rect',
		0x72b58: 'border_in', 0x72b8c: 'border_bounds', 0x72f3c: 'plain_in',
		0x72f3e: 'plain_out', 0x72f40: 'plain_in_rect', 0x72f42: 'plain_out_rect',
		0x72f44: 'plain_bounds',
		0xb18c: 'volume_register', 0xb1d0: 'file_open', 0xb938: 'file_read', 0xc490: 'file_close',
		0xf480: 'nv_read', 0xf8c4: 'nv_write', 0x113cc: 'dispatch_g', 0x12acc: 'dispatch_m',
		0x14a30: 'dispatch_command', 0x15ea4: 'linear_move', 0x1973e: 'survey_entry',
		0x198fa: 'mesh_reset', 0x19cd4: 'survey', 0x1a534: 'z_correction',
		0x1a6a4: 'mesh_edit', 0x1a7f0: 'mesh_list',
		0x1d3c0: 'survey_move', 0x1e580: 'delta_towers', 0x1eaa0: 'delta_queue',
		0x233ec: 'output', 0x236a8: 'report_suffix', 0x23714: 'report_prefix',
		0x26fd4: 'ascii_command', 0x29d48: 'disk_status', 0x317c8: 'sqrt_double', 0x33904: 'g32_level',
		0x33f74: 'probe_start', 0x3404a: 'probe_end', 0x34120: 'probe_measure',
		0x34d70: 'settings_store', 0x3811c: 'sqrt_single', 0x49ff4: 'set_label',
		0x54bda: 'level_screen', 0x59c50: 'copy_label',
		0xfcd0: 'nv_send_byte', 0xfd88: 'nv_receive_byte', 0x10860: 'wait_motion',
		0x14c3c: 'sample_endstops', 0x152f0: 'update_kinematics', 0x159a8: 'stop_machine',
		0x17484: 'home_axes', 0x1ac90: 'probe_move', 0x1c8a8: 'relative_move',
		0x22876: 'main', 0x29b28: 'fatal_stop', 0x29ba8: 'fatal_report',
		0x29d56: 'disk_read', 0x29d78: 'disk_write', 0x2cbe6: 'serial_byte',
		0x2ce28: 'g333_service', 0x31b94: 'probe_plane', 0x34534: 'probe_result',
		0x356a4: 'store_probe_defaults', 0x35cf4: 'settings_load', 0x36660: 'settings_init',
		0x37db0: 'settings_checksum', 0x396d4: 'sd_init', 0x3d8f8: 'store_config_defaults',
		0x3f30a: 'config_init', 0x3f9e8: 'derive_config', 0x4f5c0: 'enqueue_text',
		0x23a84: 'watchdog_reload', 0x34a40: 'm206_update', 0x3810c: 'store_mesh_cell',
		0x5878c: 'nv_int32', 0x587b8: 'nv_float',
		0x10f14: 'set_flow', 0x2f9d8: 'select_extruder',
		0x2483c: 'spi_read', 0x25960: 'dialog_event', 0x25cc8: 'dialog_screen',
		0x549f8: 'level_event',
		0x2a392: 'tim2_irq', 0x2a3d6: 'tim4_irq', 0x2a4ec: 'systick_irq',
		0x4d8b6: 'timer_interrupt_pending', 0x4d8ca: 'timer_interrupt_clear',
		0x2a700: 'timer_set_interval', 0xf050: 'stepper_timer',
		0x209b0: 'step_delta_queue', 0x21528: 'step_linear_queue', 0x38e18: 'delta_endstops',
		0xf3c2: 'pin_write', 0xf3e2: 'pin_read', 0x2ab1a: 'gpio_input_bit',
		0x30024: 'clear_extruder_step', 0x2a764: 'enable_interrupts',
		0xf0cc: 'pwm_and_adc', 0x107b0: 'periodic_service', 0x10cf8: 'report_temperature',
		0x15d94: 'update_current_position', 0x16b18: 'idle_service',
		0x26f54: 'peek_command', 0x27924: 'receive_commands',
		0x2ebf8: 'assign_adc_channels', 0x2ed10: 'manage_heaters',
		0x2f768: 'clear_heater_errors', 0x2fbf4: 'set_hotend_target', 0x2ff18: 'set_bed_target',
		0x30114: 'disable_extruders', 0x30154: 'read_temperature', 0x3103c: 'init_heater_channels',
		0x37e00: 'refresh_checksum', 0x232c8: 'info_line',
		0x1704c: 'home_delta',
		0x42410: 'menu_30_event', 0x55428: 'menu_34_event', 0x2264c: 'poll_print_inputs',
		0x18c8c: 'report_config', 0x5ef20: 'path_last', 0x5f630: 'double_remainder',
		0x5f9c0: 'fill_forward', 0x24edc: 'uint_float_tail', 0x381a8: 'uint_double_tail',
		0x55c14: 'menu_33_event', 0x2cd8c: 'queue_level_home', 0x5fb68: 'gui_hline',
		0x5fbb0: 'gui_vline', 0x5e5ea: 'draw_disc', 0x4b168: 'gui_point',
		0x5e468: 'gui_circle', 0x1ca24: 'corrected_move',
		0x9678: 'record_position', 0x22618: 'power_off_screen', 0x110ec: 'setup_callback',
		0x16f7c: 'seek_towers', 0x33e58: 'probe_max',
		0x48864: 'menu_32_event', 0x23e28: 'spi_write', 0x2d13c: 'queue_script',
		0x2d1b4: 'queue_level_point', 0x2d408: 'queue_filament', 0x1de6c: 'plan_queue',
		0x389d0: 'queue_unlock', 0x38b08: 'queue_lock',
		0x9b24: 'pulse_startup_pins', 0x2a518: 'systick_init', 0x16488: 'printer_setup',
		0x10354: 'main_loop', 0x23b0c: 'spi_init',
		0x16cf8: 'restore_coordinates', 0x15a60: 'move_to',
		0x20634: 'arc_segments', 0x58300: 'scaled_hypot_double', 0x58524: 'scaled_hypot_single',
		0x58974: 'atan_kernel', 0xfea4: 'load_resume_file', 0x38b0c: 'atan2_single',
		0x38bd8: 'sine_phase_single', 0x58a68: 'reduce_angle_single', 0x318b8: 'hypot_double',
		0x31b64: 'hypot_single', 0x110ee: 'arc_move', 0x5ab10: 'qr_payload',
		0x59d14: 'qr_encode', 0x4a0c8: 'menu_23_event', 0x5e2d0: 'window_enable',
		0x5e2fc: 'window_disable', 0x4cd34: 'menu_28_event',
		0x2c668: 'transfer_dma_irq', 0x42d8a: 'dma_clear',
		0x16c04: 'save_coordinates',
		0x72bbc: 'clock_startup', 0x73038: 'application_start', 0x73052: 'runtime_required',
		0x730ac: 'nmi_irq', 0x730b0: 'hard_fault_irq', 0x730b4: 'memory_fault_irq',
		0x730b6: 'bus_fault_irq', 0x730b8: 'usage_fault_irq', 0x730ba: 'svc_irq',
		0x730bc: 'debug_monitor_irq', 0x730be: 'pendsv_irq', 0x73150: 'wwdg_irq',
		0x73154: 'pvd_irq', 0x73158: 'tamper_irq', 0x7315c: 'rtc_irq',
		0x73160: 'flash_irq', 0x73164: 'rcc_irq', 0x73168: 'dma1_channel1_irq',
		0x7316c: 'dma1_channel2_irq', 0x73170: 'dma1_channel3_irq', 0x73174: 'dma1_channel4_irq',
		0x73178: 'dma1_channel6_irq', 0x7317c: 'dma1_channel7_irq', 0x73180: 'adc1_2_irq',
		0x73184: 'usb_hp_can1_tx_irq', 0x73188: 'usb_lp_can1_rx0_irq', 0x7318c: 'can1_rx1_irq',
		0x73190: 'can1_sce_irq', 0x73194: 'tim1_brk_irq', 0x73198: 'tim1_up_irq',
		0x7319c: 'tim1_trg_com_irq', 0x731a0: 'tim1_cc_irq', 0x731a4: 'i2c1_ev_irq',
		0x731a8: 'i2c1_er_irq', 0x731ac: 'i2c2_ev_irq', 0x731b0: 'i2c2_er_irq',
		0x731b4: 'spi1_irq', 0x731b8: 'spi2_irq', 0x731bc: 'usart2_irq',
		0x731c0: 'rtc_alarm_irq', 0x731c4: 'usbwakeup_irq', 0x731c8: 'tim8_brk_irq',
		0x731cc: 'tim8_up_irq', 0x731d0: 'tim8_trg_com_irq', 0x731d4: 'tim8_cc_irq',
		0x731d8: 'adc3_irq', 0x731dc: 'fsmc_irq', 0x731e0: 'spi3_irq',
		0x731e4: 'uart4_irq', 0x731e8: 'uart5_irq', 0x731ec: 'dma2_channel1_irq',
		0x731f0: 'dma2_channel2_irq', 0x731f4: 'dma2_channel3_irq', 0x731f8: 'dma2_channel4_5_irq',
		0x2b1d0: 'transfer_receive', 0x31b32: 'double_class', 0x586cc: 'float_scale',
		0x5f540: 'float_normalize', 0x5f566: 'float_unpack', 0x5f7d8: 'float_truncate',
		0x5f828: 'float_remainder', 0x513a8: 'menu_09_event', 0x5f948: 'move_bytes',
		0x5d824: 'qr_place', 0x5d8ac: 'qr_mask', 0x5d9da: 'qr_format',
		0x5dbe4: 'qr_penalty', 0x5c688: 'qr_patterns',
		0x223aa: 'clear_regions', 0x72484: 'initial_byte', 0x724a6: 'initial_store',
		0x724e6: 'expand_regions', 0x72ef0: 'load_runtime', 0x7264a: 'startup_error',
		0x72650: 'runtime_exit', 0x73056: 'application_exit',
		0x26754: 'menu_06_event', 0x48658: 'menu_04_axis', 0x52410: 'menu_10_refresh',
		0x4daac: 'transfer_reply', 0x4dc10: 'transfer_send', 0x4debc: 'transfer_begin',
		0x4e160: 'wifi_update_step', 0x2c730: 'wifi_startup', 0x4e584: 'wifi_update',
		0x188d0: 'babystep', 0x38e14: 'disable_interrupts', 0x47fc4: 'menu_04_event',
		0x4b1f4: 'menu_05_event', 0x4b988: 'menu_07_event', 0x4c218: 'menu_07_step',
		0x525a4: 'menu_08_event', 0x51f70: 'menu_10_event',
		0x2a694: 'init_timer_objects', 0x14c14: 'init_motion_objects', 0x2260e: 'clear_halfword',
		0x38492: 'construct_array', 0x72fb0: 'run_constructors', 0x72f90: 'startup_constructors',
		0x2aebc: 'transfer_status', 0x2c9d8: 'serial_construct', 0x2ca06: 'serial_start',
		0x2cb0c: 'serial_stop', 0x4ef4c: 'uart_configure', 0x4f5ac: 'receive_queue_init',
		0x72e68: 'serial_init', 0x599b8: 'compare_asset_name', 0x49b88: 'load_image',
		0x49c24: 'screen_read', 0x2dfb4: 'screen_image', 0x59a00: 'image_palette',
		0x49cfc: 'gui_image', 0x24f78: 'menu_01_event', 0xefc4: 'init_timers',
		0x2a24c: 'init_tim2', 0x2a2ba: 'init_tim4', 0x2a324: 'init_tim5',
		0x2a38e: 'timer_setup_hook',
		0x22608: 'enter_critical', 0x22614: 'leave_critical',
		0x2e0e0: 'menu_03_event', 0x4b0e8: 'gui_frame', 0x4b1ac: 'gui_fill',
		0x18c4e: 'set_case_light', 0x18c50: 'report_case_light', 0x30e88: 'firmware_retract',
		0x19344: 'level_point', 0x19350: 'level_raise', 0x25242: 'home_bed_label',
		0x56218: 'menu_33_refresh', 0x23a94: 'string_find', 0x24dcc: 'string_copy_padded',
		0x389d4: 'int64_divmod', 0x4da80: 'string_compare_n', 0x18c68: 'clear_service_flag',
		0x2283e: 'wake_display', 0x26ed0: 'report_busy', 0x2c1e8: 'transfer_poll',
		0x2dd78: 'refresh_screen', 0x9a2c: 'save_resume_position', 0x10f9c: 'set_fan',
		0x17e88: 'home_cartesian', 0x194a0: 'level_lower', 0x195fc: 'level_record',
		0x49c4c: 'print_activity', 0x565c0: 'text_at_clear', 0x5f108: 'text_clear_tail',
		0x250a0: 'home_tool_labels', 0x253a6: 'home_fan_frame', 0x252a8: 'home_fan_label',
		0x2534e: 'home_message', 0x485ee: 'menu_04_refresh', 0x4b75a: 'menu_05_labels',
		0x4b714: 'menu_05_progress', 0x26ca0: 'menu_06_refresh', 0x4c2d6: 'menu_07_refresh',
		0x52c0a: 'menu_08_refresh', 0x51d02: 'menu_09_refresh', 0x263c0: 'dialog_refresh',
		0x4a518: 'menu_23_refresh', 0x4d3fe: 'menu_28_refresh', 0x5518e: 'level_refresh',
		0x42a2e: 'menu_30_refresh', 0x48d58: 'menu_32_tool', 0x48df0: 'menu_32_bed',
		0x55aa8: 'menu_34_refresh', 0x37e38: 'epr_tool', 0x37e88: 'epr_float',
		0x37ef8: 'epr_int32', 0x37f68: 'epr_int16', 0x37fd4: 'epr_byte',
		0x587e4: 'report_byte', 0x367fc: 'report_settings',
		0x43684: 'format_fields',
		0x14b60: 'm112_notify', 0xf04e: 'm112_callback',
		0x30066: 'extruder_direction', 0x30734: 'pid_autotune', 0x2e5e4: 'print_time_stop',
		0x2e5f4: 'print_time_label', 0x2e6d6: 'print_tool_labels', 0x2e870: 'print_fan_label',
		0x2e8e2: 'print_bed_label', 0x2e946: 'print_progress', 0x2d6f0: 'poll_ui_event',
		0x4f5e8: 'ui_action', 0x2f66c: 'suspend_extruders', 0x2f858: 'init_extruders',
		0x2ffe4: 'set_extruder_step', 0x300de: 'enable_extruder', 0x43d74: 'format_float',
		0x31440: 'float_divide', 0x38464: 'double_compare', 0x39532: 'utf8_encoded_size',
		0x44160: 'format_digits', 0x44822: 'client_bounds', 0x394c4: 'utf8_decode',
		0x3950c: 'utf8_size', 0x3954e: 'utf8_encode', 0x4b074: 'byte_decode',
		0x4b078: 'byte_size', 0x4b07c: 'byte_encoded_size', 0x4b080: 'byte_encode',
		0x72d80: 'file_line_width', 0x72db6: 'file_line_length', 0x72dd8: 'file_line_draw',
		0x59a5a: 'gui_client_rect', 0x59a64: 'rect_inset', 0x59a80: 'gui_clip',
		0x59ac8: 'text_rect', 0x5e384: 'window_is_transparent', 0x5e3a0: 'window_client_rect',
		0x5fbf8: 'text_line_end', 0x1abc8: 'float_add', 0x22efc: 'float_subtract',
		0x4f5e4: 'temperature_reached', 0x29d04: 'float_reverse_flags', 0x2eadc: 'float_equal',
		0x3153c: 'float_compare_flags', 0x24e64: 'double_to_uint', 0x24e70: 'scaled_to_uint',
		0x384bc: 'double_reverse_compare', 0x38a18: 'uint64_divmod', 0x58d06: 'int_divmod',
		0x2256e: 'format_put', 0x42b9c: 'string_first', 0x43c6c: 'format_integer',
		0x443aa: 'format_send',
		0x43160: 'double_scaled_product', 0x431b2: 'double_decimal',
		0x43578: 'double_scale', 0x72258: 'proportional_glyph', 0x72418: 'proportional_info',
		0x72460: 'gui_foreground', 0x72474: 'gui_background_pixel', 0x72974: 'fixed_info',
		0x5f134: 'lcd_fsmc_configure', 0x5f1f4: 'lcd_fsmc_enable', 0x5f218: 'lcd_delay',
		0x7282c: 'fixed_glyph', 0x7295e: 'fixed_width', 0x7297a: 'fixed_has',
		0x723c4: 'proportional_width', 0x7241e: 'proportional_has', 0x7243a: 'gui_memset',
		0x7244e: 'gui_background', 0x7247a: 'gui_foreground_pixel', 0x223cc: 'double_multiply',
		0x318ec: 'double_divide', 0x58c4c: 'double_normalize', 0x58c90: 'double_equal',
		0x58cb0: 'double_unpack',
		0x24c80: 'parse_double_checked', 0x24dc8: 'parse_double',
		0x43360: 'hex_chunks', 0x24ae8: 'parse_uint_checked', 0x24c2c: 'parse_uint',
		0x4d520: 'parse_int', 0x42e74: 'double_prefix', 0x42fa8: 'decimal_chunks',
		0x39466: 'gui_init', 0x46874: 'desktop_init', 0x56744: 'lcd_init',
		0x395c8: 'widget_ids_init', 0x4f3ce: 'draw_init', 0x59a44: 'draw_before_clear',
		0x5ecb0: 'lcd_after_clear', 0x5ecb2: 'lcd_start', 0x46b9c: 'browser_event',
		0x42dd4: 'is_letter', 0x42de8: 'is_space', 0x42dfc: 'to_lower',
		0x42e10: 'find_byte', 0x58b90: 'locale_slot', 0x58bde: 'runtime_address',
		0x58be0: 'locale_init', 0x58c1a: 'locale_fields', 0x30d94: 'periodic_temperature_report',
		0x30d9a: 'report_heater_error', 0x10ffc: 'report_print_usage', 0x366ae: 'store_print_usage',
		0x2f610: 'wait_heater', 0x2f6c8: 'wait_hotends',
		0x44488: 'visible_clip', 0x44640: 'visible_limit_bottom', 0x44760: 'visible_limit_right',
		0x47888: 'browser_page', 0x56390: 'widget_set_flags', 0x59140: 'gui_calloc',
		0x59160: 'window_to_back', 0x59200: 'draw_restore', 0x58d14: 'gui_reserve',
		0x58efe: 'gui_allocate', 0x58f20: 'gui_free', 0x58f6a: 'gui_release',
		0x5fc10: 'gui_text_changed', 0x5fc50: 'gui_text_length', 0x59cae: 'gui_bitmap',
		0x58fcc: 'rect_intersect', 0x5902c: 'rect_union', 0x5908c: 'draw_set_clip',
		0x590ac: 'rect_shift', 0x590c8: 'rect_limit', 0x4483a: 'window_invalidate_rect',
		0x449de: 'window_invalidate', 0x5e328: 'window_transparent', 0x5e352: 'window_opaque',
		0x563bc: 'widget_clear_flags', 0x4a01c: 'button_font', 0x59ce4: 'button_set_bitmap',
		0x4ae3a: 'progress_font', 0x4ae7e: 'progress_text_color', 0x5e40a: 'widget_effect',
		0x5fc68: 'gui_digits', 0x5fc8e: 'gui_decimal', 0x5e3d4: 'gui_integer',
		0x5e3f2: 'gui_text_width', 0x5fd24: 'font_height', 0x5e406: 'gui_text_height',
		0x44c04: 'window_new', 0x443f8: 'window_mark', 0x44b5c: 'window_mark_all',
		0x5fac8: 'window_previous_sibling', 0x591a4: 'window_notify', 0x4454e: 'window_link_child',
		0x445ca: 'window_unlink_child', 0x4460a: 'window_offset', 0x446dc: 'visible_skip_left',
		0x452c4: 'visible_region', 0x591b8: 'paint_defaults', 0x591f8: 'draw_save',
		0x599fa: 'gui_draw_mode', 0x59ab8: 'text_mode', 0x5fb08: 'pen_size',
		0x5fb18: 'text_align', 0x459fc: 'paint_children', 0x45c54: 'paint_window',
		0x465ee: 'desktop_event', 0x977c: 'resume_reopen', 0x592c0: 'string_last',
		0x393a8: 'clear_area', 0xefe4: 'init_adc_history', 0x2a56c: 'init_adc_dma',
		0x4d8f8: 'adc_reset', 0x4d950: 'adc_configure', 0x4d990: 'adc_enable',
		0x4d9a2: 'adc_dma_enable', 0x4d9b4: 'adc_reset_calibration', 0x4d9be: 'adc_reset_pending',
		0x4d9c8: 'adc_calibrate', 0x4d9d2: 'adc_calibration_pending', 0x4d9dc: 'adc_software_start',
		0x4d9ee: 'adc_channel',
		0x2f946: 'heater_integral_limits', 0x2ffb4: 'bed_temperature',
		0x381c0: 'output_mode', 0x3823c: 'write_output', 0x3825a: 'read_input',
		0x3827c: 'write_pwm', 0x4d5a8: 'timer_configure', 0x4d63e: 'timer_compare_1',
		0x4d6be: 'timer_compare_2', 0x4d732: 'timer_compare_3', 0x4d7a4: 'timer_compare_4',
		0x72e08: 'exti0_irq', 0x72e36: 'exti4_irq',
		0x56364: 'button_default_font', 0x56378: 'button_default_background', 0x512e0: 'display_file_name',
		0x2d728: 'menu_segment', 0x2dd0c: 'menu_defaults', 0x5636a: 'button_default_foreground',
		0x565b0: 'widget_default_effect', 0x563e6: 'widget_init',
		0x96b8: 'resume_position', 0x994c: 'resume_print',
		0x25808: 'menu_close_01', 0x26604: 'menu_close_21', 0x26952: 'menu_06',
		0x39404: 'display_clear', 0x39604: 'widget_id', 0x46690: 'window_default',
		0x47800: 'menu_02', 0x48260: 'menu_04', 0x49432: 'menu_close_12',
		0x49514: 'menu_31_event', 0x53098: 'menu_14_event', 0x53150: 'menu_14',
		0x53358: 'menu_15', 0x53496: 'menu_close_15', 0x53538: 'menu_16_event',
		0x54194: 'menu_22_event', 0x54214: 'menu_22', 0x54332: 'network_status',
		0x54608: 'menu_24', 0x54928: 'menu_close_24', 0x55260: 'menu_close_29',
		0x56384: 'ui_set_code', 0x59270: 'window_watch', 0x71954: 'cursor_move',
		0x72100: 'window_find', 0x72172: 'window_at', 0x72214: 'window_input',
		0x72234: 'window_release', 0x58f08: 'gui_object', 0x5faf4: 'window_parent',
		0x5ff50: 'window_first_sibling', 0x4461c: 'window_listed', 0x443f2: 'window_valid',
		0x721e4: 'window_descendant', 0x59a46: 'window_enabled', 0x447d6: 'window_send',
		0x447fc: 'window_signal', 0x5924c: 'window_send_parent', 0x5927a: 'window_unwatch',
		0x5ff66: 'window_deliver', 0x71eec: 'pointer_dispatch', 0x2d870: 'menu_title',
		0x44ea4: 'window_create', 0x49f9c: 'button_create', 0x4a03c: 'button_background',
		0x4a060: 'button_foreground', 0x4a084: 'button_image', 0x4a0a4: 'button_bitmap',
		0x450c4: 'window_delete', 0x2ebc4: 'gui_pump', 0x2dc54: 'menu_back',
		0x556d0: 'menu_34', 0x55e5e: 'menu_33', 0x2cdf4: 'queue_home',
		0x2db60: 'menu_clear', 0x4a85a: 'caption_create', 0x4a8d8: 'caption_background',
		0x4a90a: 'caption_foreground', 0x4a92a: 'caption_align', 0x4a94a: 'caption_text',
		0x4ab28: 'progress_create', 0x4ae5a: 'progress_color', 0x4ab9c: 'progress_value',
		0x4aea2: 'progress_text', 0x4b0a4: 'caption_font', 0x4b0c4: 'button_align',
		0x24e90: 'format', 0x4b086: 'text_encoding_file', 0x395a8: 'text_encoding_default',
		0x254cc: 'menu_01', 0x2e1ae: 'menu_03', 0x2e5ca: 'print_time_reset',
		0x2e5da: 'print_time_start', 0x2cdc0: 'queue_home_and_zero', 0x2d6ac: 'menu_enqueue',
		0x4a15c: 'menu_request_restart', 0x465ae: 'gui_dispatch', 0x5921a: 'key_dispatch',
		0x5fb38: 'key_send', 0x58b84: 'desktop_handle', 0x464d8: 'paint_pending',
		0x47f30: 'menu_close_02', 0x2e9be: 'menu_close_03', 0x4874c: 'menu_close_04',
		0x4b87c: 'menu_close_05', 0x26dcc: 'menu_close_06', 0x4c33e: 'menu_close_07',
		0x52c8a: 'menu_close_08', 0x51cde: 'menu_close_09', 0x523ec: 'menu_close_10',
		0x52ffa: 'menu_close_13', 0x5325e: 'menu_close_14', 0x53b02: 'menu_close_16',
		0x53e0a: 'menu_close_17', 0x540b6: 'menu_close_18', 0x5444e: 'menu_close_22',
		0x4a76a: 'menu_close_23', 0x4cc00: 'menu_close_27', 0x42a7e: 'menu_close_30',
		0x49a76: 'menu_close_31', 0x48e4c: 'menu_close_32', 0x561ee: 'menu_close_33',
		0x55a80: 'menu_close_34', 0x4b3ee: 'menu_05', 0x4be02: 'menu_07',
		0x528d8: 'menu_08', 0x5192e: 'menu_09', 0x5216e: 'menu_10',
		0x490ee: 'menu_12', 0x52dec: 'menu_13', 0x5364c: 'menu_16',
		0x53cda: 'menu_17', 0x53ebe: 'menu_18', 0x4a178: 'menu_23',
		0x4c6d4: 'menu_27', 0x4d156: 'menu_28', 0x4247e: 'menu_30',
		0x496fc: 'menu_31', 0x48abe: 'menu_32', 0x48f04: 'menu_12_event',
		0x52d54: 'menu_13_event', 0x544cc: 'menu_24_event', 0x4c4a8: 'menu_27_event',
		0x592d8: 'touch_setup_screen', 0x5329c: 'menu_15_event', 0x53c84: 'menu_17_event',
		0x53e68: 'menu_18_event', 0x49b78: 'font_select', 0x4a8ca: 'caption_default_font',
		0x538b8: 'language_buttons', 0x53fec: 'menu_18_images', 0x3fcc0: 'language_labels',
		0x29c9c: 'fill_backward', 0x29ca4: 'pattern_backward', 0x24f70: 'clear_backward',
		0x34b06: 'factory_reset',
		0x26f6c: 'finish_command', 0x26fb0: 'echo_command', 0x2991c: 'print_command',
		0x23ac0: 'clear_bytes', 0x24aac: 'fill_bytes', 0x24ab4: 'fill_pattern',
		0x24ef8: 'copy_bytes', 0x24f18: 'copy_aligned',
		0x39e68: 'sd_power_on',
		0x10b8e: 'report_position', 0x10eac: 'set_speed', 0x150a4: 'position_allowed', 0x15c0c: 'move_to_real',
		0xe8f4: 'fat_rename', 0x3a2d8: 'sd_decode_info', 0x3a684: 'sdio_irq',
		0x45678: 'visible_next', 0x45788: 'visible_first', 0x59108: 'rect_overlaps',
		0x58b54: 'text_position', 0x5ecc4: 'text_character', 0x5ed02: 'text_baseline',
		0x5ed2c: 'text_spacing', 0x5ed3a: 'character_width', 0x5ed4c: 'line_length',
		0x5ed80: 'line_width', 0x5edb4: 'draw_line_text', 0x5eed0: 'next_character',
		0x5eef6: 'text_bytes', 0x4f4b0: 'draw_text', 0x2c9c0: 'text_background',
		0x2c9c4: 'text_foreground', 0x2c9c8: 'draw_text_at',
		0x58110: 'touch_status', 0x58118: 'touch_read', 0x58178: 'touch_rate',
		0x58202: 'touch_sample', 0x5f21c: 'touch_filter', 0x5f46c: 'touch_poll',
		0x580f0: 'touch_x', 0x5810a: 'touch_y', 0x58144: 'touch_move',
		0x60028: 'touch_load', 0x60040: 'touch_store', 0x2eba8: 'touch_calibrate',
		0x2eaf8: 'touch_map', 0x5f51c: 'touch_position', 0x5ff24: 'touch_change',
		0x39644: 'priority_group', 0x3964e: 'nvic_init', 0x396ac: 'vector_base',
		0x58192: 'spi2_exchange',
		0xbb0c: 'file_write', 0xc4e0: 'file_seek', 0xae94: 'fat_file_info',
		0xccf8: 'directory_open', 0xd18c: 'directory_read', 0xd4b8: 'fat_unlink',
		0xdf84: 'fat_mkdir',
		0x56612: 'lcd_window', 0x565d4: 'lcd_begin', 0x5660c: 'lcd_data',
		0x57f04: 'lcd_cursor', 0x57f94: 'lcd_read', 0x5803c: 'lcd_pixel',
		0x5e69c: 'display_put', 0x5e6a6: 'display_get', 0x5e6ae: 'display_invert',
		0x5e6d4: 'display_hline', 0x5e752: 'display_vline', 0x5e7d0: 'display_fill',
		0x4f0ea: 'draw_pixel', 0x4f120: 'draw_hline', 0x5e428: 'draw_vline', 0x4f15c: 'draw_fill',
		0x58b70: 'display_bounds', 0x4f3c8: 'draw_reset_clip', 0x4f0ca: 'draw_mode',
		0x5f8f6: 'color_pack', 0x5f90c: 'color_mask', 0x5f912: 'color_expand',
		0x58b64: 'display_pack', 0x58b68: 'display_expand', 0x58b6c: 'display_mask',
		0x4f456: 'draw_pack', 0x4f45a: 'draw_expand', 0x4f45e: 'draw_background', 0x4f480: 'draw_foreground',
		0x5e838: 'display_bitmap', 0x4f1a4: 'draw_bitmap',
		0x1aaf0: 'float_multiply',
		0x31560: 'double_add', 0x31648: 'double_subtract',
		0x5f5b2: 'truncate_double', 0x58810: 'reduce_angle', 0x384ec: 'sine_phase',
		0x2235c: 'float_to_double', 0x22578: 'double_to_float', 0x24ec4: 'int_to_float',
		0x24ed8: 'uint_to_float', 0x38190: 'int_to_double', 0x381a4: 'uint_to_double',
		0x9f12: 'fat_allocate', 0xa540: 'fat_create_entry',
		0x42bb4: 'spi_configure', 0x42bec: 'spi_enable', 0x42c00: 'spi_dma_request',
		0x42c10: 'spi_send', 0x42c14: 'spi_receive', 0x42c18: 'spi_flag', 0x249ce: 'spi_dma_mode',
		0x42c28: 'dma_reset', 0x42d18: 'dma_configure', 0x42d4e: 'dma_enable',
		0x42d62: 'dma_interrupts', 0x42d72: 'dma_flag',
		0xc3aa: 'file_sync', 0x2a248: 'fat_timestamp',
		0xa280: 'fat_find', 0xabcc: 'fat_component', 0xb088: 'fat_walk', 0x29da0: 'fat_convert', 0x29e1c: 'fat_upper',
		0x33e18: 'set_autolevel', 0x2f7f0: 'bed_integral_limits',
		0x9b94: 'fat_check_lock', 0x9c02: 'fat_take_lock', 0x9c84: 'fat_flush',
		0x9cd4: 'fat_sync', 0x9dd4: 'fat_get', 0x29d28: 'disk_initialize', 0x29d90: 'disk_control',
		0x3a7bc: 'sd_read_blocks', 0x3b148: 'sd_write_blocks',
		0x1e4b0: 'plan_ramps', 0x38918: 'floor_double', 0x24e38: 'double_to_int',
		0x42e68: 'error_location', 0x582f4: 'math_domain_error',
		0x19768: 'correction_enable', 0x197ca: 'correction_disable', 0x198e6: 'correction_report',
		0x3482c: 'apply_rotation', 0x348f0: 'undo_rotation', 0x349ac: 'reset_rotation', 0x15d7e: 'set_g92_offsets',
		0x14fbe: 'set_debug_level', 0x14fe6: 'toggle_debug_echo', 0x15012: 'toggle_debug_info',
		0x1503e: 'toggle_debug_errors', 0x1506a: 'toggle_debug_dry_run', 0x152a6: 'report_printer_mode',
		0x3059c: 'clear_heater_targets',
		0x22fe4: 'string_length', 0x23a66: 'string_append', 0x23ac8: 'string_copy',
		0x2301c: 'config_line', 0x230ae: 'config_int_line', 0x23148: 'config_float_line',
		0x231c8: 'warning_text', 0x23232: 'warning_line', 0x2335a: 'error_line',
		0x234e4: 'print_text', 0x23520: 'label_int', 0x23580: 'label_uint', 0x235c2: 'label_int_line',
		0x23644: 'label_uint_line', 0x23758: 'print_string', 0x2378c: 'print_int', 0x237b4: 'print_uint',
		0x23814: 'report_array', 0x238d0: 'print_float', 0x2ab90: 'buffer_write',
		0x31414: 'float_class', 0x38978: 'float_to_uint', 0x1ac4c: 'float_to_int', 0x3899c: 'floor_float',
		0x4efec: 'uart_enable', 0x4f000: 'uart_interrupt_enable', 0x4f030: 'uart_dma_enable',
		0x4f040: 'uart_write', 0x4f048: 'uart_read', 0x4f050: 'uart_flag', 0x4f05e: 'uart_clear',
		0x4f064: 'uart_pending', 0x4f0a2: 'uart_clear_pending', 0x2cb9e: 'serial_available',
		0x2cbb8: 'serial_read', 0x2cbde: 'serial_discard', 0x2cc00: 'serial_receive',
		0x2cc78: 'usart1_reset', 0x2cc8e: 'usart1_flush', 0x2ccaa: 'usart1_available',
		0x2ccbe: 'usart1_read', 0x2ccf0: 'usart1_receive', 0x72ea4: 'usart1_irq', 0x72ea8: 'usart3_irq',
		0x2a768: 'adc_clock_divider', 0x2a776: 'read_clocks', 0x2a7f2: 'ahb_clock', 0x2a804: 'apb2_clock',
		0x2a816: 'apb1_clock', 0x2a828: 'apb2_reset', 0x2a85c: 'gpio_configure', 0x2ab30: 'pin_remap',
		0x2ab28: 'gpio_set', 0x2ab2c: 'gpio_clear', 0xf344: 'pin_mode', 0xf400: 'nv_gpio_init',
		0x14d28: 'report_endstops', 0x14eb8: 'load_axis_settings', 0x14f10: 'clamp_destination', 0x15256: 'set_fan_duty',
		0x4d7fe: 'timer_enable', 0x4d812: 'timer_main_output', 0x4d828: 'timer_interrupt_enable',
		0x4d860: 'timer_prescaler', 0x4d866: 'timer_period_preload',
		0x4d87a: 'timer_preload_1', 0x4d888: 'timer_preload_2', 0x4d898: 'timer_preload_3', 0x4d8a6: 'timer_preload_4',
		0x2a3ba: 'tim3_irq', 0x2a3f6: 'tim5_irq', 0x2a412: 'tim6_irq', 0x2a42e: 'tim7_irq',
		0x4d8d0: 'exti_pending', 0x4d8e6: 'exti_clear', 0x2a468: 'exti1_irq', 0x2a44c: 'exti2_irq',
		0x2a490: 'exti3_irq', 0x2a4ac: 'exti9_5_irq', 0x2a4c8: 'exti15_10_irq',
		0x2a4e6: 'millis', 0x2a500: 'tick_count', 0x2a506: 'tick_difference', 0x22c9c: 'systick_service',
	},
	'F407': {
		0x14220: 'dispatch_g', 0x15444: 'dispatch_m', 0x168d8: 'dispatch_command',
		0x17704: 'survey_move', 0x19a62: 'survey_entry', 0x19be6: 'mesh_reset',
		0x19f94: 'survey', 0x1a190: 'z_correction', 0x1a344: 'mesh_edit', 0x1a488: 'mesh_list',
		0x1de6a: 'output', 0x1df12: 'report_suffix', 0x1df3a: 'report_prefix',
		0x20e44: 'ascii_parse', 0x21a92: 'nv_read', 0x21abe: 'nv_write', 0x27a50: 'g32_level',
		0x27d64: 'probe_start', 0x27e66: 'probe_end', 0x27f5c: 'probe_measure', 0x28acc: 'probe_restore',
	},
}
SELECTORS = {'F103': (0x113d6, 0x12ad6), 'F407': (0x1422e, 0x1544e)}
BRANCH = re.compile(r'b(?:eq|ne|cs|hs|cc|lo|mi|pl|vs|vc|hi|ls|ge|lt|gt|le)?|cbn?z')
LITERAL = re.compile(r'(\w+), \[pc(?:, #(-?\w+))?\]')

def word(raw, offset):
	return struct.unpack_from('<I', raw, offset)[0]

def number(text):
	return int(text.removeprefix('#'), 0)

def commands(md, raw, start, prefix):
	"""Follow the compiler's linear r0 selectors. Stop if the pattern changes."""
	cases = {}
	bias = limit = 0
	r1 = None
	for pc, _, mnemonic, args in md.disasm_lite(raw[start:start+1024], start):
		op = mnemonic.removesuffix('.w')
		if op == 'subs' and args.startswith('r0, '):
			bias += number(args.split(', ')[-1])
			limit = 0
		elif op == 'movw' and args.startswith('r1, #'):
			r1 = number(args.split(', ')[1])
		elif op == 'cmp' and (args.startswith('r0, #') or args == 'r0, r1' and r1 is not None):
			limit = r1 if args == 'r0, r1' else number(args.split(', ')[1])
		elif op == 'ldr' and not args.startswith('r0, ') and LITERAL.fullmatch(args):
			continue
		elif op in ('beq', 'bls'):
			for value in range(bias if op == 'bls' else bias+limit, bias+limit+1):
				cases[prefix+str(value)] = number(args)
		elif op == 'b':
			return cases, number(args)
		else:
			raise ValueError(f'Unrecognized {prefix} selector at {pc:#x}')
	raise ValueError(f'Incomplete {prefix} selector')

def push_lr(raw, pc):
	return 0 <= pc <= len(raw)-4 and (raw[pc+1] == 0xb5 or
		raw[pc:pc+2] == b'\x2d\xe9' and raw[pc+3] & 0x40)

def hints(md, raw, origin, start):
	# Follow plausible code pointers in data and calls in disconnected code.
	# A matching prologue reduces accidental hits. Neither pattern proves a function.
	for pc in range(start, len(raw)-3, 2):
		if pc % 4 == 0:
			pointer = word(raw, pc)
			target = pointer-origin-1
			if pointer & 1 and target >= start:
				if push_lr(raw, target):
					yield target, 'pointer_push'
				# GUI handlers often filter a message before they save LR.
				# Require the complete guard and an aligned Thumb pointer.
				elif raw[target:target+8] in (
						b'\x01\x68\x0c\x29\x00\xd1\x70\x47',
						b'\x01\x68\x0f\x29\x00\xd1\x70\x47',
						b'\x01\x68\x26\x29\x00\xd0\x70\x47'):
					yield target, 'pointer_event'
		if raw[pc+1] & 0xf8 == 0xf0 and raw[pc+3] & 0xd0 == 0xd0:
			for _, _, op, args in md.disasm_lite(raw[pc:pc+4], pc):
				if op == 'bl' and number(args)>=start and push_lr(raw, number(args)):
					yield number(args), 'bl_push'

def table(raw, pc, op, args, previous):
	# Only consume tables with a local unsigned upper bound on this index.
	if len(previous) >= 2 and previous[-1][0] == 'bhi' and previous[-2][0] == 'cmp':
		compare = previous[-2]
	elif (len(previous) >= 5 and previous[-5][0] == 'cmp' and previous[-4] == ('it', 'hi')
			and previous[-3][0] == 'b' and previous[-2] == ('push', '{lr}')
			and previous[-1] == ('sub', 'sp, #4')):
		# menu_clear saves LR and aligns SP after its conditional tail exit.
		# The decoder reads each instruction separately, so IT supplies HI.
		compare = previous[-5]
		if compare[1].startswith('sp, '):
			return []
	else:
		return []
	reg, bound = compare[1].split(', ', 1)
	if not bound.startswith('#') or ',' in bound:
		return []
	if args not in (f'[pc, {reg}]', f'[pc, {reg}, lsl #1]'):
		return []
	count = number(bound)+1
	width = 1 if op == 'tbb' else 2
	start = pc+4
	if start+count*width > len(raw):
		return []
	offsets = struct.unpack_from(f'<{count}' + ('B' if width == 1 else 'H'), raw, start)
	return [start+2*n for n in offsets]

def trace(md, raw, origin, roots, first=0):
	"""Decode only reachable paths. Preserve exits and indirect transfers explicitly."""
	work = deque(roots)
	sizes, flow, tables, literals = {}, {}, {}, {}
	while work:
		pc = work.popleft()
		predicated = 0
		previous = deque(maxlen=5)
		last_load = None
		while pc not in sizes and first <= pc < len(raw):
			insn = next(md.disasm_lite(raw[pc:pc+4], pc, count=1), None)
			if insn is None:
				break
			_, size, mnemonic, args = insn
			op = mnemonic.removesuffix('.w')
			sizes[pc] = size
			follow = pc+size
			edges = []
			load = None
			if op == 'ldr' and (match := LITERAL.fullmatch(args)):
				slot = ((pc+4) & ~3) + number(match[2] or '0')
				if 0 <= slot <= len(raw)-4:
					value = word(raw, slot)
					literals[pc] = (slot, value)
					if value & 1 and origin < value < origin+len(raw) and not predicated:
						load = (match[1], value-origin-1)
			if op == 'bl' or op == 'blx':
				dest = number(args) if args.startswith('#') else (
					last_load[1] if last_load and args == last_load[0] else None)
				edges = [('call', dest), ('next', follow)]
				# The F103 reset stub ends with BL to application_start.
				# It cannot return. Text and the RGB565 callback table
				# immediately follow the call in the same flash page.
				if origin == base and (pc, dest) == (0x73120, 0x73038):
					edges.pop()
				if dest is not None and first <= dest < len(raw):
					roots[dest].add('call')
			elif BRANCH.fullmatch(op):
				dest = number(args.split(', ')[-1])
				edges = [('branch', dest)]
				if op != 'b':
					edges.append(('next', follow))
				elif dest >= first and push_lr(raw, dest):
					roots[dest].add('branch_push')
			elif op in ('tbb', 'tbh'):
				targets = table(raw, pc, op, args, previous)
				if targets:
					tables[pc] = (op, targets)
					edges = [('case', t) for t in sorted(set(targets))]
				else:
					edges = [('indirect', None)]
			elif (op == 'bx' and args == 'lr' or op == 'pop' and 'pc' in args or
				op == 'ldr' and args.startswith('pc, [sp]')):
				edges = [('return', None)]
			elif op == 'bx' or args.startswith('pc, ') or op.startswith('ldm') and 'pc' in args:
				transfer = last_load if op == 'bx' and last_load and args == last_load[0] else load
				edges = [('branch', transfer[1])] if transfer else [('indirect', None)]
			elif op in ('udf', 'bkpt'):
				edges = [('trap', None)]
				# Continuing past the runtime debugger request repeats it.
				if origin == base and pc == 0x7265c and op == 'bkpt':
					edges.append(('next', follow))
			if edges:
				if predicated and ('next', follow) not in edges:
					edges.append(('next', follow))
				flow[pc] = edges
				for kind, dest in edges:
					if kind != 'next' and dest is not None and dest not in sizes:
						work.append(dest)
				if ('next', follow) not in edges:
					break
			previous.append((op, args))
			last_load = load
			predicated = len(op)-1 if op.startswith('it') else max(0, predicated-1)
			pc = follow
	return sizes, flow, tables, literals

def graph(sizes, flow, roots, names):
	leaders = set(roots)
	for edges in flow.values():
		leaders.update(t for _, t in edges if t is not None)
	blocks = {}
	start = None
	for pc in sorted(sizes):
		if start is None:
			start = pc
		end = pc+sizes[pc]
		if pc in flow or end in leaders or end not in sizes:
			edges = flow.get(pc, [('next', end)])
			blocks[start] = dict(start=start, end=end, site=pc, edges=edges)
			start = None
	functions = []
	for entry in sorted(roots):
		seen, calls, work = set(), [], [entry]
		while work:
			head = work.pop()
			if head in seen or head not in blocks:
				continue
			seen.add(head)
			block = blocks[head]
			for kind, dest in block['edges']:
				if kind == 'call':
					calls.append((block['site'], dest, 'call'))
				elif dest is not None:
					if dest in roots and dest != entry:
						calls.append((block['site'], dest, 'tail_candidate'))
					else:
						work.append(dest)
		functions.append(dict(entry=entry, name=names.get(entry), evidence=sorted(roots[entry]),
			blocks=sorted(seen), calls=sorted(calls)))
	return functions, list(blocks.values())

def coverage(length, nvec, first, sizes, tables, literals, fragment_sizes):
	flags = bytearray(length)
	def mark(start, size, flag):
		for i in range(start, start+size):
			flags[i] |= flag
	mark(0, nvec*4, 1)
	mark(nvec*4, first-nvec*4, 16)
	for pc, size in sizes.items():
		mark(pc, size, 2)
	for pc, size in fragment_sizes.items():
		mark(pc, size, 32)
	for op_pc, (op, targets) in tables.items():
		mark(op_pc+4, len(targets)*(1 if op == 'tbb' else 2), 4)
	for slot, _ in literals.values():
		mark(slot, 4, 8)
	kinds = {0: 'unknown', 1: 'vectors', 2: 'code', 4: 'table', 8: 'literal', 16: 'opaque', 32: 'fragment'}
	totals, ranges = Counter(), []
	for run in re.finditer(rb'(.)\1*', flags, re.DOTALL):
		kind = kinds.get(flags[run.start()], 'conflict')
		totals[kind] += run.end()-run.start()
		ranges.append((run.start(), run.end(), kind))
	return dict(totals), ranges

def config_fragments(md, raw, origin):
	# All three blocks require an existing stack frame. Limit this separate
	# walk to the visible tail so it cannot produce extra function candidates.
	names = {0x8004: 'config_address_tail', 0x8084: 'config_line_tail', 0x9538: 'config_finish_file'}
	roots = {pc: {'fragment'} for pc in names}
	sizes, flow, tables, literals = trace(md, raw[:0x956a], origin, roots, 0x8004)
	if tables or roots.keys() != names.keys():
		raise ValueError("Unexpected settings parser boundary")
	fragments, blocks = graph(sizes, flow, roots, names)
	for fragment in fragments:
		fragment['calls'] = [(p, t, 'continuation' if t in names else k)
			for p, t, k in fragment['calls']]
		fragment['exits'] = [(b['site'], dest) for b in blocks if b['start'] in fragment['blocks']
			for kind, dest in b['edges'] if kind == 'branch' and dest is not None and dest < 0x8000]
	return fragments, blocks, sizes, literals

def analyze(raw, board):
	origin, nvec = (base, 76) if board == 'F103' else (f4base, 98)
	# Record the identity of the input file. Keep only the vectors and
	# mapped application in the byte buffer available to disassembly.
	identity = sha(raw)
	first = 0x8000 if board == 'F103' else 4*nvec
	if board == 'F103':
		raw = raw[:4*nvec] + bytes(first-4*nvec) + raw[first:]
	md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
	roots = defaultdict(set)
	vectors = []
	for i in range(1, nvec):
		target = word(raw, 4*i)
		if target:
			if not target & 1 or not origin <= target < origin+len(raw):
				raise ValueError(f'Invalid vector {i}')
			roots[target-origin-1].add('vector')
		vectors.append(target-origin-1 if target else None)
	names = {vectors[0]: 'reset_handler', **ANCHORS[board]}
	for entry in names:
		roots[entry].add('anchor')
	for entry, evidence in hints(md, raw, origin, first):
		if entry >= first:
			roots[entry].add(evidence)
	cases, defaults = {}, {}
	for prefix, start in zip('GM', SELECTORS[board]):
		found, defaults[prefix] = commands(md, raw, start, prefix)
		cases.update(found)
	sizes, flow, tables, literals = trace(md, raw, origin, roots, first)
	functions, blocks = graph(sizes, flow, roots, names)
	fragments, parts, pieces = [], [], {}
	if board == 'F103':
		fragments, parts, pieces, slots = config_fragments(md, raw, origin)
		literals.update(slots)
	totals, ranges = coverage(len(raw), nvec, first, sizes, tables, literals, pieces)
	loads = [(k, *literals[k]) for k in sorted(literals)]
	return dict(board=board, base=origin, size=len(raw), sha256=identity, initial_sp=word(raw, 0),
		vectors=vectors, commands=cases, defaults=defaults, coverage=totals, ranges=ranges,
		fragments=fragments, fragment_blocks=parts,
		functions=functions, blocks=blocks, tables=[(k, *tables[k]) for k in sorted(tables)],
		literals=loads, ram=ram_fields.index(board,loads))

def query(report, token):
	"""Show call sites for a command, a known function or an exact file offset."""
	if found := ram_fields.query(report,token):
		yield from found
		return
	functions = {f['entry']: f for f in report['functions']}
	functions.update((f['entry'], f) for f in report.get('fragments', []))
	by_name = {f['name']: f['entry'] for f in functions.values() if f['name']}
	blocks = {b['start']: b for b in report['blocks']}
	blocks.update((b['start'], b) for b in report.get('fragment_blocks', []))
	cases = report['commands']
	def label(offset):
		if offset is None:
			return 'indirect'
		name = functions.get(offset, {}).get('name')
		return f'{offset:#x} {name}' if name else f'{offset:#x}'
	if token.upper() in cases:
		target = cases[token.upper()]
	elif token in by_name:
		target = by_name[token]
	elif re.fullmatch('0x[0-9a-fA-F]+', token) and int(token, 16) < report['size']:
		target = int(token, 16)
	else:
		raise ValueError(f"{report['board']} has no entry for {token}")
	yield f"{report['board']} {token} at {target:#x}, flash {report['base']+target:#x}"
	if 'fragment' in functions.get(target, {}).get('evidence', []):
		yield '  Partial block with inherited registers and stack'
		for site, dest in functions[target]['exits']:
			yield f'  {site:#x} external branch to {dest:#x}'
	for f in functions.values():
		for site, dest, kind in f['calls']:
			if dest == target:
				yield f"  from {label(f['entry'])} at {site:#x} ({kind})"
	for site, slot, value in report['literals']:
		if target == slot or report['base']+target == value:
			yield f'  literal at {slot:#x} loaded from {site:#x} = {value:#x}'
	# Stop at another command case or function. Shared cleanup is still reachable.
	boundaries = set(cases.values()) | set(functions)
	seen, pending = set(), [target]
	while pending:
		head = pending.pop()
		if head in seen or head not in blocks:
			continue
		seen.add(head)
		block = blocks[head]
		for kind, dest in block['edges']:
			if kind == 'call' or dest in functions and dest != target:
				yield f"  {block['site']:#x} {kind} to {label(dest)}"
			elif dest is not None and dest not in boundaries:
				pending.append(dest)

def main():
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument('directory', type=Path, help='Directory with the matching Q5.zip')
	parser.add_argument('--board', choices=ANCHORS)
	parser.add_argument('--find', help='Show call sites for a command, name or 0x file offset')
	args = parser.parse_args()
	for info in source:
		board = info[3]
		if args.board and args.board != board:
			continue
		report = analyze(stock(args.directory, info), board)
		OUT.mkdir(exist_ok=True, parents=True)
		path = OUT / (board+'.json')
		path.write_text(json.dumps(report, separators=(',', ':'))+'\n', encoding='utf-8', newline='\n')
		print(path, len(report['functions']), 'entries,', len(report['blocks']), 'blocks,',
			len(report['commands']), 'selector cases, bytes:', report['coverage'])
		if args.find:
			try:
				print(*query(report, args.find), sep='\n')
			except ValueError as exc:
				parser.error(str(exc))

if __name__ == '__main__':
	main()

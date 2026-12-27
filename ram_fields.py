"""Observed RAM locations. Numeric addresses are specific to these two application hashes."""

from collections import Counter

# Use a label alone for a structure or an array with a partially known layout.
# Scalar types describe actual ARM loads and stores, not a recovered source ABI.
FIELDS = {
	"F103": {
		0x20000000: ("label", "movement_queue"),
		0x20000cd8: ("u32", "active_queue_entry"),
		0x20000cdc: ("u32", "queue_write_index"),
		0x20000ce0: ("u32", "queued_count"),
		0x20000ce4: ("u32", "queue_read_index"),
		0x20000cfc: ("u32", "active_delta_segment"),
		0x20001324: ("label", "extruder_0"),
		0x20001354: ("label", "hotend_controller"),
		0x2000135c: ("f32", "hotend_temperature"),
		0x20001360: ("f32", "hotend_target"),
		0x200016cc: ("label", "bed_controller"),
		0x200016d4: ("f32", "bed_temperature"),
		0x200016d8: ("f32", "bed_target"),
		0x20001724: ("label", "heater_table"),
		0x20001745: ("u8", "autotune_channel"),
		0x20001748: ("u32", "active_extruder"),
		0x20001974: ("label", "menu_text_buffer"),
		0x20001f18: ("label", "motion_state"),
		0x20001f40: ("u8", "correction_enabled"),
		0x20001f44: ("label", "steps_per_mm"),
		0x20001f54: ("label", "mm_per_step"),
		0x20001fa4: ("label", "planned_position"),
		0x20001fac: ("i32", "planned_z_steps"),
		0x20001fb4: ("label", "destination_steps"),
		0x20001fe0: ("label", "planned_towers"),
		0x20001ff0: ("label", "current_mm"),
		0x20001ffc: ("label", "last_command_mm"),
		0x20002014: ("label", "stepper_position"),
		0x2000201c: ("i32", "probe_tower_steps"),
		0x20002024: ("u8", "motion_flags"),
		0x20002048: ("u32", "step_interval"),
		0x20002050: ("label", "rod_lengths_squared"),
		0x2000205c: ("f32", "radius_squared"),
		0x20002068: ("label", "tower_positions"),
		0x20002080: ("i32", "remaining_probe_steps"),
		0x2000209c: ("i32", "maximum_z_steps"),
		0x200020a8: ("i32", "minimum_z_steps"),
		0x200020bc: ("f32", "z_length_mm"),
		0x200020cc: ("i32", "flow_percent"),
		0x20002100: ("u32", "stable_endstops"),
		0x20002104: ("u32", "previous_endstops"),
		0x20002108: ("u32", "latched_endstops"),
		0x20002300: ("label", "level_ui"),
		0x20002440: ("label", "command_queue"),
		0x200024b8: ("u32", "fatal_reason"),
		0x200028a0: ("u32", "menu_command_cursor"),
		0x200090e0: ("label", "sd_file"),
		0x20009308: ("label", "sd_volume"),
		0x20009a28: ("label", "eeprom_mirror"),
		0x20009d50: ("f32", "probe_height_mm"),
		0x20009d54: ("f32", "probe_speed"),
		0x20009f6e: ("label", "original_mesh"),
		0x2000a448: ("label", "printer_config"),
		0x2000a44c: ("u8", "drive_mode"),
		0x2000a504: ("u8", "probe_enabled"),
		0x2000a505: ("u8", "plane_method"),
		0x2000a530: ("f32", "plane_grid_size"),
		0x2000a5a4: ("label", "derived_config"),
		0x2000a5b8: ("u8", "adc_channel_count"),
		0x2000a5d8: ("u8", "heater_count"),
		0x2000a622: ("u8", "delta_queue_enabled"),
		0x2000b3a8: ("label", "file_locks"),
		0x2000b3c8: ("u32", "drive_1_volume"),
		0x2000ba5c: ("label", "command_service"),
		0x2000bab0: ("label", "step_timer"),
		0x2000cc49: ("u8", "heater_pwm_phase"),
		0x2000cd0c: ("label", "rotation_matrix"),
		0x2000cd84: ("label", "filtered_adc"),
		0x2000cda8: ("u8", "g333_active"),
		0x2000ce08: ("label", "pwm_duty"),
		0x2000ce30: ("label", "adc_samples"),
		0x2000ce80: ("label", "idle_menu_text"),
		0x2000ce86: ("u8", "heater_update_due"),
	},
	"F407": {
		0x20000908: ("label", "mm_per_step"),
		0x20007fdc: ("label", "eeprom_mirror"),
		0x20008a00: ("u8", "drive_mode"),
		0x2000b93c: ("label", "steps_per_mm"),
	}
}


def index(board,literals):
	counts = Counter(value for _,_,value in literals)
	return [dict(address=addr,name=name,type=kind,direct_loads=counts[addr])
		for addr,(kind,name) in sorted(FIELDS[board].items())]


def query(report,token):
	for row in report["ram"]:
		if token.lower() in (row["name"],hex(row["address"])):
			text = [f"{report['board']} {row['name']} at {row['address']:#x}, {row['type']}"]
			text.extend(f"  literal at {slot:#x} loaded from {site:#x}"
				for site,slot,value in report["literals"] if value==row["address"])
			text.append(f"  {row['direct_loads']} direct address loads. Base plus offset accesses are separate.")
			return text
	return None

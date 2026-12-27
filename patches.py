"""F103 community patch. All offsets here are physical offsets in the stock file."""


# Leave the bootloader, interrupt vectors, stock settings importer and drivers intact.
FILE_API = {"file_open": 0xb1d0, "file_read": 0xb938, "file_close": 0xc490}
MENU = {"menu_resume": 0x25b90, "menu_return": 0x25baa}
# Seven repeated plane search blocks leave room for the common limit and
# movement functions. The original loads of the saved tower pointer stay.
PLANE = {
	"plane_a": (0x31c28, 0x31c68, "bounded_drop"),
	"plane_b": (0x31f50, 0x31f8a, "start_drop check_menu"),
	"plane_c": (0x3226c, 0x322ac, "drop_distance menu_error"),
	"plane_d": (0x32ae0, 0x32b20, "probe_floor"),
	"plane_e": (0x32d94, 0x32dd4, "cancel_level"),
	"plane_f": (0x33048, 0x33088, "safe_start"),
	"plane_g": (0x33300, 0x33340, ""),
}
DOWN = {"drop_4": 0x32782, "drop_measure": 0x341ea}
COMMAND_EXIT = 0x11cbe
PROBE = {"probe_move": 0x1ac90, **{name+"_return": end for name,(_,end,_) in PLANE.items()}}
EXTENSION = 0x73418
LIMIT = 0x737a0  # Last byte plus one for the previous F103 GRID10 image.
NAME = "build/F103-community"


def regions(stock_slots, delta):
	# Keep each original entry address. Move helpers into the free space
	# after the replacement routines to stay on the last stock flash page.
	placement = {
		"adjust": "adjust sample_at sample9",
		"capture": "capture preflight lookup report ready valid storemap check configured menu_gate",
		"point": "point interpolate previous about menu_abort",
	}
	slots = [(0x11c94, 0x11c98, "survey_error"), (0x139c8, 0x139cc, "query_call")]
	slots.append((0x11ca0, 0x11ca4, "level_error"))
	slots.extend([
		(0x11b66, 0x11b6a, "latch_probe"),
		(0x11c9c, 0x11ca0, "latch_level"),
		(0x29b58-delta, 0x29b5a-delta, "skip_recovery_move"),
		(0x29b84-delta, 0x29b86-delta, "stop_heaters"),
	])
	for lo, hi, names in stock_slots:
		first = names.split()[0]
		if first == "reset_call":
			# Preserve the original caller. Redirect the reset entry itself.
			lo,hi = 0x198fa-delta,0x19900-delta
		elif first == "hardware":
			lo = 0x19e2c - delta
		elif first == "probes":
			hi = 0x19e2c - delta
		slots.append((lo, hi, placement.get(first, names)))
	# Remainder of the original reset routine and its inline message.
	slots.append((0x19900-delta, 0x19930-delta, "checked_floor"))
	slots.append((0x25b8c-delta, 0x25b90-delta, "menu_call"))
	slots.append((0x1a7f0-delta, 0x1aaaa-delta, "legacy_list legacy_axis list lookup10 put"))
	for name,(lo,hi,helper) in PLANE.items():
		slots.append((lo-delta, hi-delta, name+" "+helper))
	for name,off in DOWN.items():
		slots.append((off-delta, off+4-delta, name))
	slots.append((EXTENSION-delta, LIMIT-delta, "logical"))
	return slots

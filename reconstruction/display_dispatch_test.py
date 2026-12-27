"""Check the panel action handler with synthetic edits, motion, heater and timing services."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack
from unittest.mock import patch

from display_confirm import ACTIONS
from display_images import stack
from display_leveling import UI, menu_fixture
from display_print_test import bits, ACTIVE, TOOL, TOOLS, BED, BED_TARGET
from machine import FLASH, require

FLAGS, AXES, STEPS, MACHINE = 0x200027e8, 0x20001ff0, 0x20001f44, 0x2000a448
NOW = 0xffffea90
SERVICES = {
	"millis": 0, "relative_move": 7, "report_position": 1, "save_resume_position": 0, "probe_move": 8,
	"home_axes": 3, "home_cartesian": 3, "level_point": 1, "level_raise": 1, "level_lower": 1,
	"level_record": 3, "set_hotend_target": 4, "set_bed_target": 2, "set_fan": 2, "set_speed": 1,
	"set_flow": 1, "set_g92_offsets": 3, "update_current_position": 1, "update_kinematics": 0,
	"toggle_debug_echo": 0, "toggle_debug_info": 0, "toggle_debug_errors": 0, "toggle_debug_dry_run": 0,
	"output": 1, "report_suffix": 3, "label_int_line": 2, "settings_store": 1, "stop_machine": 1,
	"m112_notify": 0, "m112_callback": 0, "select_extruder": 1, "move_to_real": 6, "wait_motion": 0
}

# Actions 1016 and 1017 transfer to the excluded prefix.
SUPPORTED = (*range(100, 114), *range(1004, 1009), 1014, 1015, *range(1018, 1025),
	*range(1032, 1040), *range(1041, 1057), *range(1058, 1072), 1073, *range(1079, 1085),
	1091, 1092, 1093, *range(1095, 1102), 1106, *range(1108, 1113), 1121, 1122, 1123,
	1128, 1129, 1130, 1150, 1151, 1152, 1153, 4012, *range(5000, 5013))


@contextmanager
def dispatch(pair):
	run = pair.original.run

	def seed(entry, argv, registers, *args):
		if entry == FLASH+0x4f5e8:
			registers = list(registers)
			registers[4] = argv[2] & 0xffffffff
			argv = argv[:2]
		return run(entry, argv, registers, *args)

	def move(m, *args):
		m.events.append(("relative_move", *args, *stack(m, 3), m.read(0x20002025, 1),
			*(m.read(FLAGS+8+4*i) for i in range(3))))

	def select(m, tool, *_):
		m.events.append(("select_extruder", tool))
		m.write(ACTIVE, TOOL+tool*0x100)

	def toggle(m, *_):
		m.events.append(("toggle_debug_dry_run",))
		m.write(0x20002027, m.read(0x20002027, 1) ^ 8, 1)

	with menu_fixture(pair, SERVICES) as result, patch.object(pair.original, "run", seed):
		result["millis"] = NOW
		pair.mock("relative_move", move)
		pair.mock("select_extruder", select)
		pair.mock("toggle_debug_dry_run", toggle)
		yield


def invoke(pair, action, delta):
	pair.write(FLAGS+4, 0x11111111)
	pair.call("ui_action", 0x2000bea0, action, delta)
	require(pair.original.events[-1] == ("millis",))
	require(pair.original.read(FLAGS+4) == (NOW+30000) & 0xffffffff)
	return pair.original.events


def setup(pair, scenario):
	pair.write(MACHINE+4, 3 if scenario % 2 else 1, 1)
	pair.write(MACHINE+0x6c, pack("<ff", 261.75, 120.5))
	pair.write(TOOLS, bytes(((0, 1, 2, 3, 255)[scenario % 5], (0, 1, 2)[scenario % 3])))
	pair.write(ACTIVE, TOOL)
	for i in range(3):
		pair.write(TOOL+i*0x100, i, 1)
		pair.write(TOOL+i*0x100+56, bits((25.25, 35.5, 45.75)[scenario % 3]))
	pair.write(STEPS, pack("<4f", 80.125, 99.875, 400, 123.5))
	pair.write(0x20001fc4, pack("<7f", 30, 42, 3.125, 11, 120, 115, 10))
	pair.write(AXES, pack("<3f", 5, -12, 208))
	pair.write(0x200020ac, pack("<6f", 30, -30, 50, -50, 210, 0))
	pair.write(UI+0x40, pack("<6f", 212, 199, 61, 190, 185, 46))
	pair.write(UI+0x6c, scenario % 2, 1)
	pair.write(UI+0x80, bits(-2.5))
	pair.write(UI+0x214, bits(0.375))
	pair.write(0x20009a24, scenario % 2, 1)
	pair.write(0x2000a5d5, 2, 1)
	pair.write(0x2000ce0a, 105, 1)
	pair.write(0x20002027, 8*(scenario % 2), 1)
	pair.write(0x20002023, scenario % 3, 1)


def all_actions(pair):
	require(len(set(SUPPORTED)) == 113)
	for scenario, delta in enumerate((-100, -1, 0, 1, 100, -11, 255, -256, 2, 99, -42, 3)):
		setup(pair, scenario)
		for action in SUPPORTED:
			invoke(pair, action, delta)
	for unknown in (-1, 0, 1, 99, 114, 1003, 1009, 1040, 1057, 1072, 1154, 4011, 5013, 65535):
		require(invoke(pair, unknown, 47) == [("millis",)])


def axis_limits(pair):
	setup(pair, 3)
	values = (-48, -1.02, -1.005, -1, -0.995, -0.991, -0.99, -0.875, 0,
		9.97, 9.99, 9.997, 10, 10.01, 10.5)
	for axis, position, distance in product(range(3), values, (-3, -0.025, 0, 0.125, 3)):
		pair.write(0x200020ac+8*axis, pack("<2f", 10, -1))
		pair.write(AXES+4*axis, bits(position))
		pair.write(UI+0x80, bits(distance))
		pair.write(FLAGS+8+4*axis, 0)
		events = invoke(pair, 1005+axis, 47)
		require([e[0] for e in events[-3:]] == ["report_position", "save_resume_position", "millis"])
		if position == -1 and distance == -3:
			require(events[0][0] == "relative_move" and events[0][axis+1] == 0)
			require(pair.original.read(FLAGS+8+4*axis) & 0x80000000)
		if position == 10.5:
			require(len(events) == 3)
	for direction, old, lift in product((5008, 5009), range(25), (0, 1, 2)):
		pair.write(FLAGS+1, bytes((old, lift)))
		events = invoke(pair, direction, 0)
		require(pair.original.read(FLAGS+1, 1) not in (0, 4, 20, 24))
		require((events[0][0] == "move_to_real") == (lift == 1))


def float_fields(pair):
	fields = {1038: 0x200020d0, 1039: 0x200020d4, 1058: TOOL+76, 1059: TOOL+80,
		1060: TOOL+84, 1065: TOOL+16, 1066: TOOL+28, 1067: TOOL+24, 1068: TOOL+32}
	for action, address in ((1032, 0x20001f64), (1035, 0x20001f74), (1041, 0x20001fd4),
			(1044, 0x20001fc4), (1047, STEPS)):
		fields.update({action+i: address+i*4 for i in range(3)})
	numbers = (-1000, -0.1, 0, 0.1, 0.2, 1, 1.1, 4, 5, 9.75, 12.35, 99.9, 100,
		200, 999, 1000, 9999, 10000, 99999, 100000)
	for scenario in (2, 3):
		setup(pair, scenario)
		for (action, address), old, delta in product(fields.items(), numbers, (-3, -1, 0, 1, 3)):
			pair.write(address, bits(old))
			invoke(pair, action, delta)


def integer_fields(pair):
	setup(pair, 3)
	fields = {1061: (TOOL+73, 1), 1062: (TOOL+72, 1), 1063: (TOOL+4, 4), 1064: (TOOL+8, 4),
		1069: (TOOL+51, 1), 1070: (TOOL+40, 2), 1071: (TOOL+88, 1), 1100: (TOOL+42, 2),
		1101: (TOOL+44, 2), 1055: (0x200020c8, 4), 1096: (0x200020cc, 4), 1111: (0x2000202e, 2),
		1056: (0x20000ccc, 4), 1112: (0x20000cc8, 4)}
	numbers = (-100001, -99999, -32768, -126, -1, 0, 1, 3, 25, 99, 100, 126, 127,
		255, 261, 500, 999, 1001, 32767, 59999, 60000, 99999, 100000, 10080999, 0xfffffffe)
	for (action, (address, size)), old, delta in product(fields.items(), numbers, (-257, -2, -1, 0, 1, 257)):
		pair.write(address, old % (1 << (size*8)), size)
		invoke(pair, action, delta)


def temperatures(pair):
	setup(pair, 3)
	pair.write(BED, 1, 1)
	for action, old, delta in product((1121, 1122, 1123), (-15.5, 0, 1, 2, 55.25, 121, 260, 302),
			(-25, -1, 0, 1, 25)):
		pair.write((BED_TARGET, 0x20001360, 0x200013fc)[action-1121], bits(old))
		events = invoke(pair, action, delta)
		if old == 0 and delta == 1:
			require(events[0][1] == 0)
	for action, temp in product((1128, 1129), (-10.75, 0, 0.49, 0.5, 0.75, 149.5)):
		pair.write(TOOL+(action-1128)*0x100+56, bits(temp))
		invoke(pair, action, 0)
		require(pair.original.read(UI+52+4*(action-1128)) == bits(temp+(temp in (0.5, 0.75, 149.5))))


def extreme_inputs(pair):
	setup(pair, 4)
	pair.write(TOOLS, 2, 1)
	for action, address in ((1032, 0x20001f64), (1038, 0x200020d0), (1039, 0x200020d4),
			(1041, 0x20001fd4), (1047, STEPS), (1058, TOOL+76), (1059, TOOL+80), (1060, TOOL+84),
			(1065, TOOL+16), (1066, TOOL+28), (1067, TOOL+24), (1068, TOOL+32), (1128, TOOL+56),
			(1122, 0x20001360)):
		for old, delta in product((0x7f800000, 0xff800000, 0x7f800080, 0x7fc00000, 0xffffffff,
				0x80000000, 0, 1, 0x80000123, 0x47c34f81), (-1, 0, 1, -0x80000000, 0x7fffffff)):
			pair.write(address, old)
			invoke(pair, action, delta)
	for action, address, size in ((1061, TOOL+73, 1), (1069, TOOL+51, 1), (1070, TOOL+40, 2),
			(1100, TOOL+42, 2), (1101, TOOL+44, 2), (1055, 0x200020c8, 4), (1096, 0x200020cc, 4),
			(1112, 0x20000cc8, 4)):
		for old, delta in product((0, 1, 100, 200, 65535, 0x80000000, 0xffffffff),
				(-1, 0, 1, -0x80000000, 0x7fffffff)):
			pair.write(address, old % (1 << (8*size)), size)
			invoke(pair, action, delta)
			if action == 1100 and old == 200 and delta == -0x80000000:
				require(pair.original.read(address, 2) == 200)


def queued(pair):
	setup(pair, 3)
	# Exercise the complete call chain for actions independent of R4.
	for action in (100, 112, 1014, 1021, 1079, 1080, 1092, 1108, 1129, 1153, 5007, 5012):
		pair.write(ACTIONS+40, bytes((19, 0)))
		pair.write(ACTIONS+38, action, 2)
		pair.call("poll_ui_event")
		require(pair.original.read(ACTIONS+40, 1) == 0)
		require(pair.original.events[-1] == ("millis",))


def verify(pair):
	pair.reset(Random(0x4f5e8).randbytes(65536))
	with dispatch(pair):
		all_actions(pair)
		axis_limits(pair)
		float_fields(pair)
		integer_fields(pair)
		temperatures(pair)
		extreme_inputs(pair)
		queued(pair)

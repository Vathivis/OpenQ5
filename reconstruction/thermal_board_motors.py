"""Identify direction, enable, secondary driver and homing settings on reset."""
from pathlib import Path
from struct import pack

from machine import REGS, require
from thermal_board_axes import TOOLS
from thermal_board_config import Field, SettingsRecord, RAM, UI, before_reader, check_names, check_values, match, stored
from thermal_board_test import ROOM, h

REFERENCE = Path(__file__).with_name("thermal_board_motors.tsv")
ENABLE = (49, 13, 34, 29)
DIRECTION = (51, 35, 30, 26)
E = 0x40011800
B = 0x40010c00
D = 0x40011400
PORTS = ((E, 4), (E, 1), (B, 8), (B, 3), (E, 2), (B, 9), (B, 4), (D, 3))
ORDERS = ("xyz", "xzy", "yxz", "yzx", "zxy", "zyx")


def outputs():
	for i, name in enumerate(("X", "Y", "Z", "EXT0", "EXT1")):
		invert = f"INVERT_{name}_DIR" if i < 3 else name+"_INVERSE"
		yield Field(invert, 0x6d9d0+16*i, 0x292+i, 0x6a0+4*i, "B", "flag",
			(1, 0, 1, 1, 1)[i], int(i >= 3), (0, 1, 0, 1, 0)[i])
		tool = TOOLS+0x9c*(i-3)+0x15 if i >= 3 else None
		yield Field(name+"_ENABLE_ON", 0x6e100+16*i, 0x315+i, 0x6c4+4*i, "B", "level",
			0, 0, (1, 0, 1, 0, 1)[i], tool)
	for i, name in enumerate("XYZ"):
		yield Field(name+"_HOME_DIR", 0x6da30+12*i, 0x298+i, 0x6b8+4*i, "b", "direction",
			-1, 1, (-1, 1, -1)[i])
		yield Field(f"FEATURE_TWO_{name}STEPPER", 0x6e270+24*i, 0x33d+i, 0x78c+4*i,
			"B", "flag", 0, 0, (1, 0, 1)[i])


FIELDS = (
	*outputs(),
	Field("HOMING_ORDER", 0x6da20, 0x297, 0x6b4, "B", "code", 1, 1, 6),
	Field("STEPPER_HIGH_DELAY", 0x6df6c, 0x310, 0x73c, "I", "loop count", 0, 0, 2),
)


def check_profile(directory):
	check_values(directory, FIELDS)


def observe(b):
	def write(cpu, pc, width, user):
		pin = cpu.reg_read(REGS[0])
		if pin in ENABLE+DIRECTION or pin == 0xffffffff:
			b.m.events.append(("motor", pin, cpu.reg_read(REGS[1])))

	def home(cpu, pc, width, axis):
		b.m.events.append(("home", axis))

	b.at(b.entries["q5_pin_write"], write)
	for axis in "xyz":
		b.at(b.entries["q5_home_"+axis], home, axis)
	b.u.ctl_flush_tb()


def writes(t, levels, secondary=0):
	selected = ENABLE+DIRECTION
	events = t.m.events
	actual = [(p, v) for kind, p, v in (e for e in events if e[0] == "motor") if p != 0xffffffff]
	require(actual == list(zip(selected, levels)), actual, levels)
	require(sum(e[:2] == ("motor", 0xffffffff) for e in events) == secondary)
	# Match the callback arguments against real set/clear writes.
	for (port, bit), level in zip(PORTS, levels):
		require(("write", port+(0x10 if level else 0x14), 4, 1 << bit) in events, hex(port), bit, level)


def motion(t, values):
	for unit in t.boards:
		observe(unit)
	enable = tuple(values[name+"_ENABLE_ON"] for name in ("X", "Y", "Z", "EXT0"))
	direction = tuple(values[f"INVERT_{axis}_DIR"] for axis in "XYZ")+(values["EXT0_INVERSE"],)
	home = [values[axis+"_HOME_DIR"] for axis in "XYZ"]
	doubled = [values[f"FEATURE_TWO_{axis}STEPPER"] for axis in "XYZ"]
	# Invalid secondary pins still reach the pin writer for each rising
	# step, each clear on all three axes and the direction selection.
	extra = sum(flag*(1+pulses+30) for flag, pulses in zip(doubled, (10, 20, 30)))
	require(not t.control(744, ROOM))
	reply = t.send("M360")
	for axis, sign in zip("XYZ", home):
		require(f"Config:{axis}HomeDir:{sign}\r\n".encode() in reply)
	for forward, cmd in ((1, "G1 X1 Y2 Z3 E1 F600"), (0, "G1 X0 Y0 Z0 E0 F600")):
		require(not t.send(cmd) and t.pulses() == (10, 20, 30, 10))
		writes(t, enable+tuple(forward ^ flag for flag in direction), extra)
	t.send("M84")
	writes(t, tuple(1-x for x in enable))
	answer = t.send("G28")
	order = "".join(e[1] for e in t.m.events if e[0] == "home")
	require(order == ORDERS[values["HOMING_ORDER"]-1], order)
	x, y, z = (size if sign > 0 else 0 for sign, size in zip(home, (3, 5, 7)))
	require(f"X:{x}.00 Y:{y}.00 Z:{z}.000 E:0.0000\r\n".encode() in answer, answer)
	require(t.pulses() == (x*10, y*10, z*10, 0), t.pulses())
	require(not t.m.read(h.DUTY, 2))


def inspect(t, values, tools):
	for f in FIELDS:
		data = f.packed(values[f.key])
		require(t.m.cpu.mem_read(UI+f.ui, len(data)) == data, f.key)
		if f.live is not None and (tools > 1 or f.key.startswith("EXT0")):
			match(t.unit.before_load, f.live, data, f.key, RAM)
			require(t.m.read(f.live, 1) == values[f.key])


def verify(sections, entries, raw=None, offsets=None, update=False):
	check_names(raw, FIELDS)
	record = SettingsRecord(sections, entries, raw, offsets)
	values = {f.key: f.sample for f in FIELDS}
	changes = [(f.ui, f.packed(values[f.key])) for f in FIELDS]
	# No homing switches are fitted in this synthetic input. The six
	# permutations execute the real seeks and final move without waiting
	# for a contact. Switch behavior is covered separately in 78.
	changes.extend(((0x228, pack("<4f", 10, 10, 10, 10)), (0x29c, pack("<3f", 3, 5, 7)),
		(0x2ba, bytes(6))))
	t = record.boot("input", updates=changes)
	before_reader(t, FIELDS, {f.key: f.default for f in FIELDS}, False)
	inspect(t, values, 1)
	motion(t, values)
	original = bytearray(t.unit.eeprom)
	for i in range(6):
		original[0x6fc+4*i] = 0
	for order in range(1, 6):
		values = {f.key: f.profile for f in FIELDS}
		if order > 1:
			for i, axis in enumerate("XYZ"):
				values[axis+"_HOME_DIR"] = 1 if order & (1 << i) else -1
				values[axis+"_ENABLE_ON"] = (order >> i) & 1
				values[f"INVERT_{axis}_DIR"] = (order >> (2-i)) & 1
			values["EXT0_ENABLE_ON"] = order%2
			values["EXT0_INVERSE"] = 1-order%2
			values["FEATURE_TWO_YSTEPPER"] = 1
			values["STEPPER_HIGH_DELAY"] = 1
		values["HOMING_ORDER"] = order
		image = stored(original, FIELDS, values)
		t = record.boot(f"order {order}", image, fill=0xff)
		before_reader(t, FIELDS, values, True)
		inspect(t, values, 1)
		require(t.unit.eeprom == image and not t.unit.calls["nv_write"])
		motion(t, values)
		require(t.unit.eeprom == image)
	# With two tools, the later visible setup clears the second X and Y
	# driver requests, but leaves the Z flag and both tool levels intact.
	for axis in "XYZ":
		values[f"FEATURE_TWO_{axis}STEPPER"] = 1
	values["EXT1_ENABLE_ON"] = 1
	original[0x698] = 2
	t = record.boot("two tools", stored(original, FIELDS, values))
	before_reader(t, FIELDS, values, True)
	values.update(FEATURE_TWO_XSTEPPER=0, FEATURE_TWO_YSTEPPER=0)
	inspect(t, values, 2)
	require(t.m.read(TOOLS+0x9c+0x14, 1) == 255)
	return record.finish(REFERENCE, update)


def self_test(sections, entries):
	return verify(sections, entries)

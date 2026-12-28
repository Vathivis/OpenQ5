"""Check the printer startup sequence up to the unresolved print-state call."""
from itertools import product
from random import Random
from struct import pack

from machine import require
from sd_browser_page import continuation, stop_at_request
from thermal_targets_test import bits
from kinematics import CONFIG, DERIVED, MIRROR, MOTION, ROD_SQUARED, TOWERS
import reports
import thermal_timer_test

FLAGS = MOTION+0x10c
DUTY = 0x2000ce08
SERVICES = ("init_extruders", "settings_init", "update_kinematics", "home_delta",
	"delta_queue", "survey_move", "select_extruder", "buffer_write")


def prepare(pair, rng, geometry, delta, home, tools, variant, *, after_home=None):
	pair.reset()
	reports.configure(pair, bool(variant & 1))
	pair.write(CONFIG+4, geometry, 1)
	pair.write(CONFIG+0x74, tools & 255, 1)
	pair.write(CONFIG+0x80, pack("<6f", 200, 190, 210, -100, -90, 2))
	pair.write(CONFIG+0x158, 86)
	pair.write(CONFIG+0xe4, bits(106.7))
	pair.write(CONFIG+0xbc, variant % 3, 1)
	pair.write(CONFIG+0xf9, bytes((variant & 1, variant & 2, variant & 4)))
	pair.write(CONFIG+0x121, bytes((variant & 1, (variant >> 1) & 1, variant % 3)))
	pair.write(DERIVED+6, bytes([1]*6) if variant & 1 else bytes([1, 0, 2, 1, 1, 0]))
	pair.write(DERIVED+0x7e, delta, 1)
	pair.write(DERIVED+0x74, home)
	pair.write(MIRROR+0x3dc, variant, 1)
	pair.write(MIRROR+0x3fc, variant*3, 1)
	pair.write(MOTION+0x114, b"\x60\x42")
	pair.write(MOTION+0x1bc, bits(123))
	pair.write(MOTION+0x8c, rng.randbytes(16))
	pair.write(MOTION+0xd8, rng.randbytes(24))
	pair.write(MOTION+0x1c0, rng.randbytes(12))
	pair.write(DUTY, b"\xfe"*12)
	pair.write(0x20002064, pack("<7i", 1200, *TOWERS))
	pair.write(0x20002050, pack("<3I", *([ROD_SQUARED]*3)))

	def extruders(m, *_):
		require(m.read(FLAGS+1, 1) == 0x40 and m.read(FLAGS, 1) == 1)
		require(m.read(MOTION+0x1bc) == bits(123 if geometry == 3 else 0.3))
		require(m.read(MOTION+0x114, 2) == (0 if geometry in (1, 2, 8, 9, 10) else 0x4260))
		require(m.cpu.mem_read(MOTION+0x194, 24) == pack("<6f", 200, -100, 190, -90, 210, 2))
		require(m.cpu.mem_read(DUTY, 12) == bytes(max(0, tools+3))+b"\xfe"*(12-max(0, tools+3)))
		m.events.append(("init_extruders",))

	def settings(m, *_):
		m.events.append(("settings_init",))
		m.write(MOTION+0x2c, pack("<4f", 80, 90, 80.125, 360))
		m.write(MOTION+0x3c, pack("<4f", 1/80, 1/90, 1/80.125, 1/360))
		m.write(FLAGS, 1 | (32 if variant & 2 else 0), 1)
		m.write(MOTION+0xc4, bits(999999 if variant == 3 else 120))
		m.write(MOTION+0x12c, bits(4))

	def update(m, *_):
		require(m.cpu.mem_read(MOTION+0x8c, 16) == bytes(16))
		require(m.cpu.mem_read(MOTION+0xd8, 12) == bytes(12))
		if geometry == 3:
			require(m.cpu.mem_read(MOTION+8, 8) == pack("<2i", 3445, 6890))
		else:
			require(m.cpu.mem_read(MOTION+16, 16) == pack("<4i", 3600, 800, 4050, 900))
		require(m.read(MOTION+0x20) == 40 and m.read(MOTION+0x24) == 32050)
		require(m.read(MOTION+0x28, 1) == int(variant != 0))
		m.events.append(("update_kinematics",))

	def home_delta(m, *_):
		require(m.read(FLAGS, 1) & 32 == 0 and m.read(FLAGS+1, 1) & 1)
		m.events.append(("home_delta",))
		m.write(MOTION+0x1c0, pack("<3f", 0.125, -0.5, 2))
		m.write(0x20001cd4, bits(1))
		m.write(MOTION+0x94, 16000)
		if after_home is not None:
			m.write(DERIVED+0x7e, after_home, 1)

	def queue(m, a, b, c, _):
		require((a, b, c) == (0, 1, 1))
		m.events.append(("delta_queue",))
		if variant & 1:
			m.write(MOTION+0x8c, bytes(m.cpu.mem_read(MOTION+0x9c, 12)))
		return variant & 1

	def select(m, tool, *_):
		require(tool == 0 and bool(m.read(FLAGS, 1) & 32) == bool(variant & 2))
		m.events.append(("select_extruder",))

	for name, callback in zip(SERVICES[:5], (extruders, settings, update, home_delta, queue)):
		pair.mock(name, callback)
	pair.mock("select_extruder", select)


def setup(pair, rng):
	with pair.intercept(*SERVICES), stop_at_request(pair, (0x16ad4,), frame=72) as hits:
		for i, (geometry, delta, home, variant) in enumerate(product((0, 1, 2, 3, 8, 9, 10, 11),
				(0, 1, 2), (0, bits(1), bits(1)+1, 0x7fc00000), range(4))):
			tools = (-4, -1, 0, 1, 2, 6)[i % 6]
			prepare(pair, rng, geometry, delta, home, tools, variant)
			hits.clear()
			pair.call("printer_setup", masked=i & 1, limit=500000)
			m = pair.original
			require(hits == [0x16ad4])
			want = ["init_extruders", "settings_init", "update_kinematics"]
			if delta == 1 and home == bits(1):
				want += ["home_delta", "delta_queue"]
				require((b"Delta cannot home" in reports.output(m)) == (not variant & 1))
				require((b"returns error" in reports.output(m)) == (not variant & 1))
			require([e[0] for e in m.events if e[0] in SERVICES] == want+["select_extruder"])
			require((b"Autoretract:" in reports.output(m)) == (delta == 1))
			require(b"zDistortionCorrection:" in reports.output(m))


def finish(pair):
	with continuation(pair, "printer_setup", 0x16ad8, "printer_setup_continue", {}, frame=72) as block:
		for masked in (0, 1):
			pair.reset()
			block.call("printer_setup", masked=masked)
			for timer in (2, 4, 5):
				thermal_timer_test.check(pair.original, timer)


def verify(pair):
	setup(pair, Random(0x16488))
	finish(pair)

"""Check a pending lift, both motion paths, rounding and the signed Z step."""
from contextlib import contextmanager
from itertools import product
from random import Random
from struct import pack, unpack

from display_dispatch_test import AXES, FLAGS, NOW, STEPS
from display_images import stack
from display_level_record_test import MIRROR, MOTION, grid
from display_print_test import bits
from machine import require

LIFT = FLAGS+2
DEST = MOTION+0x9c
FEED = MOTION+0x1ac
OFFSET = MOTION+0x1c0
AUTO = 0x2000a622
Z_RATE = MIRROR+0x32c
ROTATION = 0x2000cd0c
WARNING = ("warning", b"moveToReal / queueDeltaMove returns error")


def snapshot(m):
	return (unpack("<3I", m.cpu.mem_read(AXES, 12)), unpack("<4i", m.cpu.mem_read(DEST, 16)),
		m.read(FEED), m.read(LIFT, 1))


@contextmanager
def motion_io(pair):
	replies = {"queue": 1}

	def queue(m, check, optimize, limit, *_):
		m.events.append(("queue", check, optimize, limit, *snapshot(m)))
		return replies["queue"]

	def survey(m, check, optimize, *_):
		m.events.append(("survey", check, optimize, *snapshot(m)))

	def warning(m, p, *_):
		m.events.append(("warning", m.string(p)))

	def wait(m, *_):
		m.events.append(("wait",))
		for p, value in replies.get("changes", ()):
			m.write(p, value)

	def probe(m, *args):
		m.events.append(("probe", *args, *stack(m, 4)))

	handlers = dict(delta_queue=queue, survey_move=survey, warning_line=warning, wait_motion=wait,
		probe_move=probe, millis=lambda *_: NOW)
	with pair.intercept(*handlers):
		for name, handler in handlers.items():
			pair.mock(name, handler)
		yield replies


def prepare(pair, auto, lift, rotate, rate):
	grid(pair, 3)
	pair.write(AUTO, auto, 1)
	pair.write(LIFT, lift, 1)
	pair.write(AXES, pack("<3f", 4, -2, 1))
	pair.write(DEST, pack("<4i", -7, 9, 0, 12345))
	pair.write(OFFSET, pack("<3f", -0.5, 0.125, -0.5))
	pair.write(0x20001cd4, bits(0.25))
	pair.write(FEED, bits(21))
	pair.write(Z_RATE, bits(rate))
	pair.write(MOTION+0x10c, 32 if rotate else 0, 1)
	pair.write(ROTATION, pack("<9f", 0, 1, 0, -1, 0, 0, 0, 0, 1))


def verify(pair):
	rng = Random(0x19350)
	pair.reset(rng.randbytes(65536))
	with motion_io(pair) as replies:
		for down, lift, auto, ok, rotate, rate, step in product((False, True), (0, 1, 2), (0, 1, 2),
				(0, 1), (False, True), (1.25, 999999), (-0.5, 0, 0.03125, 0.125, 1)):
			prepare(pair, auto, lift, rotate, rate)
			replies["queue"] = ok
			pair.call("level_lower" if down else "level_raise", bits(step))
			events = []
			if lift == 1:
				point = (60, 224, -20, 12345) if rotate else (112, -120, -20, 12345)
				state = ((bits(4), bits(-2), 0), point, bits(21 if rate == 999999 else rate), 0)
				if auto == 1:
					events.append(("queue", 0, 1, 1, *state))
					if not ok:
						events.append(WARNING)
				else:
					events.append(("survey", 0, 1, *state))
				events.append(("wait",))
			else:
				require(pair.original.read(LIFT, 1) == lift and pair.original.read(AXES+8) == bits(1))
			dz = int(step*(-80 if down else 80))
			events.append(("probe", 0, 0, dz & 0xffffffff, 0, bits(rate), 1, 1, 1))
			require(pair.original.events == events, events, pair.original.events)

		for i in range(256):
			prepare(pair, i % 2, 1, i & 2, 6)
			replies["queue"] = i & 4
			for p in (AXES, OFFSET, STEPS):
				pair.write(p, pack("<3f", *(rng.uniform(-200, 200) for _ in range(3))))
			pair.call("level_lower" if i & 8 else "level_raise", bits(rng.uniform(-1, 1)))

		# The wait can change the Z rate and step scale before the final probe move.
		for action, expected in ((5010, 20), (5011, -20)):
			prepare(pair, 1, 1, False, 6)
			pair.write(FLAGS+24, bits(0.125))
			replies["changes"] = [(Z_RATE, bits(4)), (STEPS+8, bits(160))]
			pair.call("ui_action", 0, action, 0)
			m = pair.original
			require(m.events[-1] == ("probe", 0, 0, expected & 0xffffffff, 0, bits(4), 1, 1, 1))
			require(m.read(FLAGS+4) == (NOW+30000) & 0xffffffff)

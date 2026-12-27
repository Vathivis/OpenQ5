"""Exercise timer setup, compare channels, PWM pins and external callbacks."""
from itertools import product
from random import Random

import unicorn as uc

from build import IMPORTS
from machine import require

BITS, FLAGS, CORE = 0x200026dc, 0x200026e0, 0x20002854
CTRL, PENDING, HANDLERS = 0x40010400, 0x40010414, 0x2000cb60


def check_output(pair, rng):
	for pin in [*range(89), 90, 255, 0xffffffff]:
		for mode in range(7):
			pair.call("output_mode", pin, mode)
		for level in (0, 1, 2, -1):
			pair.call("write_output", pin, level)
		for bits in (0, 0xffff, rng.getrandbits(16)):
			for index in range(7):
				pair.write(0x40010808+index*0x400, bits)
			actual = pair.call("read_input", pin, results=1)
			if pin == 32:
				require(actual == ((bits >> 11) & 1))


def check_config(pair, rng):
	timers = [0x40000000+0x400*i for i in range(6)]
	timers += [0x40012c00, 0x40013400, 0x40014000, 0x40014400, 0x40014800]
	config = 0x20000700
	for timer in timers:
		for data in [bytes(16), bytes([255])*16, *(rng.randbytes(16) for _ in range(20))]:
			pair.write(timer, rng.randbytes(0x48))
			pair.write(config, data)
			pair.call("timer_configure", timer, config)
			for channel in range(1, 5):
				pair.call(f"timer_compare_{channel}", timer, config)
				require(pair.original.read(timer + 0x30 + channel*4, 2) == int.from_bytes(data[6:8], "little"))


def check_pwm(pair, rng):
	for pin in [*range(90), 90, 255, 0xffffffff]:
		for bits, frequency in ((1, 8000000), (8, 72000000), (12, 36000000)):
			pair.write(BITS, bits)
			pair.write(CORE, frequency)
			pair.write(FLAGS, bytes(89))
			for value in (0, 1, (1 << bits)-1, rng.getrandbits(32)):
				pair.call("write_pwm", pin, value)
				if pin >= 89:
					require(not pair.original.events)
	# Test rounding and the digital fallback around the midpoint.
	pair.write(BITS, 8)
	pair.write(CORE, 72000000)
	pair.write(FLAGS, bytes(89))
	for value in range(256):
		pair.call("write_pwm", 4, value)
		require(pair.original.read(0x40000834, 2) == value*100//255*10)
		pair.call("write_pwm", 32, value)
		reg = 0x40010810 if value >= 128 else 0x40010814
		require(pair.original.events[-1] == ("write", reg, 4, 1 << 11))
	require(pair.original.read(0x4000082c, 2) == 999)
	require(pair.original.read(0x40000828, 2) == 71)
	for bits in (0, 31, 32, 39, 40, 255, 256, 264, 0xffffffff):
		pair.write(BITS, bits)
		for pin in (0, 2):
			pair.call("write_pwm", pin, 0x87654321)


def check_irq(pair):
	def callback(m, *_):
		m.events.append(("callback",))
	target = IMPORTS + 0xf00
	hooks = []
	try:
		for m in pair.machines:
			m.handlers["callback"] = callback
			hooks.append((m, m.cpu.hook_add(uc.UC_HOOK_CODE, m.service, "callback", target, target)))
		for line, enabled, pending, valid in product((0, 4), (0, 1, 16, 17), (0, 1, 16, 17), (0, 1)):
			pair.write(CTRL, enabled)
			pair.write(PENDING, pending)
			pair.write(HANDLERS+line*4, (target|1) if valid else 0)
			pair.call(f"exti{line}_irq", masked=valid)
			events = pair.original.events
			require(events[0] == ("write", 0x40010c10, 4, 1 << 14))
			require((("callback",) in events) == bool(valid and enabled & pending & (1 << line)))
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)
			del m.handlers["callback"]


def verify(pair):
	rng = Random(0x3827c)
	pair.reset(rng.randbytes(65536))
	check_output(pair, rng)
	check_config(pair, rng)
	check_pwm(pair, rng)
	check_irq(pair)

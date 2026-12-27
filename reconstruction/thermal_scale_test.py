"""Check binary scales, signed zero, NaN classification and rounding ties."""
from random import Random

from machine import require

VALUE = 0x20003800
POWER = VALUE+6
MAX = 0xffffffff
SINGLE = (0, 1, 2, 3, 0x3fffff, 0x400000, 0x7fffff, 0x800000, 0x800001, 0xffffff,
	0x1000000, 0x3effffff, 0x3f000000, 0x3f800000, 0x3f800001, 0x3f800002, 0x3f800003,
	0x3fffffff, 0x40000000, 0x4effffff, 0x4f000000, 0x7f7fffff, 0x7f800000, 0x7f800001,
	0x7fc00000, 0x7fffffff)
POWERS = (-2147483648, -32768, -278, -277, -276, -255, -254, -253, -151, -150, -149, -148,
	-128, -127, -126, -125, -25, -24, -23, -22, -2, -1, 0, 1, 2, 22, 23, 24, 126, 127,
	128, 149, 150, 151, 252, 253, 254, 255, 276, 277, 278, 32767, 2147483647)


def doubles(pair, rng):
	for word in [*(x | (s << 63) for s in (0, 1) for x in (0, 1, (1 << 52)-1, 1 << 52,
			0x3ff0000000000000, 0x7fefffffffffffff, 0x7ff0000000000000, 0x7ff0000000000001,
			0x7ff0000100000000, 0x7ff8000000000000)), *(rng.getrandbits(64) for _ in range(512))]:
		value = pair.call("double_class", word & MAX, word >> 32, results=1)
		e = (word >> 52) & 2047
		f = word & ((1 << 52) - 1)
		expected = (2 if f else 1) if e == 2047 else -1 if e else -2 if f else 0
		require(value == expected & MAX)


def powers(pair, word, values):
	for power in values:
		pair.write(VALUE, word)
		status = pair.call("float_scale", VALUE, power, results=1)
		if power == 0:
			require(pair.original.read(VALUE) == word)
		if status == 0:
			require(pair.original.read(VALUE) == word & 0x80000000)
		pair.write(VALUE, word)
		status = pair.call("float_truncate", VALUE, power, results=1)
		require((status == MAX) == (word != pair.original.read(VALUE)))


def verify(pair):
	rng = Random(0x586cc)
	pair.reset(rng.randbytes(65536))
	doubles(pair, rng)
	hooks = []
	try:
		for m in pair.machines:
			hooks.append((m, m.trace_writes(VALUE, 8)))
			m.cpu.ctl_flush_tb()
		for i, word in enumerate([*(v | (s << 31) for s in (0, 1) for v in SINGLE),
				*(rng.getrandbits(32) for _ in range(512))]):
			pair.write(VALUE, word)
			pair.call("float_normalize", VALUE, results=1)
			pair.write(VALUE, word)
			pair.write(POWER, 0xaaff, 2)
			status = pair.call("float_unpack", POWER, VALUE, results=1)
			if status == MAX:
				require(pair.original.read(VALUE) & 0x7f800000 == 0x3f000000)
				n = pair.original.read(POWER, 2)
				pair.call("float_scale", VALUE, n-65536 if n >= 32768 else n, results=1)
				require(pair.original.read(VALUE) == word)
			else:
				require(pair.original.read(POWER, 2) == 0 and pair.original.read(VALUE) == word)
			if i < 2 * len(SINGLE):
				powers(pair, word, POWERS)
			else:
				exponent = word >> 23 & 255
				powers(pair, word, (rng.randrange(-280, 280), rng.randrange(-24, 2) - exponent, 255 - exponent))
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)
			m.cpu.ctl_flush_tb()

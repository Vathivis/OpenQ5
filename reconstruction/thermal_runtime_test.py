"""Check division bits and the condition flags observed by stock callers."""
from itertools import product
from random import Random

from unicorn import arm_const as arm

from machine import require


def vectors():
	base = (0, 1, 0x3fffff, 0x7fffff, 0x800000, 0x800001, 0x3f000000, 0x3f7fffff,
		0x3f800000, 0x3f800001, 0x40000000, 0x7effffff, 0x7f000000, 0x7f7fffff, 0x7f800000,
		0x7f800001, 0x7fffffff)
	words = [sign | word for sign, word in product((0, 1 << 31), base)]
	yield from product(words, repeat=2)
	rng = Random(0x31440)
	for _ in range(250):
		yield rng.getrandbits(32), rng.getrandbits(32)


def check_flags(pair, name, x, y):
	# The original returns via APSR, so leave R0 out of pair.call's result.
	# Check the flags at return before the next call changes the CPU state.
	pair.call(name, x, y)
	a, b = pair.machines
	require(a.cpu.reg_read(arm.UC_ARM_REG_R0) == x and a.cpu.reg_read(arm.UC_ARM_REG_R1) == y)
	expected = a.cpu.reg_read(arm.UC_ARM_REG_APSR) & 0xf0000000
	if name == "float_equal":
		expected = (expected >> 30) & 1
	actual = b.cpu.reg_read(arm.UC_ARM_REG_R0)
	require(expected == actual, name, hex(x), hex(y), hex(expected), hex(actual))


def verify(pair):
	pair.reset()
	for x, y in vectors():
		pair.call("float_divide", x, y, results=1)
		check_flags(pair, "float_compare_flags", x, y)
		check_flags(pair, "float_reverse_flags", x, y)
		check_flags(pair, "float_equal", x, y)
	# Exercise every underflow shift, including exact half-way values.
	for exponent, extra in product(range(122, 155), (0, 1, 0x3fffff, 0x7fffff)):
		pair.call("float_divide", 0x800000 | extra, exponent << 23, results=1)
	require(pair.call("float_divide", 0x7f000000, 0x3f800000, results=1) == 0x7f800000)


def verify_extended(pair):
	pair.reset()
	rng = Random(0x3153c)
	for ea, eb in product(range(256), repeat=2):
		x = (rng.getrandbits(1) << 31) | (ea << 23) | rng.getrandbits(23)
		y = (rng.getrandbits(1) << 31) | (eb << 23) | rng.getrandbits(23)
		pair.call("float_divide", x, y, results=1)
	for i in range(4096):
		x = rng.getrandbits(32)
		y = (x, x ^ 0x80000000, (x + 1) & 0xffffffff, rng.getrandbits(32))[i % 4]
		check_flags(pair, "float_compare_flags", x, y)
		check_flags(pair, "float_reverse_flags", x, y)
		check_flags(pair, "float_equal", x, y)

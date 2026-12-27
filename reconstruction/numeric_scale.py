"""Check binary scaling, signed zeros and the ARM equality flag."""
from itertools import product
from random import Random

import unicorn as uc
from unicorn import arm_const as arm

from machine import FLASH, REGS, require
from numeric_arithmetic import FRACTION, INF, SIGN, SPECIAL, UNIT, words

VALUE, POWER = 0x20004600, 0x20004610


def equality(pair, rng):
	# The stock function ends in BX LR with a boolean in APSR.Z.
	# Convert that flag to the C result register at this return only.
	def result(cpu, pc, size, data):
		cpu.reg_write(REGS[0], (cpu.reg_read(arm.UC_ARM_REG_APSR) >> 30) & 1)

	pc = FLASH+0x58cae
	hook = pair.original.cpu.hook_add(uc.UC_HOOK_CODE, result, None, pc, pc)
	try:
		for x, y in product(SPECIAL, repeat=2):
			for a, b in ((x, y), (x | SIGN, y), (x | SIGN, y | SIGN)):
				test_equal(pair, a, b)
		for _ in range(250):
			x = rng.getrandbits(64)
			for y in (x, x ^ SIGN, x ^ 1, x ^ UNIT):
				test_equal(pair, x, y)
	finally:
		pair.original.cpu.hook_del(hook)


def test_equal(pair, x, y):
	flag = pair.call("double_equal", *words(x), *words(y), results=1)
	if x != y:
		require(flag == (x | y == SIGN and x & y == 0))
	else:
		require(flag == ((x & ~SIGN) < INF+(1 << 32)))


def store(pair, word):
	pair.write(VALUE, word, 8)
	pair.write(POWER, 0x55aa55aa)


def scale(pair, word, power):
	store(pair, word)
	try:
		status = pair.call("double_scale", VALUE, power, results=1)
		result = pair.original.read(VALUE, 8)
		magnitude = result & ~SIGN
		require((result & SIGN) == (word & SIGN))
		require(status == (2 if magnitude > INF else 1 if magnitude == INF else 0xffffffff if magnitude else 0))
	except AssertionError as error:
		raise AssertionError("scale", hex(word), power, error) from error


def unpack(pair, word):
	store(pair, word)
	status = pair.call("double_unpack", POWER, VALUE, results=1)
	m = pair.original
	require(m.read(POWER+2, 2) == 0x55aa)
	if status == 0xffffffff:
		fraction = m.read(VALUE, 8)
		require((fraction & INF) == 1022*UNIT)
		power = int.from_bytes(m.cpu.mem_read(POWER, 2), "little", signed=True)
		require(pair.call("double_scale", VALUE, power, results=1) == 0xffffffff)
	else:
		require(not m.read(POWER, 2))
	require(m.read(VALUE, 8) == word)


def normalize(pair, word):
	store(pair, word)
	status = pair.call("double_normalize", VALUE, results=1)
	fraction = word & FRACTION
	shift = 53-fraction.bit_length() if fraction else 0
	require(status == (1-shift) & 0xffffffff)
	require(pair.original.read(VALUE, 8) == (word & SIGN) | ((fraction << shift) & FRACTION))


def verify(pair):
	rng = Random(0x43578)
	pair.reset(rng.randbytes(65536))
	equality(pair, rng)
	for word in (*SPECIAL, *(1 << i for i in range(52)), *(rng.getrandbits(64) for _ in range(420))):
		for sign in (0, SIGN):
			normalize(pair, word ^ sign)
			unpack(pair, word ^ sign)
	for word, power, sign in product(SPECIAL, (-0x80000000, -2048, -1075, -1024, -54, -53, -52, -33,
			-32, -31, -2, -1, 0, 1, 2, 31, 32, 52, 53, 1024, 2047, 0x7fffffff), (0, SIGN)):
		scale(pair, word | sign, power)
	# Exercise every discarded-bit position, including a carry into the high word.
	for shift in range(1, 54):
		half = 1 << (shift-1)
		for kept in (0, 1, 2, 0xffffffff, 0x100000000):
			for delta in (-1, 0, 1):
				fraction = ((kept << shift)+half+delta) & FRACTION
				scale(pair, UNIT | fraction, -shift)
	for _ in range(900):
		word = rng.getrandbits(64)
		scale(pair, word, rng.randrange(-2600, 2601))

"""Check the condition register and both halves of division results."""
from contextlib import contextmanager
from itertools import product
from random import Random

import unicorn as uc
from unicorn import arm_const as arm

from machine import FLASH, REGS, SP, require
from numeric_arithmetic import INF, MASK, SIGN, SPECIAL, UNIT, bits, words

RESULT = 0x20005a00


@contextmanager
def returns(pair, sites, adapter):
	cpu = pair.original.cpu
	hooks = []
	try:
		for site in sites:
			hooks.append(cpu.hook_add(uc.UC_HOOK_CODE, adapter, None, FLASH+site, FLASH+site))
		yield
	finally:
		for hook in hooks:
			cpu.hook_del(hook)


def convert(pair, rng):
	for exp, mantissa in product(range(2048), (0, 0x7fffffff)):
		word = (exp << 21) | 0x1234
		result = pair.call("scaled_to_uint", mantissa, word, results=1)
		require(result == min(0xffffffff, ((mantissa | 0x80000000) << exp) >> 1054))
	for word in (*SPECIAL, *(bits(v) for v in (0.25, 0.999, 1, 2147483648, 4294967294, 4294967295, 4294967296)),
			*(rng.getrandbits(63) for _ in range(330))):
		for sign in (0, SIGN):
			actual = pair.call("double_to_uint", *words(word | sign), results=1)
			if sign or word < 1023*UNIT:
				require(not actual)
			elif word >= 1055*UNIT:
				require(actual == 0xffffffff)


def comparisons(pair, rng):
	# Compare the four APSR condition bits as the C return value.
	def flags(cpu, pc, size, data):
		cpu.reg_write(REGS[0], cpu.reg_read(arm.UC_ARM_REG_APSR) >> 28)

	values = (*SPECIAL, *(x | SIGN for x in SPECIAL))
	with returns(pair, (0x38488, 0x38490, 0x384e0, 0x384e8), flags):
		for x, y in (*product(values, repeat=2), *((rng.getrandbits(64), rng.getrandbits(64)) for _ in range(512))):
			forward = pair.call("double_compare", *words(x), *words(y), results=1)
			reverse = pair.call("double_reverse_compare", *words(y), *words(x), results=1)
			require(forward == reverse)
			if (x & ~SIGN) > INF+0xffffffff or (y & ~SIGN) > INF+0xffffffff:
				require(forward == 2)


def unsigned(pair, rng):
	# R0:R1 already hold the quotient. Copy R2:R3 to the C out parameter.
	def remainder(cpu, pc, size, data):
		require(pair.original.read(SP) == RESULT)
		word = cpu.reg_read(REGS[2]) | (cpu.reg_read(REGS[3]) << 32)
		pair.original.write(RESULT, word, 8)

	sites = (0x38a2c, 0x38a38, 0x38a42, 0x38a8c, 0x38ad8, 0x38b04, 0x58970)
	values = (0, 1, 2, 3, 8, 10, 16, 0xffff, 0x10000, 0x10001, 0x7fffffff, 0xffffffff, 1 << 32,
		(1 << 32)+1, (1 << 48)-1, 1 << 48, SIGN-1, SIGN, MASK)
	with returns(pair, sites, remainder):
		for a, b in (*product(values, repeat=2), *((rng.getrandbits(64), rng.getrandbits(rng.randrange(1, 65)))
				for _ in range(860))):
			pair.write(RESULT, 0xaaaaaaaa55555555, 8)
			lo, hi = pair.call("uint64_divmod", *words(a), *words(b), RESULT, results=2)
			expected = divmod(a, b) if b else (a, 0)
			require((lo | hi << 32, pair.original.read(RESULT, 8)) == expected)


def signed(pair, rng):
	values = (0, 1, -1, 2, -2, 3, -3, 10, -10, 0x7fffffff, -0x80000000, -0x7fffffff)
	for a, b in (*product(values, repeat=2), *((rng.randrange(-2**31, 2**31), rng.randrange(-2**31, 2**31))
			for _ in range(400))):
		pair.call("int_divmod", RESULT, a, b)
		quotient = abs(a)//abs(b) if b else 0
		if (a < 0) != (b < 0):
			quotient = -quotient
		require(pair.original.read(RESULT) == quotient & 0xffffffff)
		require(pair.original.read(RESULT+4) == (a-quotient*b) & 0xffffffff)


def verify(pair):
	rng = Random(0x38a18)
	pair.reset(rng.randbytes(65536))
	convert(pair, rng)
	comparisons(pair, rng)
	unsigned(pair, rng)
	signed(pair, rng)

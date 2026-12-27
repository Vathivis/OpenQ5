"""Compare transfer string handling and the signed ARM quotient and remainder."""
from itertools import product
from random import Random

import unicorn as uc

from machine import FLASH, REGS, SP, require
from numeric_arithmetic import MASK, SIGN, words
from numeric_convert import RESULT, returns

SOURCE, TARGET = 0x20004200, 0x20004a00


def strings(pair, rng):
	fixed = (b"", b"A", b"AA", b"AAAB", b"ABABABA", b"ABABAC", b"ABABABAC",
		b"\x80", b"\xff", b"\x7f\x80", b"\x80\xff", b" \t\r\n", b"\0A", b"A\0B", b"A\0C")
	pairs = list(product(fixed, repeat=2))
	for _ in range(160):
		text = bytes(rng.choices(b"ABab\xff", k=rng.randrange(64)))
		start = rng.randrange(len(text)+1)
		needle = text[start:start+rng.randrange(17)]
		pairs.append((text, needle + rng.choice((b"", b"a", b"\xff"))))
	for i, (text, needle) in enumerate(pairs):
		a, b = SOURCE + (i & 3), TARGET + (i >> 2 & 3)
		pair.write(a, text+b"\0")
		pair.write(b, needle+b"\0")
		x, y = text.split(b"\0")[0], needle.split(b"\0")[0]
		index = x.find(y)
		require(pair.call("string_find", a, b, results=1) == (a+index if index >= 0 else 0))
		for limit in sorted({0, 1, len(y), len(x), min(len(x), len(y))+1, 0xffffffff}):
			ret = pair.call("string_compare_n", a, b, limit, results=1)
			require(ret == ((x[:limit] > y[:limit]) - (x[:limit] < y[:limit])) & 0xffffffff)
	require(pair.call("string_compare_n", 0, 0, 0, results=1) == 0)


def padding(pair, rng):
	def access(cpu, kind, address, size, value, m):
		m.events.append(("read", address, size))

	hooks = []
	try:
		# Compare the output in SRAM. A Unicorn 2.1.4 write hook on the
		# predicated STR at 0x24de8 can leave stale IT state at 0x24dd4.
		for m in pair.machines:
			hooks.append((m, m.cpu.hook_add(uc.UC_HOOK_MEM_READ, access, m, SOURCE, SOURCE+2047)))
		for align, length in product(range(4), (*range(25), 31, 32, 63, 64, 95, 512, 1024)):
			for at in sorted({0, 1, 2, 3, 4, 5, 6, 7, length//2, max(0, length-1), length, length+1}):
				a, b = SOURCE+align, TARGET+((align+at) & 3)
				text = rng.randbytes(at).replace(b"\0", b"\x80")
				pair.write(a, text+b"\0\x01\x01\xff\xfe\x80")
				pair.write(b, b"\xaa"*(length+4))
				require(pair.call("string_copy_padded", b, a, length, results=1) == b)
				require(pair.original.cpu.mem_read(b, length+4) == text[:length].ljust(length, b"\0")+b"\xaa"*4)
		require(pair.call("string_copy_padded", 0, 0, 0, results=1) == 0)
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)


def division(pair, rng):
	# Two nonnegative inputs tail-call unsigned division. Other sign
	# combinations return from the signed wrapper after sign correction.
	def remainder(cpu, pc, size, data):
		if (pc == FLASH+0x38a14) != signed:
			return
		require(pair.original.read(SP) == RESULT)
		word = cpu.reg_read(REGS[2]) | (cpu.reg_read(REGS[3]) << 32)
		pair.original.write(RESULT, word, 8)
		saved.append(word)

	sites = (0x38a14, 0x38a2c, 0x38a38, 0x38a42, 0x38a8c, 0x38ad8, 0x38b04, 0x58970)
	edges = (1, 2, 3, 10, 0xffff, 0x10000, 0x10001, 0x7fffffff, 0xffffffff, 1 << 32,
		(1 << 32)+1, 1 << 48, SIGN-1)
	values = (0, -SIGN, *edges, *(-v for v in edges))
	with returns(pair, sites, remainder):
		for a, b in (*product(values, repeat=2), *((rng.randrange(-SIGN, SIGN), rng.randrange(-SIGN, SIGN))
				for _ in range(480))):
			signed = a < 0 or b < 0
			saved = []
			pair.write(RESULT, 0xaaffaa55aaffaa55, 8)
			lo, hi = pair.call("int64_divmod", *words(a & MASK), *words(b & MASK), RESULT, results=2)
			q, r = divmod(abs(a), abs(b)) if b else (abs(a), 0)
			if (a < 0) != (b < 0):
				q = -q
			if a < 0:
				r = -r
			require((lo | hi << 32) == (q & MASK) and saved == [r & MASK])


def verify(pair):
	rng = Random(0x24dcc)
	pair.reset(rng.randbytes(65536))
	strings(pair, rng)
	padding(pair, rng)
	division(pair, rng)

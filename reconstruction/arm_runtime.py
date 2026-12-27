"""Verify the soft-float comparison in the final linked ARM executable."""
from io import BytesIO
from itertools import product
from random import Random
from struct import unpack

from elftools.elf.elffile import ELFFile

import build
from machine import Machine, require


def number(word):
	return unpack("<f", word.to_bytes(4, "little"))[0]


def verify(sections):
	elf = ELFFile(BytesIO((build.OUT/"compare.elf").read_bytes()))
	entries = [s["st_value"] & ~1 for s in elf.get_section_by_name(".symtab").iter_symbols()
		if s.name == "__aeabi_fcmpgt" and s["st_info"]["type"] == "STT_FUNC"]
	require(len(entries) == 1, "Missing or duplicate float comparison", entries)
	m = Machine(sections, {})
	positive = [0, 1, 0x7fffff, 0x800000, 0x3f800000, 0x41700000, 0x7f7fffff,
		0x7f800000, 0x7f800001, 0x7fc00000, 0x7fffffff]
	values = positive + [word | 0x80000000 for word in positive]
	rng = Random(0x41700000)
	cases = list(product(values, repeat=2))
	cases.extend((rng.getrandbits(32), rng.getrandbits(32)) for _ in range(1024))
	for x, y in cases:
		actual, = m.run(entries[0], (x, y), [0]*13, 1, 500, 0)
		require(actual == int(number(x) > number(y)), "Float comparison", hex(x), hex(y), actual)
	return len(cases)

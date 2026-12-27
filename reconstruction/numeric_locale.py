"""Verify character tails, padded searches and locale setup."""
from itertools import product
from random import Random

import unicorn as uc

from machine import FLASH, require

FIELDS, SLOTS, TABLE = 0x200025e0, 0x20002670, 0x20004000


def locale(pair, rng):
	for address in (0, 1, FIELDS, SLOTS, 0xffffffff, *(rng.getrandbits(32) for _ in range(50))):
		require(pair.call("runtime_address", address, results=1) == address)
	for i in range(6):
		value = rng.getrandbits(32)
		pair.write(SLOTS+4*i, value)
		require(pair.call("locale_slot", i, results=1) == value)
	for direct, first, _ in product((False, True), (0, 1, 0xffffffff), range(12)):
		data = first.to_bytes(4, "little")+rng.randbytes(68)
		pair.write(FIELDS, data)
		if direct:
			pair.call("locale_init")
		else:
			require(pair.call("locale_fields", results=1) == FIELDS)
		m = pair.original
		if direct or not first:
			require(m.read(FIELDS) == FLASH+0x58c34 and m.read(FIELDS+36) == FLASH+0x58c38)
			require(m.cpu.mem_read(FIELDS+28, 8) == data[28:36])
		else:
			require(m.cpu.mem_read(FIELDS, len(data)) == data)
		pair.write(FIELDS+36, TABLE)
		require(pair.call("locale_fields", results=1) == FIELDS and m.read(FIELDS+36) == TABLE)


def characters(pair):
	for value in (*range(-256, 512), -0x80000000, 0x7fffffff, 0x80000041, 0xffffff20):
		upper = 65 <= value <= 90
		require(pair.call("is_letter", value, results=1) == (upper or 97 <= value <= 122))
		require(pair.call("is_space", value, results=1) == (9 <= value <= 13 or value == 32))
		require(pair.call("to_lower", value, results=1) == (value+32*upper) & 0xffffffff)


def search(pair, rng):
	def access(cpu, kind, address, size, value, m):
		m.events.append(("read", address, size))

	# Check each individual table read as well as the returned pointer.
	hooks = [(m, m.cpu.hook_add(uc.UC_HOOK_MEM_READ, access, m, TABLE, TABLE+2047)) for m in pair.machines]
	try:
		for align, length in product(range(4), (*range(41), 63, 64, 127, 256, 1000)):
			for at in sorted({-1, 0, 1, 3, 4, length//2, length-1, length}):
				addr = TABLE+align
				code = rng.getrandbits(32)
				target = bytes([code & 255])
				data = rng.randbytes(length+8).replace(target, bytes([(code+1) & 255]))
				if at >= 0:
					data = data[:at]+target+data[at+1:]
				pair.write(addr, data)
				ret = pair.call("find_byte", addr, code, length, results=1)
				require(ret == (addr+at if 0 <= at < length else 0))
		for target in range(256):
			pair.write(TABLE, bytes(range(256))*2)
			require(pair.call("find_byte", TABLE, target-256, 512, results=1) == TABLE+target)
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)


def verify(pair):
	rng = Random(0x42de8)
	pair.reset(rng.randbytes(65536))
	locale(pair, rng)
	characters(pair)
	search(pair, rng)

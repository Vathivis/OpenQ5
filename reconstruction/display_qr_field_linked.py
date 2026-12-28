"""Check the panel QR encoder at all effective lengths of a 20-byte status field."""
from collections import Counter
from contextlib import ExitStack
from itertools import permutations
from random import Random

from display_panel_linked import Standalone, startup
from display_qr_data_test import BITS, PAYLOAD, SEGMENTS
from display_qr_grid_test import GRID, COUNT, SIZE, WORDS
from display_qr_test import VERSION, check_parity
from display_resources_linked import PanelResources
from machine import SRAM, require
from transfer_status import DEVICE, status

INPUT = SRAM+0xe100
ALPHABET = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"


def identifiers():
	# Include an embedded terminator followed by nonzero field bytes.
	for n in range(21):
		for char in (b"7", b"A", b"_", b"\xe0\xa1"):
			yield ((char*20)[:n]+b"\0").ljust(20, b"x")[:20]
	for left, right in permutations((b"1", b"A", b"b", b"\x81@"), 2):
		for split in range(1, 20):
			if split % len(left) == 0 and (20-split) % len(right) == 0:
				yield left*(split//len(left))+right*((20-split)//len(right))
	for value in range(256):
		yield b"Q5"+bytes([value])+b"@9abcdef012345678"
	rng = Random(0x2af86)
	for _ in range(160):
		yield bytes(rng.randrange(1, 256) for _ in range(20))


def decode(m, expected):
	"""Read back the pre-padding bit stream without calling the C routines."""
	count = m.read(BITS)
	data = m.cpu.mem_read(PAYLOAD, (count+7)//8)
	value = int.from_bytes(data, "big")
	at = 0

	def read(n):
		nonlocal at
		at += n
		require(at <= count)
		return value >> (len(data)*8-at) & ((1 << n)-1)

	out = bytearray()
	parts = []
	modes = set()
	for _ in range(m.read(SEGMENTS)):
		start, offset = at, len(out)
		mode = read(4)
		modes.add(mode)
		n = read({1: 10, 2: 9, 4: 8, 8: 8}[mode])
		require(n > 0)
		if mode == 1:
			while n:
				k = min(n, 3)
				digits = read((0, 4, 7, 10)[k])
				require(digits < 10**k)
				out.extend(str(digits).zfill(k).encode())
				n -= k
		elif mode == 2:
			for _ in range(n//2):
				first, second = divmod(read(11), 45)
				out.extend((ALPHABET[first], ALPHABET[second]))
			if n % 2:
				out.append(ALPHABET[read(6)])
		elif mode == 4:
			out.extend(read(8) for _ in range(n))
		else:
			for _ in range(n):
				page, low = divmod(read(13), 192)
				code = (0x8140 if page < 31 else 0xc140) + 256*page + low
				out.extend(code.to_bytes(2, "big"))
		parts.append((len(out)-offset, at-start))
	require(at == count and out == expected, expected, out)
	# An adjacent pair cannot cost more than a single byte segment.
	# Shorter pairs of two or three bytes always merge. This leaves
	# at most five disjoint pairs or singletons in a 20-byte field.
	for (a, x), (b, y) in zip(parts, parts[1:]):
		require(a+b >= 4 and x+y <= 12+8*(a+b), expected, parts)
	require(len(parts) <= 10 and count <= 8*len(out)+12*((len(parts)+1)//2))
	return modes


def exercise(pair):
	m = pair.machines[0]
	resources = PanelResources(pair.rewrite, pair.entries)
	lengths, modes, sizes = set(), set(), Counter()
	with ExitStack() as stack:
		for machine in pair.machines:
			stack.enter_context(resources.attach(machine, original=machine is not pair.rewrite))
		for field in dict.fromkeys(identifiers()):
			require(len(field) == 20)
			# Restore the startup tables for each independent first draw.
			startup(pair)
			record = status(device=field)
			pair.write(INPUT, record)
			pair.call("transfer_status", INPUT, len(record))
			require(m.cpu.mem_read(DEVICE, 21) == field+b"\0")
			data = field.split(b"\0", 1)[0]
			lengths.add(len(data))
			if not data:
				require(pair.call("qr_encode", DEVICE, results=1) == 0)
				sizes[0] += 1
				continue
			require(pair.call("qr_payload", DEVICE, len(data), 0, results=1) == 1)
			modes.update(decode(m, data))
			bits = m.read(BITS)
			require(bits <= 220)
			version = 1 if bits <= 152 else 2
			pre = bytes(m.cpu.mem_read(PAYLOAD, (bits+7)//8))
			require(pair.call("qr_encode", DEVICE, results=1, limit=1800000) == 1)
			require(m.read(VERSION) == version and m.read(SIZE) == 17+4*version)
			size, parity = (26, 7) if version == 1 else (44, 10)
			require(m.read(COUNT) == size)
			words = m.cpu.mem_read(WORDS, size)
			capacity = size-parity
			end = min(bits+4, capacity*8)
			require(m.read(BITS) == end)
			block = pre.ljust((end+7)//8, b"\0")
			block += (b"\xec\x11"*capacity)[:capacity-len(block)]
			require(words[:capacity] == block)
			for degree in (7, 10):
				pointer = m.read(GRID+0x1bc+4*degree)
				if version == 1:
					require(pointer == resources.generators[degree])
				else:
					require(pointer & 0xfefefefe == 0)
			check_parity(words, parity)
			require(set(m.cpu.mem_read(GRID, 441 if version == 1 else 529)) == {0, 1})
			sizes[version] += 1
	require(lengths == set(range(21)) and modes == {1, 2, 4, 8} and set(sizes) == {0, 1, 2})
	require(sizes == {0: 1, 1: 418, 2: 246})
	return sizes


def verify(pair):
	pair.reset()
	exercise(pair)


def self_test(sections, entries):
	test = Standalone(sections, entries)
	exercise(test)
	return test.count

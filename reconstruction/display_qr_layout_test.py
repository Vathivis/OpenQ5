"""Check larger panel layouts with fresh synthetic coefficients for each draw."""
from random import Random

from display_jog_test import CALLS
from display_link_test import FLAGS, STATE, TEXT, fills, initialize
from display_prompts import prompts
from display_qr_test import COUNT, GRID, MASK, SIZE, VERSION, WORDS, check_parity, encode, install
from machine import require


def complete(pair):
	rng = Random(0x5c688)
	# Last payload for each of the first four layouts, by encoding.
	for token, maximum in ((b"x", (17, 32, 53, 78)), (b"7", (41, 77, 127, 187)),
			(b"A", (25, 47, 77, 114)), (b"\x81@", (10, 20, 32, 48))):
		for n in range(1, maximum[-1]+1):
			pair.reset(rng.randbytes(65536))
			install(pair)
			version = next(i+1 for i, size in enumerate(maximum) if n <= size)
			require(encode(pair, token*n) == 1)
			m = pair.original
			side = 17+4*version
			require(m.read(VERSION) == version and m.read(SIZE) == side and not m.read(MASK))
			require(m.read(COUNT) == (26, 44, 70, 100)[version-1])
			check_parity(m.cpu.mem_read(WORDS, m.read(COUNT)), (7, 10, 15, 20)[version-1])
			# The panel increments X by 21 bytes even when the height exceeds 21.
			span = 21*(side-1)+side
			require(set(m.cpu.mem_read(GRID, span)) == {0, 1})
			if version > 1:
				require(m.read(GRID+0x1bc+4*7) & 0xfefefefe == 0)


def mask_scores(pair):
	rng = Random(0x5dbe4)
	pair.reset()
	for side in (25, 29, 33):
		span = 21*(side-1)+side
		pair.write(SIZE, side)
		for mask in range(8):
			for _ in range(4):
				stored = bytes(rng.choices((0, 2, 0x20, 0x30), k=span))
				pair.write(GRID, stored)
				pair.call("qr_mask", mask)
				masked = pair.original.cpu.mem_read(GRID, span)
				require(all((a == b if a & 32 else a == b & 0xfe) for a, b in zip(stored, masked)))
				pair.call("qr_format", mask)
				pair.call("qr_penalty", results=1, limit=900000)


def panel(pair):
	# The next known object starts at 0x20008810. Keep the synthetic
	# identifier and its terminator below that address.
	for length in range(17, 24):
		initialize(pair)
		install(pair)
		pair.write(TEXT, b"a"*length+b"\0")
		pair.write(STATE, 18, 1)
		with prompts(pair, {**CALLS, "gui_fill": 4}):
			pair.call("menu_23", limit=2000000)
			side = 21 if length == 17 else 25
			require(pair.original.read(SIZE) == side)
			fills(pair, side)
			require(("draw_text_at", TEXT, 15, 200) in pair.original.events)
			pair.call("menu_23_refresh")
			require(not any(e[0] == "gui_fill" for e in pair.original.events))
			pair.write(TEXT, 0, 1)
			pair.call("menu_23_refresh")
			require(not pair.original.read(FLAGS+1, 1))
			install(pair)
			pair.write(TEXT, b"z"*length+b"\0")
			pair.call("menu_23_refresh", limit=2000000)
			fills(pair, side)
			require(("draw_text_at", TEXT, 10, 200) in pair.original.events)


def before_placement(pair):
	# At version 5 the finder touches the stored size. Observe the actual
	# pattern stage, stop at placement and omit all dependent drawing.
	def capture(m, *_):
		m.events.append((m.read(VERSION), m.read(SIZE), m.read(COUNT),
			bytes(m.cpu.mem_read(GRID, 0x690))))
		m.write(SIZE, 0)

	for version, n in enumerate((79, 107, 135, 155, 193, 231, 275, 321, 368), 5):
		pair.reset()
		install(pair)
		text = b"q"*n if n < 256 else b"q"*200+b"1"*24+b"w"*(n-210)
		with pair.intercept("qr_place", "qr_mask", "qr_format"):
			pair.mock("qr_place", capture)
			pair.mock("qr_mask", lambda *_: 0)
			pair.mock("qr_format", lambda *_: 0)
			require(encode(pair, text) == 1)
		observed, size, count, _ = pair.original.events[0]
		if version <= 11:
			require(observed == version and size == 48)
		else:
			# The original clear reaches the version word before the block lookup.
			require(observed == 0 and size == 17 and count == (466 if version == 12 else 532))


def verify(pair):
	complete(pair)
	mask_scores(pair)
	panel(pair)
	before_placement(pair)
